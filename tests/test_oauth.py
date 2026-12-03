"""OAuth flow: authorize -> approve -> token -> use -> revoke (0.4.0).

Covers the happy path plus the failure modes: PKCE mismatch, expired
code, code reuse, revocation, unknown scope, non-owner approval, and
the rule that only token hashes are stored (the raw access token never
appears in auth.json). The HTTP-level tests reuse the same fixture
tokens as tests/test_auth.py (rad_test_token / rad_test_ai_token).
"""
import base64
import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

os.environ["RADIUS_API_TOKEN"] = "rad_test_token"
os.environ["RADIUS_AI_TOKEN"] = "rad_test_ai_token"
os.environ.setdefault("RADIUS_DATA_DIR", "/tmp/radius-oauth-test-data")

from oauth import AuthStore, OAuthError  # noqa: E402
import http_server  # noqa: E402

VERIFIER = "verifier-" + "x" * 40


def challenge_for(verifier):
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _now_plus(seconds):
    return datetime.now(timezone.utc) + timedelta(seconds=seconds)


class OAuthStoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="radius-oauth-")
        self.store = AuthStore(self.dir)
        self.req = self.store.create_request(
            client_id="rikka-client",
            redirect_uri="rikkahub://oauth/callback",
            scope="radius:read radius:recall radius:diary",
            state="state-1",
            code_challenge=challenge_for(VERIFIER))

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _exchange(self, code, verifier=VERIFIER, client_id="rikka-client",
                  redirect_uri="rikkahub://oauth/callback", now=None):
        return self.store.exchange_code(code, verifier, client_id,
                                        redirect_uri, now=now)

    def test_happy_path(self):
        code = self.store.approve(self.req["authorization_id"])
        grant, token = self._exchange(code["code"])
        self.assertEqual(grant["client_id"], "rikka-client")
        self.assertEqual(grant["scope"], ["radius:read", "radius:recall",
                                          "radius:diary"])
        self.assertFalse(grant["revoked"])
        found = self.store.find_grant_by_token(token)
        self.assertIsNotNone(found)
        self.assertEqual(found["grant_id"], grant["grant_id"])
        # The raw token is never written to auth.json — only its hash.
        with open(self.store.path, encoding="utf-8") as fh:
            self.assertNotIn(token, fh.read())

    def test_pkce_mismatch_is_refused(self):
        code = self.store.approve(self.req["authorization_id"])
        with self.assertRaises(OAuthError) as ctx:
            self._exchange(code["code"], verifier="wrong-verifier")
        self.assertEqual(ctx.exception.error, "invalid_grant")

    def test_expired_code_is_refused(self):
        code = self.store.approve(self.req["authorization_id"],
                                  now=datetime.now(timezone.utc))
        with self.assertRaises(OAuthError) as ctx:
            self._exchange(code["code"], now=_now_plus(601))
        self.assertEqual(ctx.exception.error, "invalid_grant")
        self.assertIn("expired", str(ctx.exception))

    def test_code_reuse_is_refused(self):
        code = self.store.approve(self.req["authorization_id"])
        self._exchange(code["code"])
        with self.assertRaises(OAuthError) as ctx:
            self._exchange(code["code"])
        self.assertEqual(ctx.exception.error, "invalid_grant")
        self.assertIn("already used", str(ctx.exception))

    def test_wrong_client_or_redirect_is_refused(self):
        code = self.store.approve(self.req["authorization_id"])
        with self.assertRaises(OAuthError):
            self._exchange(code["code"], client_id="someone-else")
        with self.assertRaises(OAuthError):
            self._exchange(code["code"],
                           redirect_uri="rikkahub://oauth/other")

    def test_revoke_kills_the_token(self):
        code = self.store.approve(self.req["authorization_id"])
        grant, token = self._exchange(code["code"])
        self.store.revoke(grant["grant_id"])
        self.assertIsNone(self.store.find_grant_by_token(token))
        listed = self.store.list_grants()
        self.assertTrue(listed[0]["revoked"])
        self.assertNotIn("token_hash", listed[0])

    def test_unknown_scope_is_refused(self):
        with self.assertRaises(OAuthError) as ctx:
            self.store.create_request(
                client_id="c", redirect_uri="x://y",
                scope="radius:read radius:everything",
                state=None, code_challenge=challenge_for(VERIFIER))
        self.assertEqual(ctx.exception.error, "invalid_scope")

    def test_plain_pkce_is_refused(self):
        with self.assertRaises(OAuthError):
            self.store.create_request(
                client_id="c", redirect_uri="x://y",
                scope="radius:read", state=None,
                code_challenge="abc",
                code_challenge_method="plain")

    def test_expired_request_is_refused(self):
        with self.assertRaises(OAuthError):
            self.store.get_request(self.req["authorization_id"],
                                   now=_now_plus(601))

    def test_deny_blocks_approval(self):
        self.store.deny(self.req["authorization_id"])
        with self.assertRaises(OAuthError):
            self.store.approve(self.req["authorization_id"])

    def test_unknown_grant_revoke_is_refused(self):
        with self.assertRaises(OAuthError):
            self.store.revoke("no-such-grant")


class OAuthHttpTest(unittest.TestCase):
    """The same flow over HTTP, including the /mcp side of a grant."""

    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0),
                                         http_server.Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever,
                                      daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def _request(self, method, path, body=None, headers=None):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json", **(headers or {})},
            method=method)
        try:
            with urllib.request.urlopen(req) as resp:
                return resp.status, json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def _owner(self):
        return {"Authorization": "Bearer rad_test_token"}

    def _ai(self):
        return {"Authorization": "Bearer rad_test_ai_token"}

    def _mcp(self, tool, token_headers, args=None):
        return self._request("POST", "/mcp", {
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": tool, "arguments": args or {}}},
            headers=token_headers)

    def _full_grant(self, scope="radius:read radius:recall"):
        _, auth = self._request("POST", "/oauth/authorize", {
            "client_id": "http-client", "redirect_uri": "app://cb",
            "scope": scope, "state": "s1",
            "code_challenge": challenge_for(VERIFIER),
            "code_challenge_method": "S256"})
        auth_id = auth["authorization_id"]
        _, approved = self._request("POST", "/oauth/approve",
                                    {"authorization_id": auth_id},
                                    headers=self._owner())
        _, token_resp = self._request("POST", "/oauth/token", {
            "grant_type": "authorization_code",
            "code": approved["code"], "code_verifier": VERIFIER,
            "client_id": "http-client", "redirect_uri": "app://cb"})
        return token_resp

    def test_http_happy_path_and_grant_can_call_mcp(self):
        token_resp = self._full_grant()
        token = token_resp["access_token"]
        self.assertEqual(token_resp["token_type"], "Bearer")
        code, body = self._mcp("radius_get",
                               {"Authorization": f"Bearer {token}"})
        self.assertEqual(code, 200)
        self.assertNotIn("error", body)
        # A read-only grant cannot write a feeling.
        code, body = self._mcp(
            "radius_commit", {"Authorization": f"Bearer {token}"},
            {"feeling": "x", "reason": "y"})
        self.assertEqual(code, 200)
        self.assertEqual(body["error"]["code"], -32003)

    def test_approve_needs_the_owner_token(self):
        _, auth = self._request("POST", "/oauth/authorize", {
            "client_id": "http-client", "redirect_uri": "app://cb",
            "scope": "radius:read", "state": "s1",
            "code_challenge": challenge_for(VERIFIER)})
        code, _ = self._request("POST", "/oauth/approve",
                                {"authorization_id": auth["authorization_id"]},
                                headers=self._ai())
        self.assertEqual(code, 401)
        code, _ = self._request("POST", "/oauth/approve",
                                {"authorization_id": auth["authorization_id"]})
        self.assertEqual(code, 401)

    def test_deny_then_token_exchange_fails(self):
        _, auth = self._request("POST", "/oauth/authorize", {
            "client_id": "http-client", "redirect_uri": "app://cb",
            "scope": "radius:read", "state": "s1",
            "code_challenge": challenge_for(VERIFIER)})
        auth_id = auth["authorization_id"]
        code, denied = self._request("POST", "/oauth/deny",
                                     {"authorization_id": auth_id},
                                     headers=self._owner())
        self.assertEqual(code, 200)
        self.assertIn("access_denied", denied["redirect_url"])
        code, body = self._request("POST", "/oauth/token", {
            "grant_type": "authorization_code", "code": "nope",
            "code_verifier": VERIFIER, "client_id": "http-client",
            "redirect_uri": "app://cb"})
        self.assertEqual(code, 400)
        self.assertEqual(body["error"], "invalid_grant")

    def test_revoke_then_mcp_is_unauthorized(self):
        token_resp = self._full_grant()
        token = token_resp["access_token"]
        code, _ = self._request("POST", "/oauth/revoke",
                                {"grant_id": token_resp["grant_id"]},
                                headers=self._owner())
        self.assertEqual(code, 200)
        code, _ = self._mcp("radius_get",
                            {"Authorization": f"Bearer {token}"})
        self.assertEqual(code, 401)

    def test_grants_list_hides_token_hashes(self):
        self._full_grant()
        code, body = self._request("GET", "/oauth/grants",
                                   headers=self._owner())
        self.assertEqual(code, 200)
        self.assertTrue(body["grants"])
        for grant in body["grants"]:
            self.assertNotIn("token_hash", grant)
            self.assertNotIn("token", json.dumps(grant).lower()
                             .replace("token_prefix", ""))

    def test_requests_list_needs_the_owner_token(self):
        code, _ = self._request("GET", "/oauth/requests",
                                headers=self._ai())
        self.assertEqual(code, 401)


if __name__ == "__main__":
    unittest.main()
