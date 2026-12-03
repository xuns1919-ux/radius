"""Embedding client: keyless endpoints and header behaviour (0.3.1).

No provider is pinned: any OpenAI-compatible endpoint works, and local
endpoints that need no key must work with the key left empty.
"""

import io  # noqa: F401  (kept for symmetry with the other test modules)
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))

from embedding import EmbeddingClient  # noqa: E402


class FakeResp:
    def __init__(self, body):
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self._body


def _capture():
    seen = {}

    def fake_urlopen(req, timeout=30):
        seen["headers"] = dict(req.header_items())
        seen["url"] = req.full_url
        seen["body"] = json.loads(req.data.decode("utf-8"))
        payload = {"data": [{"embedding": [1.0, 0.0]},
                            {"embedding": [0.0, 1.0]}]}
        return FakeResp(json.dumps(payload).encode("utf-8"))

    return seen, fake_urlopen


class TestEmbeddingKeyOptional(unittest.TestCase):
    def test_keyless_endpoint_sends_no_authorization(self):
        seen, fake_urlopen = _capture()
        client = EmbeddingClient(model="nomic-embed-text", provider="ollama",
                                 url="http://127.0.0.1:11434/v1/embeddings",
                                 api_key="")
        with mock.patch("urllib.request.urlopen",
                        side_effect=fake_urlopen):
            vectors = client.embed(["a", "b"])
        self.assertEqual(vectors, [[1.0, 0.0], [0.0, 1.0]])
        self.assertNotIn("Authorization", seen["headers"])
        self.assertEqual(seen["body"]["model"], "nomic-embed-text")
        self.assertEqual(seen["url"],
                         "http://127.0.0.1:11434/v1/embeddings")

    def test_keyed_endpoint_sends_bearer(self):
        seen, fake_urlopen = _capture()
        client = EmbeddingClient(model="BAAI/bge-m3", provider="siliconflow",
                                 url="https://api.siliconflow.cn/v1/embeddings",
                                 api_key="sk-test")
        with mock.patch("urllib.request.urlopen",
                        side_effect=fake_urlopen):
            vectors = client.embed(["a", "b"])
        self.assertEqual(vectors, [[1.0, 0.0], [0.0, 1.0]])
        self.assertEqual(seen["headers"].get("Authorization"),
                         "Bearer sk-test")


if __name__ == "__main__":
    unittest.main()
