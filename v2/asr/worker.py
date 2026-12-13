"""CUDA/CPU inference subprocess spawned on demand by control.py.

The parent (control.py) never imports CUDA/Whisper. This process is the only
one that loads the model and touches the GPU. Communication is a frame
protocol on stdin/stdout:

  parent -> worker : 4-byte big-endian length + raw 16 kHz mono PCM16LE
  worker -> parent : UTF-8 JSON, one object per line
      {"event":"ready","device":"cuda"|"cpu"}          after model loaded
      {"event":"error","message":"..."}                unrecoverable load failure
      {"state":..., "lang":..., "confidence":..., "text":..., "ms":...}  result

Keep the recognizer identical to v1 (en/ja/ko auto-detect, silence / non-target
language / low-confidence filtering) so no regression in transcription quality.
"""
import argparse
import json
import os
import re
from pathlib import Path
import sys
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


def emit(obj):
    sys.stdout.buffer.write(json.dumps(obj, ensure_ascii=False).encode("utf-8") + b"\n")
    sys.stdout.buffer.flush()


def setup_cuda_dirs():
    dirs = [p for base in (ROOT / "gpu", ROOT / "dnn", Path(sys.prefix) / "Lib/site-packages")
            for p in base.glob("nvidia/*/bin")]
    os.environ["PATH"] = os.pathsep.join([*map(str, dirs), os.environ["PATH"]])
    handles = [os.add_dll_directory(str(p)) for p in dirs]
    return handles


def load_model(device):
    from faster_whisper import WhisperModel
    return WhisperModel(str(MODEL), device=device, cpu_threads=4,
                        compute_type="float16" if device == "cuda" else "int8",
                        local_files_only=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--device", default="cuda")
    args = parser.parse_args()

    device = args.device
    handles = None
    try:
        if device == "cuda":
            try:
                handles = setup_cuda_dirs()
            except OSError:
                handles = None
        model = load_model(device)
    except Exception:
        if device == "cuda":
            # CUDA unavailable or failed to init; fall back to CPU (v1 behaviour).
            device = "cpu"
            try:
                model = load_model("cpu")
            except Exception as e:
                emit({"event": "error", "message": "cpu load failed: %s %s" % (type(e).__name__, str(e)[:160])})
                return 1
        else:
            emit({"event": "error", "message": "load failed: %s" % type(e).__name__})
            return 1

    try:
        # Warm-up / self-check so failures surface before announcing ready.
        import numpy as np
        segments, _ = model.transcribe(np.zeros(32000, np.float32), beam_size=1, temperature=0)
        list(segments)
        recognize(model, np.full(24000, 300, dtype="<i2").tobytes())
        emit({"event": "ready", "device": device})

        stdin = sys.stdin.buffer
        while True:
            header = stdin.read(4)
            if len(header) < 4:
                break
            n = int.from_bytes(header, "big")
            pcm = stdin.read(n)
            if len(pcm) < n:
                break
            start = time.perf_counter()
            result = recognize(model, pcm)
            result["ms"] = round((time.perf_counter() - start) * 1000, 1)
            emit(result)
    except (BrokenPipeError, OSError, ValueError, KeyboardInterrupt):
        pass
    finally:
        try:
            sys.stdout.buffer.close()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
