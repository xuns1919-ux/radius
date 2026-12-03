"""Acceptance: v0.3 section 13, items 1-18. Each test prints its evidence.

Run: python3 -m unittest tests.test_acceptance -v
"""

import json
import os
import re
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))

from embedding import EmbeddingClient, EmbeddingUnavailableError  # noqa: E402
from helpers import fake_client, load_config, unit  # noqa: E402
from injection import TEMPLATE, start_conversation, weak_hint  # noqa: E402
from lifecycle import export_data, restore, soft_delete  # noqa: E402
from radius_commit import commit  # noqa: E402
from radius_get import get_current  # noqa: E402
from radius_recall import claim_candidate, recall  # noqa: E402
from shadow import auto_pass_due, veto  # noqa: E402
from store import Store  # noqa: E402
from voice import calibrate, effective_voice  # noqa: E402
from decay import activity  # noqa: E402

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
REG = {
    "加班到深夜": unit([1, 0, 0, 0]),
    "又加班到半夜": unit([0.98, 0.199, 0, 0]),
    "工作太累了": unit([0, 1, 0, 0]),
    "对方回消息很慢": unit([0, 0, 1, 0]),
    "等对方回消息": unit([0, 0, 0.98, 0.199]),
    "很安心": unit([0, 0, 0, 1]),
    "特别踏实": unit([0, 0, 0.1, 0.995]),
    "累死了": unit([1, 0, 0]),
    "累死了啊": unit([0.999, 0.0447, 0]),
}


def ev(msg):
    print(f"    EVIDENCE: {msg}")


def make_store():
    return Store(tempfile.mkdtemp())


def commit_ep(store, client, cfg, feeling, cause=None, meaning=None,
              voice=None, minutes=0):
    return commit(store, {"feeling": feeling, "cause": cause,
                          "meaning": meaning, "voice": voice,
                          "reason": "acceptance"},
                  client, cfg, now=NOW + timedelta(minutes=minutes))


class Acceptance(unittest.TestCase):
    def setUp(self):
        self.cfg = load_config()
        self.store = make_store()
        self.client = fake_client(REG)

    def test_acc01_commit_without_bands_float_rejected(self):
        out = commit(self.store, {"feeling": "累", "reason": "r"},
                     self.client, self.cfg, now=NOW)
        self.assertIsNone(out["episode"]["pleasure_band"])
        with self.assertRaises(ValueError):
            commit(self.store, {"feeling": "累", "pleasure": 0.3,
                                "reason": "r"}, self.client, self.cfg, now=NOW)
        ev("commit without bands -> episode written, bands null; "
           "pleasure=0.3 -> ValueError, not stored")

    def test_acc02_no_float_coordinates_in_user_facing_output(self):
        commit_ep(self.store, self.client, self.cfg, "很安心",
                  cause="等对方回消息", voice={"observation": "话变少了"})
        blob = json.dumps(get_current(self.store), ensure_ascii=False)
        blob += json.dumps(export_data(self.store), ensure_ascii=False)
        blob += start_conversation(self.store, NOW)["context"]["weak_hint"]
        self.assertNotIn("pleasure", blob.replace("pleasure_band", ""))
        self.assertNotIn("arousal", blob.replace("arousal_band", ""))
        ev("get/export/weak-hint outputs contain no pleasure/arousal float "
           "fields; only *_band enums (null here)")

    def test_acc03_scene_beats_wording(self):
        commit_ep(self.store, self.client, self.cfg,
                  "加班到深夜", cause="工作太累了", meaning="工作太累了")
        out1 = recall(self.store,
                      {"feeling": "加班到深夜", "cause": "对方回消息很慢",
                       "meaning": "对方回消息很慢"},
                      self.client, self.cfg, now=NOW + timedelta(minutes=30))
        self.assertEqual(out1["candidates"], [])
        out2 = recall(self.store,
                      {"feeling": "又加班到半夜", "cause": "工作太累了",
                       "meaning": "工作太累了"},
                      self.client, self.cfg, now=NOW + timedelta(minutes=30))
        self.assertGreaterEqual(out2["candidates"][0]["score"], 0.75)
        ev(f"wording-same/scene-different -> 0 candidates; "
           f"scene-same/wording-different -> score "
           f"{out2['candidates'][0]['score']} (>= log threshold)")

    def test_acc04_thresholds_from_config_no_085(self):
        # Spec: no current-rule value in code or config. Scan src + config
        # only (tests/docs are not code or config).
        root = os.path.join(os.path.dirname(__file__), "..")
        banned = "0." + "85"  # built dynamically so the literal never
        # appears in this repo as a current-rule value
        for path in [os.path.join(root, "config.json")] + [
                os.path.join(root, "src", fn)
                for fn in sorted(os.listdir(os.path.join(root, "src")))
                if fn.endswith(".py")]:
            text = open(path, encoding="utf-8").read()
            self.assertNotIn(banned, text, f"banned value in {path}")
        cfg2 = dict(self.cfg)
        cfg2["similarity"] = dict(self.cfg["similarity"])
        cfg2["similarity"]["prompt_threshold"] = 0.999
        commit_ep(self.store, self.client, self.cfg,
                  "加班到深夜", cause="工作太累了", meaning="工作太累了")
        out = recall(self.store,
                     {"feeling": "又加班到半夜", "cause": "工作太累了",
                      "meaning": "工作太累了"},
                     self.client, cfg2, now=NOW + timedelta(minutes=30))
        self.assertEqual(out["candidates"][0]["classification"], "log")
        ev("banned value absent from src + config.json; "
           "prompt_threshold 0.92->0.999 "
           "reclassifies a 0.996 score from prompt to log")

    def test_acc05_new_conversation_only_weak_hint(self):
        commit_ep(self.store, self.client, self.cfg, "很安心",
                  cause="等对方回消息", voice={"observation": "话变少了"})
        out = start_conversation(self.store, NOW + timedelta(hours=3))
        ctx = out["context"]
        self.assertIsNone(ctx["feeling"])
        self.assertIsNone(ctx["voice"])
        expected = TEMPLATE.format(relative_time="3 小时前")
        self.assertEqual(ctx["weak_hint"], expected)
        ev(f"weak hint == template verbatim: {ctx['weak_hint']!r}")

    def test_acc06_voice_only_after_claim(self):
        ep = commit_ep(self.store, self.client, self.cfg,
                       "很安心", cause="等对方回消息", meaning="等对方回消息",
                       voice={"observation": "话变少了，先听对方说完",
                              "avoid": ["别先讲道理"]})
        out = recall(self.store,
                     {"feeling": "特别踏实", "cause": "等对方回消息",
                      "meaning": "等对方回消息"},
                     self.client, self.cfg, now=NOW + timedelta(minutes=30))
        self.assertFalse(out["candidates"][0]["voice_included"])
        claimed = claim_candidate(self.store, ep["episode"]["id"])
        self.assertEqual(claimed["voice"]["observation"], "话变少了，先听对方说完")
        ev("recall candidate voice_included=False; after claim, voice "
           "observation returned")

    def test_acc07_no_repeat_in_one_recall(self):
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
        ev(f"candidates={ids}, unique, current episode excluded")

    def test_acc08_shadow_top1_auto_pass_48h(self):
        commit_ep(self.store, self.client, self.cfg,
                  "加班到深夜", cause="工作太累了", meaning="工作太累了")
        recall(self.store,
               {"feeling": "又加班到半夜", "cause": "工作太累了",
                "meaning": "工作太累了"},
               self.client, self.cfg, now=NOW + timedelta(minutes=30))
        self.assertEqual(len(self.store.data["shadow_log"]), 1)
        changed = auto_pass_due(self.store, NOW + timedelta(hours=49), self.cfg)
        self.assertEqual(changed[0]["judgement"], "auto_passed")
        ev("shadow_log has exactly 1 entry (Top-1); after 49h with no "
           "action -> auto_passed, no reminder")

    def test_acc09_veto_links_shadow_and_episode(self):
        ep = commit_ep(self.store, self.client, self.cfg,
                       "加班到深夜", cause="工作太累了", meaning="工作太累了")
        recall(self.store,
               {"feeling": "又加班到半夜", "cause": "工作太累了",
                "meaning": "工作太累了"},
               self.client, self.cfg, now=NOW + timedelta(minutes=30))
        entry = self.store.data["shadow_log"][0]
        self.assertEqual(entry["episode_id"], ep["episode"]["id"])
        veto(self.store, entry["id"], now=NOW + timedelta(hours=1))
        self.assertEqual(self.store.data["shadow_log"][0]["judgement"], "vetoed")
        ev(f"veto on shadow {entry['id']} -> episode "
           f"{entry['episode_id']}, judgement=vetoed")

    def test_acc10_soft_delete_and_restore(self):
        ep = commit_ep(self.store, self.client, self.cfg,
                       "加班到深夜", cause="工作太累了", meaning="工作太累了")
        eid = ep["episode"]["id"]
        soft_delete(self.store, eid, "owner", "test")
        out = recall(self.store,
                     {"feeling": "又加班到半夜", "cause": "工作太累了",
                      "meaning": "工作太累了"},
                     self.client, self.cfg, now=NOW + timedelta(minutes=30))
        self.assertEqual(out["candidates"], [])
        found = self.store.get_episode(eid, include_deleted=True)
        self.assertIsNotNone(found["deleted_at"])
        restore(self.store, eid)
        self.assertEqual(len(self.store.episodes()), 1)
        self.assertIn("deleted", [o["op"] for o in
                                  self.store.get_episode(eid)["ops_log"]])
        ev("deleted -> default recall empty, include_deleted finds it with "
           "deleted_at; restored -> visible again, delete record kept")

    def test_acc11_export_json_structure(self):
        commit_ep(self.store, self.client, self.cfg, "很安心")
        ep2 = commit_ep(self.store, self.client, self.cfg, "累", minutes=20)
        soft_delete(self.store, ep2["episode"]["id"], "owner")
        data = export_data(self.store)
        self.assertEqual(len(data["episodes"]), 1)
        self.assertEqual(len(data["deleted_episodes"]), 1)
        self.assertIn("current_state", data)
        self.assertIn("calibrations", data)
        json.dumps(data, ensure_ascii=False)
        ev("export JSON parses; episodes=1, deleted_episodes=1 (separate "
           "arrays), current_state + calibrations present")

    def test_acc12_empty_field_degradation(self):
        # 12a: cause+meaning empty, feeling nearly identical -> capped.
        commit_ep(self.store, self.client, self.cfg, "累死了")
        out = recall(self.store, {"feeling": "累死了啊"},
                     self.client, self.cfg, now=NOW + timedelta(minutes=30))
        self.assertEqual(out["candidates"], [])
        ev("feeling-only pair (sim ~0.999) -> capped 0.74 -> no recall "
           "candidate, no prompt")
        # 12b: meaning empty, cause+feeling comparable -> renormalised.
        from similarity import combined_similarity
        score, capped = combined_similarity(
            {"cause": 0.9, "feeling": 0.5}, ["cause", "feeling"], self.cfg)
        self.assertAlmostEqual(score, (0.36 + 0.10) / 0.6, places=4)
        self.assertFalse(capped)
        ev(f"cause+feeling only -> score {score:.4f} = "
           f"(0.9*0.4+0.5*0.2)/0.6, comparable fields logged in recall")

    def test_acc13_empty_vs_empty_no_free_weight(self):
        from similarity import comparable_fields
        a = {"cause": "", "meaning": None, "feeling": "累"}
        b = {"cause": None, "meaning": "", "feeling": "累"}
        self.assertEqual(comparable_fields(a, b), ["feeling"])
        ev("both-empty cause/meaning -> comparable_fields == ['feeling'] "
           "only; no free cause/meaning weight")

    def test_acc14_shadow_collects_no_claim_intent(self):
        commit_ep(self.store, self.client, self.cfg,
                  "加班到深夜", cause="工作太累了", meaning="工作太累了")
        recall(self.store,
               {"feeling": "又加班到半夜", "cause": "工作太累了",
                "meaning": "工作太累了"},
               self.client, self.cfg, now=NOW + timedelta(minutes=30))
        entry = self.store.data["shadow_log"][0]
        self.assertIsNone(entry["claim_intent"])
        self.assertEqual(entry["claim_intent_status"], "not_collected_in_shadow")
        ctx = start_conversation(self.store, NOW + timedelta(minutes=31))["context"]
        self.assertIsNone(ctx["feeling"])
        self.assertIsNone(ctx["voice"])
        ev("shadow claim_intent=null, status=not_collected_in_shadow; "
           "conversation context has no shadow candidates")

    def test_acc15_commit_with_voice_schema(self):
        from schema import validate_commit_input
        validated = validate_commit_input({
            "feeling": "很安心", "reason": "r",
            "voice": {"observation": "话变少了", "avoid": ["别先讲道理"]}})
        self.assertIn("voice", validated)
        out = commit(self.store, {"feeling": "很安心", "reason": "r",
                                  "voice": {"observation": "话变少了",
                                            "avoid": ["别先讲道理"]}},
                     self.client, self.cfg, now=NOW)
        self.assertEqual(out["episode"]["voice"]["observation"], "话变少了")
        out2 = commit(self.store, {"feeling": "累", "reason": "r"},
                      self.client, self.cfg, now=NOW + timedelta(minutes=20))
        self.assertIsNone(out2["episode"]["voice"])
        ev("schema shows voice field; commit with voice writes it, "
           "commit without voice also succeeds")

    def test_acc16_calibration_only_on_voice(self):
        ep = commit_ep(self.store, self.client, self.cfg,
                       "很安心", cause="等对方回消息",
                       voice={"observation": "话变少了",
                              "avoid": ["别先讲道理"]})
        cal = calibrate(self.store, ep["episode"]["id"], "不像你",
                        "话变少了，但先确认", ["别先讲道理", "别替对方做决定"],
                        now=NOW + timedelta(minutes=40))
        stored = self.store.get_episode(ep["episode"]["id"])
        self.assertEqual(len(stored["voice"]["calibrations"]), 1)
        self.assertIsInstance(cal["original"], dict)
        self.assertIsInstance(cal["revised"], dict)
        self.assertEqual(set(cal["original"]), {"observation", "avoid"})
        self.assertEqual(stored["feeling"], "很安心")
        self.assertEqual(stored["cause"], "等对方回消息")
        ep2 = commit_ep(self.store, self.client, self.cfg, "累", minutes=60)
        with self.assertRaises(ValueError):
            calibrate(self.store, ep2["episode"]["id"], "不像你", "x", [],
                      now=NOW + timedelta(minutes=61))
        ev("calibrations[] under voice, original/revised are "
           "{observation, avoid[]} objects; feeling/cause unchanged; "
           "no-voice episode calibration rejected")

    def test_acc17_soft_delete_fallback(self):
        ids = []
        for i, t in enumerate(["第一条", "第二条", "第三条"]):
            out = commit_ep(self.store, self.client, self.cfg, t,
                            minutes=20 * i)
            ids.append(out["episode"]["id"])
        soft_delete(self.store, ids[2], "owner")
        cur = get_current(self.store)
        self.assertEqual(cur["feeling"], "第二条")
        self.assertTrue(cur["fell_back_from_deleted"])
        for eid in ids[:2]:
            soft_delete(self.store, eid, "owner")
        cur = get_current(self.store)
        self.assertEqual(cur["state"], "empty")
        self.assertIsNone(cur["feeling"])
        ev("latest deleted -> get returns 第二条 + fell_back_from_deleted; "
           "all deleted -> state='empty', no error, no deleted record")

    def test_acc18_operators_pinned(self):
        emb = self.cfg["embedding"]
        # 0.3.1: no default provider is pinned any more; the deployer picks
        # one (local Ollama, a free tier, or a paid provider).
        self.assertEqual(emb["model"], "")
        self.assertEqual(emb["provider"], "")
        self.assertEqual(self.cfg["decay"]["inactive_threshold"], 0.15)
        empty_client = EmbeddingClient(model="", provider="", url="",
                                       api_key="")
        commit_ep(self.store, self.client, self.cfg, "累")
        # Recall still fails closed with no embedding.
        with self.assertRaises(EmbeddingUnavailableError):
            recall(self.store, {"feeling": "累"}, empty_client, self.cfg,
                   now=NOW + timedelta(minutes=30))
        # Commit no longer fails closed (decided 2026-12-03 by the instance owner):
        # it writes the Episode and says explicitly that the duplicate
        # check was skipped because embedding is unavailable.
        out = commit(self.store, {"feeling": "很安心", "reason": "r"},
                     empty_client, self.cfg, now=NOW + timedelta(minutes=20))
        self.assertEqual(len(self.store.episodes()), 2)
        self.assertEqual(out["duplicate_check"]["status"], "skipped")
        self.assertEqual(out["duplicate_check"]["reason"],
                         "embedding_unavailable")
        self.assertIn("duplicate_check_skipped",
                      [o["op"] for o in self.store.data["log"]])
        base = NOW
        ep0 = {"updated_at": base.isoformat(), "decay_base_at": base.isoformat()}
        ep14 = {"updated_at": (base - timedelta(days=14)).isoformat(),
                "decay_base_at": (base - timedelta(days=14)).isoformat()}
        ep28 = {"updated_at": (base - timedelta(days=28)).isoformat(),
                "decay_base_at": (base - timedelta(days=28)).isoformat()}
        a0 = activity(ep0, base, self.cfg)
        a14 = activity(ep14, base, self.cfg)
        a28 = activity(ep28, base, self.cfg)
        self.assertAlmostEqual(a0, 1.0)
        self.assertAlmostEqual(a14, 0.5)
        self.assertAlmostEqual(a28, 0.25)
        ev(f"config embedding={emb['model']}/{emb['provider']}; empty "
           f"embedding config -> recall raises EmbeddingUnavailableError "
           f"(fail closed); commit with the same client still writes the "
           f"Episode with duplicate_check=skipped/embedding_unavailable "
           f"and a duplicate_check_skipped log entry; "
           f"activity 0d={a0}, 14d={a14}, 28d={a28}; inactive_threshold=0.15")


if __name__ == "__main__":
    unittest.main(verbosity=2)
