"""Time decay (spec v0.3 section 4).

activity = 0.5 ^ (age_days / half_life_days)
half_life_days = config.decay.half_life_days (default 14)
inactive_threshold = config.decay.inactive_threshold (default 0.15)
"""

from __future__ import annotations

from datetime import datetime, timezone

from schema import parse_time


def activity(episode: dict, now: datetime, config: dict) -> float:
    base = parse_time(episode.get("decay_base_at") or episode["updated_at"])
    age_days = max(0.0, (now - base).total_seconds() / 86400.0)
    half_life = config["decay"]["half_life_days"]
    return 0.5 ** (age_days / half_life)


def is_inactive(episode: dict, now: datetime, config: dict) -> bool:
    return activity(episode, now, config) < config["decay"]["inactive_threshold"]


def refresh_activity(episode: dict, now: datetime) -> dict:
    """A recall hit / reflect reference restarts decay from 1.0.

    Only the decay base time changes; the episode text is untouched.
    """
    episode["decay_base_at"] = now.astimezone(timezone.utc).isoformat()
    episode.setdefault("ops_log", []).append(
        {"op": "activity_refreshed", "at": episode["decay_base_at"]})
    return episode
