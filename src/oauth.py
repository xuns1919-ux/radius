"""OAuth 2.0-style authorization for Radius 0.4.0 (standard library only).

The flow the authorization page ("让它，先敲门") shows:

1. Client POST /oauth/authorize {client_id, redirect_uri, scope, state,
   code_challenge, code_challenge_method="S256"} -> a pending request
   (10 minutes) plus the authorize parameters: the client opens the
   authorization page with those parameters in the query string.
2. The owner opens the page and pastes the owner token. The page
   verifies it with GET /oauth/requests?authorization_id=... and shows
   the request: what the client asks for, nothing more.
3. The owner approves (POST /oauth/approve) -> a one-time authorization
   code (10 minutes) and a redirect URL (redirect_uri + code + state);
   or denies (POST /oauth/deny) -> a redirect URL with
   error=access_denied.
4. The client POST /oauth/token {grant_type="authorization_code", code,
   code_verifier, client_id, redirect_uri} -> the server checks the
   PKCE S256 challenge, then issues an access token. The code is
   single-use: exchanging it twice fails.
5. The access token IS an AI key: it calls /mcp with
   Authorization: Bearer <token> and may only use the AI tools inside
   the approved scopes (see auth.py). The owner lists and revokes
   grants any time (GET /oauth/grants, POST /oauth/revoke); a revoked
   token stops working immediately.

Storage: <data_dir>/auth.json — requests, codes, grants. Only SHA-256
hashes of access tokens are stored; the raw token is returned once,
at issue time, and never written to disk or logs. Authorization codes
are random one-time values too (they are useless without the PKCE
verifier, but they are still not logged).

Tunable numbers live in config.json "auth" (request_ttl_seconds,
code_ttl_seconds); the defaults are 600 seconds each. Access tokens
themselves do not expire — revocation is the off switch, same as the
server-side AI key.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime, timedelta, timezone

from auth import SCOPES

DEFAULT_REQUEST_TTL_SECONDS = 600
DEFAULT_CODE_TTL_SECONDS = 600


class OAuthError(ValueError):
    """An OAuth request that cannot be honoured. `error` is the
    machine-readable code (invalid_request / invalid_scope /
    invalid_grant / access_denied)."""

    def __init__(self, error: str, message: str):
        super().__init__(message)
        self.error = error


def _now():
    return datetime.now(timezone.utc)


def _iso(moment):
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse(moment: str):
    return datetime.fromisoformat(moment.replace("Z", "+00:00"))


def _is_expired(expires_at: str, now=None) -> bool:
    return _parse(expires_at) <= (now or _now())


def _pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def empty_auth() -> dict:
    return {"requests": [], "codes": [], "grants": []}


class AuthStore:
    """auth.json next to store.json. Atomic writes (tmp + rename),
    same pattern as Store."""

    def __init__(self, data_dir: str, config=None):
        self.data_dir = data_dir
        self.path = os.path.join(data_dir, "auth.json")
        auth_cfg = (config or {}).get("auth", {}) or {}
        self.request_ttl = int(auth_cfg.get(
            "request_ttl_seconds", DEFAULT_REQUEST_TTL_SECONDS))
        self.code_ttl = int(auth_cfg.get(
            "code_ttl_seconds", DEFAULT_CODE_TTL_SECONDS))
        os.makedirs(data_dir, exist_ok=True)
        if os.path.exists(self.path):
            with open(self.path, "r", encoding="utf-8") as fh:
                self.data = json.load(fh)
            for key in ("requests", "codes", "grants"):
                self.data.setdefault(key, [])
        else:
            self.data = empty_auth()
            self.save()

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.data, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    # -- authorization requests -------------------------------------------
    def create_request(self, client_id, redirect_uri, scope, state,
                       code_challenge, code_challenge_method=None,
                       client_name=None, now=None):
        now = now or _now()
        if not (client_id or "").strip():
            raise OAuthError("invalid_request", "client_id is required")
        if not (redirect_uri or "").strip():
            raise OAuthError("invalid_request", "redirect_uri is required")
        if not (code_challenge or "").strip():
            raise OAuthError("invalid_request", "code_challenge is required")
        method = code_challenge_method or "S256"
        if method != "S256":
            raise OAuthError(
                "invalid_request",
                "only code_challenge_method S256 is supported")
        if isinstance(scope, str):
            scopes = [s for s in scope.replace(",", " ").split() if s]
        else:
            scopes = [s for s in (scope or []) if s]
        if not scopes:
            raise OAuthError("invalid_request", "scope is required")
        for scope_name in scopes:
            if scope_name not in SCOPES:
                raise OAuthError("invalid_scope",
                                 f"unknown scope: {scope_name}")
        request = {
            "authorization_id": secrets.token_urlsafe(24),
            "client_id": client_id.strip(),
            "client_name": (client_name or "").strip() or None,
            "redirect_uri": redirect_uri.strip(),
            "scope": scopes,
            "state": (state or "").strip() or None,
            "code_challenge": code_challenge.strip(),
            "code_challenge_method": "S256",
            "status": "pending",
            "created_at": _iso(now),
            "expires_at": _iso(now + timedelta(seconds=self.request_ttl)),
        }
        self.data["requests"].append(request)
        self.save()
        return request

    def get_request(self, authorization_id, now=None):
        now = now or _now()
        for request in self.data["requests"]:
            if request["authorization_id"] == authorization_id:
                if request["status"] != "pending":
                    raise OAuthError(
                        "invalid_request",
                        "this authorization request was already "
                        f"{request['status']}")
                if _is_expired(request["expires_at"], now):
                    raise OAuthError("invalid_request",
                                     "this authorization request expired")
                return request
        raise OAuthError("invalid_request",
                         "unknown authorization request")

    def list_pending_requests(self, now=None):
        now = now or _now()
        return [r for r in self.data["requests"]
                if r["status"] == "pending"
                and not _is_expired(r["expires_at"], now)]

    def public_request(self, request):
        return {k: request[k] for k in (
            "authorization_id", "client_id", "client_name",
            "redirect_uri", "scope", "state", "code_challenge",
            "code_challenge_method", "status", "created_at",
            "expires_at")}

    # -- approve / deny ----------------------------------------------------
    def approve(self, authorization_id, now=None):
        now = now or _now()
        request = self.get_request(authorization_id, now=now)
        request["status"] = "approved"
        code = {
            "code": secrets.token_urlsafe(32),
            "authorization_id": authorization_id,
            "client_id": request["client_id"],
            "redirect_uri": request["redirect_uri"],
            "scope": list(request["scope"]),
            "code_challenge": request["code_challenge"],
            "used": False,
            "created_at": _iso(now),
            "expires_at": _iso(now + timedelta(seconds=self.code_ttl)),
        }
        self.data["codes"].append(code)
        self.save()
        return code

    def deny(self, authorization_id, now=None):
        now = now or _now()
        request = self.get_request(authorization_id, now=now)
        request["status"] = "denied"
        self.save()
        return request

    # -- token exchange ----------------------------------------------------
    def exchange_code(self, code, code_verifier, client_id, redirect_uri,
                      now=None):
        now = now or _now()
        if not code or not code_verifier:
            raise OAuthError("invalid_request",
                             "code and code_verifier are required")
        for entry in self.data["codes"]:
            if entry["code"] == code:
                if entry["used"]:
                    raise OAuthError("invalid_grant",
                                     "this authorization code was already used")
                if _is_expired(entry["expires_at"], now):
                    raise OAuthError("invalid_grant",
                                     "this authorization code expired")
                if entry["client_id"] != (client_id or ""):
                    raise OAuthError(
                        "invalid_grant",
                        "client_id does not match the authorization request")
                if entry["redirect_uri"] != (redirect_uri or ""):
                    raise OAuthError(
                        "invalid_grant",
                        "redirect_uri does not match the authorization request")
                if not hmac.compare_digest(
                        _pkce_challenge(code_verifier),
                        entry["code_challenge"]):
                    raise OAuthError(
                        "invalid_grant",
                        "code_verifier does not match the code_challenge")
                entry["used"] = True
                token = secrets.token_urlsafe(32)
                grant = {
                    "grant_id": secrets.token_urlsafe(16),
                    "client_id": entry["client_id"],
                    "scope": list(entry["scope"]),
                    "token_hash": _token_hash(token),
                    "token_prefix": token[:8],
                    "created_at": _iso(now),
                    "revoked": False,
                    "revoked_at": None,
                }
                self.data["grants"].append(grant)
                self.save()
                return grant, token
        raise OAuthError("invalid_grant", "unknown authorization code")

    # -- grants -------------------------------------------------------------
    def find_grant_by_token(self, token: str):
        if not token:
            return None
        digest = _token_hash(token)
        for grant in self.data["grants"]:
            if not grant["revoked"] and hmac.compare_digest(
                    grant["token_hash"], digest):
                return grant
        return None

    def public_grant(self, grant):
        return {k: grant[k] for k in (
            "grant_id", "client_id", "scope", "token_prefix",
            "created_at", "revoked", "revoked_at")}

    def list_grants(self):
        return [self.public_grant(g) for g in self.data["grants"]]

    def revoke(self, grant_id):
        for grant in self.data["grants"]:
            if grant["grant_id"] == grant_id:
                if not grant["revoked"]:
                    grant["revoked"] = True
                    grant["revoked_at"] = _iso(_now())
                    self.save()
                return grant
        raise OAuthError("invalid_request", "unknown grant")
