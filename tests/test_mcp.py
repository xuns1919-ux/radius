"""MCP dispatcher tests: initialize / tools/list / tools/call for all ten
Radius tools, error mapping, and the shadow / calibration guardrails.

Uses a temp Store and the fixture embedding client (helpers.fake_client);
no production data, no network.
"""

import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))

from embedding import EmbeddingClient  # noqa: E402
from helpers import fake_client, load_config  # noqa: E402
from mcp_server import RadiusMCP, TOOLS, handle as _default_handle  # noqa: E402
from store import Store  # noqa: E402

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)


def make_server():
    store = Store(tempfile.mkdtemp())
    return RadiusMCP(store, fake_client(), load_config()), store


def call(server, name, args=None, ident=1):
    return server.handle({"jsonrpc": "2.0", "id": ident, "method": "tools/call",
                          "params": {"name": name, "arguments": args or {}}})


def result(resp):
    assert "result" in resp, resp
    return resp["result"]["structuredContent"]


def commit_one(server, feeling="很安心", cause="对方回了消息",
               meaning="被在意着", voice=None, minutes=0):
    args = {"feeling": feeling, "reason": "测试",
            "cause": cause, "meaning": meaning}
    if voice is not None:
        args["voice"] = voice
    resp = call(server, "radius_commit", args)
    return result(resp)


class TestMcpHandshake(unittest.TestCase):
    def setUp(self):
        self.server, self.store = make_server()

    def test_initialize(self):
        resp = self.server.handle({"jsonrpc": "2.0", "id": 1,
                                   "method": "initialize", "params": {}})
        self.assertEqual(resp["result"]["protocolVersion"], "2025-03-26")
        self.assertEqual(resp["result"]["serverInfo"]["name"], "radius")
        self.assertEqual(resp["result"]["serverInfo"]["version"], "0.3")

    def test_notifications_initialized_returns_none(self):
        self.assertIsNone(self.server.handle(
            {"jsonrpc": "2.0", "method": "notifications/initialized"}))

    def test_ping(self):
        resp = self.server.handle({"jsonrpc": "2.0", "id": 7,
                                   "method": "ping"})
        self.assertEqual(resp["result"], {})

    def test_unknown_method(self):
        resp = self.server.handle({"jsonrpc": "2.0", "id": 1,
                                   "method": "resources/list"})
        self.assertEqual(resp["error"]["code"], -32601)

    def test_tools_list_has_four_core_tools(self):
        resp = self.server.handle({"jsonrpc": "2.0", "id": 1,
                                   "method": "tools/list"})
        names = [t["name"] for t in resp["result"]["tools"]]
        for core in ("radius_get", "radius_recall", "radius_reflect",
                     "radius_commit"):
            self.assertIn(core, names)
        self.assertEqual(len(names), 16)

    def test_unknown_tool(self):
        resp = call(self.server, "radius_nope")
        self.assertEqual(resp["error"]["code"], -32602)

    def test_default_handle_is_callable(self):
        # Module-level handle exists and dispatches (production wiring);
        # only check the handshake shape, never production data.
        self.assertTrue(callable(_default_handle))


class TestMcpCoreTools(unittest.TestCase):
    def setUp(self):
        self.server, self.store = make_server()

    def test_get_empty_state(self):
        out = result(call(self.server, "radius_get"))
        self.assertEqual(out["state"], "empty")
        self.assertIsNone(out["feeling"])
        self.assertFalse(out["fell_back_from_deleted"])

    def test_commit_then_get(self):
        out = commit_one(self.server)
        self.assertEqual(out["episode"]["feeling"], "很安心")
        self.assertEqual(out["duplicate_check"]["status"], "checked")
        got = result(call(self.server, "radius_get"))
        self.assertEqual(got["state"], "current")
        self.assertEqual(got["feeling"], "很安心")
        self.assertEqual(got["episode_id"], out["episode_id"])

    def test_commit_float_rejected(self):
        resp = call(self.server, "radius_commit",
                    {"feeling": "累", "pleasure": 0.3, "reason": "x"})
        self.assertEqual(resp["error"]["code"], -32602)
        self.assertEqual(len(self.store.episodes()), 0)

    def test_commit_with_voice(self):
        out = commit_one(self.server, voice={
            "observation": "话变少了，先听对方说完", "avoid": ["别先讲道理"]})
        self.assertEqual(out["episode"]["voice"]["observation"],
                         "话变少了，先听对方说完")

    def test_commit_embedding_unavailable_still_writes(self):
        # Approved 2026-12-03: duplicate check skipped explicitly, commit writes.
        # Needs one prior Episode, otherwise there is nothing to check
        # against and embedding is never called.
        commit_one(self.server)
        empty_client = EmbeddingClient(model="", provider="", url="",
                                       api_key="")
        server = RadiusMCP(self.store, empty_client, load_config())
        out = result(call(server, "radius_commit",
                          {"feeling": "很安心", "cause": "对方回了消息",
                           "meaning": "被在意着", "reason": "b"}))
        self.assertEqual(len(self.store.episodes()), 2)
        self.assertEqual(out["duplicate_check"]["status"], "skipped")
        self.assertEqual(out["duplicate_check"]["reason"],
                         "embedding_unavailable")
        self.assertTrue(any("防重复检查未做" in w for w in out["warnings"]))

    def test_recall_shadow_only(self):
        commit_one(self.server)
        out = result(call(self.server, "radius_recall",
                          {"feeling": "很安心", "cause": "对方回了消息",
                           "meaning": "被在意着"}))
        self.assertTrue(out["candidates"])
        self.assertFalse(out["candidates"][0]["voice_included"])
        self.assertEqual(out["note"], "这是旧感觉，不是你现在的状态")
        self.assertEqual(out["dismiss_option"], "都不适用")
        # Shadow: exactly one Top-1 entry, claim intent never collected.
        self.assertEqual(len(self.store.data["shadow_log"]), 1)
        entry = self.store.data["shadow_log"][0]
        self.assertIsNone(entry["claim_intent"])
        self.assertEqual(entry["claim_intent_status"],
                         "not_collected_in_shadow")
        self.assertEqual(self.store.data["shadow_state"]["recall_count"], 1)

    def test_recall_embedding_unavailable_fails_closed(self):
        commit_one(self.server)
        empty_client = EmbeddingClient(model="", provider="", url="",
                                       api_key="")
        server = RadiusMCP(self.store, empty_client, load_config())
        resp = call(server, "radius_recall", {"feeling": "很安心"})
        self.assertEqual(resp["error"]["code"], -32000)
        self.assertIn("embedding_unavailable", resp["error"]["message"])

    def test_recall_exact_by_episode_id(self):
        out = commit_one(self.server)
        got = result(call(self.server, "radius_recall",
                          {"episode_id": out["episode_id"]}))
        self.assertEqual(len(got["candidates"]), 1)
        self.assertEqual(got["candidates"][0]["episode_id"],
                         out["episode_id"])
        self.assertEqual(got["candidates"][0]["classification"], "exact")

    def test_reflect_is_read_only(self):
        commit_one(self.server)
        before = open(self.store.path, encoding="utf-8").read()
        out = result(call(self.server, "radius_reflect",
                          {"decision": "unchanged", "reason": "还一样"}))
        self.assertEqual(out["decision"], "unchanged")
        self.assertEqual(out["current"]["feeling"], "很安心")
        after = open(self.store.path, encoding="utf-8").read()
        self.assertEqual(before, after)

    def test_reflect_bad_decision(self):
        resp = call(self.server, "radius_reflect", {"decision": "maybe"})
        self.assertEqual(resp["error"]["code"], -32602)


class TestMcpSupportTools(unittest.TestCase):
    def setUp(self):
        self.server, self.store = make_server()

    def test_weak_hint_empty_then_present(self):
        out = result(call(self.server, "radius_weak_hint"))
        self.assertIsNone(out["weak_hint"])
        self.assertFalse(out["has_record"])
        commit_one(self.server)
        out = result(call(self.server, "radius_weak_hint"))
        self.assertTrue(out["weak_hint"].startswith("你上次留下过一条记录"))
        self.assertEqual(out["visible_to"], "ai_only")

    def test_calibrate_voice_requires_voice(self):
        out = commit_one(self.server)  # no voice
        resp = call(self.server, "radius_calibrate_voice",
                    {"episode_id": out["episode_id"], "feedback": "太硬",
                     "revised_observation": "先听对方说完",
                     "revised_avoid": ["别讲道理"]})
        self.assertEqual(resp["error"]["code"], -32602)

    def test_calibrate_voice_only_touches_voice(self):
        out = commit_one(self.server, voice={
            "observation": "话变少了，先听对方说完", "avoid": ["别先讲道理"]})
        cal = result(call(self.server, "radius_calibrate_voice",
                          {"episode_id": out["episode_id"],
                           "feedback": "太硬了", "revised_observation": "先听对方说完",
                           "revised_avoid": ["别先讲道理", "别急着安慰"]}))
        self.assertEqual(cal["claim"], "pending")
        ep = self.store.get_episode(out["episode_id"])
        self.assertEqual(ep["feeling"], "很安心")
        self.assertEqual(ep["cause"], "对方回了消息")
        self.assertEqual(len(ep["voice"]["calibrations"]), 1)

    def test_soft_delete_restore_roundtrip(self):
        first = commit_one(self.server, feeling="第一条")
        second = commit_one(self.server, feeling="第二条")
        out = result(call(self.server, "radius_soft_delete",
                          {"episode_id": second["episode_id"],
                           "reason": "测试删除"}))
        self.assertEqual(out["deleted"], second["episode_id"])
        got = result(call(self.server, "radius_get"))
        self.assertEqual(got["feeling"], "第一条")
        self.assertTrue(got["fell_back_from_deleted"])
        out = result(call(self.server, "radius_restore",
                          {"episode_id": second["episode_id"]}))
        self.assertEqual(out["restored"], second["episode_id"])
        got = result(call(self.server, "radius_get"))
        self.assertEqual(got["feeling"], "第二条")
        self.assertFalse(got["fell_back_from_deleted"])

    def test_export_separates_deleted(self):
        out = commit_one(self.server)
        call(self.server, "radius_soft_delete",
             {"episode_id": out["episode_id"]})
        exp = result(call(self.server, "radius_export"))
        self.assertEqual(exp["episodes"], [])
        self.assertEqual(len(exp["deleted_episodes"]), 1)
        self.assertIn("current_state", exp)

    def test_shadow_review_veto_and_summary(self):
        commit_one(self.server)
        result(call(self.server, "radius_recall",
                    {"feeling": "很安心", "cause": "对方回了消息",
                     "meaning": "被在意着"}))
        shadow_id = self.store.data["shadow_log"][0]["id"]
        # Only 实例拥有者 may judge.
        resp = call(self.server, "radius_shadow_review",
                    {"action": "veto", "shadow_id": shadow_id, "by": "AI"})
        self.assertEqual(resp["error"]["code"], -32602)
        out = result(call(self.server, "radius_shadow_review",
                         {"action": "veto", "shadow_id": shadow_id}))
        self.assertEqual(out["judgement"], "vetoed")
        out = result(call(self.server, "radius_shadow_review",
                         {"action": "summary"}))
        self.assertEqual(out["summary"]["vetoed"], 1)
        self.assertEqual(out["summary"]["veto_rate"], 1.0)

    def test_shadow_review_auto_pass_48h(self):
        commit_one(self.server)
        result(call(self.server, "radius_recall",
                    {"feeling": "很安心", "cause": "对方回了消息",
                     "meaning": "被在意着"}))
        # Backdate the shadow entry 49h; summary must auto-pass it.
        entry = self.store.data["shadow_log"][0]
        created = datetime.fromisoformat(entry["created_at"])
        entry["created_at"] = (created - timedelta(hours=49)).isoformat()
        self.store.save()
        out = result(call(self.server, "radius_shadow_review",
                         {"action": "summary"}))
        self.assertEqual(out["auto_passed_now"], 1)
        self.assertEqual(self.store.data["shadow_log"][0]["judgement"],
                         "auto_passed")

    def test_shadow_confirm_end_refused_until_ready(self):
        resp = call(self.server, "radius_shadow_review",
                    {"action": "confirm_end"})
        self.assertEqual(resp["error"]["code"], -32602)


if __name__ == "__main__":
    unittest.main()
