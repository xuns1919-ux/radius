"""http_server bind host: default 127.0.0.1, RADIUS_HTTP_HOST overrides.

Only checks the listen address; auth is untouched.
"""
import importlib
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))


def load_host():
    import http_server
    importlib.reload(http_server)
    return http_server.HOST


class HttpBindTest(unittest.TestCase):
    def setUp(self):
        self._saved = os.environ.pop("RADIUS_HTTP_HOST", None)

    def tearDown(self):
        if self._saved is None:
            os.environ.pop("RADIUS_HTTP_HOST", None)
        else:
            os.environ["RADIUS_HTTP_HOST"] = self._saved
        load_host()

    def test_default_is_loopback(self):
        self.assertEqual(load_host(), "127.0.0.1")

    def test_env_override(self):
        os.environ["RADIUS_HTTP_HOST"] = "0.0.0.0"
        self.assertEqual(load_host(), "0.0.0.0")


if __name__ == "__main__":
    unittest.main()
