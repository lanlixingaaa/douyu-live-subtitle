"""Lightweight on-demand control service for douyu-live-subtitle v3.

Zero-GPU idle: this process never imports CUDA or Whisper and never pre-spawns
an inference process. It binds 127.0.0.1 and only launches the independent
inference subprocess (worker.py) when a douyu tab calls POST /session/start,
keeps it alive while activeCount >= 1, and destroys it 30 seconds after the
last active session ends.

Endpoints (all localhost-only):
  GET  /health            five-state machine-readable JSON (HTTP 200)
  POST /session/start     register a clientId; spawn worker on demand
  POST /session/heartbeat keep-alive (5 s cadence, 15 s timeout)
  POST /session/stop      unregister a clientId
  POST /transcribe        forward one PCM16LE frame to the worker

CSRF-style gate (no CORS preflight, Origin allow-list, custom header):
  - OPTIONS is always rejected (no Access-Control-Allow-Origin is ever emitted).
  - every mutating endpoint requires header ``X-Douyu-Subtitle: 1``.
  - if an ``Origin`` header is present it must equal https://www.douyu.com.
"""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time

HOST = "127.0.0.1"
ORIGIN = "https://www.douyu.com"
REQUIRED_HEADER = "X-Douyu-Subtitle"
REQUIRED_HEADER_VALUE = "1"
HEARTBEAT_TIMEOUT_S = 15
GRACE_S = 30
INFER_TIMEOUT_S = 15
WORKER_PY = Path(__file__).with_name("worker.py")


def utcnow_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class Worker:
    def __init__(self, proc):
        self.proc = proc
        self.stdin = proc.stdin
        self.stdout = proc.stdout
        self.device = None
        self.ready = False
        self.error = None
        self.ready_event = threading.Event()
        self.results = queue.Queue()
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        try:
            for raw in self.stdout:
                try:
                    obj = json.loads(raw.decode("utf-8"))
                except ValueError:
                    continue
                if obj.get("event") == "ready":
                    self.device = obj.get("device")
                    self.ready = True
                    self.ready_event.set()
                elif obj.get("event") == "error":
                    self.error = obj.get("message", "unknown")
                    self.ready_event.set()
                else:
                    self.results.put(obj)
        except Exception:
            pass
        finally:
            self.ready_event.set()

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def pid(self):
        return self.proc.pid if self.proc is not None else None

    def stop(self):
        # Close input first so the worker sees EOF and can exit cleanly, then
        # escalate to terminate()/kill() and wait for the handle to be reaped.
        try:
            self.stdin.close()
        except Exception:
            pass
        try:
            self.proc.wait(timeout=2)
        except Exception:
            pass
        if self.alive():
            try:
                self.proc.terminate()
            except Exception:
                pass
            try:
                self.proc.wait(timeout=2)
            except Exception:
                pass
        if self.alive():
            try:
                self.proc.kill()
            except Exception:
                pass
            try:
                self.proc.wait(timeout=2)
            except Exception:
                pass
        if self.alive():
            # Backstop: on Windows the venv python.exe is a launcher whose real
            # interpreter (and the CUDA context) runs in a child process. Kill
            # the whole tree so no GPU memory is left behind.
            try:
                subprocess.run(["taskkill", "/PID", str(self.pid()), "/T", "/F"],
                               capture_output=True, timeout=10)
                self.proc.wait(timeout=2)
            except Exception:
                pass
        try:
            self.stdout.close()
        except Exception:
            pass


class SessionManager:
    def __init__(self, force_cpu=False):
        self.lock = threading.RLock()
        self.sessions = {}          # clientId -> time.monotonic() last seen
        self.worker = None
        self.state = "idle"
        self.device = None
        self.grace_deadline = None
        self.last_released_at = None
        self.error = None
        self.count = 0
        self.force_cpu = force_cpu
        self.infer_lock = threading.Lock()
        self._stop = threading.Event()
        self.monitor = threading.Thread(target=self._monitor, daemon=True)
        self.monitor.start()

    # ---- lifecycle helpers (call under self.lock) ----
    def _spawn_locked(self):
        device = "cpu" if self.force_cpu else "cuda"
        cmd = [sys.executable, "-B", str(WORKER_PY), "--device", device]
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=None, bufsize=0, env=env)
        self.worker = Worker(proc)
        self.state = "loading"
        self.device = None
        self.error = None
        self.grace_deadline = None
        self.last_released_at = None

    def _begin_release(self):
        self.state = "releasing"
        self.grace_deadline = time.monotonic() + GRACE_S

    def _destroy_worker(self):
        if self.worker is not None:
            self.worker.stop()
        self.worker = None

    def _finish_release(self):
        self._destroy_worker()
        self.state = "released"
        self.device = None
        self.grace_deadline = None
        self.last_released_at = utcnow_iso()

    # ---- public operations ----
    def start(self, client_id):
        with self.lock:
            self.sessions[client_id] = time.monotonic()
            w = self.worker
            if w is not None and not w.alive():
                self._destroy_worker()
                w = None
            if w is None:
                # idle/released/error -> (re)spawn and enter loading.
                self._spawn_locked()
            elif self.state == "releasing":
                # reuse the still-loaded worker: cancel the grace timer.
                self.grace_deadline = None
                self.state = "ready" if w.ready else "loading"
                self.device = w.device
            return self.snapshot()

    def heartbeat(self, client_id):
        with self.lock:
            if client_id in self.sessions:
                self.sessions[client_id] = time.monotonic()
                return True
            return False

    def stop(self, client_id):
        with self.lock:
            self.sessions.pop(client_id, None)
            if (len(self.sessions) == 0 and self.state in ("ready", "loading")
                    and self.worker is not None and self.worker.alive()):
                self._begin_release()
            return self.snapshot()

    def transcribe(self, pcm):
        with self.lock:
            if self.state != "ready" or self.worker is None or not self.worker.alive():
                return 503, {"state": self.state, "error": "not ready"}
            w = self.worker
        if not self.infer_lock.acquire(blocking=False):
            return 429, {"state": "busy"}
        try:
            # Drop any stale result from a previously timed-out request.
            while True:
                try:
                    w.results.get_nowait()
                except queue.Empty:
                    break
            try:
                w.stdin.write(len(pcm).to_bytes(4, "big") + pcm)
                w.stdin.flush()
            except (BrokenPipeError, OSError):
                return 503, {"state": "error"}
            try:
                result = w.results.get(timeout=INFER_TIMEOUT_S)
            except queue.Empty:
                return 503, {"state": "retry"}
            with self.lock:
                self.count += 1
            return 200, result
        finally:
            self.infer_lock.release()

    def active_count(self):
        with self.lock:
            return len(self.sessions)

    def snapshot(self):
        with self.lock:
            w = self.worker
            alive = w is not None and w.alive()
            pid = w.pid() if w is not None else None
            grace = None
            if self.state == "releasing" and self.grace_deadline is not None:
                grace = max(0, min(GRACE_S, int(round(self.grace_deadline - time.monotonic()))))
            return {
                "state": self.state,
                "ready": self.state == "ready",
                "workerAlive": alive,
                "workerPid": pid,
                "device": self.device,
                "activeCount": len(self.sessions),
                "graceRemainingSec": grace,
                "lastReleasedAt": self.last_released_at,
                "model": "large-v3-turbo",
                "count": self.count,
            }

    def shutdown(self):
        self._stop.set()
        with self.lock:
            self._destroy_worker()

    # ---- monitor thread: time-based transitions only ----
    def _monitor(self):
        while not self._stop.is_set():
            time.sleep(0.25)
            with self.lock:
                self._tick()

    def _tick(self):
        now = time.monotonic()
        # 1. purge stale sessions (no heartbeat for > 15 s)
        stale = [cid for cid, seen in self.sessions.items() if now - seen > HEARTBEAT_TIMEOUT_S]
        for cid in stale:
            self.sessions.pop(cid, None)
        w = self.worker
        # 2. worker finished loading (or failed)
        if w is not None and self.state == "loading":
            if w.error is not None:
                self.error = w.error
                self._destroy_worker()
                self.state = "error"
            elif w.ready:
                self.device = w.device
                if len(self.sessions) >= 1:
                    self.state = "ready"
                else:
                    self._begin_release()
        # 3. worker died unexpectedly
        if w is not None and not w.alive():
            if self.state in ("loading", "ready"):
                self.error = "worker exited unexpectedly"
                self._destroy_worker()
                self.state = "error"
            elif self.state == "releasing":
                self._finish_release()
        # 4. active-count transitions
        active = len(self.sessions)
        if active == 0:
            if self.state in ("ready", "loading") and self.worker is not None and self.worker.alive():
                self._begin_release()
        else:
            if self.state == "releasing":
                self.grace_deadline = None
                self.state = "ready" if w and w.ready else "loading"
        # 5. grace expiry
        if self.state == "releasing" and self.grace_deadline is not None and now >= self.grace_deadline:
            self._finish_release()


manager = None  # set in main()


class Handler(BaseHTTPRequestHandler):
    timeout = 10

    def log_message(self, *args):
        pass

    def reply(self, status, obj):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except (ConnectionError, BrokenPipeError, OSError):
            pass

    def csrf_ok(self):
        origin = self.headers.get("Origin")
        if origin is not None and origin != ORIGIN:
            return False
        return self.headers.get(REQUIRED_HEADER) == REQUIRED_HEADER_VALUE

    def read_json_body(self):
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return None
        if n <= 0 or n > 1_000_000:
            return None
        raw = self.rfile.read(n)
        try:
            return json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None

    def do_OPTIONS(self):
        self.reply(403, {"error": "no-cors"})

    def do_GET(self):
        if self.path != "/health":
            return self.reply(404, {"error": "not found"})
        self.reply(200, manager.snapshot())

    def do_POST(self):
        if self.path in ("/session/start", "/session/heartbeat", "/session/stop"):
            return self.session(self.path.rsplit("/", 1)[1])
        if self.path == "/transcribe":
            return self.transcribe()
        return self.reply(404, {"error": "not found"})

    def session(self, action):
        # Gate before reading any body: untrusted cross-site requests die here.
        if not self.csrf_ok():
            return self.reply(403, {"error": "forbidden"})
        if self.headers.get_content_type() != "application/json":
            return self.reply(415, {"error": "bad content type"})
        body = self.read_json_body()
        if not isinstance(body, dict) or not isinstance(body.get("clientId"), str) or not body["clientId"]:
            return self.reply(400, {"error": "bad clientId"})
        cid = body["clientId"]
        if action == "start":
            return self.reply(200, manager.start(cid))
        if action == "heartbeat":
            ok = manager.heartbeat(cid)
            return self.reply(200, {"registered": ok, "activeCount": manager.active_count()})
        return self.reply(200, manager.stop(cid))

    def transcribe(self):
        if not self.csrf_ok():
            return self.reply(403, {"error": "forbidden"})
        if self.headers.get_content_type() != "application/octet-stream":
            return self.reply(415, {"error": "bad content type"})
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self.reply(400, {"error": "bad length"})
        if not 8000 <= n <= 96000 or n % 2:
            return self.reply(400, {"error": "bad pcm"})
        pcm = self.rfile.read(n)
        if len(pcm) != n:
            return self.reply(400, {"error": "short body"})
        status, obj = manager.transcribe(pcm)
        return self.reply(status, obj)


def main():
    global manager
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=18766)
    parser.add_argument("--cpu", action="store_true")
    args = parser.parse_args()
    manager = SessionManager(force_cpu=args.cpu)
    http = ThreadingHTTPServer((HOST, args.port), Handler)
    print(f"IDLE zero-GPU control http://{HOST}:{args.port}/health  Ctrl+C to stop", flush=True)
    try:
        http.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        manager.shutdown()
        http.server_close()


if __name__ == "__main__":
    main()
