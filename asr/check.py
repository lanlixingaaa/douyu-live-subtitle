"""Optional end-to-end ASR regression using public, hash-checked audio in RAM.

Requires the v3 control service to be running. Exercises the full session
lifecycle (start -> wait ready -> transcribe -> stop) plus en/ja/ko accuracy
and the negative cases. Needs network to fetch the ModelScope samples.
"""
import argparse
import hashlib
import io
import json
import subprocess
import sys
import time
from urllib.request import Request, urlopen

import av
import numpy as np

HASHES = {
    "en": "f10378336a4e584f3f63799e62f99d5add3c2a401b51d3abe7d3a3a82f255ada",
    "ja": "496dbc43b289e1d0d0cb916df9737450bca56acd8aaca046a7a2472363b1be53",
    "ko": "8612f62db8319a6cb4ab4b1d2039bfc32f174f89611889ddafdeb5c0a6070b5f",
    "zh": "0e64de19e4ff9a02e682955c9112f32d2317cfdbb5bc2f3504664044c993f195",
}

HEADERS = {"X-Douyu-Subtitle": "1"}


def http(url, data=None, headers=None, method=None, timeout=15):
    h = dict(HEADERS)
    if headers:
        h.update(headers)
    req = Request(url, data=data, headers=h, method=method)
    return json.load(urlopen(req, timeout=timeout))


def sample(lang):
    url = f"https://www.modelscope.cn/models/iic/SenseVoiceSmall/resolve/master/example/{lang}.mp3"
    data = subprocess.check_output(["curl.exe", "-fsSL", "--max-time", "45", "--retry", "2", url])
    if hashlib.sha256(data).hexdigest() != HASHES[lang]:
        raise ValueError(f"Sample changed: {lang}")
    resampler = av.AudioResampler(format="fltp", layout="mono", rate=16000)
    with av.open(io.BytesIO(data)) as f:
        return np.concatenate([out.to_ndarray()[0] for frame in f.decode(audio=0)
                               for out in resampler.resample(frame)])


def cases():
    for lang in HASHES:
        audio = sample(lang)
        for index in range(2):
            yield lang, audio[index * 40000:(index + 1) * 40000]
    yield "silence", np.zeros(32000)
    yield "noise", np.random.default_rng(23).normal(0, .07, 32000)
    t = np.arange(32000) / 16000
    yield "music", sum(.08 * np.sin(2 * np.pi * f * t) for f in (261.63, 329.63, 392))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=18766)
    parser.add_argument("--client-id", default="check-py-client")
    args = parser.parse_args()
    base = f"http://127.0.0.1:{args.port}"
    print("health:", json.load(urlopen(base + "/health", timeout=5)))
    print("start:", http(base + "/session/start", json.dumps({"clientId": args.client_id}).encode(),
                         {"Content-Type": "application/json"}, "POST"))
    deadline = time.time() + 180
    while time.time() < deadline:
        h = json.load(urlopen(base + "/health", timeout=5))
        if h["state"] == "ready":
            break
        if h["state"] in ("error", "released"):
            raise SystemExit("server not ready: " + json.dumps(h))
        time.sleep(1)
    else:
        raise SystemExit("timed out waiting for ready")
    print("ready:", json.load(urlopen(base + "/health", timeout=5)))

    failed = 0
    for expected, audio in cases():
        http(base + "/session/heartbeat", json.dumps({"clientId": args.client_id}).encode(),
             {"Content-Type": "application/json"}, "POST")
        pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
        start = time.perf_counter()
        result = http(base + "/transcribe", pcm, {"Content-Type": "application/octet-stream"}, "POST")
        result.update(sample=expected, sha256=hashlib.sha256(pcm).hexdigest(), seconds=len(pcm) / 32000,
                      roundTripMs=round((time.perf_counter() - start) * 1000, 1))
        if expected in ("en", "ja", "ko"):
            ok = result["lang"] == expected and bool(result["text"])
        else:
            ok = not result["text"]
        print(json.dumps(result, ensure_ascii=False))
        failed += int(not ok)
    print("stop:", http(base + "/session/stop", json.dumps({"clientId": args.client_id}).encode(),
                        {"Content-Type": "application/json"}, "POST"))
    sys.exit(int(bool(failed)))


if __name__ == "__main__":
    main()
