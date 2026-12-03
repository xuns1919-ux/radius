"""HTTP auth: POST /mcp requires Authorization Bearer token when set."""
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

    def _post(self, headers=None):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/mcp",
            data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                             "params": {"name": "radius_get", "arguments": {}}}).encode(),
            headers={"Content-Type": "application/json", **(headers or {})},
            method="POST")
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_no_token_401(self):
        code, _ = self._post()
        self.assertEqual(code, 401)

    def test_wrong_token_401(self):
        code, _ = self._post({"Authorization": "Bearer rad_wrong"})
        self.assertEqual(code, 401)

    def test_right_token_200(self):
        code, body = self._post({"Authorization": "Bearer rad_test_token"})
        self.assertEqual(code, 200)
        self.assertIn(b"empty", body)


if __name__ == "__main__":
    unittest.main()
