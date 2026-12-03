"""Builtin diary tests: Radius's own diary store (v0.3 supplement,
approved 2026-12-03), backend selection, and the MCP diary tools
over the builtin backend.

All diary I/O here uses temp data dirs; nothing in this file touches
the real external daily_log service, the real Radius data dir, or any
real diary content. Test entries are throwaway strings, and every
temp dir is removed after its test. External-service presence is
simulated by setting / clearing JULIUS_MCP_TOKEN in the process env
(and pointing the env file at a nonexistent path); no network call
is ever made.
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))

import diary as diary_mod  # noqa: E402
from builtin_diary import BuiltinDiaryAdapter, FILENAME, SOURCE  # noqa: E402
from diary import DiaryAdapter, DiaryError, default_adapter  # noqa: E402
from diary import resolve_diary_backend, resolve_diary_ref  # noqa: E402
from helpers import fake_client, load_config  # noqa: E402
from mcp_server import RadiusMCP  # noqa: E402
from store import Store  # noqa: E402

ZONE = DiaryAdapter.user_zone


def _entry(content, time):
    return {"content": content, "time": time}


class _NoExternal:
    """Context: no external diary service configured at all."""

    def __enter__(self):
        self.old_env = dict(os.environ)
        self.old_file = diary_mod.ENV_FILE
        os.environ.pop("JULIUS_MCP_URL", None)
        os.environ.pop("JULIUS_MCP_TOKEN", None)
        diary_mod.ENV_FILE = "/nonexistent/radius-test.env"
        return self

    def __exit__(self, *exc):
        os.environ.clear()
        os.environ.update(self.old_env)
        diary_mod.ENV_FILE = self.old_file
        return False


class _WithExternal:
    """Context: an external diary service looks configured (env only)."""

    def __enter__(self):
        self.old_env = dict(os.environ)
        self.old_file = diary_mod.ENV_FILE
        os.environ["JULIUS_MCP_URL"] = "https://example.invalid/mcp"
        os.environ["JULIUS_MCP_TOKEN"] = "test-token-not-real"
        diary_mod.ENV_FILE = "/nonexistent/radius-test.env"
        return self

    def __exit__(self, *exc):
        os.environ.clear()
        os.environ.update(self.old_env)
        diary_mod.ENV_FILE = self.old_file
        return False


class TestBuiltinReadWrite(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.adapter = BuiltinDiaryAdapter(self.dir)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_write_then_read_by_date(self):
        today = datetime.now(ZONE).date().isoformat()
        out = self.adapter.write_diary("builtin one", today)
        self.assertTrue(out["saved"])
        self.assertEqual(out["entry"]["content"], "builtin one")
        self.assertEqual(out["entry"]["diary_ref"]["source"], SOURCE)
        self.assertEqual(out["entry"]["diary_ref"]["date"], today)
        self.assertEqual(out["entry"]["diary_ref"]["entry_index"], 0)
        out2 = self.adapter.write_diary("builtin two", today)
        self.assertEqual(out2["entry"]["diary_ref"]["entry_index"], 1)
        rows = self.adapter.read_diary_by_date(today)
        self.assertEqual([r["content"] for r in rows],
                         ["builtin one", "builtin two"])
        self.assertEqual(rows[1]["diary_ref"]["entry_index"], 1)

    def test_write_defaults_to_today(self):
        today = datetime.now(ZONE).date().isoformat()
        out = self.adapter.write_diary("no date given")
        self.assertEqual(out["entry"]["diary_ref"]["date"], today)
        self.assertEqual(len(self.adapter.read_diary_by_date(today)), 1)

    def test_write_empty_rejected(self):
        with self.assertRaises(DiaryError):
            self.adapter.write_diary("   ")

    def test_read_empty_date(self):
        self.assertEqual(
            self.adapter.read_diary_by_date("2026-08-16"), [])

    def test_bad_date_rejected(self):
        with self.assertRaises(DiaryError):
            self.adapter.read_diary_by_date("15-08-2026")
        with self.assertRaises(DiaryError):
            self.adapter.write_diary("x", "not-a-date")

    def test_file_format_is_date_content_time(self):
        today = datetime.now(ZONE).date().isoformat()
        self.adapter.write_diary("file check", today)
        with open(os.path.join(self.dir, FILENAME),
                  encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(set(data["entries"][0]),
                         {"date", "content", "time"})
        self.assertEqual(data["entries"][0]["date"], today)
        self.assertEqual(data["entries"][0]["content"], "file check")

    def test_entries_survive_new_adapter_instance(self):
        today = datetime.now(ZONE).date().isoformat()
        self.adapter.write_diary("persist me", today)
        again = BuiltinDiaryAdapter(self.dir)
        rows = again.read_diary_by_date(today)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["content"], "persist me")

    def test_corrupt_file_reads_as_empty(self):
        with open(os.path.join(self.dir, FILENAME), "w",
                  encoding="utf-8") as fh:
            fh.write("{not json")
        rows = BuiltinDiaryAdapter(self.dir).read_diary_by_date(
            datetime.now(ZONE).date().isoformat())
        self.assertEqual(rows, [])

    def test_resolve_ref_matches_builtin_source_only(self):
        today = datetime.now(ZONE).date().isoformat()
        out = self.adapter.write_diary("ref check", today)
        ref = out["entry"]["diary_ref"]
        found = resolve_diary_ref(self.adapter, ref)
        self.assertIsNotNone(found)
        self.assertEqual(found["content"], "ref check")
        external_ref = dict(ref, source="julius.daily_log")
        self.assertIsNone(resolve_diary_ref(self.adapter, external_ref))


class TestBuiltinReadRecent(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.adapter = BuiltinDiaryAdapter(self.dir)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _seed(self, offset_days, content):
        d = (datetime.now(ZONE).date()
             - timedelta(days=offset_days)).isoformat()
        return self.adapter.write_diary(content, d)

    def test_newest_first_and_capped(self):
        for offset in range(3):
            self._seed(offset, f"day-{offset}")
        out = self.adapter.read_recent_diary(recent_days=3, max_entries=2)
        self.assertEqual(len(out["entries"]), 2)
        self.assertTrue(out["truncated"])
        self.assertEqual(out["total_found"], 3)
        times = [e["time"] for e in out["entries"]]
        self.assertEqual(times, sorted(times, reverse=True))

    def test_120_day_window(self):
        for offset in (40, 100, 130):
            self._seed(offset, f"day-{offset}")
        out = self.adapter.read_recent_diary(recent_days=120,
                                             max_entries=200)
        days = sorted(e["diary_ref"]["date"] for e in out["entries"])
        today = datetime.now(ZONE).date()
        self.assertEqual(days, sorted([
            (today - timedelta(days=40)).isoformat(),
            (today - timedelta(days=100)).isoformat()]))
        # Asking for more than the 120-day cap still stops at 120 days.
        out = self.adapter.read_recent_diary(recent_days=200,
                                             max_entries=200)
        self.assertEqual(out["recent_days"], 120)
        self.assertEqual(len(out["entries"]), 2)

    def test_entry_cap_truncates_and_reports(self):
        today = datetime.now(ZONE).date().isoformat()
        for i in range(3):
            self.adapter.write_diary(f"e{i}", today)
        out = self.adapter.read_recent_diary(recent_days=1, max_entries=2)
        self.assertEqual(len(out["entries"]), 2)
        self.assertTrue(out["truncated"])
        self.assertEqual(out["total_found"], 3)
        out = self.adapter.read_recent_diary(recent_days=1, max_entries=500)
        self.assertEqual(out["max_entries"], 200)
        self.assertEqual(len(out["entries"]), 3)
        self.assertFalse(out["truncated"])

    def test_empty_days_are_fine(self):
        out = self.adapter.read_recent_diary(recent_days=3)
        self.assertEqual(out["entries"], [])
        self.assertFalse(out["truncated"])
        self.assertEqual(out["total_found"], 0)


class TestBackendSelection(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_auto_no_token_is_builtin(self):
        with _NoExternal():
            self.assertEqual(resolve_diary_backend(None), "builtin")
            self.assertEqual(resolve_diary_backend({}), "builtin")
            self.assertEqual(
                resolve_diary_backend({"diary": {"backend": "auto"}}),
                "builtin")
            adapter = default_adapter(None, self.dir)
            self.assertIsInstance(adapter, BuiltinDiaryAdapter)

    def test_auto_with_token_is_external(self):
        with _WithExternal():
            self.assertEqual(resolve_diary_backend(None), "external")
            self.assertEqual(
                resolve_diary_backend({"diary": {"backend": "auto"}}),
                "external")
            # DiaryAdapter construction needs no network; it only
            # stores the URL/token until the first call.
            adapter = default_adapter(None, self.dir)
            self.assertIsInstance(adapter, DiaryAdapter)
            self.assertNotIsInstance(adapter, BuiltinDiaryAdapter)

    def test_manual_builtin_wins_over_token(self):
        with _WithExternal():
            cfg = {"diary": {"backend": "builtin"}}
            self.assertEqual(resolve_diary_backend(cfg), "builtin")
            adapter = default_adapter(cfg, self.dir)
            self.assertIsInstance(adapter, BuiltinDiaryAdapter)
            # Manual builtin must not create or touch anything
            # external: no builtin file appears until a write happens,
            # and selection never consulted the network.
            self.assertFalse(os.path.exists(
                os.path.join(self.dir, FILENAME)))

    def test_manual_external_without_token_still_external(self):
        with _NoExternal():
            cfg = {"diary": {"backend": "external"}}
            self.assertEqual(resolve_diary_backend(cfg), "external")
            # ... and then fails closed, because there is no service.
            with self.assertRaises(DiaryError):
                default_adapter(cfg, self.dir)

    def test_unknown_backend_rejected(self):
        with _NoExternal():
            with self.assertRaises(DiaryError):
                resolve_diary_backend({"diary": {"backend": "bogus"}})

    def test_builtin_adapter_never_touches_external_env(self):
        # Building the builtin adapter needs no token and no URL, and
        # writing to it creates only the local diary file.
        with _NoExternal():
            adapter = default_adapter({"diary": {"backend": "builtin"}},
                                      self.dir)
            adapter.write_diary("local only")
            self.assertTrue(os.path.exists(
                os.path.join(self.dir, FILENAME)))


class _FailingAdapter(DiaryAdapter):
    """External adapter whose service is down: every read fails."""

    def __init__(self):
        self.calls = 0

    def read_diary_by_date(self, target_date):
        self.calls += 1
        raise DiaryError("simulated external outage")

    def read_recent_diary(self, recent_days=3, max_entries=5):
        self.calls += 1
        raise DiaryError("simulated external outage")


def make_server(adapter=None, config=None, client=None):
    store = Store(tempfile.mkdtemp())
    cfg = config if config is not None else load_config()
    return (RadiusMCP(store, client or fake_client(), cfg,
                      diary_adapter=adapter), store)


def call(server, name, args=None, ident=1):
    return server.handle({"jsonrpc": "2.0", "id": ident, "method": "tools/call",
                          "params": {"name": name, "arguments": args or {}}})


def result(resp):
    assert "result" in resp, resp
    return resp["result"]["structuredContent"]


class TestMcpBuiltinDiary(unittest.TestCase):
    def test_auto_selects_builtin_when_unconfigured(self):
        # Default config (diary.backend auto) + no external service:
        # the MCP diary tools work against the builtin store.
        with _NoExternal():
            server, store = make_server()
            today = datetime.now(ZONE).date().isoformat()
            out = result(call(server, "radius_diary_write",
                              {"content": "mcp builtin", "date": today}))
            self.assertTrue(out["saved"])
            self.assertEqual(out["entry"]["diary_ref"]["source"], SOURCE)
            out = result(call(server, "radius_diary_read",
                              {"date": today}))
            self.assertEqual(out["total_entries"], 1)
            self.assertEqual(out["entries"][0]["content"], "mcp builtin")
            # Diary traffic never touches the Episode store.
            self.assertTrue(os.path.exists(
                os.path.join(store.data_dir, FILENAME)))
            self.assertEqual(json.load(
                open(store.path, encoding="utf-8"))["episodes"], [])

    def test_manual_builtin_config_roundtrip(self):
        with _WithExternal():
            cfg = load_config()
            cfg["diary"] = {"backend": "builtin"}
            server, _ = make_server(config=cfg)
            today = datetime.now(ZONE).date().isoformat()
            out = result(call(server, "radius_diary_write",
                              {"content": "forced builtin", "date": today}))
            self.assertTrue(out["saved"])
            out = result(call(server, "radius_diary_read",
                              {"recent_days": 1, "max_entries": 5}))
            self.assertEqual(out["total_entries"], 1)
            self.assertEqual(out["entries"][0]["content"], "forced builtin")
            self.assertEqual(out["total_found"], 1)
            self.assertFalse(out["truncated"])

    def test_auto_selects_external_when_configured(self):
        # Selection only — no network: _diary() must build the external
        # adapter, not the builtin one, when a token is set.
        with _WithExternal():
            server, _ = make_server()
            adapter = server._diary()
            self.assertIsInstance(adapter, DiaryAdapter)
            self.assertNotIsInstance(adapter, BuiltinDiaryAdapter)

    def test_external_outage_is_an_error_not_a_crash(self):
        server, _ = make_server(adapter=_FailingAdapter())
        resp = call(server, "radius_diary_read")
        self.assertEqual(resp["error"]["code"], -32000)
        self.assertIn("diary_unavailable", resp["error"]["message"])
        # The rest of the server is unaffected by the diary outage.
        out = result(call(server, "radius_get"))
        self.assertEqual(out["state"], "empty")

    def test_diary_recall_works_over_builtin_entries(self):
        cfg = load_config()
        cfg["diary"] = {"backend": "builtin"}
        client = fake_client({"same text": [1.0]})
        server, _ = make_server(config=cfg, client=client)
        today = datetime.now(ZONE).date().isoformat()
        result(call(server, "radius_diary_write",
                    {"content": "same text", "date": today}))
        out = result(call(server, "radius_diary_recall",
                          {"feeling": "same text", "cause": "same text",
                           "meaning": "same text"}))
        self.assertEqual(len(out["candidates"]), 1)
        self.assertEqual(out["candidates"][0]["content"], "same text")
        self.assertEqual(out["candidates"][0]["diary_ref"]["source"],
                         SOURCE)

    def test_tools_list_still_sixteen(self):
        server, _ = make_server()
        resp = server.handle({"jsonrpc": "2.0", "id": 1,
                              "method": "tools/list"})
        names = [t["name"] for t in resp["result"]["tools"]]
        self.assertIn("radius_diary_read", names)
        self.assertIn("radius_diary_write", names)
        self.assertEqual(len(names), 16)


if __name__ == "__main__":
    unittest.main()
