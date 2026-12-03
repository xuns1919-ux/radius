"""Builtin diary — Radius's own diary store (added 2026-12-03, v0.3
supplement approved by the instance owner).

For people who have no external diary service: when no external
daily_log service is configured (JULIUS_MCP_TOKEN unset), Radius
keeps the diary itself instead of failing. One JSON file in Radius's
own data dir (<data_dir>/diary.json), one entry per line: each entry
is {date, content, time} — date is the Asia/Shanghai calendar date
the entry belongs to, time is the UTC timestamp it was written.

This is deliberately boring and local: no network, no embedding, no
migration, no copying. If an external service is configured later,
radius_diary_read/write go back to the external service (see diary.py
resolve_diary_backend) and the builtin file is left alone — entries
are never migrated or copied across backends. The builtin store is
never read when the external backend is active, and vice versa.

Interface mirrors DiaryAdapter exactly (read_diary_by_date /
read_recent_diary / write_diary / recent) so the two MCP diary tools
and radius_diary_recall work unchanged whichever backend is active:
same 120-day / 200-entry caps, same truncated / total_found reply,
same diary_ref shape — only diary_ref.source differs
("radius.builtin_diary" here, "julius.daily_log" there).
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

from diary import (MAX_RECENT_DAYS, MAX_RECENT_ENTRIES, DiaryAdapter,
                   DiaryError, _iso, _valid_date)

FILENAME = "diary.json"
SOURCE = "radius.builtin_diary"


class BuiltinDiaryAdapter:
    """Diary stored in Radius's own data dir, one JSON file."""

    diary_ref_source = SOURCE
    user_zone = DiaryAdapter.user_zone

    def __init__(self, data_dir: str):
        self.data_dir = data_dir
        self.path = os.path.join(data_dir, FILENAME)
        os.makedirs(data_dir, exist_ok=True)

    # -- storage --------------------------------------------------------
    def _load(self) -> dict:
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return {"entries": []}
        if not isinstance(data, dict) or not isinstance(
                data.get("entries"), list):
            return {"entries": []}
        return data

    def _save(self, data: dict):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    # -- reads ----------------------------------------------------------
    def read_diary_by_date(self, target_date: str) -> list[dict]:
        target_date = _valid_date(target_date)
        rows = [e for e in self._load()["entries"]
                if isinstance(e, dict) and e.get("date") == target_date
                and isinstance(e.get("content"), str)
                and isinstance(e.get("time"), str)]
        rows.sort(key=lambda e: _iso(e["time"]))
        return [{"content": e["content"], "time": e["time"],
                 "diary_ref": {"source": SOURCE, "date": target_date,
                               "time": e["time"], "entry_index": i}}
                for i, e in enumerate(rows)]

    def read_recent_diary(self, recent_days: int = 3,
                          max_entries: int = 5) -> dict:
        """Read the most recent days, newest first.

        Same caps and reply shape as DiaryAdapter.read_recent_diary:
        recent_days at most MAX_RECENT_DAYS (120), max_entries at most
        MAX_RECENT_ENTRIES (200); truncated=True and total_found counts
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

    # -- writes ---------------------------------------------------------
    def write_diary(self, content: str,
                    target_date: str | None = None) -> dict:
        content = (content or "").strip()
        if not content:
            raise DiaryError("content is required")
        target_date = _valid_date(
            target_date or datetime.now(self.user_zone).date().isoformat())
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        data = self._load()
        data["entries"].append({"date": target_date, "content": content,
                                "time": now})
        self._save(data)
        rows = [r for r in self.read_diary_by_date(target_date)
                if r["time"] == now and r["content"] == content]
        entry = rows[-1] if rows else {
            "content": content, "time": now,
            "diary_ref": {"source": SOURCE, "date": target_date,
                          "time": now, "entry_index": 0}}
        return {"saved": True, "entry": entry,
                "server_result": {"backend": "builtin"}}

    def recent(self, days=3):
        return self.read_recent_diary(days)
