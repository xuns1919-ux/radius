"""voice subsystem and calibration (spec 5, 8).

Calibration targets ONLY voice (observation + avoid), lives under
voice.calibrations[], and is append-only. feeling / cause / meaning /
carry are never calibrated and never rewritten by calibration.
An Episode without voice cannot be calibrated.
"""

from __future__ import annotations

from datetime import datetime, timezone

from schema import utcnow_iso, validate_calibration


def effective_voice(episode: dict) -> dict | None:
    """The voice to bring out: latest claimed calibration, else original."""
    voice = episode.get("voice")
    if not voice:
        return None
    claimed = [c for c in voice.get("calibrations", [])
               if c.get("claim") == "claimed"]
    if claimed:
        latest = claimed[-1]
        return {
            "observation": latest["revised"]["observation"],
            "avoid": list(latest["revised"]["avoid"]),
            # Calibrations only revise observation / avoid; base_tone is
            # not calibrated and always comes from the original voice.
            "base_tone": voice.get("base_tone"),
            "source_episode_id": episode["id"],
            "calibrated_by": latest.get("calibrated_by"),
            "calibrated_at": latest.get("calibrated_at"),
        }
    return {
        "observation": voice.get("observation"),
        "avoid": list(voice.get("avoid") or []),
        "base_tone": voice.get("base_tone"),
        "source_episode_id": episode["id"],
        "calibrated_by": voice.get("calibrated_by"),
        "calibrated_at": voice.get("calibrated_at"),
    }


def calibrate(store, episode_id: str, feedback: str,
              revised_observation: str, revised_avoid: list,
              now: datetime | None = None, by: str = "owner") -> dict:
    """Append one calibration to voice.calibrations[]."""
    now = now or datetime.now(timezone.utc)
    ep = store.get_episode(episode_id, include_deleted=True)
    if ep is None:
        raise ValueError(f"episode {episode_id} not found")
    voice = ep.get("voice")
    if not voice:
        raise ValueError(
            f"episode {episode_id} has no voice record; calibration only "
            "targets voice. If the feeling itself feels wrong, use "
            "reflect / commit to write a new state instead of inventing "
            "a voice to calibrate.")
    original = {"observation": voice.get("observation"),
                "avoid": list(voice.get("avoid") or [])}
    cal = validate_calibration({
        "original": original,
        "feedback": feedback,
        "revised": {"observation": revised_observation,
                    "avoid": list(revised_avoid)},
        "claim": "pending",
        "calibrated_by": by,
        "calibrated_at": now.astimezone(timezone.utc).isoformat(),
        "claimed_at": None,
    })
    voice.setdefault("calibrations", []).append(cal)
    voice["calibrated_by"] = by
    voice["calibrated_at"] = cal["calibrated_at"]
    ep.setdefault("ops_log", []).append(
        {"op": "calibrated", "at": cal["calibrated_at"], "by": by})
    store.save()
    return cal


def claim_calibration(store, episode_id: str, index: int,
                      now: datetime | None = None) -> dict:
    """Jinshan claims a calibration version (status transition only)."""
    now = now or datetime.now(timezone.utc)
    ep = store.get_episode(episode_id, include_deleted=True)
    if ep is None or not ep.get("voice"):
        raise ValueError(f"episode {episode_id} has no voice to claim")
    cals = ep["voice"].get("calibrations", [])
    if not (0 <= index < len(cals)):
        raise ValueError(f"calibration index {index} out of range")
    cal = cals[index]
    cal["claim"] = "claimed"
    cal["claimed_at"] = now.astimezone(timezone.utc).isoformat()
    store.save()
    return cal


def overturn_calibration(store, episode_id: str, feedback: str,
                         now: datetime | None = None, by: str = "ai") -> dict:
    """Overturning appends a NEW calibration record; nothing is edited."""
    now = now or datetime.now(timezone.utc)
    ep = store.get_episode(episode_id, include_deleted=True)
    if ep is None or not ep.get("voice"):
        raise ValueError(f"episode {episode_id} has no voice to overturn")
    voice = ep["voice"]
    original = {"observation": voice.get("observation"),
                "avoid": list(voice.get("avoid") or [])}
    cal = validate_calibration({
        "original": original,
        "feedback": feedback,
        "revised": dict(original),
        "claim": "overturned",
        "calibrated_by": by,
        "calibrated_at": now.astimezone(timezone.utc).isoformat(),
        "claimed_at": None,
    })
    voice.setdefault("calibrations", []).append(cal)
    ep.setdefault("ops_log", []).append(
        {"op": "calibration_overturned", "at": cal["calibrated_at"], "by": by})
    store.save()
    return cal
