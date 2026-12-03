"""Persistent localhost HTTP MCP wrapper for Radius v0.3.

POST /mcp dispatches one
JSON-RPC message through mcp_server.handle, GET /health answers
{"status":"ok","service":"radius"}. Listens on 127.0.0.1 by default;
public access is via the nginx /radius-mcp location, never by binding
0.0.0.0 on the host. Only inside a container may RADIUS_HTTP_HOST be
0.0.0.0, and then the host side must still map to 127.0.0.1 only
(see compose.yaml).

Host: RADIUS_HTTP_HOST (default 127.0.0.1).
Port: RADIUS_HTTP_PORT (default 28102).
Data dir: RADIUS_DATA_DIR (default /opt/radius/data).
Config: RADIUS_CONFIG (default /opt/radius/config.json).
Embedding credentials come from the environment / /etc/radius.env
via the embedding module. POST /mcp requires Authorization: Bearer <RADIUS_API_TOKEN> when it is set; the token is never logged.
"""

from __future__ import annotations

import hmac
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mcp_server import handle  # noqa: E402

API_TOKEN = os.environ.get("RADIUS_API_TOKEN") or ""

# Bind address. Default 127.0.0.1 (loopback only). Overridden to 0.0.0.0
# only inside the Docker container, where compose maps the host side to
# 127.0.0.1:28102 so nothing is exposed externally.
HOST = os.environ.get("RADIUS_HTTP_HOST", "127.0.0.1")


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != "/mcp":
            self.send_error(404)
            return
        if API_TOKEN:
            auth = self.headers.get("Authorization", "")
            if not auth.startswith("Bearer ") or not hmac.compare_digest(auth[7:], API_TOKEN):
                body = json.dumps(
                    {"jsonrpc": "2.0", "id": None,
                     "error": {"code": -32001,
                               "message": "unauthorized: missing or invalid Authorization Bearer token"}},
                    ensure_ascii=False).encode()
                self.send_response(401)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            message = json.loads(self.rfile.read(size))
            result = handle(message)
            body = json.dumps(result or {}, ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except Exception as exc:  # noqa: BLE001
            body = json.dumps(
                {"jsonrpc": "2.0", "id": None,
                 "error": {"code": -32000, "message": str(exc)}},
                ensure_ascii=False).encode()
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            body = b'{"status":"ok","service":"radius"}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_error(404)

    def log_message(self, *_):
        pass


if __name__ == "__main__":
    port = int(os.environ.get("RADIUS_HTTP_PORT", "28102"))
    ThreadingHTTPServer((HOST, port), Handler).serve_forever()
