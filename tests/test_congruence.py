"""PAD congruence re-rank tests (v0.3 supplement, decided 2026-12-03).

The re-rank is a weak multiplier after the activity multiplier:
final = score * (0.8 + 0.2 * activity) * (0.85 + 0.15 * congruence).
Thresholds are judged on the combined similarity BEFORE any multiplier,
so re-ranking reorders candidates but never moves one between
prompt / log / ignore.
"""

import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))

from congruence import (congruence, congruence_multiplier,  # noqa: E402
                        dimension_score)
from helpers import fake_client, load_config, unit  # noqa: E402
from mcp_server import RadiusMCP  # noqa: E402
from radius_commit import commit  # noqa: E402
from radius_recall import recall  # noqa: E402
from store import Store  # noqa: E402

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)

REG = {
    "很安心": unit([1, 0, 0, 0, 0, 0, 0, 0]),
    "对方回了消息": unit([1, 0, 0, 0, 0, 0, 0, 0]),
    "对方需要我": unit([1, 0, 0, 0, 0, 0, 0, 0]),
    "有点像": unit([0.8, 0.6, 0, 0, 0, 0, 0, 0]),
}


def make_store():
    return Store(tempfile.mkdtemp())


def commit_ep(store, client, cfg, feeling, cause=None, meaning=None,
              pleasure_band=None, arousal_band=None, minutes=0):
    return commit(store, {"feeling": feeling, "cause": cause,
                          "meaning": meaning, "reason": "test",
                          "pleasure_band": pleasure_band,
                          "arousal_band": arousal_band},
                  client, cfg, now=NOW + timedelta(minutes=minutes))


class TestDimensionScore(unittest.TestCase):
    def test_same_one_step_two_steps(self):
        self.assertEqual(dimension_score("positive", "positive",
                                         {"negative": 0, "neutral": 1,
                                          "positive": 2}), 1.0)
        self.assertEqual(dimension_score("positive", "neutral",
                                         {"negative": 0, "neutral": 1,
                                          "positive": 2}), 0.9)
        self.assertEqual(dimension_score("negative", "positive",
                                         {"negative": 0, "neutral": 1,
                                          "positive": 2}), 0.8)
        self.assertEqual(dimension_score("low", "high",
                                         {"low": 0, "medium": 1,
                                          "high": 2}), 0.8)

    def test_missing_band_is_not_counted(self):
        self.assertIsNone(dimension_score(None, "positive",
                                          {"negative": 0, "neutral": 1,
                                           "positive": 2}))
        self.assertIsNone(dimension_score("neutral", None,
                                          {"negative": 0, "neutral": 1,
                                           "positive": 2}))


class TestCongruence(unittest.TestCase):
    def test_both_same_is_one(self):
        value, detail = congruence(
            {"pleasure_band": "positive", "arousal_band": "low"},
            {"pleasure_band": "positive", "arousal_band": "low"})
        self.assertEqual(value, 1.0)
        self.assertEqual(detail["dimensions_used"], ["pleasure", "arousal"])

    def test_both_opposite_is_zero_point_eight(self):
        value, _ = congruence(
            {"pleasure_band": "positive", "arousal_band": "low"},
            {"pleasure_band": "negative", "arousal_band": "high"})
        self.assertEqual(value, 0.8)

    def test_one_dimension_missing_uses_the_other(self):
        value, detail = congruence(
            {"pleasure_band": "positive", "arousal_band": None},
            {"pleasure_band": "negative", "arousal_band": "high"})
        self.assertEqual(value, 0.8)
        self.assertEqual(detail["dimensions_used"], ["pleasure"])

    def test_no_bands_at_all_is_one(self):
        value, detail = congruence({}, {})
        self.assertEqual(value, 1.0)
        self.assertEqual(detail["dimensions_used"], [])

    def test_multiplier_range(self):
        cfg = load_config()
        self.assertAlmostEqual(congruence_multiplier(1.0, cfg), 1.0)
        self.assertAlmostEqual(congruence_multiplier(0.9, cfg), 0.985)
        self.assertAlmostEqual(congruence_multiplier(0.8, cfg), 0.97)


class TestRecallWithCongruence(unittest.TestCase):
    def setUp(self):
        self.cfg = load_config()
        self.store = make_store()
        self.client = fake_client(REG)

    def test_same_score_different_bands_reorders_only_by_congruence(self):
        # Two episodes with identical texts: identical score and activity.
        # Only the congruence multiplier differs.
        commit_ep(self.store, self.client, self.cfg,
                  "很安心", cause="对方回了消息", meaning="对方需要我",
                  pleasure_band="positive", arousal_band="low")
        commit_ep(self.store, self.client, self.cfg,
                  "很安心", cause="对方回了消息", meaning="对方需要我",
                  pleasure_band="negative", arousal_band="high",
                  minutes=1)
        out = recall(self.store,
                     {"feeling": "很安心", "cause": "对方回了消息",
                      "meaning": "对方需要我", "pleasure_band": "positive",
                      "arousal_band": "low"},
                     self.client, self.cfg, now=NOW + timedelta(minutes=30))
        self.assertEqual(len(out["candidates"]), 2)
        first, second = out["candidates"]
        self.assertEqual(first["score"], second["score"])
        self.assertEqual(first["classification"], second["classification"])
        self.assertEqual(first["congruence"], 1.0)
        self.assertEqual(first["congruence_multiplier"], 1.0)
        self.assertEqual(second["congruence"], 0.8)
        self.assertAlmostEqual(second["congruence_multiplier"], 0.97)
        self.assertGreater(first["final_score"], second["final_score"])
        self.assertIn("final = score", first["ranking_detail"])
        self.assertIn("congruence", first["ranking_detail"])

    def test_threshold_uses_pre_multiplier_score(self):
        # Score 0.8 is the log band; congruence 0.8 must not push it out.
        commit_ep(self.store, self.client, self.cfg,
                  "有点像", cause="有点像", meaning="有点像",
                  pleasure_band="negative", arousal_band="high")
        out = recall(self.store,
                     {"feeling": "很安心", "cause": "对方回了消息",
                      "meaning": "对方需要我", "pleasure_band": "positive",
                      "arousal_band": "low"},
                     self.client, self.cfg, now=NOW + timedelta(minutes=30))
        self.assertEqual(len(out["candidates"]), 1)
        cand = out["candidates"][0]
        self.assertAlmostEqual(cand["score"], 0.8, places=3)
        self.assertEqual(cand["classification"], "log")
        self.assertEqual(cand["congruence"], 0.8)
        self.assertLess(cand["final_score"], cand["score"])

    def test_no_bands_is_backwards_compatible(self):
        commit_ep(self.store, self.client, self.cfg,
                  "很安心", cause="对方回了消息", meaning="对方需要我",
                  pleasure_band="positive", arousal_band="low")
        out = recall(self.store,
                     {"feeling": "很安心", "cause": "对方回了消息",
                      "meaning": "对方需要我"},
                     self.client, self.cfg, now=NOW + timedelta(minutes=30))
        cand = out["candidates"][0]
        self.assertEqual(cand["congruence"], 1.0)
        self.assertEqual(cand["congruence_multiplier"], 1.0)
        self.assertAlmostEqual(cand["final_score"], cand["score"], places=3)


class TestRecallBandsViaMCP(unittest.TestCase):
    def test_bad_band_rejected(self):
        server = RadiusMCP(make_store(), fake_client(REG), load_config())
        resp = server.handle({"jsonrpc": "2.0", "id": 1,
                              "method": "tools/call",
                              "params": {"name": "radius_recall",
                                         "arguments": {
                                             "feeling": "很安心",
                                             "pleasure_band": "happy"}}})
        self.assertEqual(resp["error"]["code"], -32602)

    def test_bands_accepted(self):
        server = RadiusMCP(make_store(), fake_client(REG), load_config())
        resp = server.handle({"jsonrpc": "2.0", "id": 1,
                              "method": "tools/call",
                              "params": {"name": "radius_recall",
                                         "arguments": {
                                             "feeling": "很安心",
                                             "pleasure_band": "positive",
                                             "arousal_band": "low"}}})
        self.assertIn("result", resp)


if __name__ == "__main__":
    unittest.main()
