"""Diary adapter for Radius: a straight pass-through to an external
daily_log diary service.

The diary does NOT live in Radius. It lives in the external daily_log
service (tool ``daily_log``, action=read/write, partitioned by calendar
date in Asia/Shanghai, each entry {content, time}). Radius only calls
it; it stores no diary entries and no margin notes of its own.

Read pattern (read-only source): initialize to get a session,
tools/call, SSE-or-JSON response parsing, read by date, write
confirmed by reading back exactly one new record.

URL and token come from the server environment only (JULIUS_MCP_URL /
JULIUS_MCP_TOKEN, process env first, then the file named by
RADIUS_ENV_FILE, default /etc/radius.env, the same file the embedding
module reads). They are never written to a file, never logged, and
never appear in config.json.

Backend selection (added 2026-12-03, v0.3 supplement approved by the
instance owner): this adapter is the *external* backend. When no
external service is configured, Radius falls back to its own builtin
diary (src/builtin_diary.py, data/diary.json) instead of failing — see
resolve_diary_backend / default_adapter below. Which backend is used
is decided once per adapter build from config.json diary.backend
("auto" by default: token set -> external, no token -> builtin).
"builtin" forces the builtin store even when a token is set;
"external" forces the external service. The two backends never
migrate, copy or touch each other's entries.
"""

from __future__ import annotations

import json
import os
import urllib.request
from datetime import date, datetime, timedelta, timezone
from typing import Any

ENV_URL = "JULIUS_MCP_URL"
ENV_TOKEN = "JULIUS_MCP_TOKEN"
# Server-side env file Read server-side only,
# values stay in memory, never logged or written out.
ENV_FILE = os.environ.get("RADIUS_ENV_FILE", "/etc/radius.env")


class DiaryError(RuntimeError):
    """daily_log is not configured or a call failed. Fail closed."""


def _load_env_file(path: str) -> dict:
    values: dict = {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, val = line.partition("=")
                values[key.strip()] = val.strip().strip('"').strip("'")
    except OSError:
        pass
    return values


def _env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if value:
        return value
    return _load_env_file(ENV_FILE).get(name, "").strip()


def _iso(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _valid_date(value: str) -> str:
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise DiaryError(f"bad date {value!r}, expected YYYY-MM-DD") from exc


MAX_RECENT_DAYS = 120
MAX_RECENT_ENTRIES = 200


class DiaryAdapter:
    """Thin client for the external daily_log MCP tool."""

    tool_name = "daily_log"
    diary_ref_source = "julius.daily_log"
    # Asia/Shanghai has a fixed UTC+08:00 offset (no DST). Using an
    # explicit offset keeps the adapter runnable in minimal Python images
    # without the optional system tzdata package.
    user_zone = timezone(timedelta(hours=8))

    def __init__(self, mcp_url: str | None = None, timeout: float = 15):
        self.url = (mcp_url or _env(ENV_URL) or "").strip() or None
        self.timeout = timeout
        self.token = _env(ENV_TOKEN) or None
        if not self.url:
            raise DiaryError("daily_log not configured: JULIUS_MCP_URL missing")

    @staticmethod
    def _event_json(body: bytes) -> dict[str, Any]:
        text = body.decode("utf-8", errors="replace")
        for line in text.splitlines():
            if line.startswith("data:") and line[5:].strip():
                return json.loads(line[5:].strip())
        try:
            return json.loads(text)
        except Exception as exc:
            raise DiaryError("invalid MCP response") from exc

    def _http(self, payload: dict[str, Any], session_id: str | None = None):
        headers = {"Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream"}
        if session_id:
            headers["Mcp-Session-Id"] = session_id
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(
            self.url, data=json.dumps(payload, ensure_ascii=False).encode(),
            method="POST", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.headers, resp.read()
        except Exception as exc:
            raise DiaryError(f"MCP request failed: {exc}") from exc

    def _session(self) -> str:
        headers, body = self._http({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                       "clientInfo": {"name": "radius", "version": "0.3"}}})
        response = self._event_json(body)
        if "error" in response:
            raise DiaryError(str(response["error"].get("message",
                                                      "initialize failed")))
        session = headers.get("mcp-session-id")
        if not session:
            raise DiaryError("MCP initialize did not return a session")
        return session

    def call(self, name: str, arguments: dict[str, Any]) -> Any:
        _, body = self._http(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
             "params": {"name": name, "arguments": arguments}},
            self._session())
        response = self._event_json(body)
        if "error" in response:
            raise DiaryError(str(response["error"].get("message",
                                                      "MCP tool failed")))
        result = response.get("result", {})
        if result.get("isError"):
            raise DiaryError("external daily_log returned an error")
        if result.get("structuredContent") is not None:
            return result["structuredContent"]
        return "\n".join(x.get("text", "") for x in result.get("content", [])
                         if x.get("type") == "text")

    @staticmethod
    def _parse_read(value: Any) -> list[dict[str, str]]:
        if isinstance(value, dict) and isinstance(value.get("content"), list):
            value = value["content"]
        if isinstance(value, str):
            if "没有日志记录" in value:
                return []
            try:
                value = json.loads(value)
            except json.JSONDecodeError:
                return []
        if not isinstance(value, list):
            return []
        return [{"content": x["content"], "time": x["time"]}
                for x in value
                if isinstance(x, dict) and isinstance(x.get("content"), str)
                and isinstance(x.get("time"), str)]

    def read_diary_by_date(self, target_date: str) -> list[dict[str, Any]]:
        target_date = _valid_date(target_date)
        items = self._parse_read(self.call(
            self.tool_name, {"action": "read", "date": target_date}))
        return [{"content": x["content"], "time": x["time"],
                 "diary_ref": {"source": self.diary_ref_source,
                               "date": target_date, "time": x["time"],
                               "entry_index": i}}
                for i, x in enumerate(items)]

    def read_recent_diary(self, recent_days: int = 3,
                          max_entries: int = 5) -> dict[str, Any]:
        """Read the most recent days, newest first.

        Caps: recent_days at most MAX_RECENT_DAYS (120), max_entries at
        most MAX_RECENT_ENTRIES (200). Anything beyond a cap is cut off
        and the result says so: truncated=True and total_found counts
        what was found before the entry cap was applied.
        """
        today = datetime.now(self.user_zone).date()
        recent_days = max(1, min(MAX_RECENT_DAYS, int(recent_days)))
        max_entries = max(1, min(MAX_RECENT_ENTRIES, int(max_entries)))
        entries = []
        for offset in range(recent_days):
            entries.extend(self.read_diary_by_date(
                (today - timedelta(days=offset)).isoformat()))
        entries.sort(key=lambda x: _iso(x["time"]), reverse=True)
        total_found = len(entries)
        return {"entries": entries[:max_entries],
                "recent_days": recent_days,
                "max_entries": max_entries,
                "total_found": total_found,
                "truncated": total_found > max_entries}

    def write_diary(self, content: str,
                    target_date: str | None = None) -> dict[str, Any]:
        # daily_log is partitioned by a calendar date, while its timestamps
        # are UTC. The user-facing diary date is Asia/Shanghai, so never
        # derive the default partition from the server's UTC date.
        target_date = _valid_date(
            target_date or datetime.now(self.user_zone).date().isoformat())
        before = self.read_diary_by_date(target_date)
        started = datetime.now(timezone.utc)
        result = self.call(self.tool_name, {"action": "write",
                                            "date": target_date,
                                            "content": content})
        after = self.read_diary_by_date(target_date)
        old = {(x["time"], x["content"]) for x in before}
        candidates = [x for x in after
                      if (x["time"], x["content"]) not in old
                      and x["content"] == content
                      and _iso(x["time"]) >= started]
        if len(candidates) != 1:
            raise DiaryError("write succeeded but new diary record could "
                             "not be uniquely confirmed")
        return {"saved": True, "entry": candidates[0],
                "server_result": result}

    def recent(self, days=3):
        return self.read_recent_diary(days)


def resolve_diary_ref(adapter: DiaryAdapter,
                      ref: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(ref, dict):
        return None
    expected = getattr(adapter, "diary_ref_source", "julius.daily_log")
    if ref.get("source") != expected:
        return None
    return next((x for x in adapter.read_diary_by_date(str(ref.get("date", "")))
                 if x["time"] == ref.get("time")), None)


def external_configured() -> bool:
    """True when an external daily_log service is configured.

    The token is the signal: JULIUS_MCP_TOKEN set (process env, else
    /etc/radius.env) means somebody wired up the external
    service; unset means there is none and the builtin diary applies.
    The token value itself is never returned, logged or stored.
    """
    return bool(_env(ENV_TOKEN))


def resolve_diary_backend(config: dict | None = None) -> str:
    """Which diary backend radius_diary_read/write use.

    config.json diary.backend: "auto" (default), "external" or
    "builtin". "auto" picks external when an external service is
    configured, builtin otherwise. An explicit "builtin" wins even
    when a token is set; an explicit "external" wins even when none
    is (and then fails closed if the service is not really there).
    Anything else is rejected, never silently reinterpreted.
    """
    backend = None
    if isinstance(config, dict):
        diary_cfg = config.get("diary")
        if isinstance(diary_cfg, dict):
            backend = diary_cfg.get("backend")
    if backend is None or backend == "auto":
        return "external" if external_configured() else "builtin"
    if backend in ("external", "builtin"):
        return backend
    raise DiaryError(
        f"unknown diary.backend {backend!r}, expected 'auto', "
        "'external' or 'builtin'")


def default_adapter(config: dict | None = None,
                    data_dir: str | None = None):
    """Build the production diary adapter from config + server env.

    External backend: the external pass-through (DiaryAdapter). Builtin
    backend: Radius's own data/diary.json (BuiltinDiaryAdapter). The
    builtin store is only ever opened when the builtin backend is
    selected; the external backend never reads or writes it.
    """
    if resolve_diary_backend(config) == "builtin":
        from builtin_diary import BuiltinDiaryAdapter
        if data_dir is None:
            data_dir = os.path.join(
                os.path.dirname(os.path.dirname(
                    os.path.abspath(__file__))), "data")
        return BuiltinDiaryAdapter(data_dir)
    return DiaryAdapter()
