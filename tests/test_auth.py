"""HTTP auth: POST /mcp requires Authorization Bearer token when set.

Two keys (0.4.0): the owner token calls every tool; the AI token only
calls the AI tools, and an owner-only tool answers JSON-RPC -32003
"forbidden" (HTTP stays 200 — the call was authenticated, just not
permitted)."""
import json
import os
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
os.environ["RADIUS_API_TOKEN"] = "rad_test_token"
os.environ["RADIUS_AI_TOKEN"] = "rad_test_ai_token"
os.environ.setdefault("RADIUS_DATA_DIR", "/tmp/radius-auth-test-data")

import http_server  # noqa: E402


class AuthTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), http_server.Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def _post(self, tool="radius_get", args=None, headers=None):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/mcp",
            data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                             "params": {"name": tool,
                                        "arguments": args or {}}}).encode(),
            headers={"Content-Type": "application/json", **(headers or {})},
            method="POST")
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def test_no_token_401(self):
        code, _ = self._post()
        self.assertEqual(code, 401)

    def test_wrong_token_401(self):
        code, _ = self._post(headers={"Authorization": "Bearer rad_wrong"})
        self.assertEqual(code, 401)

    def test_right_token_200(self):
        code, body = self._post(
            headers={"Authorization": "Bearer rad_test_token"})
        self.assertEqual(code, 200)
        self.assertIn("empty", json.dumps(body))

    def test_ai_token_can_read(self):
        code, body = self._post(
            headers={"Authorization": "Bearer rad_test_ai_token"})
        self.assertEqual(code, 200)
        self.assertNotIn("error", body)

    def test_ai_token_export_is_forbidden_not_500(self):
        code, body = self._post(
            "radius_export", headers={
                "Authorization": "Bearer rad_test_ai_token"})
        self.assertEqual(code, 200)
        self.assertEqual(body["error"]["code"], -32003)
        self.assertIn("forbidden", body["error"]["message"])

    def test_owner_token_export_is_allowed(self):
        code, body = self._post(
            "radius_export", headers={
                "Authorization": "Bearer rad_test_token"})
        self.assertEqual(code, 200)
        self.assertNotIn("error", body)


if __name__ == "__main__":
    unittest.main()
