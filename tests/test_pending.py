"""攒话 tests (2026-12-03 v0.3 supplement).

Minimal by design: add / list-unsaid-in-order / mark-said, empty list
returns empty. No scores, no tags, no priorities, no push. Uses a temp
data dir and the fixture embedding client; no production data, no network.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))

from helpers import fake_client, load_config  # noqa: E402
from mcp_server import RadiusMCP, TOOLS  # noqa: E402
from pending import (add_pending, list_pending, mark_said,  # noqa: E402
                     pending_count)
from store import Store  # noqa: E402


def call(server, name, args=None, ident=1):
    return server.handle({"jsonrpc": "2.0", "id": ident, "method": "tools/call",
                          "params": {"name": name, "arguments": args or {}}})


def result(resp):
    assert "result" in resp, resp
    return resp["result"]["structuredContent"]


class TestPendingModule(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def test_empty_list(self):
        self.assertEqual(list_pending(self.dir), [])
        self.assertEqual(pending_count(self.dir), 0)

    def test_add_list_order(self):
        first = add_pending(self.dir, "first line")
        second = add_pending(self.dir, "second line")
        self.assertTrue(first["id"].startswith("pd_"))
        self.assertNotEqual(first["id"], second["id"])
        self.assertFalse(first["said"])
        self.assertEqual([e["id"] for e in list_pending(self.dir)],
                         [first["id"], second["id"]])
        self.assertEqual(pending_count(self.dir), 2)
        # Only the four fields, nothing else.
        self.assertEqual(set(first), {"id", "text", "created_at", "said"})

    def test_add_empty_text_refused(self):
        for bad in ("", "   ", None):
            with self.assertRaises(ValueError):
                add_pending(self.dir, bad)

    def test_mark_said_leaves_list(self):
        first = add_pending(self.dir, "first line")
        second = add_pending(self.dir, "second line")
        done = mark_said(self.dir, first["id"])
        self.assertTrue(done["said"])
        self.assertEqual(done["text"], "first line")
        self.assertEqual([e["id"] for e in list_pending(self.dir)],
                         [second["id"]])
        self.assertEqual(pending_count(self.dir), 1)

    def test_mark_said_unknown_id_refused(self):
        with self.assertRaises(ValueError):
            mark_said(self.dir, "pd_doesnotexist")

    def test_mark_said_twice_is_fine(self):
        entry = add_pending(self.dir, "once is enough")
        mark_said(self.dir, entry["id"])
        again = mark_said(self.dir, entry["id"])
        self.assertTrue(again["said"])
        self.assertEqual(list_pending(self.dir), [])


class TestPendingMcp(unittest.TestCase):
    def setUp(self):
        store = Store(tempfile.mkdtemp())
        self.server = RadiusMCP(store, fake_client(), load_config())
        self.store = store

    def test_tools_listed(self):
        names = [t["name"] for t in TOOLS]
        for name in ("radius_pending_add", "radius_pending_list",
                     "radius_pending_done"):
            self.assertIn(name, names)
        self.assertEqual(len(names), 16)

    def test_add_list_done_roundtrip(self):
        out = result(call(self.server, "radius_pending_add",
                          {"text": "saved for next time"}))
        self.assertEqual(out["text"], "saved for next time")
        listed = result(call(self.server, "radius_pending_list"))
        self.assertEqual(listed["count"], 1)
        self.assertEqual(listed["pending"][0]["id"], out["id"])
        done = result(call(self.server, "radius_pending_done",
                           {"pending_id": out["id"]}))
        self.assertEqual(done["said"], out["id"])
        listed = result(call(self.server, "radius_pending_list"))
        self.assertEqual(listed["count"], 0)
        self.assertEqual(listed["pending"], [])

    def test_list_empty(self):
        out = result(call(self.server, "radius_pending_list"))
        self.assertEqual(out, {"pending": [], "count": 0})

    def test_add_empty_text_errors(self):
        resp = call(self.server, "radius_pending_add", {"text": "  "})
        self.assertEqual(resp["error"]["code"], -32602)

    def test_done_unknown_id_errors(self):
        resp = call(self.server, "radius_pending_done",
                    {"pending_id": "pd_nope"})
        self.assertEqual(resp["error"]["code"], -32602)

    def test_get_carries_pending_count_only(self):
        out = result(call(self.server, "radius_get"))
        self.assertEqual(out["state"], "empty")
        self.assertEqual(out["pending_count"], 0)
        result(call(self.server, "radius_pending_add",
                    {"text": "one saved line"}))
        result(call(self.server, "radius_pending_add",
                    {"text": "another saved line"}))
        out = result(call(self.server, "radius_get"))
        self.assertEqual(out["pending_count"], 2)
        # Count only — the content is never expanded in radius_get.
        self.assertNotIn("pending", out)
        self.assertNotIn("text", out)


if __name__ == "__main__":
    unittest.main()
