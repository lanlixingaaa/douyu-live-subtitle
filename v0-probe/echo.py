"""One-shot diagnostic protocol, loopback only. Stop with Ctrl+C."""
import base64
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Echo(BaseHTTPRequestHandler):
    timeout = 8

    def log_message(self, *args):
        pass

    def do_POST(self):
        if (self.path != "/probe" or self.headers.get("Content-Length") != "4"
                or self.rfile.read(4) != b"ping"):
            return self.send_error(400)
        self.send_response(200)
        self.send_header("Content-Length", "4")
        self.end_headers()
        self.wfile.write(b"pong")

    def do_GET(self):
        key = self.headers.get("Sec-WebSocket-Key")
        if (self.path != "/probe" or not key or
                self.headers.get("Origin") != "https://www.douyu.com" or
                self.headers.get("Upgrade", "").lower() != "websocket"):
            return self.send_error(403)
        digest = hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode())
        self.protocol_version = "HTTP/1.1"
        self.send_response(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", base64.b64encode(digest.digest()).decode())
        self.end_headers()
        self.close_connection = True
        if self.rfile.read(2) == b"\x81\x84":
            mask, data = self.rfile.read(4), self.rfile.read(4)
            if bytes(a ^ b for a, b in zip(mask, data)) == b"ping":
                self.wfile.write(b"\x81\x04pong\x88\x02\x03\xe8")


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 18765), Echo).serve_forever()
