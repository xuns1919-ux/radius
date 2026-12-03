"""Steps 4-7 tests: recall, shadow, voice/calibration, injection, lifecycle."""

import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))

from helpers import fake_client, load_config, unit  # noqa: E402
from injection import start_conversation, weak_hint, TEMPLATE  # noqa: E402
from lifecycle import export_data, restore, soft_delete  # noqa: E402
from radius_commit import commit  # noqa: E402
from radius_recall import claim_candidate, recall  # noqa: E402
from shadow import (auto_pass_due, check_end_ready, confirm_end,  # noqa: E402
                    is_active, summary, veto)  # noqa: E402
from store import Store  # noqa: E402
from voice import calibrate, claim_calibration, effective_voice  # noqa: E402

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)

# Fixture vectors: same scene/meaning -> high cosine; different -> low.
REG = {
    "加班到深夜": unit([1, 0, 0, 0]),
    "又加班到半夜": unit([0.98, 0.199, 0, 0]),
    "工作太累了": unit([0, 1, 0, 0]),
    "对方回消息很慢": unit([0, 0, 1, 0]),
    "等对方回消息": unit([0, 0, 0.98, 0.199]),
    "很安心": unit([0, 0, 0, 1]),
    "特别踏实": unit([0, 0, 0.1, 0.995]),
}


def make_store():
    return Store(tempfile.mkdtemp())


def commit_ep(store, client, cfg, feeling, cause=None, meaning=None,
              voice=None, minutes=0):
    return commit(store, {"feeling": feeling, "cause": cause,
                          "meaning": meaning, "voice": voice,
                          "reason": "test"},
                  client, cfg, now=NOW + timedelta(minutes=minutes))


class TestRecall(unittest.TestCase):
    def setUp(self):
        self.cfg = load_config()
        self.store = make_store()
        self.client = fake_client(REG)

    def test_wording_similar_but_scene_different_not_prompt(self):
        # Acceptance 3, first half: same wording, different cause/meaning.
        commit_ep(self.store, self.client, self.cfg,
                  "加班到深夜", cause="工作太累了", meaning="工作太累了")
        out = recall(self.store,
                     {"feeling": "加班到深夜", "cause": "对方回消息很慢",
                      "meaning": "对方回消息很慢"},
                     self.client, self.cfg, now=NOW + timedelta(minutes=30))
        scores = [c["score"] for c in out["candidates"]]
        # cause sim ~0, meaning sim ~0, feeling sim ~1:
        # (0*0.4 + 0*0.4 + 1*0.2)/1.0 = 0.2 -> below log threshold.
        self.assertEqual(scores, [])

    def test_scene_same_wording_different_reaches_log(self):
        # Acceptance 3, second half.
        commit_ep(self.store, self.client, self.cfg,
                  "加班到深夜", cause="工作太累了", meaning="工作太累了")
        out = recall(self.store,
                     {"feeling": "又加班到半夜", "cause": "工作太累了",
                      "meaning": "工作太累了"},
                     self.client, self.cfg, now=NOW + timedelta(minutes=30))
        self.assertEqual(len(out["candidates"]), 1)
        # cause 1.0, meaning 1.0, feeling ~0.98 -> ~0.996
        self.assertGreater(out["candidates"][0]["score"], 0.92)
        self.assertEqual(out["candidates"][0]["reason"], "场景像、意义像、措辞像")

    def test_no_duplicate_candidates_and_no_current_as_candidate(self):
        ep = commit_ep(self.store, self.client, self.cfg,
                       "加班到深夜", cause="工作太累了", meaning="工作太累了")
        out = recall(self.store,
                     {"feeling": "又加班到半夜", "cause": "工作太累了",
                      "meaning": "工作太累了",
                      "episode_id": ep["episode"]["id"]},
                     self.client, self.cfg, now=NOW + timedelta(minutes=30))
        ids = [c["episode_id"] for c in out["candidates"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertNotIn(ep["episode"]["id"], ids)

    def test_recall_returns_note_and_dismiss(self):
        commit_ep(self.store, self.client, self.cfg,
                  "加班到深夜", cause="工作太累了", meaning="工作太累了")
        out = recall(self.store,
                     {"feeling": "又加班到半夜", "cause": "工作太累了",
                      "meaning": "工作太累了"},
                     self.client, self.cfg, now=NOW + timedelta(minutes=30))
        self.assertEqual(out["note"], "这是旧感觉，不是你现在的状态")
        self.assertEqual(out["dismiss_option"], "都不适用")
        # voice is NOT included in recall candidates.
        self.assertFalse(any(c["voice_included"] for c in out["candidates"]))

    def test_claim_brings_voice_only_after_claim(self):
        ep = commit_ep(self.store, self.client, self.cfg,
                       "很安心", cause="等对方回消息", meaning="等对方回消息",
                       voice={"observation": "话变少了，先听对方说完",
                              "avoid": ["别先讲道理"]})
        out = recall(self.store,
                     {"feeling": "特别踏实", "cause": "等对方回消息",
                      "meaning": "等对方回消息"},
                     self.client, self.cfg, now=NOW + timedelta(minutes=30))
        self.assertEqual(len(out["candidates"]), 1)
        claimed = claim_candidate(self.store, ep["episode"]["id"],
                                  now=NOW + timedelta(minutes=31))
        self.assertEqual(claimed["voice"]["observation"], "话变少了，先听对方说完")

    def test_recall_multiplier_is_0_8_to_1_0(self):
        # Decided 2026-12-03 by the instance owner: final = score * (0.8 + 0.2 * activity).
        # Episode aged 14 days -> activity ~0.5, score ~0.996.
        ep = commit_ep(self.store, self.client, self.cfg,
                       "加班到深夜", cause="工作太累了", meaning="工作太累了")
        stored = self.store.get_episode(ep["episode"]["id"])
        stored["decay_base_at"] = (NOW - timedelta(days=14)).isoformat()
        self.store.save()
        out = recall(self.store,
                     {"feeling": "又加班到半夜", "cause": "工作太累了",
                      "meaning": "工作太累了"},
                     self.client, self.cfg, now=NOW + timedelta(minutes=30))
        cand = out["candidates"][0]
        self.assertAlmostEqual(cand["score"], 0.996, places=3)
        # 0.996 * (0.8 + 0.2 * 0.5) = 0.8964; the old 0.5+0.5 formula
        # would give 0.747, so this also proves the old formula is gone.
        self.assertAlmostEqual(cand["final_score"], 0.8964, places=2)
        self.assertGreater(cand["final_score"], cand["score"] * 0.75)

    def test_deleted_episode_not_recalled(self):
        ep = commit_ep(self.store, self.client, self.cfg,
                       "加班到深夜", cause="工作太累了", meaning="工作太累了")
        soft_delete(self.store, ep["episode"]["id"], "owner", "test")
        out = recall(self.store,
                     {"feeling": "又加班到半夜", "cause": "工作太累了",
                      "meaning": "工作太累了"},
                     self.client, self.cfg, now=NOW + timedelta(minutes=30))
        self.assertEqual(out["candidates"], [])


class TestShadow(unittest.TestCase):
    def setUp(self):
        self.cfg = load_config()
        self.store = make_store()
        self.client = fake_client(REG)

    def _recall_once(self):
        commit_ep(self.store, self.client, self.cfg,
                  "加班到深夜", cause="工作太累了", meaning="工作太累了")
        return recall(self.store,
                      {"feeling": "又加班到半夜", "cause": "工作太累了",
                       "meaning": "工作太累了"},
                      self.client, self.cfg, now=NOW + timedelta(minutes=30))

    def test_shadow_only_top1_and_claim_intent_null(self):
        out = self._recall_once()
        self.assertEqual(len(self.store.data["shadow_log"]), 1)
        entry = self.store.data["shadow_log"][0]
        self.assertIsNone(entry["claim_intent"])
        self.assertEqual(entry["claim_intent_status"], "not_collected_in_shadow")
        self.assertEqual(entry["judgement"], "pending")
        self.assertEqual(out["shadow"]["id"], entry["id"])

    def test_veto_recorded(self):
        self._recall_once()
        entry = self.store.data["shadow_log"][0]
        veto(self.store, entry["id"], now=NOW + timedelta(hours=1))
        self.assertEqual(self.store.data["shadow_log"][0]["judgement"], "vetoed")
        self.assertEqual(summary(self.store)["vetoed"], 1)

    def test_auto_pass_after_48h(self):
        self._recall_once()
        changed = auto_pass_due(self.store, NOW + timedelta(hours=49), self.cfg)
        self.assertEqual(len(changed), 1)
        self.assertEqual(changed[0]["judgement"], "auto_passed")
        self.assertEqual(auto_pass_due(self.store, NOW + timedelta(hours=50),
                                       self.cfg), [])

    def test_shadow_end_needs_owner_confirmation(self):
        # Decided 2026-12-03: 14 days reached -> notification only.
        self._recall_once()
        st = self.store.data["shadow_state"]
        st["started_at"] = (NOW - timedelta(days=15)).isoformat()
        self.store.save()
        note = check_end_ready(self.store, NOW + timedelta(minutes=31),
                               self.cfg)
        self.assertIsNotNone(note)
        self.assertEqual(note["status"], "pending_confirmation")
        self.assertEqual(note["reason"], "duration_days_reached")
        self.assertFalse(self.store.data["shadow_state"]["ended"])
        # Still shadowed until she confirms; a further recall still
        # goes to the shadow log only.
        self.assertTrue(is_active(self.store, NOW + timedelta(minutes=31),
                                  self.cfg))
        # The AI / the system may not end it for the owner.
        with self.assertRaises(ValueError):
            confirm_end(self.store, now=NOW + timedelta(minutes=32),
                        by="ai", config=self.cfg)
        with self.assertRaises(ValueError):
            confirm_end(self.store, now=NOW + timedelta(minutes=32),
                        by=None, config=self.cfg)
        self.assertFalse(self.store.data["shadow_state"]["ended"])
        out = confirm_end(self.store, now=NOW + timedelta(minutes=33),
                          by="owner", config=self.cfg)
        self.assertTrue(out["ended"])
        self.assertEqual(out["ended_by"], "owner")
        self.assertEqual(
            self.store.data["shadow_state"]["end_notification"]["status"],
            "confirmed")
        self.assertFalse(is_active(self.store, NOW + timedelta(minutes=34),
                                   self.cfg))
        with self.assertRaises(ValueError):
            confirm_end(self.store, now=NOW + timedelta(minutes=35),
                        by="owner", config=self.cfg)

    def test_shadow_end_ready_by_max_recalls(self):
        self._recall_once()
        st = self.store.data["shadow_state"]
        st["recall_count"] = 30
        self.store.save()
        note = check_end_ready(self.store, NOW + timedelta(minutes=31),
                               self.cfg)
        self.assertIsNotNone(note)
        self.assertEqual(note["reason"], "max_recalls_reached")
        self.assertFalse(self.store.data["shadow_state"]["ended"])
        # One notification only, repeated checks do not duplicate it.
        note2 = check_end_ready(self.store, NOW + timedelta(minutes=32),
                                self.cfg)
        self.assertEqual(note2["created_at"], note["created_at"])

    def test_shadow_end_refused_before_ready(self):
        self._recall_once()
        with self.assertRaises(ValueError):
            confirm_end(self.store, now=NOW + timedelta(minutes=31),
                        by="owner", config=self.cfg)
        self.assertFalse(self.store.data["shadow_state"]["ended"])


class TestVoiceCalibration(unittest.TestCase):
    def setUp(self):
        self.cfg = load_config()
        self.store = make_store()
        self.client = fake_client(REG)

    def test_calibration_hangs_on_voice(self):
        ep = commit_ep(self.store, self.client, self.cfg,
                       "很安心", cause="等对方回消息",
                       voice={"observation": "话变少了",
                              "avoid": ["别先讲道理"]})
        cal = calibrate(self.store, ep["episode"]["id"], "不像你",
                        "话变少了，但会先确认对方说完",
                        ["别先讲道理", "别替对方做决定"],
                        now=NOW + timedelta(minutes=40))
        stored = self.store.get_episode(ep["episode"]["id"])
        self.assertEqual(len(stored["voice"]["calibrations"]), 1)
        self.assertEqual(cal["original"]["observation"], "话变少了")
        self.assertEqual(cal["revised"]["avoid"],
                         ["别先讲道理", "别替对方做决定"])
        # feeling / cause untouched, word for word.
        self.assertEqual(stored["feeling"], "很安心")
        self.assertEqual(stored["cause"], "等对方回消息")
        # Not claimed yet -> effective voice is still the original.
        self.assertEqual(effective_voice(stored)["observation"], "话变少了")
        claim_calibration(self.store, ep["episode"]["id"], 0,
                          now=NOW + timedelta(minutes=41))
        stored = self.store.get_episode(ep["episode"]["id"])
        self.assertEqual(effective_voice(stored)["observation"],
                         "话变少了，但会先确认对方说完")

    def test_calibration_without_voice_rejected(self):
        ep = commit_ep(self.store, self.client, self.cfg, "很安心")
        with self.assertRaises(ValueError) as ctx:
            calibrate(self.store, ep["episode"]["id"], "不像你",
                      "改后", [], now=NOW)
        self.assertIn("has no voice", str(ctx.exception))


class TestInjection(unittest.TestCase):
    def test_weak_hint_template_exact(self):
        hint = weak_hint((NOW - timedelta(hours=3)).isoformat(), NOW)
        self.assertEqual(
            hint, "你上次留下过一条记录（3 小时前）。需要时你可以自己查，不查也没关系。")
        # Signature check: weak_hint takes only updated_at (+ clock).
        import inspect
        import injection
        params = list(inspect.signature(injection.weak_hint).parameters)
        self.assertEqual(params, ["updated_at", "now"])

    def test_start_conversation_has_no_feeling_or_voice(self):
        store = make_store()
        client = fake_client(REG)
        commit_ep(store, client, load_config(),
                  "很安心", cause="等对方回消息", voice={"observation": "话变少了"})
        out = start_conversation(store, NOW + timedelta(hours=3))
        ctx = out["context"]
        self.assertIsNone(ctx["feeling"])
        self.assertIsNone(ctx["voice"])
        self.assertEqual(ctx["weak_hint_visible_to"], "ai_only")
        self.assertIn("3 小时前", ctx["weak_hint"])
        self.assertNotIn("很安心", ctx["weak_hint"])


class TestLifecycle(unittest.TestCase):
    def setUp(self):
        self.cfg = load_config()
        self.store = make_store()
        self.client = fake_client(REG)

    def test_soft_delete_restore_and_export(self):
        ep = commit_ep(self.store, self.client, self.cfg, "很安心")
        eid = ep["episode"]["id"]
        soft_delete(self.store, eid, "owner", "不想要了")
        self.assertEqual(self.store.episodes(), [])
        self.assertEqual(len(self.store.episodes(include_deleted=True)), 1)
        data = export_data(self.store)
        self.assertEqual(data["episodes"], [])
        self.assertEqual(len(data["deleted_episodes"]), 1)
        self.assertEqual(data["deleted_episodes"][0]["deleted_at"] is not None, True)
        restored = restore(self.store, eid)
        self.assertIsNone(restored["deleted_at"])
        self.assertEqual(len(self.store.episodes()), 1)
        # Delete record stays in the ops log.
        ops = [o["op"] for o in restored["ops_log"]]
        self.assertIn("deleted", ops)
        self.assertIn("restored", ops)


if __name__ == "__main__":
    unittest.main(verbosity=2)
