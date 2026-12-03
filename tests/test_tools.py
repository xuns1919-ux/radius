"""Step 3 tests: get / commit / reflect (acceptance 1, 17 partially)."""

import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))

from embedding import EmbeddingClient  # noqa: E402
from helpers import fake_client, load_config, unit  # noqa: E402
from radius_commit import commit  # noqa: E402
from radius_get import get_current  # noqa: E402
from radius_reflect import reflect  # noqa: E402
from store import Store  # noqa: E402

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)


def make_store():
    return Store(tempfile.mkdtemp())


class TestCommit(unittest.TestCase):
    def setUp(self):
        self.cfg = load_config()
        self.store = make_store()
        self.client = fake_client()

    def test_commit_without_bands_succeeds(self):
        out = commit(self.store,
                     {"feeling": "有点累", "reason": "真的变了"},
                     self.client, self.cfg, now=NOW)
        self.assertEqual(out["episode"]["feeling"], "有点累")
        self.assertIsNone(out["episode"]["pleasure_band"])
        self.assertIsNone(out["episode"]["arousal_band"])

    def test_commit_float_coordinates_rejected(self):
        with self.assertRaises(ValueError):
            commit(self.store,
                   {"feeling": "累", "pleasure": 0.3, "reason": "x"},
                   self.client, self.cfg, now=NOW)
        with self.assertRaises(ValueError):
            commit(self.store,
                   {"feeling": "累", "arousal": -0.4, "reason": "x"},
                   self.client, self.cfg, now=NOW)
        self.assertEqual(len(self.store.episodes()), 0)

    def test_commit_requires_feeling_and_reason(self):
        with self.assertRaises(ValueError):
            commit(self.store, {"reason": "x"}, self.client, self.cfg, now=NOW)
        with self.assertRaises(ValueError):
            commit(self.store, {"feeling": "累"}, self.client, self.cfg, now=NOW)

    def test_commit_with_voice(self):
        out = commit(self.store, {
            "feeling": "很安心", "cause": "对方回了消息",
            "voice": {"observation": "话变少了，先听对方说完",
                      "avoid": ["别先讲道理"]},
            "reason": "真的变了"}, self.client, self.cfg, now=NOW)
        self.assertEqual(out["episode"]["voice"]["observation"], "话变少了，先听对方说完")
        self.assertEqual(out["episode"]["voice"]["source_episode_id"],
                         out["episode"]["id"])

    def test_commit_writes_when_embedding_unavailable(self):
        # Decided 2026-12-03 by the instance owner: embedding down -> the duplicate
        # check is skipped explicitly, the feeling is still recorded.
        # No fake score from any lexical fallback, and nothing is silent.
        commit(self.store, {"feeling": "累", "reason": "a"},
               self.client, self.cfg, now=NOW)
        empty_client = EmbeddingClient(model="", provider="", url="",
                                       api_key="")
        out = commit(self.store, {"feeling": "很安心", "reason": "b"},
                     empty_client, self.cfg, now=NOW + timedelta(minutes=20))
        self.assertEqual(len(self.store.episodes()), 2)
        self.assertIsNone(out["duplicate"])
        self.assertEqual(out["duplicate_check"]["status"], "skipped")
        self.assertEqual(out["duplicate_check"]["reason"],
                         "embedding_unavailable")
        self.assertTrue(any("防重复检查未做" in w for w in out["warnings"]))
        ops = [o["op"] for o in self.store.data["log"]]
        self.assertIn("duplicate_check_skipped", ops)

    def test_min_interval_warning_not_blocking(self):
        commit(self.store, {"feeling": "累", "reason": "a"},
               self.client, self.cfg, now=NOW)
        out = commit(self.store, {"feeling": "还是累", "reason": "b"},
                     self.client, self.cfg, now=NOW + timedelta(minutes=5))
        self.assertTrue(any("不到 10 分钟" in w for w in out["warnings"]))
        self.assertEqual(len(self.store.episodes()), 2)


class TestGetFallback(unittest.TestCase):
    def setUp(self):
        self.cfg = load_config()
        self.store = make_store()
        self.client = fake_client()

    def _commit3(self):
        ids = []
        for i, t in enumerate(["第一条", "第二条", "第三条"]):
            out = commit(self.store, {"feeling": t, "reason": "r"},
                         self.client, self.cfg,
                         now=NOW + timedelta(minutes=20 * i))
            ids.append(out["episode"]["id"])
        return ids

    def test_get_returns_latest(self):
        ids = self._commit3()
        cur = get_current(self.store)
        self.assertEqual(cur["episode_id"], ids[2])
        self.assertEqual(cur["feeling"], "第三条")
        self.assertFalse(cur["fell_back_from_deleted"])

    def test_get_falls_back_after_soft_delete(self):
        # Acceptance 17, first half.
        ids = self._commit3()
        latest = self.store.get_episode(ids[2], include_deleted=True)
        latest["deleted_at"] = (NOW + timedelta(hours=1)).isoformat()
        latest["deleted_by"] = "owner"
        self.store.save()
        cur = get_current(self.store)
        self.assertEqual(cur["episode_id"], ids[1])
        self.assertEqual(cur["feeling"], "第二条")
        self.assertTrue(cur["fell_back_from_deleted"])

    def test_get_empty_when_all_deleted(self):
        ids = self._commit3()
        for eid in ids:
            ep = self.store.get_episode(eid, include_deleted=True)
            ep["deleted_at"] = NOW.isoformat()
            ep["deleted_by"] = "owner"
        self.store.save()
        cur = get_current(self.store)
        self.assertEqual(cur["state"], "empty")
        self.assertIsNone(cur["feeling"])


class TestReflect(unittest.TestCase):
    def test_reflect_is_read_only(self):
        store = make_store()
        before = open(store.path, encoding="utf-8").read()
        out = reflect(store, "uncertain", reason="说不清")
        self.assertIn("说不清，先放着", out["assessment"])
        self.assertEqual(open(store.path, encoding="utf-8").read(), before)
        out2 = reflect(store, "changed",
                       suggested={"feeling": "变好了"}, reason="变了")
        self.assertEqual(out2["suggested"]["feeling"], "变好了")
        self.assertEqual(open(store.path, encoding="utf-8").read(), before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
