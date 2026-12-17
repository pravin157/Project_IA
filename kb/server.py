"""Minimal local image server: GET /images/<ab>/<sha256>.<ext> and /health, bound to 127.0.0.1.

Serves only files whose path matches the storage-key pattern inside IMAGE_STORAGE_ROOT
(no directory listing, no traversal, no other paths). Not for remote deployment.
"""
from __future__ import annotations

import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from kb.storage.provider import LocalStorageProvider, StorageError

_PATH_RE = re.compile(r"^/images/([0-9a-f]{2}/[0-9a-f]{64}\.(png|jpg|gif|webp))$")
_MIME = {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif", "webp": "image/webp"}


def make_handler(provider: LocalStorageProvider):
    class Handler(BaseHTTPRequestHandler):
        server_version = "intoaec-kb-images"

        def log_message(self, fmt, *args):  # keep local paths out of logs
            pass

        def do_GET(self):  # noqa: N802
            if self.path == "/health":
                self._send(200, b"ok", "text/plain")
                return
            m = _PATH_RE.match(self.path.split("?", 1)[0])
            if not m:
                self._send(404, b"not found", "text/plain")
                return
            key = "images/" + m.group(1)
            try:
                if not provider.exists(key):
                    self._send(404, b"not found", "text/plain")
                    return
                data = provider.read(key)
            except StorageError:
                self._send(400, b"bad request", "text/plain")
                return
            self._send(200, data, _MIME[m.group(2)], cache=True)

        def _send(self, code, body, ctype, cache=False):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            if cache:
                self.send_header("Cache-Control", "public, max-age=31536000, immutable")
            self.end_headers()
            self.wfile.write(body)

    return Handler


def serve(provider: LocalStorageProvider, host: str = "127.0.0.1", port: int = 8000) -> ThreadingHTTPServer:
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("the image server binds to loopback only")
    return ThreadingHTTPServer((host, port), make_handler(provider))
