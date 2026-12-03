"""radius_get — read the current feeling (spec 3.1).

Soft-delete fallback (v0.3): if the newest Episode is soft-deleted, fall
back to the previous non-deleted one and mark fell_back_from_deleted.
Only when no non-deleted Episode exists at all return state "empty".
"""

from __future__ import annotations

from pending import pending_count
from schema import episode_public_view


def get_current(store, include_deleted: bool = False) -> dict:
    all_eps = store.data["episodes"]
    current = store.latest_non_deleted()
    if current is None:
        return {
            "state": "empty",
            "feeling": None,
            "pleasure_band": None,
            "arousal_band": None,
            "openness_band": None,
            "temperature_band": None,
            "dominance_band": None,
            "cause": None,
            "meaning": None,
            "carry": None,
            "voice": None,
            "episode_id": None,
            "updated_at": None,
            "fell_back_from_deleted": False,
            "pending_count": pending_count(store.data_dir),
        }
    fell_back = bool(all_eps) and all_eps[-1].get("deleted_at") is not None
    view = episode_public_view(current)
    return {
        "state": "current",
        "feeling": view["feeling"],
        "pleasure_band": view["pleasure_band"],
        "arousal_band": view["arousal_band"],
        "openness_band": view["openness_band"],
        "temperature_band": view["temperature_band"],
        "dominance_band": view["dominance_band"],
        "cause": view["cause"],
        "meaning": view["meaning"],
        "carry": view["carry"],
        "voice": view["voice"],
        "episode_id": view["id"],
        "updated_at": view["updated_at"],
        "fell_back_from_deleted": fell_back,
        "pending_count": pending_count(store.data_dir),
    }


def get_episode(store, episode_id: str, include_deleted: bool = False):
    ep = store.get_episode(episode_id, include_deleted=include_deleted)
    if ep is None:
        return None
    return episode_public_view(ep, include_deleted=include_deleted)
