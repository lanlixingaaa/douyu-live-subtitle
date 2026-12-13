"""Stateless 16 kHz mono PCM16LE transcription, bounded to one inference."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from multiprocessing import Pipe, Process, freeze_support
import os
import re
from pathlib import Path
import sys
import threading
import time

from prepare import MODEL, ROOT


def recognize(model, pcm):
    import numpy as np
    from faster_whisper.audio import pad_or_trim
    from faster_whisper.tokenizer import Tokenizer
    from faster_whisper.vad import get_speech_timestamps, VadOptions
    audio = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
    result = dict(text="", lang=None, confidence=0, state="silence")
    if np.mean(audio * audio) < 0.000004:
        return result
    spans = get_speech_timestamps(audio, VadOptions(min_speech_duration_ms=200,
                                                  min_silence_duration_ms=250, speech_pad_ms=160))
    if not spans:
        return result
    # Reuse one encoder pass for language detection and decoding.
    speech = audio[spans[0]["start"]:spans[-1]["end"]]
    encoded = model.encode(pad_or_trim(model.feature_extractor(speech)))
    label, confidence = model.model.detect_language(encoded)[0][0]
    lang = label[2:-2]
    result.update(lang=lang, confidence=round(confidence, 4))
    if lang not in ("en", "ja", "ko"):
        return dict(result, state="other")
    if confidence < 0.55:
        return dict(result, state="uncertain")
    tok = Tokenizer(model.hf_tokenizer, True, "transcribe", lang)
    prediction = model.model.generate(
        encoded, [tok.sot_sequence + [tok.no_timestamps]], beam_size=1, max_length=54,
        return_scores=True, return_no_speech_prob=True, suppress_blank=True,
        suppress_tokens=list(tok.non_speech_tokens))[0]
    text = tok.decode(prediction.sequences_ids[0]).strip()
    # Clipped words at a window boundary can raise no-speech despite strong
    # language and token scores. Relax only one threshold at a time.
    score = prediction.scores[0]
    confident = confidence >= 0.9
    if (prediction.no_speech_prob > (0.8 if confidence >= 0.85 and score > -0.7 else 0.6) or
            score < (-1.15 if confident and prediction.no_speech_prob < 0.35 else -1.0) or
            not any(c.isalpha() for c in text) or re.search(r"(.{2,})\1{3,}|\ufffd", text)):
        return dict(result, state="uncertain")
    return dict(result, state="speech", text=text)


def worker(conn, device):
    # Isolate native DLL load/inference failures from the HTTP process.
    try:
        if device == "cuda":
            dirs = [p for base in (ROOT / "gpu", ROOT / "dnn", Path(sys.prefix) / "Lib/site-packages")
                    for p in base.glob("nvidia/*/bin")]
            os.environ["PATH"] = os.pathsep.join([*map(str, dirs), os.environ["PATH"]])
            handles = [os.add_dll_directory(str(p)) for p in dirs]
        from faster_whisper import WhisperModel
        import numpy as np
        model = WhisperModel(str(MODEL), device=device, cpu_threads=4,
                             compute_type="float16" if device == "cuda" else "int8",
                             local_files_only=True)
        segments, _ = model.transcribe(np.zeros(32000, np.float32), beam_size=1, temperature=0)
        list(segments)
        recognize(model, np.full(24000, 300, dtype="<i2").tobytes())
        conn.send(True)
        while True:
            pcm = conn.recv_bytes()
            start = time.perf_counter()
            result = recognize(model, pcm)
            result["ms"] = round((time.perf_counter() - start) * 1000, 1)
            conn.send(result)
    except (EOFError, KeyboardInterrupt):
        pass
    except Exception as e:
        print(device, type(e).__name__, str(e)[:220], flush=True)
    finally:
        conn.close()


class Engine:
    def __init__(self):
        self.lock = threading.Lock()
        self.proc = None
        self.device = "loading"
        self.count = 0

    def stop(self):
        if self.proc:
            self.pipe.close()
            self.proc.join(1)
            if self.proc.is_alive():
                self.proc.terminate()
                self.proc.join()
            self.proc = None

    def start(self, device):
        self.stop()
        self.device = "loading"
        print("Loading Whisper Small:", device, flush=True)
        self.pipe, child = Pipe()
        self.proc = Process(target=worker, args=(child, device), daemon=True)
        self.proc.start()
        child.close()
        try:
            if not self.pipe.poll(90) or self.pipe.recv() is not True:
                raise TimeoutError()
            self.device = device
        except (OSError, EOFError, TimeoutError):
            self.stop()
            if device == "cpu":
                self.device = "error"
                raise RuntimeError("CPU initialization failed; check model and dependencies.")
            print("CUDA unavailable. Falling back to CPU.", flush=True)
            self.start("cpu")

    def infer(self, pcm):
        if not self.lock.acquire(False):
            return 429, {"state": "busy"}
        try:
            if self.device == "error":
                return 503, {"state": "error"}
            self.pipe.send_bytes(pcm)
            if not self.pipe.poll(12):
                raise TimeoutError()
            result = self.pipe.recv()
            self.count += 1
            return 200, result
        except (EOFError, OSError, TimeoutError):
            print("Inference failed; restarting on CPU.", flush=True)
            try:
                self.start("cpu")
            except RuntimeError:
                return 503, {"state": "error"}
            return 503, {"state": "retry"}
        finally:
            self.lock.release()


class Handler(BaseHTTPRequestHandler):
    timeout = 5

    def log_message(self, *args):
        pass

    def reply(self, status, obj):
        data = json.dumps(obj).encode()
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except ConnectionError:
            pass

    def do_GET(self):
        if self.path != "/health":
            return self.reply(404, {})
        ready = engine.device in ("cuda", "cpu") and engine.proc.is_alive()
        self.reply(200 if ready else 503, dict(ready=ready, device=engine.device,
                   model="whisper-small", count=engine.count))

    def do_POST(self):
        if self.path != "/transcribe":
            return self.reply(404, {})
        if self.headers.get_content_type() != "application/octet-stream":
            return self.reply(415, {})
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self.reply(400, {})
        if not 8000 <= n <= 96000 or n % 2:
            return self.reply(400, {})
        pcm = self.rfile.read(n)
        if len(pcm) != n:
            return self.reply(400, {})
        self.reply(*engine.infer(pcm))


if __name__ == "__main__":
    freeze_support()
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=18766)
    parser.add_argument("--cpu", action="store_true")
    args = parser.parse_args()
    engine = Engine()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as http:
        try:
            engine.start("cpu" if args.cpu else "cuda")
            print(f"READY {engine.device} http://127.0.0.1:{args.port}/health  Ctrl+C to stop", flush=True)
            http.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            engine.stop()
