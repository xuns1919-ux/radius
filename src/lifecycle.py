"""Lifecycle: soft delete, restore, export (spec 7).

Soft delete only marks deleted_at / deleted_by / delete_reason and appends
an ops-log entry; the text is never edited. Restore clears the delete
marker but keeps the delete record in the ops log. Export separates
non-deleted and deleted Episodes and never exports hidden scores
(activity / similarity) except in an explicit debug field.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone

from radius_get import get_current
from schema import utcnow_iso


def soft_delete(store, episode_id: str, deleted_by: str,
                reason: str = "", now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    ep = store.get_episode(episode_id, include_deleted=True)
    if ep is None:
        raise ValueError(f"episode {episode_id} not found")
    if ep.get("deleted_at"):
        raise ValueError(f"episode {episode_id} is already deleted")
    ep["deleted_at"] = now.astimezone(timezone.utc).isoformat()
    ep["deleted_by"] = deleted_by
    ep["delete_reason"] = reason
    ep.setdefault("ops_log", []).append(
        {"op": "deleted", "at": ep["deleted_at"], "by": deleted_by,
         "reason": reason})
    store.save()
    return ep


def restore(store, episode_id: str, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    ep = store.get_episode(episode_id, include_deleted=True)
    if ep is None:
        raise ValueError(f"episode {episode_id} not found")
    if not ep.get("deleted_at"):
        raise ValueError(f"episode {episode_id} is not deleted")
    ep.setdefault("ops_log", []).append(
        {"op": "restored",
         "at": now.astimezone(timezone.utc).isoformat(),
         "previous_deleted_at": ep["deleted_at"]})
    ep["deleted_at"] = None
    ep["deleted_by"] = None
    ep["delete_reason"] = None
    store.save()
    return ep


def list_episodes(store, include_deleted: bool = False) -> list:
    return store.episodes(include_deleted=include_deleted)


def export_data(store, include_deleted: bool = True, debug: bool = False) -> dict:
    """One JSON export. Deleted episodes live in a separate array."""
    current = get_current(store)
    episodes = store.episodes(include_deleted=False)
    deleted = [e for e in store.episodes(include_deleted=True)
               if e.get("deleted_at")] if include_deleted else []
    calibrations = []
    for ep in store.episodes(include_deleted=True):
        voice = ep.get("voice") or {}
        for cal in voice.get("calibrations", []):
            calibrations.append({"episode_id": ep["id"], **cal})
    out = {
        "current_state": current,
        "episodes": episodes,
        "deleted_episodes": deleted,
        "calibrations": calibrations,
        "ops_log": store.data.get("log", []),
        "shadow_log": store.data.get("shadow_log", []),
        "exported_at": utcnow_iso(),
    }
    if debug:
        out["debug"] = {"note": "debug only: backend scores, not feelings"}
    return out


def export_to_file(store, path: str, include_deleted: bool = True) -> str:
    data = export_data(store, include_deleted=include_deleted)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    return path
