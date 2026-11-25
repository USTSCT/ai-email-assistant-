"""Narrow localhost-only HTTP bridge for USTS n8n Gmail sync calls.

Only the protected sync status and batch endpoints are forwarded to the app.
Do not bind the published Docker port to a public interface.
"""

from http.client import HTTPConnection, HTTPSConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from urllib.parse import urlsplit


UPSTREAM = urlsplit(os.environ.get("UPSTREAM_URL", "http://app:8000"))
PORT = int(os.environ.get("PORT", "8081"))
MAX_BODY_BYTES = 2 * 1024 * 1024


class SyncProxyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "MailAssistantSyncBridge"

    def do_GET(self):
        self._forward("GET", "/api/internal/sync/status")

    def do_POST(self):
        self._forward("POST", "/api/internal/sync/batch")

    def do_HEAD(self):
        self._reject(405)

    def do_PUT(self):
        self._reject(405)

    def do_PATCH(self):
        self._reject(405)

    def do_DELETE(self):
        self._reject(405)

    def _forward(self, method, expected_path):
        request_path = urlsplit(self.path)
        if request_path.path != expected_path or request_path.query or request_path.fragment:
            self._reject(404)
            return

        body = b""
        if method == "POST":
            if self.headers.get_content_type() != "application/json":
                self._reject(415)
                return
            try:
                length = int(self.headers.get("Content-Length", "-1"))
            except ValueError:
                self._reject(400)
                return
            if length < 0 or length > MAX_BODY_BYTES:
                self._reject(413 if length > MAX_BODY_BYTES else 411)
                return
            body = self.rfile.read(length)
            if len(body) != length:
                self._reject(400)
                return
        elif self.headers.get("Content-Length") not in (None, "0"):
            self._reject(400)
            return

        secret = self.headers.get("X-Webhook-Secret", "")
        if not secret or len(secret) > 512:
            self._reject(401)
            return

        headers = {"X-Webhook-Secret": secret, "Accept": "application/json"}
        if method == "POST":
            headers["Content-Type"] = "application/json"

        connection_type = HTTPSConnection if UPSTREAM.scheme == "https" else HTTPConnection
        connection = connection_type(UPSTREAM.hostname, UPSTREAM.port, timeout=30)
        try:
            connection.request(method, expected_path, body=body if method == "POST" else None, headers=headers)
            response = connection.getresponse()
            payload = response.read(MAX_BODY_BYTES + 1)
            if len(payload) > MAX_BODY_BYTES:
                self._reject(502)
                return
            self.send_response(response.status)
            self.send_header("Content-Type", response.getheader("Content-Type", "application/json"))
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)
        except Exception:
            self._reject(502)
        finally:
            connection.close()

    def _reject(self, status):
        payload = b'{"error":"Request not allowed"}'
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format, *args):
        # Avoid recording request paths, which could later carry identifiers.
        return


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), SyncProxyHandler).serve_forever()
