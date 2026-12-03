"""Diary tests: external daily_log pass-through parsing, date logic and
the two MCP diary tools.

All diary I/O here uses a stubbed adapter (call() returns canned data);
nothing in this file touches the real daily_log service, and the write
path is verified only against the stub. No diary content is written
anywhere real.
"""

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))

import diary as diary_mod  # noqa: E402
from diary import DiaryAdapter, DiaryError  # noqa: E402
from helpers import fake_client, load_config  # noqa: E402
from mcp_server import RadiusMCP  # noqa: E402
from store import Store  # noqa: E402

ZONE = DiaryAdapter.user_zone


def _entry(content, time):
    return {"content": content, "time": time}


class StubAdapter(DiaryAdapter):
    """DiaryAdapter with the network call replaced by canned data."""

    def __init__(self, by_date=None, on_write=None):
        # Bypass __init__ (no URL needed for a stub).
        self.by_date = by_date or {}
        self.on_write = on_write
        self.calls = []

    def call(self, name, arguments):
        self.calls.append((name, arguments))
        action = arguments.get("action")
        if action == "read":
            return list(self.by_date.get(arguments.get("date"), []))
        if action == "write":
            if self.on_write:
                return self.on_write(arguments)
            return {"ok": True}
        raise DiaryError(f"unexpected action {action!r}")


def make_server(adapter):
    store = Store(tempfile.mkdtemp())
    return RadiusMCP(store, fake_client(), load_config(),
                     diary_adapter=adapter), store


def call(server, name, args=None, ident=1):
    return server.handle({"jsonrpc": "2.0", "id": ident, "method": "tools/call",
                          "params": {"name": name, "arguments": args or {}}})


def result(resp):
    assert "result" in resp, resp
    return resp["result"]["structuredContent"]


class TestParseRead(unittest.TestCase):
    def test_no_records_message(self):
        self.assertEqual(DiaryAdapter._parse_read("没有日志记录"), [])

    def test_json_string(self):
        raw = json.dumps([_entry("a", "2026-08-01T01:00:00Z")])
        self.assertEqual(DiaryAdapter._parse_read(raw),
                         [_entry("a", "2026-08-01T01:00:00Z")])

    def test_list_and_dict_content(self):
        entries = [_entry("a", "2026-08-01T01:00:00Z")]
        self.assertEqual(DiaryAdapter._parse_read(entries), entries)
        self.assertEqual(DiaryAdapter._parse_read({"content": entries}),
                         entries)

    def test_garbage_and_bad_rows(self):
        self.assertEqual(DiaryAdapter._parse_read("not json at all"), [])
        self.assertEqual(DiaryAdapter._parse_read(42), [])
        mixed = [_entry("ok", "2026-08-01T01:00:00Z"),
                 {"content": 1, "time": "x"},
                 {"content": "no time"}]
        self.assertEqual(DiaryAdapter._parse_read(mixed),
                         [_entry("ok", "2026-08-01T01:00:00Z")])


class TestReadByDate(unittest.TestCase):
    def test_diary_ref_attached(self):
        stub = StubAdapter({"2026-08-15": [
            _entry("first", "2026-08-15T01:00:00Z"),
            _entry("second", "2026-08-15T02:00:00Z")]})
        out = stub.read_diary_by_date("2026-08-15")
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0]["diary_ref"],
                         {"source": "julius.daily_log", "date": "2026-08-15",
                          "time": "2026-08-15T01:00:00Z", "entry_index": 0})
        self.assertEqual(out[1]["diary_ref"]["entry_index"], 1)

    def test_bad_date_rejected(self):
        stub = StubAdapter()
        with self.assertRaises(DiaryError):
            stub.read_diary_by_date("15-08-2026")

    def test_old_date_readable(self):
        # July / August diaries must be readable by explicit date.
        stub = StubAdapter({"2026-07-20": [
            _entry("old", "2026-07-20T03:00:00Z")]})
        out = stub.read_diary_by_date("2026-07-20")
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["content"], "old")


class TestReadRecent(unittest.TestCase):
    def test_newest_first_and_capped(self):
        today = datetime.now(ZONE).date()
        by_date = {}
        for offset in range(3):
            d = (today - timedelta(days=offset)).isoformat()
            by_date[d] = [_entry(f"day-{offset}",
                                 f"{d}T0{offset}:00:00Z")]
        stub = StubAdapter(by_date)
        out = stub.read_recent_diary(recent_days=3, max_entries=2)
        self.assertEqual(len(out["entries"]), 2)
        self.assertTrue(out["truncated"])
        self.assertEqual(out["total_found"], 3)
        times = [e["time"] for e in out["entries"]]
        self.assertEqual(times, sorted(times, reverse=True))

    def test_empty_days_are_fine(self):
        stub = StubAdapter({})
        out = stub.read_recent_diary(recent_days=3)
        self.assertEqual(out["entries"], [])
        self.assertFalse(out["truncated"])
        self.assertEqual(out["total_found"], 0)

    def test_days_beyond_old_31_day_cap(self):
        # Sept+ entries sit 40-100 days back; the old 31-day cap cut them.
        today = datetime.now(ZONE).date()
        by_date = {}
        for offset in (40, 100, 130):
            d = (today - timedelta(days=offset)).isoformat()
            by_date[d] = [_entry(f"day-{offset}", f"{d}T01:00:00Z")]
        stub = StubAdapter(by_date)
        out = stub.read_recent_diary(recent_days=120, max_entries=200)
        days = sorted(e["diary_ref"]["date"] for e in out["entries"])
        self.assertEqual(days, sorted([
            (today - timedelta(days=40)).isoformat(),
            (today - timedelta(days=100)).isoformat()]))
        # Asking for more than the 120-day cap still stops at 120 days.
        out = stub.read_recent_diary(recent_days=200, max_entries=200)
        self.assertEqual(out["recent_days"], 120)
        self.assertEqual(len(out["entries"]), 2)

    def test_entry_cap_truncates_and_reports(self):
        today = datetime.now(ZONE).date().isoformat()
        stub = StubAdapter({today: [
            _entry(f"e{i}", f"{today}T0{i}:00:00Z") for i in range(3)]})
        out = stub.read_recent_diary(recent_days=1, max_entries=2)
        self.assertEqual(len(out["entries"]), 2)
        self.assertTrue(out["truncated"])
        self.assertEqual(out["total_found"], 3)
        # Asking for more than the 200-entry cap clamps, no truncation.
        out = stub.read_recent_diary(recent_days=1, max_entries=500)
        self.assertEqual(out["max_entries"], 200)
        self.assertEqual(len(out["entries"]), 3)
        self.assertFalse(out["truncated"])


class TestWriteDiary(unittest.TestCase):
    def _stub_with_write(self, content, date):
        state = {"entries": []}

        def on_write(args):
            state["entries"].append(
                _entry(content, (datetime.now(timezone.utc) + timedelta(seconds=2))
                       .strftime("%Y-%m-%dT%H:%M:%SZ")))
            return {"ok": True}

        stub = StubAdapter({date: list(state["entries"])}, on_write=on_write)
        # read_diary_by_date must see the write: point it at live state.
        stub.by_date = {date: state["entries"]}
        return stub

    def test_write_confirmed_by_readback(self):
        date = datetime.now(ZONE).date().isoformat()
        stub = self._stub_with_write("hello", date)
        out = stub.write_diary("hello", date)
        self.assertTrue(out["saved"])
        self.assertEqual(out["entry"]["content"], "hello")
        self.assertEqual(out["entry"]["diary_ref"]["date"], date)

    def test_write_unconfirmed_raises(self):
        # Write claims success but nothing new appears on read-back.
        date = datetime.now(ZONE).date().isoformat()
        stub = StubAdapter({date: []}, on_write=lambda args: {"ok": True})
        with self.assertRaises(DiaryError):
            stub.write_diary("hello", date)

    def test_write_two_candidates_raises(self):
        # Two identical new rows: cannot uniquely confirm which is ours.
        date = datetime.now(ZONE).date().isoformat()
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        state = {"entries": []}

        def on_write(args):
            state["entries"].append(_entry("hello", now))
            state["entries"].append(_entry("hello", now))
            return {"ok": True}

        stub = StubAdapter({date: state["entries"]}, on_write=on_write)
        with self.assertRaises(DiaryError):
            stub.write_diary("hello", date)


class TestAdapterConfig(unittest.TestCase):
    def test_missing_url_raises(self):
        old_env = dict(os.environ)
        old_file = diary_mod.ENV_FILE
        try:
            os.environ.pop("JULIUS_MCP_URL", None)
            os.environ.pop("JULIUS_MCP_TOKEN", None)
            diary_mod.ENV_FILE = "/nonexistent/radius-test.env"
            with self.assertRaises(DiaryError):
                DiaryAdapter()
        finally:
            os.environ.clear()
            os.environ.update(old_env)
            diary_mod.ENV_FILE = old_file


class TestMcpDiaryTools(unittest.TestCase):
    def setUp(self):
        today = datetime.now(ZONE).date()
        self.today = today.isoformat()
        yesterday = (today - timedelta(days=1)).isoformat()
        self.stub = StubAdapter({
            self.today: [_entry("today-one", f"{self.today}T01:00:00Z"),
                         _entry("today-two", f"{self.today}T02:00:00Z")],
            yesterday: [_entry("yday", f"{yesterday}T03:00:00Z")],
            "2026-08-15": [_entry("aug", "2026-08-15T01:00:00Z")],
        })
        self.server, self.store = make_server(self.stub)

    def test_tools_list_has_thirteen(self):
        resp = self.server.handle({"jsonrpc": "2.0", "id": 1,
                                   "method": "tools/list"})
        names = [t["name"] for t in resp["result"]["tools"]]
        self.assertIn("radius_diary_read", names)
        self.assertIn("radius_diary_write", names)
        self.assertEqual(len(names), 16)

    def test_read_defaults_to_most_recent(self):
        # No date, no recent_days: latest days, newest first.
        out = result(call(self.server, "radius_diary_read"))
        self.assertEqual(out["recent_days"], 7)
        self.assertEqual(out["total_entries"], 3)
        times = [e["time"] for e in out["entries"]]
        self.assertEqual(times, sorted(times, reverse=True))
        self.assertEqual(out["entries"][0]["content"], "today-two")

    def test_read_recent_days_explicit(self):
        out = result(call(self.server, "radius_diary_read",
                          {"recent_days": 1, "max_entries": 5}))
        self.assertEqual(out["total_entries"], 2)
        self.assertTrue(all(e["diary_ref"]["date"] == self.today
                            for e in out["entries"]))

    def test_read_reports_truncation(self):
        out = result(call(self.server, "radius_diary_read",
                          {"recent_days": 1, "max_entries": 1}))
        self.assertEqual(out["total_entries"], 1)
        self.assertEqual(out["total_found"], 2)
        self.assertTrue(out["truncated"])
        self.assertEqual(out["max_entries"], 1)

    def test_read_one_date(self):
        out = result(call(self.server, "radius_diary_read",
                          {"date": "2026-08-15"}))
        self.assertEqual(out["date"], "2026-08-15")
        self.assertEqual(out["total_entries"], 1)
        self.assertEqual(out["entries"][0]["content"], "aug")

    def test_read_empty_date(self):
        out = result(call(self.server, "radius_diary_read",
                          {"date": "2026-08-16"}))
        self.assertEqual(out["date"], "2026-08-16")
        self.assertEqual(out["total_entries"], 0)
        self.assertEqual(out["entries"], [])

    def test_read_bad_date_is_diary_error(self):
        resp = call(self.server, "radius_diary_read",
                    {"date": "not-a-date"})
        self.assertEqual(resp["error"]["code"], -32000)
        self.assertIn("diary_unavailable", resp["error"]["message"])

    def test_write_roundtrip_via_stub(self):
        date = self.today
        state = {"entries": []}

        def on_write(args):
            state["entries"].append(
                _entry("new words", (datetime.now(timezone.utc)
                       + timedelta(seconds=2))
                       .strftime("%Y-%m-%dT%H:%M:%SZ")))
            return {"ok": True}

        stub = StubAdapter({date: state["entries"]}, on_write=on_write)
        server, _ = make_server(stub)
        out = result(call(server, "radius_diary_write",
                          {"content": "new words", "date": date}))
        self.assertTrue(out["saved"])
        self.assertEqual(out["entry"]["content"], "new words")

    def test_write_requires_content(self):
        resp = call(self.server, "radius_diary_write",
                    {"content": "   ", "date": self.today})
        self.assertEqual(resp["error"]["code"], -32602)

    def test_write_defaults_to_today(self):
        state = {"entries": []}

        def on_write(args):
            self.assertEqual(args["date"], self.today)
            state["entries"].append(
                _entry("t", (datetime.now(timezone.utc)
                       + timedelta(seconds=2))
                       .strftime("%Y-%m-%dT%H:%M:%SZ")))
            return {"ok": True}

        stub = StubAdapter({self.today: state["entries"]}, on_write=on_write)
        server, _ = make_server(stub)
        out = result(call(server, "radius_diary_write", {"content": "t"}))
        self.assertTrue(out["saved"])

    def test_diary_read_writes_nothing_to_radius_store(self):
        before = open(self.store.path, encoding="utf-8").read()
        result(call(self.server, "radius_diary_read"))
        after = open(self.store.path, encoding="utf-8").read()
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
