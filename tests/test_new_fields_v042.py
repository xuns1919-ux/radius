"""v0.4.2 new fields: openness / temperature / dominance bands and
voice.base_tone (acceptance 19-21).

- The three new bands live on the Episode, same pattern as
  pleasure_band / arousal_band: optional three-step enums, no default,
  no floats, backend grouping only. They do not participate in recall
  ranking, do not enter weak hints, and are not calibrated.
- base_tone lives on voice next to observation / avoid: an optional
  string, "what he is like when nothing is happening". Calibration
  still only revises observation / avoid and never touches base_tone.
"""

import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))

from helpers import fake_client, load_config  # noqa: E402
from lifecycle import export_data  # noqa: E402
from mcp_server import RadiusMCP  # noqa: E402
from radius_commit import commit  # noqa: E402
from radius_get import get_current  # noqa: E402
from radius_recall import claim_candidate, recall  # noqa: E402
from schema import episode_public_view  # noqa: E402
from store import Store  # noqa: E402
from voice import calibrate, effective_voice  # noqa: E402

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)


def make_store():
    return Store(tempfile.mkdtemp())


def commit_full(store, client, cfg, **extra):
    args = {"feeling": "心里踏实了一点", "reason": "真的变了",
            "pleasure_band": "positive", "arousal_band": "medium",
            "openness_band": "open", "temperature_band": "warm",
            "dominance_band": "medium",
            "voice": {"observation": "话变少了，先听对方说完",
                      "avoid": ["别先讲道理"],
                      "base_tone": "没什么事的时候话不多，但都在"}}
    args.update(extra)
    return commit(store, args, client, cfg, now=NOW)


class TestNewBands(unittest.TestCase):
    def setUp(self):
        self.cfg = load_config()
        self.store = make_store()
        self.client = fake_client()

    def test_commit_with_new_bands_and_base_tone_roundtrip(self):
        out = commit_full(self.store, self.client, self.cfg)
        ep = out["episode"]
        self.assertEqual(ep["openness_band"], "open")
        self.assertEqual(ep["temperature_band"], "warm")
        self.assertEqual(ep["dominance_band"], "medium")
        self.assertEqual(ep["voice"]["base_tone"], "没什么事的时候话不多，但都在")
        cur = get_current(self.store)
        self.assertEqual(cur["state"], "current")
        self.assertEqual(cur["openness_band"], "open")
        self.assertEqual(cur["temperature_band"], "warm")
        self.assertEqual(cur["dominance_band"], "medium")
        self.assertEqual(cur["voice"]["base_tone"], "没什么事的时候话不多，但都在")

    def test_commit_without_new_fields_succeeds_with_nulls(self):
        out = commit(self.store, {"feeling": "有点累", "reason": "真的变了"},
                     self.client, self.cfg, now=NOW)
        ep = out["episode"]
        self.assertIsNone(ep["openness_band"])
        self.assertIsNone(ep["temperature_band"])
        self.assertIsNone(ep["dominance_band"])
        cur = get_current(self.store)
        self.assertIsNone(cur["openness_band"])
        self.assertIsNone(cur["temperature_band"])
        self.assertIsNone(cur["dominance_band"])
        self.assertIsNone(cur["voice"])

    def test_commit_new_band_floats_rejected(self):
        for key, value in (("openness", 0.3), ("temperature", -0.2),
                           ("dominance", 0.7), ("openness_band", 0.5),
                           ("temperature_band", 1.2), ("dominance_band", -1)):
            with self.assertRaises(ValueError, msg=key):
                commit(self.store, {"feeling": "累", key: value,
                                    "reason": "x"},
                       self.client, self.cfg, now=NOW)
        self.assertEqual(len(self.store.episodes()), 0)

    def test_commit_new_band_bad_enum_rejected(self):
        for key, value in (("openness_band", "wide"),
                           ("temperature_band", "hot"),
                           ("dominance_band", "strong")):
            with self.assertRaises(ValueError, msg=key):
                commit(self.store, {"feeling": "累", key: value,
                                    "reason": "x"},
                       self.client, self.cfg, now=NOW)
        self.assertEqual(len(self.store.episodes()), 0)

    def test_voice_without_base_tone_reads_null(self):
        out = commit(self.store, {
            "feeling": "很安心", "cause": "对方回了消息",
            "voice": {"observation": "话变少了", "avoid": []},
            "reason": "真的变了"}, self.client, self.cfg, now=NOW)
        view = episode_public_view(out["episode"])
        self.assertIsNone(view["voice"]["base_tone"])
        self.assertIsNone(effective_voice(out["episode"])["base_tone"])

    def test_old_episode_without_new_fields_reads_null(self):
        # An Episode stored before v0.4.2 has none of the new keys.
        old = {
            "id": "ep_old00000001", "feeling": "很久以前的安心",
            "pleasure_band": "positive", "arousal_band": "low",
            "cause": "旧事", "meaning": None, "carry": None,
            "voice": {"observation": "以前话很多", "avoid": [],
                      "source_episode_id": "ep_old00000001",
                      "calibrated_by": None, "calibrated_at": None,
                      "calibrations": []},
            "reason": "旧记录", "created_at": "2026-11-01T00:00:00+00:00",
            "updated_at": "2026-11-01T00:00:00+00:00",
            "decay_base_at": "2026-11-01T00:00:00+00:00",
            "deleted_at": None, "deleted_by": None, "delete_reason": None,
            "ops_log": [{"op": "created", "at": "2026-11-01T00:00:00+00:00",
                         "by": "ai"}],
        }
        self.store.add_episode(old)
        self.store.save()
        cur = get_current(self.store)
        self.assertEqual(cur["state"], "current")
        self.assertIsNone(cur["openness_band"])
        self.assertIsNone(cur["temperature_band"])
        self.assertIsNone(cur["dominance_band"])
        self.assertIsNone(cur["voice"]["base_tone"])
        view = episode_public_view(old)
        self.assertIsNone(view["openness_band"])
        self.assertIsNone(view["voice"]["base_tone"])

    def test_export_includes_new_fields(self):
        out = commit_full(self.store, self.client, self.cfg)
        data = export_data(self.store)
        self.assertEqual(data["episodes"][0]["openness_band"], "open")
        self.assertEqual(data["episodes"][0]["temperature_band"], "warm")
        self.assertEqual(data["episodes"][0]["dominance_band"], "medium")
        self.assertEqual(data["episodes"][0]["voice"]["base_tone"],
                         "没什么事的时候话不多，但都在")
        self.assertEqual(data["current_state"]["openness_band"], "open")
        self.assertEqual(data["current_state"]["temperature_band"], "warm")
        self.assertEqual(data["current_state"]["dominance_band"], "medium")

    def test_recall_candidates_carry_no_bands(self):
        out = commit_full(self.store, self.client, self.cfg)
        res = recall(self.store, {"feeling": "心里踏实了一点"},
                     self.client, self.cfg, now=NOW,
                     episode_id=out["episode"]["id"])
        self.assertEqual(len(res["candidates"]), 1)
        cand = res["candidates"][0]
        for key in ("pleasure_band", "arousal_band", "openness_band",
                    "temperature_band", "dominance_band"):
            self.assertNotIn(key, cand)

    def test_claimed_voice_includes_base_tone(self):
        out = commit_full(self.store, self.client, self.cfg)
        claimed = claim_candidate(self.store, out["episode"]["id"], now=NOW)
        self.assertIsNotNone(claimed["voice"])
        self.assertEqual(claimed["voice"]["base_tone"],
                         "没什么事的时候话不多，但都在")
        self.assertEqual(claimed["voice"]["observation"],
                         "话变少了，先听对方说完")

    def test_calibration_leaves_base_tone_and_bands_untouched(self):
        out = commit_full(self.store, self.client, self.cfg)
        ep_id = out["episode"]["id"]
        cal = calibrate(self.store, ep_id, "说法还是太急",
                        "话更少了，等对方说完再接", ["别先讲道理"], now=NOW)
        self.assertNotIn("base_tone", cal["original"])
        self.assertNotIn("base_tone", cal["revised"])
        cur = get_current(self.store)
        self.assertEqual(cur["voice"]["base_tone"],
                         "没什么事的时候话不多，但都在")
        self.assertEqual(cur["openness_band"], "open")
        self.assertEqual(cur["temperature_band"], "warm")
        self.assertEqual(cur["dominance_band"], "medium")
        # Effective voice after the calibration is claimed still carries
        # the original base_tone; calibration only revised observation.
        voice = effective_voice(self.store.get_episode(ep_id))
        self.assertEqual(voice["base_tone"], "没什么事的时候话不多，但都在")
        self.assertEqual(voice["observation"], "话变少了，先听对方说完")


class TestMcpNewFields(unittest.TestCase):
    def setUp(self):
        self.store = make_store()
        self.server = RadiusMCP(self.store, fake_client(), load_config())

    def _call(self, name, args=None, ident=1):
        return self.server.handle(
            {"jsonrpc": "2.0", "id": ident, "method": "tools/call",
             "params": {"name": name, "arguments": args or {}}})

    def test_mcp_commit_and_get_new_fields(self):
        resp = self._call("radius_commit", {
            "feeling": "心里踏实了一点", "reason": "真的变了",
            "openness_band": "open", "temperature_band": "warm",
            "dominance_band": "medium",
            "voice": {"observation": "话变少了，先听对方说完",
                      "avoid": ["别先讲道理"],
                      "base_tone": "没什么事的时候话不多，但都在"}})
        self.assertIn("result", resp, resp)
        ep = resp["result"]["structuredContent"]["episode"]
        self.assertEqual(ep["openness_band"], "open")
        self.assertEqual(ep["temperature_band"], "warm")
        self.assertEqual(ep["dominance_band"], "medium")
        self.assertEqual(ep["voice"]["base_tone"],
                         "没什么事的时候话不多，但都在")
        resp = self._call("radius_get")
        cur = resp["result"]["structuredContent"]
        self.assertEqual(cur["openness_band"], "open")
        self.assertEqual(cur["temperature_band"], "warm")
        self.assertEqual(cur["dominance_band"], "medium")
        self.assertEqual(cur["voice"]["base_tone"],
                         "没什么事的时候话不多，但都在")

    def test_mcp_commit_bad_new_band_is_rejected(self):
        resp = self._call("radius_commit", {
            "feeling": "累", "reason": "x", "openness_band": "wide"})
        self.assertIn("error", resp, resp)
        self.assertEqual(len(self.store.episodes()), 0)


if __name__ == "__main__":
    unittest.main()
