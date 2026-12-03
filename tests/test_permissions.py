"""Permission matrix: every tool x {owner, ai} (Radius 0.4.0).

The owner key may call all 16 tools. The AI key may only call the
AI tools (auth.AI_TOOLS); an owner-only tool answers JSON-RPC -32003
"forbidden" and has no side effects. tools/list only shows the tools
the caller's role may use.
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from auth import AI_TOOLS, OWNER_ONLY_TOOLS, allowed_tools  # noqa: E402
from helpers import fake_client, load_config  # noqa: E402
from mcp_server import TOOLS, RadiusMCP  # noqa: E402
from store import Store  # noqa: E402

ALL_TOOL_NAMES = {t["name"] for t in TOOLS}


def _call(server, name, args=None, role="owner", allowed=None):
    return server.handle(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
         "params": {"name": name, "arguments": args or {}}},
        role=role, allowed=allowed)


def _code(resp):
    return (resp.get("error") or {}).get("code")


class MatrixTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="radius-perm-")
        self.store = Store(self.dir)
        self.server = RadiusMCP(self.store, fake_client(), load_config())
        # One episode with a voice, so delete / restore / calibrate have
        # something real to act on.
        out = _call(self.server, "radius_commit", {
            "feeling": "calm and clear",
            "reason": "setup",
            "voice": {"observation": "words get shorter",
                      "avoid": ["lecturing"]}})
        self.assertNotIn("error", out, out)
        self.episode_id = json.loads(
            out["result"]["content"][0]["text"])["episode_id"]

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_matrix_covers_all_sixteen_tools(self):
        self.assertEqual(AI_TOOLS | OWNER_ONLY_TOOLS, ALL_TOOL_NAMES)
        self.assertEqual(AI_TOOLS & OWNER_ONLY_TOOLS, set())
        self.assertEqual(len(ALL_TOOL_NAMES), 16)

    def test_owner_is_never_forbidden(self):
        args = {
            "radius_recall": {"feeling": "calm"},
            "radius_reflect": {"decision": "unchanged"},
            "radius_commit": {"feeling": "still calm", "reason": "check"},
            "radius_calibrate_voice": {
                "episode_id": self.episode_id, "feedback": "off",
                "revised_observation": "words get slower"},
            "radius_soft_delete": {"episode_id": self.episode_id},
            "radius_restore": {"episode_id": self.episode_id},
            "radius_shadow_review": {"action": "summary"},
            "radius_diary_write": {"content": "owner note"},
            "radius_diary_recall": {"feeling": "calm"},
            "radius_pending_add": {"text": "say this later"},
            "radius_pending_done": {"pending_id": "missing"},
        }
        for name in sorted(ALL_TOOL_NAMES):
            resp = _call(self.server, name, args.get(name), role="owner")
            self.assertNotEqual(_code(resp), -32003, (name, resp))

    def test_ai_allowed_tools_are_not_forbidden(self):
        args = {
            "radius_recall": {"feeling": "calm"},
            "radius_reflect": {"decision": "unchanged"},
            "radius_commit": {"feeling": "still calm", "reason": "check"},
            "radius_soft_delete": {"episode_id": self.episode_id},
            "radius_diary_recall": {"feeling": "calm"},
            "radius_pending_add": {"text": "say this later"},
        }
        for name in sorted(AI_TOOLS):
            resp = _call(self.server, name, args.get(name), role="ai")
            self.assertNotEqual(_code(resp), -32003, (name, resp))

    def test_ai_forbidden_tools(self):
        args = {
            "radius_calibrate_voice": {
                "episode_id": self.episode_id, "feedback": "off",
                "revised_observation": "words get slower"},
            "radius_restore": {"episode_id": self.episode_id},
            "radius_shadow_review": {"action": "summary"},
            "radius_diary_write": {"content": "ai note"},
        }
        for name in sorted(OWNER_ONLY_TOOLS):
            resp = _call(self.server, name, args.get(name), role="ai")
            self.assertEqual(_code(resp), -32003, (name, resp))
            self.assertIn("forbidden", (resp.get("error") or {}).get(
                "message", ""))

    def test_ai_export_is_forbidden_and_has_no_side_effect(self):
        before = sorted(os.listdir(self.dir))
        resp = _call(self.server, "radius_export", {}, role="ai")
        self.assertEqual(_code(resp), -32003)
        self.assertEqual(sorted(os.listdir(self.dir)), before)

    def test_ai_soft_delete_signs_itself_ai(self):
        resp = _call(self.server, "radius_soft_delete",
                     {"episode_id": self.episode_id}, role="ai")
        self.assertNotIn("error", resp, resp)
        text = json.loads(resp["result"]["content"][0]["text"])
        self.assertEqual(text["deleted_by"], "ai")
        ep = self.store.get_episode(self.episode_id,
                                    include_deleted=True)
        self.assertEqual(ep["deleted_by"], "ai")

    def test_ai_cannot_sign_itself_owner(self):
        resp = _call(self.server, "radius_soft_delete",
                     {"episode_id": self.episode_id,
                      "deleted_by": "owner"}, role="ai")
        self.assertNotIn("error", resp, resp)
        text = json.loads(resp["result"]["content"][0]["text"])
        self.assertEqual(text["deleted_by"], "ai")

    def test_tools_list_is_filtered_by_role(self):
        def names(role, allowed=None):
            resp = self.server.handle(
                {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                role=role, allowed=allowed)
            return {t["name"] for t in resp["result"]["tools"]}
        self.assertEqual(names("owner"), ALL_TOOL_NAMES)
        self.assertEqual(names("ai"), AI_TOOLS)
        self.assertEqual(
            names("ai", allowed_tools("ai", ["radius:read"])),
            {"radius_get", "radius_reflect", "radius_weak_hint"})

    def test_scoped_ai_key_is_limited_to_its_scopes(self):
        allowed = allowed_tools("ai", ["radius:read"])
        resp = _call(self.server, "radius_commit",
                     {"feeling": "x", "reason": "y"},
                     role="ai", allowed=allowed)
        self.assertEqual(_code(resp), -32003)
        resp = _call(self.server, "radius_get", {}, role="ai",
                     allowed=allowed)
        self.assertNotIn("error", resp, resp)


if __name__ == "__main__":
    unittest.main()
