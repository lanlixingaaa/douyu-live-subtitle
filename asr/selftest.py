"""v2 lifecycle + CSRF + GPU-memory self-test (offline; no network needed).

Spawns control.py on a test port, then walks the whole five-state machine and
records evidence as JSONL. It uses the already-downloaded Whisper model for a
silence inference so the CUDA path is genuinely exercised without needing live
speech. GPU evidence is the *total* VRAM delta (this WDDM system reports
per-process CUDA memory as [N/A], and the venv python.exe launcher runs the
real interpreter/CUDA context in a child process).

    F:/Workbench/opencode/douyu-live-subtitle/v3/runtime/env/Scripts/python.exe -B selftest.py --port 18777
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.error
import urllib.request

CONTROL = Path(__file__).with_name("control.py")
from prepare import ROOT as DEFAULT_HOME
DEFAULT_PY = DEFAULT_HOME / "env/Scripts/python.exe"
HDR = {"X-Douyu-Subtitle": "1"}


def req(url, method="GET", data=None, headers=None, timeout=20):
    h = {}
    if headers:
        h.update(headers)
    r = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode("utf-8"))
        except Exception:
            body = {}
        return e.code, body


def gpu_memory_used_mb():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10)
        return int(out.stdout.strip())
    except Exception:
        return None


def nvidia_python_compute_pids():
    """PIDs of python.exe entries currently holding a GPU (graphics/CUDA) context."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-compute-apps=pid,process_name",
                              "--format=csv,noheader"], capture_output=True, text=True, timeout=10)
        pids = []
        for line in out.stdout.splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 2 and parts[0].isdigit() and parts[1].lower().endswith("python.exe"):
                pids.append(int(parts[0]))
        return pids
    except Exception:
        return None


class Recorder:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.results = []

    def log(self, check, ok, detail):
        rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "check": check, "ok": bool(ok), **detail}
        self.results.append(rec)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(("[PASS] " if ok else "[FAIL] ") + check, flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=18777)
    ap.add_argument("--python", type=Path, default=DEFAULT_PY)
    ap.add_argument("--dy-home", type=Path, default=DEFAULT_HOME)
    ap.add_argument("--evidence", type=Path, default=Path(r"F:\Workbench\opencode\_scratch\douyu-live-subtitle\lifecycle-run.jsonl"))
    ap.add_argument("--no-gpu-check", action="store_true")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    base = f"http://127.0.0.1:{args.port}"
    env = dict(os.environ)
    env["DY_HOME"] = str(args.dy_home)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.Popen([str(args.python), "-B", str(CONTROL), "--port", str(args.port)],
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    rec = Recorder(args.evidence)
    try:
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                status, _ = req(base + "/health")
                if status == 200:
                    break
            except Exception:
                pass
            time.sleep(0.3)
        else:
            rec.log("server started", False, {})
            return 1

        def health():
            status, body = req(base + "/health")
            assert status == 200, body
            return body

        def start(cid):
            return req(base + "/session/start", "POST",
                       json.dumps({"clientId": cid}).encode(),
                       {"Content-Type": "application/json", **HDR})

        def stop(cid):
            return req(base + "/session/stop", "POST",
                       json.dumps({"clientId": cid}).encode(),
                       {"Content-Type": "application/json", **HDR})

        def heartbeat(cid):
            return req(base + "/session/heartbeat", "POST",
                       json.dumps({"clientId": cid}).encode(),
                       {"Content-Type": "application/json", **HDR})

        def wait_ready(cid, timeout=60):
            t0 = time.time()
            while time.time() < t0 + timeout:
                h = health()
                if h["state"] == "ready":
                    return h, round(time.time() - t0, 1)
                if h["state"] == "error":
                    return h, None
                heartbeat(cid)
                time.sleep(.2)
            return h, None

        # 1. idle / zero-GPU contract
        h = health()
        mem_idle = gpu_memory_used_mb()
        py_idle = nvidia_python_compute_pids()
        rec.log("idle five-state contract", all([
            h["state"] == "idle", h["ready"] is False, h["workerAlive"] is False,
            h["workerPid"] is None, h["activeCount"] == 0, h["device"] is None,
            h["lastReleasedAt"] is None]), h)
        if not args.no_gpu_check:
            rec.log("idle: no python CUDA context + memory baseline",
                    py_idle is not None and len(py_idle) == 0 and mem_idle is not None,
                    {"memIdleMB": mem_idle, "pythonPids": py_idle})

        # 2. CSRF / wake protection
        s, _ = req(base + "/session/start", "POST",
                   json.dumps({"clientId": "c-nohdr"}).encode(),
                   {"Content-Type": "application/json"})
        rec.log("start without X-Douyu-Subtitle -> 403", s == 403, {"status": s})

        s, _ = req(base + "/session/start", "POST",
                   json.dumps({"clientId": "c-evil"}).encode(),
                   {"Content-Type": "application/json", "Origin": "https://evil.example"})
        rec.log("start with evil Origin -> 403", s == 403, {"status": s})

        s, _ = req(base + "/session/start", "POST",
                   json.dumps({"clientId": "c-evil"}).encode(),
                   {"Content-Type": "application/json", "X-Douyu-Subtitle": "1",
                    "Origin": "https://evil.example"})
        rec.log("start with header + evil Origin -> 403", s == 403, {"status": s})

        s, _ = req(base + "/session/start", "OPTIONS")
        rec.log("OPTIONS -> 403 (no CORS preflight)", s == 403, {"status": s})

        # 3. legitimate start -> loading -> ready (on-demand load)
        s, b = start("c1")
        rec.log("start with header -> 200", s == 200 and b.get("activeCount", 0) >= 1,
                {"status": s, **b})
        h, load_sec = wait_ready("c1")
        rec.log("worker reached ready (loading -> ready)", load_sec is not None
                and h["ready"] is True and h["workerAlive"] is True and h["workerPid"] > 0
                and h["device"] in ("cuda", "cpu") and h["activeCount"] >= 1,
                {**h, "loadSec": load_sec})

        if not args.no_gpu_check and h["device"] == "cuda":
            mem_ready = gpu_memory_used_mb()
            py_ready = nvidia_python_compute_pids()
            rec.log("ready: GPU memory increased", mem_ready is not None and mem_idle is not None
                    and mem_ready - mem_idle >= 200,
                    {"memIdleMB": mem_idle, "memReadyMB": mem_ready})
            rec.log("ready: python CUDA context present",
                    py_ready is not None and len(py_ready) >= 1, {"pythonPids": py_ready})

        # 4. inference path (silence; no network)
        silence = bytes(32000 * 2)
        s, r = req(base + "/transcribe", "POST", silence,
                   {"Content-Type": "application/octet-stream", **HDR})
        rec.log("transcribe silence -> 200", s == 200 and r.get("state") == "silence"
                and not r.get("text"), {"status": s, **r})

        # 5. multi-tab reference counting: open 2, close 1 -> keep alive over grace
        start("c2")
        h = health()
        rec.log("two tabs: activeCount >= 2", h["activeCount"] >= 2, h)
        stop("c1")
        h = health()
        rec.log("close one of two: still ready, activeCount 1",
                h["state"] == "ready" and h["activeCount"] == 1, h)
        end = time.time() + 35
        while time.time() < end:      # keep c2 heartbeating the whole grace window
            heartbeat("c2")
            time.sleep(4)
        h = health()
        rec.log("after >30s with one tab heartbeating: worker NOT released",
                h["state"] == "ready" and h["workerAlive"] is True and h["activeCount"] == 1, h)

        # 6. heartbeat timeout path (page closed without a delivered stop)
        time.sleep(17)                # > 15 s heartbeat timeout
        h = health()
        rec.log("after 15s without heartbeat: session purged -> releasing",
                h["activeCount"] == 0 and h["state"] in ("releasing", "released"), h)

        # 7. grace expiry -> released, memory returned
        deadline = time.time() + 40
        while time.time() < deadline:
            h = health()
            if h["state"] == "released":
                break
            time.sleep(1)
        rec.log("after 30s grace -> released", h["state"] == "released"
                and h["workerAlive"] is False and h["workerPid"] is None
                and h["activeCount"] == 0 and h["lastReleasedAt"] is not None, h)
        if not args.no_gpu_check:
            mem_rel = gpu_memory_used_mb()
            py_rel = nvidia_python_compute_pids()
            rec.log("released: GPU memory returned to baseline",
                    mem_rel is not None and mem_idle is not None and mem_rel - mem_idle <= 150,
                    {"memIdleMB": mem_idle, "memReleasedMB": mem_rel})
            rec.log("released: no python CUDA context", py_rel is not None and len(py_rel) == 0,
                    {"pythonPids": py_rel})

        # 8. second wake without restarting the terminal
        start("c3")
        h, reload_sec = wait_ready("c3")
        rec.log("second wake reached ready", reload_sec is not None and h["state"] == "ready"
                and h["workerAlive"] is True, {**h, "reloadSec": reload_sec})
        stop("c3")

        fails = [r for r in rec.results if not r["ok"]]
        print("\n%d checks, %d failed" % (len(rec.results), len(fails)), flush=True)
        return 1 if fails else 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()


if __name__ == "__main__":
    sys.exit(main())
