"""Diary vector recall tests (v0.3 supplement, decided 2026-12-03).

radius_diary_recall searches diary entries by embedding similarity with
the same thresholds and feeling-only cap as Episode recall. Entry
vectors are cached in data/diary_vectors.json (vectors + refs only,
never diary content). All diary I/O here uses a stubbed adapter;
nothing touches the real daily_log service.
"""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))

from diary import DiaryAdapter, DiaryError  # noqa: E402
from diary_recall import CACHE_FILENAME, diary_recall  # noqa: E402
from embedding import EmbeddingClient, EmbeddingUnavailableError  # noqa: E402
from helpers import fake_client, load_config, unit  # noqa: E402
from mcp_server import RadiusMCP  # noqa: E402
from store import Store  # noqa: E402

# Query fields all share one direction; entry contents are placed at
# known cosines to that direction: 1.0 (prompt), 0.8 (log), 0.0 (drop).
REG = {
    "很安心": unit([1, 0, 0, 0, 0, 0, 0, 0]),
    "对方回了消息": unit([1, 0, 0, 0, 0, 0, 0, 0]),
    "对方需要我": unit([1, 0, 0, 0, 0, 0, 0, 0]),
    "很安心的一天": unit([1, 0, 0, 0, 0, 0, 0, 0]),
    "还算安心": unit([0.8, 0.6, 0, 0, 0, 0, 0, 0]),
    "完全不相干的天气": unit([0, 1, 0, 0, 0, 0, 0, 0]),
    "改过的内容": unit([1, 0, 0, 0, 0, 0, 0, 0]),
}

QUERY = {"feeling": "很安心", "cause": "对方回了消息", "meaning": "对方需要我"}


class StubAdapter(DiaryAdapter):
    """DiaryAdapter with the network call replaced by canned data."""

    def __init__(self, by_date=None):
        self.by_date = by_date or {}

    def call(self, name, arguments):
        if arguments.get("action") == "read":
            return list(self.by_date.get(arguments.get("date"), []))
        raise DiaryError(f"unexpected action {arguments.get('action')!r}")


def _entry(content, time):
    return {"content": content, "time": time}


def _by_date():
    # read_recent_diary walks back from today (real today); put entries
    # on the last three days so they are inside any recent window.
    from datetime import datetime, timedelta
    today = datetime.now(DiaryAdapter.user_zone).date()
    return {
        (today - timedelta(days=1)).isoformat(): [
            _entry("很安心的一天", "2026-12-02T01:00:00Z")],
        (today - timedelta(days=2)).isoformat(): [
            _entry("还算安心", "2026-12-01T01:00:00Z")],
        (today - timedelta(days=3)).isoformat(): [
            _entry("完全不相干的天气", "2026-11-30T01:00:00Z")],
    }


class CountingFake:
    """Wraps a vector_fn and counts embedded texts."""

    def __init__(self, vector_fn):
        self.fn = vector_fn
        self.texts = []

    def __call__(self, texts):
        self.texts.extend(texts)
        return self.fn(texts)


class TestDiaryRecallRanking(unittest.TestCase):
    def setUp(self):
        self.cfg = load_config()
        self.data_dir = tempfile.mkdtemp()
        self.adapter = StubAdapter(_by_date())
        self.client = fake_client(REG)

    def test_prompt_log_drop_bands(self):
        out = diary_recall(self.adapter, dict(QUERY), self.client,
                           self.cfg, self.data_dir)
        cands = out["candidates"]
        self.assertEqual(len(cands), 2)
        self.assertEqual(cands[0]["classification"], "prompt")
        self.assertAlmostEqual(cands[0]["score"], 1.0, places=3)
        self.assertEqual(cands[1]["classification"], "log")
        self.assertAlmostEqual(cands[1]["score"], 0.8, places=3)
        self.assertEqual(cands[0]["content"], "很安心的一天")
        self.assertEqual(cands[1]["content"], "还算安心")
        self.assertEqual(cands[0]["final_score"], cands[0]["score"])
        self.assertEqual(out["total_entries"], 3)
        self.assertIn("diary_ref", cands[0])
        self.assertEqual(cands[0]["diary_ref"]["source"], "julius.daily_log")

    def test_feeling_required(self):
        with self.assertRaises(ValueError):
            diary_recall(self.adapter, {"cause": "x"}, self.client,
                         self.cfg, self.data_dir)
        with self.assertRaises(ValueError):
            diary_recall(self.adapter, {"feeling": "   "}, self.client,
                         self.cfg, self.data_dir)

    def test_feeling_only_cap(self):
        # Only feeling is comparable -> score capped at 0.74. Lower the
        # log threshold in a copied config so the capped hit is visible.
        cfg = dict(self.cfg)
        cfg["similarity"] = dict(self.cfg["similarity"])
        cfg["similarity"]["log_threshold"] = 0.7
        out = diary_recall(self.adapter, {"feeling": "很安心"},
                           self.client, cfg, self.data_dir)
        # Both entries above the lowered threshold are capped at 0.74:
        # the cap applies per entry, not just to the top hit.
        self.assertEqual(len(out["candidates"]), 2)
        for cand in out["candidates"]:
            self.assertAlmostEqual(cand["score"], 0.74, places=3)
            self.assertTrue(cand["capped"])
            self.assertEqual(cand["classification"], "log")
            self.assertEqual(cand["comparable_fields"], ["feeling"])

    def test_embedding_unavailable_fails_closed(self):
        # The server env file holds a real embedding URL/key, so the
        # client must be built with env lookup disabled to be truly
        # unconfigured; otherwise this test would silently go live.
        from unittest import mock
        import embedding as embedding_mod
        with mock.patch.object(embedding_mod, "_env", return_value=""):
            dead = EmbeddingClient(model="BAAI/bge-m3",
                                   provider="siliconflow",
                                   url=None, api_key=None)
        with self.assertRaises(EmbeddingUnavailableError):
            diary_recall(self.adapter, dict(QUERY), dead,
                         self.cfg, self.data_dir)


class TestDiaryVectorCache(unittest.TestCase):
    def setUp(self):
        self.cfg = load_config()
        self.data_dir = tempfile.mkdtemp()
        self.by_date = _by_date()
        self.adapter = StubAdapter(self.by_date)

    def _client_with_counter(self):
        from helpers import FakeEmbedding
        counting = CountingFake(FakeEmbedding(REG))
        client = EmbeddingClient(model="fixture-model", provider="fixture",
                                 url="fixture://test", api_key="x",
                                 vector_fn=counting)
        return client, counting

    def test_second_recall_reuses_cache(self):
        client, counting = self._client_with_counter()
        diary_recall(self.adapter, dict(QUERY), client, self.cfg,
                     self.data_dir)
        first_embedded = list(counting.texts)
        # 3 entry contents + 3 query fields on the first call.
        self.assertEqual(len(first_embedded), 6)
        counting.texts.clear()
        diary_recall(self.adapter, dict(QUERY), client, self.cfg,
                     self.data_dir)
        # Only the 3 query fields are embedded again; entries come from
        # the cache.
        self.assertEqual(sorted(counting.texts),
                         sorted(["很安心", "对方回了消息", "对方需要我"]))

    def test_changed_content_is_reembedded(self):
        client, counting = self._client_with_counter()
        diary_recall(self.adapter, dict(QUERY), client, self.cfg,
                     self.data_dir)
        # Same slot (same date/time/index), different content.
        from datetime import datetime, timedelta
        today = datetime.now(DiaryAdapter.user_zone).date()
        day1 = (today - timedelta(days=1)).isoformat()
        self.by_date[day1] = [_entry("改过的内容", "2026-12-02T01:00:00Z")]
        counting.texts.clear()
        out = diary_recall(self.adapter, dict(QUERY), client, self.cfg,
                           self.data_dir)
        self.assertIn("改过的内容", counting.texts)
        self.assertNotIn("很安心的一天", counting.texts)
        self.assertEqual(out["candidates"][0]["content"], "改过的内容")

    def test_cache_file_holds_no_diary_content(self):
        client, _ = self._client_with_counter()
        diary_recall(self.adapter, dict(QUERY), client, self.cfg,
                     self.data_dir)
        path = os.path.join(self.data_dir, CACHE_FILENAME)
        with open(path, encoding="utf-8") as fh:
            raw = fh.read()
        for secret in ("很安心的一天", "还算安心", "完全不相干的天气"):
            self.assertNotIn(secret, raw)
        data = json.loads(raw)
        self.assertEqual(data["version"], 1)
        self.assertEqual(len(data["entries"]), 3)


class TestDiaryRecallViaMCP(unittest.TestCase):
    def test_tool_call_and_missing_feeling(self):
        store = Store(tempfile.mkdtemp())
        server = RadiusMCP(store, fake_client(REG), load_config(),
                           diary_adapter=StubAdapter(_by_date()))

        def call(args, ident=1):
            return server.handle(
                {"jsonrpc": "2.0", "id": ident, "method": "tools/call",
                 "params": {"name": "radius_diary_recall",
                            "arguments": args}})
        resp = call(dict(QUERY))
        got = resp["result"]["structuredContent"]
        self.assertEqual(len(got["candidates"]), 2)
        self.assertEqual(got["candidates"][0]["classification"], "prompt")
        resp = call({})
        self.assertEqual(resp["error"]["code"], -32602)


if __name__ == "__main__":
    unittest.main()
