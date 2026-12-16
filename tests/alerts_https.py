"""Loopback-only acceptance of the standalone notifier. No owner or broker."""

import os
import queue
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from deck import alerts


class Receiver(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        self.server.requests.put((self.path, self.headers.get("Authorization"), body))
        self.send_response(self.server.code)
        self.send_header("Location", "/do-not-follow")
        self.end_headers()


def main():
    with (
        tempfile.TemporaryDirectory() as home,
        ThreadingHTTPServer(("127.0.0.1", 0), Receiver) as server,
    ):
        root = Path(home)
        cert, key = root / "cert.pem", root / "key.pem"
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-days",
                "1",
                "-subj",
                "/CN=localhost",
                "-addext",
                "subjectAltName=IP:127.0.0.1",
                "-keyout",
                key,
                "-out",
                cert,
            ],
            stderr=subprocess.DEVNULL,
            check=True,
        )
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
        server.requests = queue.Queue()
        server.code = 307
        threading.Thread(target=server.serve_forever, daemon=True).start()
        path = root / "health.json"
        alerts.write(path, codes=["Live.review"])
        proc = subprocess.Popen(
            [sys.executable, "-m", "deck.watch"],
            env=dict(
                PATH=os.environ["PATH"],
                SSL_CERT_FILE=str(cert),
                DECK_WATCH_DIR=home,
                DECK_ALERT_URL=f"https://127.0.0.1:{server.server_port}/private",
                DECK_ALERT_TOKEN="test-only",
                DECK_ALERT_LANG="en",
            ),
        )
        try:

            def receive():
                path, token, body = server.requests.get(timeout=26)
                assert path == "/private" and token == "Bearer test-only"
                return body

            assert "Review required" in receive()
            time.sleep(0.5)
            assert alerts.read(root / "watch.json")["pending"]
            server.code = 204
            alerts.write(path, codes=[])
            retry = receive()
            assert "Earlier delivery failed" in retry and "Review required" in retry
            assert "heartbeat missing" in receive()
            alerts.write(path, codes=[])
            assert "No current warnings" in receive()
            alerts.write(path, codes=[])
            reference = alerts.request_test(root)["reference"]
            assert receive() == f"Nautilus Deck\nTest notification · {reference}"
            for _ in range(40):
                if alerts.test_status(root)["phase"] == "accepted":
                    break
                time.sleep(0.05)
            assert alerts.test_status(root)["phase"] == "accepted"
            assert server.requests.empty()
            print("PASS HTTPS bearer, 307 refusal, retry, lost pulse and recovery")
        finally:
            proc.terminate()
            proc.wait(timeout=5)
            server.shutdown()


if __name__ == "__main__":
    main()
