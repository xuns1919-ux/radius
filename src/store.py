"""JSON persistence for Radius.

Data lives in <data_dir>/store.json:
  episodes:   list of Episode dicts (spec 2.2, soft-delete fields)
  shadow_log: list of shadow entries (spec 9.3)
  recall_claims: records of the AI claiming a recall candidate
  log:        append-only operational log (duplicate warnings, refreshes)
  shadow_state: {started_at, recall_count, ended}
Deleted and non-deleted episodes are stored in one list but always
filtered by callers; export separates them (lifecycle.py).
"""

from __future__ import annotations

import json
import os


def empty_store() -> dict:
    return {
        "episodes": [],
        "shadow_log": [],
        "recall_claims": [],
        "log": [],
        "shadow_state": {"started_at": None, "recall_count": 0, "ended": False},
    }


class Store:
    def __init__(self, data_dir: str):
        self.data_dir = data_dir
        self.path = os.path.join(data_dir, "store.json")
        os.makedirs(data_dir, exist_ok=True)
        if os.path.exists(self.path):
            with open(self.path, "r", encoding="utf-8") as fh:
                self.data = json.load(fh)
        else:
            self.data = empty_store()
            self.save()

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.data, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    def append_log(self, entry: dict):
        self.data.setdefault("log", []).append(entry)

    # -- episodes ---------------------------------------------------------
    def episodes(self, include_deleted: bool = False) -> list:
        eps = self.data["episodes"]
        if include_deleted:
            return list(eps)
        return [e for e in eps if not e.get("deleted_at")]

    def get_episode(self, episode_id: str, include_deleted: bool = False):
        for ep in self.episodes(include_deleted=include_deleted):
            if ep["id"] == episode_id:
                return ep
        return None

    def latest_non_deleted(self):
        eps = self.episodes(include_deleted=False)
        return eps[-1] if eps else None

    def add_episode(self, episode: dict):
        self.data["episodes"].append(episode)
        self.save()
