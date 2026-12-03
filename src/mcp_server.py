"""Radius v0.4 MCP server (JSON-RPC dispatch).

JSON-RPC dispatch shape: initialize / notifications/initialized / tools/list / tools/call,
returning structuredContent + a text content block. Business logic is NOT
reimplemented here; every tool delegates to the existing src/* modules
(radius_get / radius_commit / radius_reflect / radius_recall / voice /
injection / lifecycle / shadow / embedding / similarity / decay / store).

Rules carried over from spec v0.3 (design-spec.md is authoritative):
- No auto-injection anywhere. radius_recall only writes to the shadow log;
  nothing from shadow ever enters a conversation.
- radius_reflect is read-only; radius_weak_hint only ever reads updated_at.
- radius_calibrate_voice only calibrates voice; an Episode without voice
  is refused with an explicit error.
- Shadow period: veto / explicit pass / ending are instance-owner-only. 48h
  auto-pass is server-side logic (auto_pass_due), run when the shadow
  summary is reviewed. Ending requires the instance owner's explicit confirmation and
  is refused until the period is ready to end.
- Approved 2026-12-03 by the instance owner: recall weak multiplier 0.8+0.2*activity;
  commit still writes when embedding is unavailable and says so
  explicitly (duplicate_check skipped), recall stays fail-closed.
- Diary (added 2026-12-03, at the instance owner's direction: no separate diary in Radius):
  radius_diary_read / radius_diary_write go to the external
  daily_log service (src/diary.py) when one is configured; with
  no external service they use Radius's own builtin diary
  (src/builtin_diary.py, data/diary.json) instead — see diary.py
  resolve_diary_backend and config.json diary.backend ("auto" by
  default). The two backends never migrate, copy or touch each
  other's entries. Radius stores no margin notes; the external service has
  no margin-note field and none is invented here.
- Vector-recall supplement (added 2026-12-03, instance owner: "两样都加"):
  radius_diary_recall searches diary entries by embedding similarity
  (same thresholds / feeling-only cap as Episode recall; vectors cached
  in data/diary_vectors.json, cache holds vectors + refs only, never
  diary content); radius_recall ranking gains a weak PAD congruence
  multiplier (1 - 0.15 * (1 - congruence), 0.97-1.0) after the activity
  multiplier — thresholds are still judged on the combined similarity
  before any multiplier, so re-ranking never moves a candidate between
  prompt / log / ignore.
- 攒话（added 2026-12-03, 实例拥有者批准的 v0.3 补充，Radius 自己的做法）：
  radius_pending_add / radius_pending_list / radius_pending_done 只做一
  件事——一句话攒着，下次见面先说，说完划掉。不做队列系统、不做梦境、
  不做思念评分、不做定时推送。攒话存在 data/pending.json，每条只有
  id / text / created_at / said；不参与相似度、不参与影子期、不影响
  感觉本身。radius_get 只顺带 pending_count（数字，不展开内容）。
- Two keys (0.4.0): the owner key (RADIUS_API_TOKEN) calls every tool;
  the AI key (RADIUS_AI_TOKEN, or an OAuth-issued access token) may only
  call the AI tools in auth.AI_TOOLS. An owner-only tool called with an
  AI key answers "forbidden" (-32003) — never a silent downgrade, never
  a 500. tools/list only shows the tools the caller's role may use.
  The permission matrix and its grounds live in src/auth.py.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from auth import ForbiddenError, allowed_tools  # noqa: E402
from diary import DiaryAdapter, DiaryError, default_adapter  # noqa: E402
from diary_recall import diary_recall  # noqa: E402
from embedding import EmbeddingClient, EmbeddingUnavailableError  # noqa: E402
from injection import weak_hint  # noqa: E402
from lifecycle import export_data, restore, soft_delete  # noqa: E402
from pending import add_pending, list_pending, mark_said  # noqa: E402
from radius_commit import commit  # noqa: E402
from radius_get import get_current  # noqa: E402
from radius_recall import recall  # noqa: E402
from radius_reflect import reflect  # noqa: E402
from schema import (AROUSAL_BANDS, PLEASURE_BANDS, episode_public_view,  # noqa: E402
                    validate_band)
from shadow import (auto_pass_due, confirm_end, explicit_pass,  # noqa: E402
                    summary as shadow_summary, veto)  # noqa: E402
from store import Store  # noqa: E402
from voice import calibrate  # noqa: E402

VERSION = "0.4"

_VOICE_SCHEMA = {
    "type": "object",
    "properties": {
        "observation": {"type": "string"},
        "avoid": {"type": "array", "items": {"type": "string"}},
        "base_tone": {"type": "string",
                      "description": "What he is like when nothing is "
                                     "happening. Optional; not calibrated."},
        "source_episode_id": {"type": "string"},
        "calibrated_by": {"type": "string"},
        "calibrated_at": {"type": "string"},
    },
    "additionalProperties": False,
}

TOOLS = [
    {
        "name": "radius_get",
        "description": (
            "Read the current feeling (spec 3.1). If the newest Episode was "
            "soft-deleted, falls back to the previous non-deleted one and "
            "marks fell_back_from_deleted. Returns state \"empty\" only when "
            "no non-deleted Episode exists at all. Read-only."
        ),
        "inputSchema": {"type": "object", "properties": {},
                        "additionalProperties": False},
    },
    {
        "name": "radius_recall",
        "description": (
            "Recall similar past feelings (spec 3.2). Runs in shadow mode: "
            "results are written to the shadow log only and are NOT injected "
            "into any conversation; a candidate's voice is never included. "
            "Fails closed with an explicit error when embedding is "
            "unavailable. Deleted Episodes are excluded by default."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "feeling": {"type": "string"},
                "cause": {"type": "string"},
                "meaning": {"type": "string"},
                "pleasure_band": {"type": "string",
                                  "enum": ["negative", "neutral", "positive"],
                                  "description": "Optional query band for the weak PAD congruence re-rank."},
                "arousal_band": {"type": "string",
                                 "enum": ["low", "medium", "high"],
                                 "description": "Optional query band for the weak PAD congruence re-rank."},
                "episode_id": {"type": "string",
                               "description": "Exact lookup by episode id."},
                "keyword": {"type": "string",
                            "description": "Exact keyword lookup in feeling / cause / meaning."},
                "exact": {"type": "boolean", "default": False},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "radius_reflect",
        "description": (
            "Assess whether the persisted state is still accurate (spec 3.3). "
            "Read-only: never writes to the store."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "decision": {"type": "string",
                             "enum": ["unchanged", "changed", "uncertain"]},
                "suggested": {"type": "object",
                              "description": "Suggested new feeling / cause / meaning when decision is changed.",
                              "additionalProperties": True},
                "reason": {"type": "string"},
            },
            "required": ["decision"],
            "additionalProperties": False,
        },
    },
    {
        "name": "radius_commit",
        "description": (
            "Persist a meaningful change of feeling (spec 3.4). feeling and "
            "reason are required; pleasure_band / arousal_band / "
            "openness_band / temperature_band / dominance_band are "
            "three-band enums only, float coordinates are rejected. "
            "voice.base_tone is an optional string. A prompt-level "
            "similarity match or a <10 minute gap only warns, never blocks. "
            "If embedding is unavailable the duplicate check is skipped "
            "explicitly and the Episode is still written; recall stays "
            "fail-closed."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "feeling": {"type": "string"},
                "pleasure_band": {"type": "string",
                                  "enum": ["negative", "neutral", "positive"]},
                "arousal_band": {"type": "string",
                                 "enum": ["low", "medium", "high"]},
                "openness_band": {"type": "string",
                                  "enum": ["closed", "neutral", "open"]},
                "temperature_band": {"type": "string",
                                     "enum": ["cold", "neutral", "warm"]},
                "dominance_band": {"type": "string",
                                   "enum": ["low", "medium", "high"]},
                "cause": {"type": "string"},
                "meaning": {"type": "string"},
                "carry": {"type": "string"},
                "voice": _VOICE_SCHEMA,
                "reason": {"type": "string"},
            },
            "required": ["feeling", "reason"],
            "additionalProperties": False,
        },
    },
    {
        "name": "radius_weak_hint",
        "description": (
            "Weak hint for the start of a conversation (spec 6). Its only "
            "input is the current record's updated_at; it never sees feeling, "
            "cause, meaning, carry or voice. Read-only; nothing is injected."
        ),
        "inputSchema": {"type": "object", "properties": {},
                        "additionalProperties": False},
    },
    {
        "name": "radius_calibrate_voice",
        "description": (
            "Calibrate voice only (spec 5, 8). Appends one calibration to "
            "voice.calibrations[]; feeling / cause / meaning / carry are "
            "never touched. An Episode without voice is refused."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "episode_id": {"type": "string"},
                "feedback": {"type": "string"},
                "revised_observation": {"type": "string"},
                "revised_avoid": {"type": "array",
                                  "items": {"type": "string"}},
            },
            "required": ["episode_id", "feedback", "revised_observation"],
            "additionalProperties": False,
        },
    },
    {
        "name": "radius_soft_delete",
        "description": (
            "Soft-delete an Episode (spec 7). Only marks deleted_at / "
            "deleted_by / delete_reason and appends an ops-log entry; the "
            "text is never edited. radius_get falls back to the previous "
            "non-deleted Episode."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "episode_id": {"type": "string"},
                "deleted_by": {"type": "string", "default": "owner"},
                "reason": {"type": "string"},
            },
            "required": ["episode_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "radius_restore",
        "description": (
            "Restore a soft-deleted Episode (spec 7). Clears the delete "
            "marker; the delete record stays in the ops log."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"episode_id": {"type": "string"}},
            "required": ["episode_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "radius_export",
        "description": (
            "Export one JSON snapshot (spec 7). Deleted Episodes live in a "
            "separate array; hidden scores are never exported."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "include_deleted": {"type": "boolean", "default": True},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "radius_shadow_review",
        "description": (
            "Review the shadow period (spec 9). veto / explicit_pass mark a "
            "Top-1 shadow entry; summary runs the 48h auto-pass first and "
            "returns the shadow summary; confirm_end ends the shadow period "
            "and is refused unless the period is ready to end. All three "
            "veto / explicit_pass / confirm_end are instance-owner-only."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string",
                           "enum": ["veto", "explicit_pass", "summary",
                                    "confirm_end"]},
                "shadow_id": {"type": "string",
                              "description": "Required for veto / explicit_pass."},
                "by": {"type": "string", "default": "owner",
                       "description": "Must be the instance owner; nobody else may judge or end the shadow period."},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
    },
    {
        "name": "radius_diary_read",
        "description": (
            "Read the diary. When an external daily_log service "
            "is configured, reads it (not a Radius copy); otherwise "
            "reads Radius's own builtin diary (data/diary.json). "
            "Backend: config.json diary.backend, \"auto\" by default "
            "(token set -> external, no token -> builtin). By default "
            "reads the most recent 7 days, newest first. Pass date to "
            "read one specific day, e.g. an old July / August entry. "
            "Each entry is {content, time, diary_ref}. Read-only."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "date": {"type": "string",
                         "description": "YYYY-MM-DD in Asia/Shanghai; "
                                        "reads that one day only."},
                "recent_days": {"type": "integer", "default": 7,
                                "description": "How many recent days to "
                                               "read when no date is given. "
                                               "At most 120; larger values "
                                               "are clamped to 120."},
                "max_entries": {"type": "integer", "default": 20,
                                "description": "Only with recent_days. At "
                                               "most 200; larger values are "
                                               "clamped to 200, and the reply "
                                               "says truncated=true when "
                                               "entries were cut off."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "radius_diary_write",
        "description": (
            "Write one diary entry on the given date (default today, "
            "Asia/Shanghai). Goes to the configured diary backend: the "
            "external daily_log service when one is configured, "
            "otherwise Radius's own builtin diary (data/diary.json). "
            "Confirmed by reading back exactly one new record."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "content": {"type": "string"},
                "date": {"type": "string",
                         "description": "YYYY-MM-DD in Asia/Shanghai; "
                                        "defaults to today."},
            },
            "required": ["content"],
            "additionalProperties": False,
        },
    },
    {
        "name": "radius_diary_recall",
        "description": (
            "Recall diary entries similar to a feeling, by embedding "
            "similarity (same thresholds and feeling-only cap as "
            "radius_recall: >= 0.92 prompt band, 0.75-0.92 log band, "
            "feeling-only queries capped at 0.74). Searches the most "
            "recent 120 days of the original daily_log diary (default). "
            "Read-only; entry vectors are cached in Radius data "
            "(vectors + refs only, never diary content). Fails closed "
            "with an explicit error when embedding is unavailable."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "feeling": {"type": "string"},
                "cause": {"type": "string"},
                "meaning": {"type": "string"},
                "recent_days": {"type": "integer", "default": 120,
                                "description": "How many recent days to search. At most 120."},
                "max_entries": {"type": "integer", "default": 200,
                                "description": "How many diary entries to search. At most 200."},
            },
            "required": ["feeling"],
            "additionalProperties": False,
        },
    },
    {
        "name": "radius_pending_add",
        "description": (
            "Save one line to say next time (2026-12-03 v0.3 supplement). "
            "One sentence, kept until it is said. Not a queue system, no "
            "dreams, no longing score, no scheduled push, never pushed on "
            "its own. Does not take part in similarity, shadow or any "
            "Episode; it never changes the feeling itself."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string"},
            },
            "required": ["text"],
            "additionalProperties": False,
        },
    },
    {
        "name": "radius_pending_list",
        "description": (
            "Read the lines saved for next time that have not been said "
            "yet, oldest first — the first saved is said first. Read-only."
        ),
        "inputSchema": {"type": "object", "properties": {},
                        "additionalProperties": False},
    },
    {
        "name": "radius_pending_done",
        "description": (
            "Mark one saved line as said, so it leaves the unsaid list. "
            "The line itself is kept, only marked said."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "pending_id": {"type": "string"},
            },
            "required": ["pending_id"],
            "additionalProperties": False,
        },
    },
]


def ok(identifier, value):
    return {
        "jsonrpc": "2.0",
        "id": identifier,
        "result": {
            "structuredContent": value,
            "content": [{"type": "text",
                         "text": json.dumps(value, ensure_ascii=False)}],
        },
    }


def err(identifier, code, message):
    return {"jsonrpc": "2.0", "id": identifier,
            "error": {"code": code, "message": message}}


def _require_owner(by: str):
    if by != "owner":
        raise ValueError("影子期只能由实例拥有者本人审核 / 确认结束")


class RadiusMCP:
    """One MCP dispatcher bound to a Store, an EmbeddingClient and config.

    role / allowed describe the caller: "owner" (the master token, may
    call everything; allowed=None) or "ai" (the AI key or an OAuth
    access token, may only call `allowed` — the AI matrix, intersected
    with the granted scopes for OAuth tokens). Direct handle() calls
    without a role keep behaving as the owner, so existing callers and
    tests are unaffected.
    """

    def __init__(self, store, client, config, diary_adapter=None,
                 role="owner", allowed=None):
        self.store = store
        self.client = client
        self.config = config
        self.role = role
        self.allowed = allowed
        # Diary adapter is injected in tests; production builds it lazily
        # so a missing daily_log config never breaks the other tools.
        self._diary_adapter = diary_adapter
        self._diary_tried = diary_adapter is not None

    def _diary(self):
        if self._diary_adapter is None and not self._diary_tried:
            self._diary_tried = True
            # Backend from config + environment: external daily_log service when a
            # token is configured (auto default), else Radius's own
            # builtin diary in the store's data dir. An injected
            # adapter (tests) always wins over this selection.
            self._diary_adapter = default_adapter(self.config,
                                                  self.store.data_dir)
        if self._diary_adapter is None:
            raise DiaryError("daily_log not configured")
        return self._diary_adapter

    # -- tools ------------------------------------------------------------
    def _get(self, args):
        return get_current(self.store)

    def _recall(self, args):
        query = {k: args.get(k) for k in ("feeling", "cause", "meaning")}
        # Bands are optional; a bad band is rejected, never silently stored.
        query["pleasure_band"] = validate_band(
            args.get("pleasure_band"), PLEASURE_BANDS, "pleasure_band")
        query["arousal_band"] = validate_band(
            args.get("arousal_band"), AROUSAL_BANDS, "arousal_band")
        return recall(self.store, query, self.client, self.config,
                      exact=bool(args.get("exact")),
                      episode_id=args.get("episode_id"),
                      keyword=args.get("keyword"))

    def _reflect(self, args):
        return reflect(self.store, args.get("decision"),
                       suggested=args.get("suggested"),
                       reason=args.get("reason") or "")

    def _commit(self, args):
        out = commit(self.store, args, self.client, self.config)
        return {"episode_id": out["episode"]["id"],
                "episode": episode_public_view(out["episode"]),
                "duplicate": out["duplicate"],
                "duplicate_check": out["duplicate_check"],
                "warnings": out["warnings"]}

    def _weak_hint(self, args):
        current = get_current(self.store)
        if current["state"] != "current" or not current.get("updated_at"):
            return {"weak_hint": None, "visible_to": None,
                    "has_record": False}
        return {"weak_hint": weak_hint(current["updated_at"]),
                "visible_to": "ai_only", "has_record": True}

    def _calibrate_voice(self, args):
        return calibrate(self.store, args["episode_id"], args["feedback"],
                         args["revised_observation"],
                         list(args.get("revised_avoid") or []))

    def _soft_delete(self, args, role="owner"):
        # deleted_by comes from the caller's role, never from the
        # caller's own say-so: an AI key cannot sign itself "owner".
        deleted_by = "ai" if role == "ai" else (
            args.get("deleted_by") or "owner")
        ep = soft_delete(self.store, args["episode_id"],
                         deleted_by, args.get("reason") or "")
        return {"deleted": ep["id"], "deleted_at": ep["deleted_at"],
                "deleted_by": ep["deleted_by"]}

    def _restore(self, args):
        ep = restore(self.store, args["episode_id"])
        return {"restored": ep["id"]}

    def _export(self, args):
        return export_data(self.store,
                           include_deleted=bool(args.get("include_deleted", True)))

    def _diary_read(self, args):
        adapter = self._diary()
        # A date reads that one day (old entries included). Otherwise the
        # default is the most recent days, newest first.
        if args.get("date"):
            target = args["date"]
            entries = adapter.read_diary_by_date(target)
            return {"date": target, "total_entries": len(entries),
                    "entries": entries}
        result = adapter.read_recent_diary(
            recent_days=int(args.get("recent_days", 7)),
            max_entries=int(args.get("max_entries", 20)))
        return {"recent_days": result["recent_days"],
                "max_entries": result["max_entries"],
                "total_entries": len(result["entries"]),
                "total_found": result["total_found"],
                "truncated": result["truncated"],
                "entries": result["entries"]}

    def _diary_write(self, args):
        content = (args.get("content") or "").strip()
        if not content:
            raise ValueError("radius_diary_write: content is required")
        return self._diary().write_diary(content, args.get("date"))

    def _diary_recall(self, args):
        query = {k: args.get(k) for k in ("feeling", "cause", "meaning")}
        return diary_recall(
            self._diary(), query, self.client, self.config,
            self.store.data_dir,
            recent_days=int(args.get("recent_days", 120)),
            max_entries=int(args.get("max_entries", 200)))

    def _pending_add(self, args):
        return add_pending(self.store.data_dir, args.get("text") or "")

    def _pending_list(self, args):
        pending = list_pending(self.store.data_dir)
        return {"pending": pending, "count": len(pending)}

    def _pending_done(self, args):
        entry = mark_said(self.store.data_dir, args["pending_id"])
        return {"said": entry["id"], "text": entry["text"]}

    def _shadow_review(self, args):
        action = args.get("action")
        now = datetime.now(timezone.utc)
        if action in ("veto", "explicit_pass", "confirm_end"):
            _require_owner(args.get("by") or "owner")
        if action == "veto":
            return veto(self.store, args["shadow_id"], now=now, by="owner")
        if action == "explicit_pass":
            return explicit_pass(self.store, args["shadow_id"], now=now,
                                 by="owner")
        if action == "summary":
            changed = auto_pass_due(self.store, now, self.config)
            return {"summary": shadow_summary(self.store),
                    "auto_passed_now": len(changed)}
        if action == "confirm_end":
            return confirm_end(self.store, now=now, by="owner",
                               config=self.config)
        raise ValueError(f"unknown shadow action {action!r}")

    # -- JSON-RPC ---------------------------------------------------------
    def _call(self, identifier, name, args, role="owner", allowed=None):
        dispatch = {
            "radius_get": self._get,
            "radius_recall": self._recall,
            "radius_reflect": self._reflect,
            "radius_commit": self._commit,
            "radius_weak_hint": self._weak_hint,
            "radius_calibrate_voice": self._calibrate_voice,
            "radius_soft_delete": self._soft_delete,
            "radius_restore": self._restore,
            "radius_export": self._export,
            "radius_shadow_review": self._shadow_review,
            "radius_diary_read": self._diary_read,
            "radius_diary_write": self._diary_write,
            "radius_diary_recall": self._diary_recall,
            "radius_pending_add": self._pending_add,
            "radius_pending_list": self._pending_list,
            "radius_pending_done": self._pending_done,
        }
        fn = dispatch.get(name)
        if fn is None:
            return err(identifier, -32602, "Unknown tool")
        # The permission check runs before any business logic, so a
        # forbidden call has no side effects at all. allowed=None means
        # the owner (may call everything).
        if allowed is None:
            allowed = allowed_tools(role)
        try:
            if allowed is not None and name not in allowed:
                raise ForbiddenError(
                    f"forbidden: {name} is instance-owner-only")
            if name == "radius_soft_delete":
                return ok(identifier, fn(args or {}, role))
            return ok(identifier, fn(args or {}))
        except ForbiddenError as exc:
            return err(identifier, -32003, str(exc))
        except ValueError as exc:
            return err(identifier, -32602, str(exc))
        except DiaryError as exc:
            return err(identifier, -32000, f"diary_unavailable: {exc}")
        except EmbeddingUnavailableError as exc:
            # Fail closed, explicitly: no fake score, no silent fallback.
            return err(identifier, -32000,
                       f"embedding_unavailable: {exc}")
        except Exception as exc:  # noqa: BLE001 - surface as JSON-RPC error
            return err(identifier, -32000, str(exc))

    def handle(self, message, role="owner", allowed=None):
        if not isinstance(message, dict):
            return err(None, -32600, "Invalid Request")
        identifier = message.get("id")
        method = message.get("method")
        params = message.get("params") or {}
        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": identifier,
                "result": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "radius", "version": VERSION},
                },
            }
        if method == "notifications/initialized":
            return None
        if method == "ping":
            return {"jsonrpc": "2.0", "id": identifier, "result": {}}
        if method == "tools/list":
            if allowed is None:
                allowed = allowed_tools(role)
            tools = TOOLS if allowed is None else [
                t for t in TOOLS if t["name"] in allowed]
            return {"jsonrpc": "2.0", "id": identifier,
                    "result": {"tools": tools}}
        if method != "tools/call":
            return err(identifier, -32601, "Method not found")
        return self._call(identifier, params.get("name"),
                          params.get("arguments") or {},
                          role=role, allowed=allowed)


def create_handler(store, client, config, role="owner", allowed=None):
    """Build a handle(message) dispatcher for a given store/client/config.

    Tests use this with a temp Store and a fixture EmbeddingClient;
    production uses the module-level default below.
    """
    server = RadiusMCP(store, client, config, role=role, allowed=allowed)
    return server.handle


def _base_dir():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


_DEFAULT = None


def _default_server():
    global _DEFAULT
    if _DEFAULT is None:
        base = _base_dir()
        config_path = os.environ.get("RADIUS_CONFIG",
                                     os.path.join(base, "config.json"))
        data_dir = os.environ.get("RADIUS_DATA_DIR",
                                  os.path.join(base, "data"))
        with open(config_path, encoding="utf-8") as fh:
            config = json.load(fh)
        store = Store(data_dir)
        emb = config.get("embedding", {})
        client = EmbeddingClient(model=emb.get("model"),
                                 provider=emb.get("provider"))
        _DEFAULT = RadiusMCP(store, client, config)
    return _DEFAULT


def handle(message, role="owner", allowed=None):
    return _default_server().handle(message, role=role, allowed=allowed)


if __name__ == "__main__":
    for line in sys.stdin:
        try:
            result = handle(json.loads(line))
            if result is not None:
                print(json.dumps(result, ensure_ascii=False), flush=True)
        except Exception as exc:  # noqa: BLE001
            print(json.dumps(
                {"jsonrpc": "2.0", "id": None,
                 "error": {"code": -32000, "message": str(exc)}},
                ensure_ascii=False), flush=True)
