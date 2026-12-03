"""Persistent localhost HTTP MCP wrapper for Radius v0.4.

POST /mcp dispatches one JSON-RPC message through mcp_server.handle,
GET /health answers {"status":"ok","service":"radius"}. Listens on
127.0.0.1 by default; public access is via the nginx /radius-mcp
location, never by binding 0.0.0.0 on the host. Only inside a container
may RADIUS_HTTP_HOST be 0.0.0.0, and then the host side must still map
to 127.0.0.1 only (see compose.yaml).

Host: RADIUS_HTTP_HOST (default 127.0.0.1).
Port: RADIUS_HTTP_PORT (default 28102).
Data dir: RADIUS_DATA_DIR (default /opt/radius/data).
Config: RADIUS_CONFIG (default /opt/radius/config.json).
Embedding credentials come from the environment / /etc/radius.env
via the embedding module.

Two keys (0.4.0, see src/auth.py):
- RADIUS_API_TOKEN (owner, master token): every tool, plus the
  OAuth owner endpoints (approve / deny / grants / revoke).
- RADIUS_AI_TOKEN (AI key) or an OAuth-issued access token: only the
  AI tools, further limited to the granted scopes for OAuth tokens.
POST /mcp requires Authorization: Bearer <token> when any token is
set; a token that matches nothing returns 401, and an AI key calling
an owner-only tool returns a JSON-RPC -32003 "forbidden" (never a
silent downgrade, never a 500). Tokens are never logged.

OAuth endpoints (0.4.0, see src/oauth.py — standard library only):
- POST /oauth/authorize  (client) start a request, get authorize params
- GET  /oauth/requests   (owner)  read one pending request / list pending
- POST /oauth/approve    (owner)  approve -> one-time code + redirect URL
- POST /oauth/deny       (owner)  deny -> redirect URL (access_denied)
- POST /oauth/token      (client) exchange code + PKCE verifier -> token
- GET  /oauth/grants     (owner)  list issued grants
- POST /oauth/revoke     (owner)  revoke a grant (token stops at once)
"""

from __future__ import annotations

import hmac
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from auth import AI_TOKEN, AI_TOOLS, OWNER_TOKEN, ROLE_AI, ROLE_OWNER  # noqa: E402
from auth import allowed_tools, resolve_role  # noqa: E402
from mcp_server import handle  # noqa: E402
from oauth import AuthStore, OAuthError  # noqa: E402

# Bind address. Default 127.0.0.1 (loopback only). Overridden to 0.0.0.0
# only inside the Docker container, where compose maps the host side to
# 127.0.0.1:28102 so nothing is exposed externally.
HOST = os.environ.get("RADIUS_HTTP_HOST", "127.0.0.1")


def _base_dir():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _data_dir():
    return os.environ.get("RADIUS_DATA_DIR",
                          os.path.join(_base_dir(), "data"))


def _config():
    path = os.environ.get("RADIUS_CONFIG",
                          os.path.join(_base_dir(), "config.json"))
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except OSError:
        return {}


_AUTH_STORES: dict = {}


def _auth_store():
    """One AuthStore per data dir (tests use a temp dir)."""
    data_dir = _data_dir()
    store = _AUTH_STORES.get(data_dir)
    if store is None:
        store = AuthStore(data_dir, _config())
        _AUTH_STORES[data_dir] = store
    return store


def _redirect_url(base: str, params: dict) -> str:
    parts = urlsplit(base)
    query = parse_qs(parts.query)
    for key, value in params.items():
        if value is not None:
            query[key] = [value]
    return urlunsplit((parts.scheme, parts.netloc, parts.path,
                       urlencode(query, doseq=True), parts.fragment))


class Handler(BaseHTTPRequestHandler):
    # -- helpers ----------------------------------------------------------
    def _send_json(self, status: int, obj: dict):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self):
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            size = 0
        raw = self.rfile.read(size) if size > 0 else b""
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise ValueError("request body is not valid JSON")
        if not isinstance(data, dict):
            raise ValueError("request body must be a JSON object")
        return data

    def _bearer(self) -> str:
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return ""
        return auth[7:]

    def _is_owner(self) -> bool:
        token = self._bearer()
        return bool(OWNER_TOKEN) and bool(token) and hmac.compare_digest(
            token, OWNER_TOKEN)

    def _require_owner(self) -> bool:
        if not self._is_owner():
            self._send_json(401, {"error": "unauthorized",
                                  "error_description":
                                      "this endpoint needs the owner token"})
            return False
        return True

    def _resolve_mcp_caller(self):
        """(role, allowed) for POST /mcp, or (None, None) when the
        Bearer token matches nothing."""
        token = self._bearer()
        role = resolve_role(token)
        if role == ROLE_OWNER:
            return ROLE_OWNER, None
        if role == ROLE_AI:
            return ROLE_AI, AI_TOOLS
        grant = _auth_store().find_grant_by_token(token) if token else None
        if grant is not None:
            return ROLE_AI, allowed_tools(ROLE_AI, grant["scope"])
        return None, None

    # -- POST ---------------------------------------------------------------
    def do_POST(self):
        path = urlsplit(self.path).path
        if path == "/mcp":
            self._handle_mcp()
        elif path == "/oauth/authorize":
            self._oauth_authorize()
        elif path == "/oauth/approve":
            self._oauth_approve()
        elif path == "/oauth/deny":
            self._oauth_deny()
        elif path == "/oauth/token":
            self._oauth_token()
        elif path == "/oauth/revoke":
            self._oauth_revoke()
        else:
            self.send_error(404)

    def _handle_mcp(self):
        if OWNER_TOKEN or AI_TOKEN:
            role, allowed = self._resolve_mcp_caller()
            if role is None:
                self._send_json(401, {
                    "jsonrpc": "2.0", "id": None,
                    "error": {"code": -32001,
                              "message": "unauthorized: missing or invalid "
                                         "Authorization Bearer token"}})
                return
        else:
            role, allowed = ROLE_OWNER, None
        try:
            message = self._read_json()
            result = handle(message, role=role, allowed=allowed)
            self._send_json(200, result or {})
        except ValueError as exc:
            self._send_json(400, {
                "jsonrpc": "2.0", "id": None,
                "error": {"code": -32600, "message": str(exc)}})
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {
                "jsonrpc": "2.0", "id": None,
                "error": {"code": -32000, "message": str(exc)}})

    # -- OAuth --------------------------------------------------------------
    def _oauth_authorize(self):
        try:
            body = self._read_json()
            store = _auth_store()
            request = store.create_request(
                client_id=body.get("client_id"),
                redirect_uri=body.get("redirect_uri"),
                scope=body.get("scope"),
                state=body.get("state"),
                code_challenge=body.get("code_challenge"),
                code_challenge_method=body.get("code_challenge_method"),
                client_name=body.get("client_name"))
            self._send_json(201, {
                "authorization_id": request["authorization_id"],
                "expires_in": store.request_ttl,
                "authorize_params": {
                    "authorization_id": request["authorization_id"],
                    "client_id": request["client_id"],
                    "client_name": request["client_name"],
                    "redirect_uri": request["redirect_uri"],
                    "scope": " ".join(request["scope"]),
                    "state": request["state"],
                    "code_challenge": request["code_challenge"],
                    "code_challenge_method": "S256",
                }})
        except OAuthError as exc:
            self._send_json(400, {"error": exc.error,
                                  "error_description": str(exc)})
        except ValueError as exc:
            self._send_json(400, {"error": "invalid_request",
                                  "error_description": str(exc)})

    def _oauth_approve(self):
        if not self._require_owner():
            return
        try:
            body = self._read_json()
            store = _auth_store()
            code = store.approve(body.get("authorization_id"))
            request = store.public_request(
                next(r for r in store.data["requests"]
                     if r["authorization_id"] == code["authorization_id"]))
            self._send_json(200, {
                "code": code["code"],
                "expires_in": store.code_ttl,
                "redirect_url": _redirect_url(
                    request["redirect_uri"],
                    {"code": code["code"], "state": request["state"]})})
        except OAuthError as exc:
            self._send_json(400, {"error": exc.error,
                                  "error_description": str(exc)})
        except ValueError as exc:
            self._send_json(400, {"error": "invalid_request",
                                  "error_description": str(exc)})

    def _oauth_deny(self):
        if not self._require_owner():
            return
        try:
            body = self._read_json()
            store = _auth_store()
            request = store.deny(body.get("authorization_id"))
            self._send_json(200, {
                "redirect_url": _redirect_url(
                    request["redirect_uri"],
                    {"error": "access_denied", "state": request["state"]})})
        except OAuthError as exc:
            self._send_json(400, {"error": exc.error,
                                  "error_description": str(exc)})
        except ValueError as exc:
            self._send_json(400, {"error": "invalid_request",
                                  "error_description": str(exc)})

    def _oauth_token(self):
        try:
            body = self._read_json()
            if body.get("grant_type") != "authorization_code":
                raise OAuthError("unsupported_grant_type",
                                 "only grant_type=authorization_code "
                                 "is supported")
            store = _auth_store()
            grant, token = store.exchange_code(
                code=body.get("code"),
                code_verifier=body.get("code_verifier"),
                client_id=body.get("client_id"),
                redirect_uri=body.get("redirect_uri"))
            self._send_json(200, {
                "access_token": token,
                "token_type": "Bearer",
                "scope": " ".join(grant["scope"]),
                "grant_id": grant["grant_id"]})
        except OAuthError as exc:
            self._send_json(400, {"error": exc.error,
                                  "error_description": str(exc)})
        except ValueError as exc:
            self._send_json(400, {"error": "invalid_request",
                                  "error_description": str(exc)})

    def _oauth_revoke(self):
        if not self._require_owner():
            return
        try:
            body = self._read_json()
            store = _auth_store()
            grant = store.revoke(body.get("grant_id"))
            self._send_json(200, {
                "revoked": True,
                "grant_id": grant["grant_id"]})
        except OAuthError as exc:
            self._send_json(400, {"error": exc.error,
                                  "error_description": str(exc)})
        except ValueError as exc:
            self._send_json(400, {"error": "invalid_request",
                                  "error_description": str(exc)})

    # -- GET ----------------------------------------------------------------
    def do_GET(self):
        parts = urlsplit(self.path)
        if parts.path == "/health":
            body = b'{"status":"ok","service":"radius"}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif parts.path == "/oauth/requests":
            self._oauth_requests(parts.query)
        elif parts.path == "/oauth/grants":
            self._oauth_grants()
        else:
            self.send_error(404)

    def _oauth_requests(self, query: str):
        if not self._require_owner():
            return
        params = parse_qs(query)
        authorization_id = (params.get("authorization_id") or [None])[0]
        store = _auth_store()
        try:
            if authorization_id:
                request = store.get_request(authorization_id)
                self._send_json(200, store.public_request(request))
            else:
                self._send_json(200, {
                    "requests": [store.public_request(r) for r in
                                 store.list_pending_requests()]})
        except OAuthError as exc:
            self._send_json(400, {"error": exc.error,
                                  "error_description": str(exc)})

    def _oauth_grants(self):
        if not self._require_owner():
            return
        self._send_json(200, {"grants": _auth_store().list_grants()})

    def log_message(self, *_):
        pass


if __name__ == "__main__":
    port = int(os.environ.get("RADIUS_HTTP_PORT", "28102"))
    ThreadingHTTPServer((HOST, port), Handler).serve_forever()
