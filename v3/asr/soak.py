"""Run against an idle isolated control service; sample whole-board VRAM."""
import json
import time
import sys
from selftest import gpu_memory_used_mb
from check import http, sample, np

base = "http://127.0.0.1:" + sys.argv[1]
pcm = [(np.clip(sample(k)[:28800], -1, 1)*32767).astype("<i2").tobytes()
       for k in ("en", "ja", "ko")]

def session(action):
    return http(base + "/session/" + action, b'{"clientId":"turbo-soak"}',
                {"Content-Type":"application/json"})

idle = gpu_memory_used_mb()
assert http(base+"/health")["state"] in ("idle", "released")
t = time.monotonic()
session("start")
try:
    while (h := http(base+"/health"))["state"] != "ready":
        assert time.monotonic()-t < 14, h
        time.sleep(.1)
    start = time.monotonic()
    print(json.dumps(dict(idleMiB=idle, cold=round(start-t,3), device=h["device"])), flush=True)
    assert h["device"] == "cuda"
    i = 0
    while True:
        session("heartbeat")
        r = http(base+"/transcribe", pcm[i%3], {"Content-Type":"application/octet-stream"})
        sec = round(time.monotonic()-start, 3)
        print(json.dumps(dict(sec=sec, deltaMiB=gpu_memory_used_mb()-idle,
                              ms=r["ms"], state=r["state"])), flush=True)
        if sec >= 600:
            break
        i += 1
        time.sleep(max(0, start+i*2-time.monotonic()))
finally:
    session("stop")
