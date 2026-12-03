"""Radius v0.4.2 schema (Python).

Mirrors design-spec v0.4.2 section 2 / 3.4 / 5 / 7 / 8.
Bands are enums only. There is deliberately no float pleasure/arousal
field anywhere in this module.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

PLEASURE_BANDS = ("negative", "neutral", "positive")
AROUSAL_BANDS = ("low", "medium", "high")
OPENNESS_BANDS = ("closed", "neutral", "open")
TEMPERATURE_BANDS = ("cold", "neutral", "warm")
DOMINANCE_BANDS = ("low", "medium", "high")
CALIBRATION_CLAIMS = ("pending", "claimed", "overturned")


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value)


def new_episode_id() -> str:
    return "ep_" + uuid.uuid4().hex[:12]


def _is_empty(value) -> bool:
    return value is None or (isinstance(value, str) and value.strip() == "")


def validate_band(value, allowed, name: str):
    if value is None:
        return None
    if value not in allowed:
        raise ValueError(f"{name} must be one of {allowed}, got {value!r}")
    return value


def validate_voice(value, name: str = "voice") -> dict | None:
    """voice is optional; when present it must be an evidence record."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be an object")
    if "observation" in value and not isinstance(value["observation"], str):
        raise ValueError(f"{name}.observation must be a string")
    if "base_tone" in value and value["base_tone"] is not None \
            and not isinstance(value["base_tone"], str):
        raise ValueError(f"{name}.base_tone must be a string")
    avoid = value.get("avoid", [])
    if avoid is None:
        avoid = []
    if not isinstance(avoid, list) or not all(isinstance(x, str) for x in avoid):
        raise ValueError(f"{name}.avoid must be a list of strings")
    out = {
        "observation": value.get("observation"),
        "avoid": list(avoid),
        "base_tone": value.get("base_tone"),
        "source_episode_id": value.get("source_episode_id"),
        "calibrated_by": value.get("calibrated_by"),
        "calibrated_at": value.get("calibrated_at"),
        "calibrations": [],
    }
    for cal in value.get("calibrations", []) or []:
        out["calibrations"].append(validate_calibration(cal))
    return out


def validate_calibration(value: dict) -> dict:
    """A calibration item is a voice object pair, never a bare string."""
    if not isinstance(value, dict):
        raise ValueError("calibration must be an object")
    for key in ("original", "revised"):
        part = value.get(key)
        if not isinstance(part, dict):
            raise ValueError(f"calibration.{key} must be an object "
                             "{observation, avoid[]}")
        if not isinstance(part.get("observation"), str):
            raise ValueError(f"calibration.{key}.observation must be a string")
        avoid = part.get("avoid", [])
        if not isinstance(avoid, list) or not all(isinstance(x, str) for x in avoid):
            raise ValueError(f"calibration.{key}.avoid must be a list of strings")
    claim = value.get("claim", "pending")
    if claim not in CALIBRATION_CLAIMS:
        raise ValueError(f"calibration.claim must be one of {CALIBRATION_CLAIMS}")
    return {
        "target": "voice",
        "original": {
            "observation": value["original"]["observation"],
            "avoid": list(value["original"]["avoid"]),
        },
        "feedback": value.get("feedback", ""),
        "revised": {
            "observation": value["revised"]["observation"],
            "avoid": list(value["revised"]["avoid"]),
        },
        "claim": claim,
        "calibrated_by": value.get("calibrated_by", "owner"),
        "calibrated_at": value.get("calibrated_at"),
        "claimed_at": value.get("claimed_at"),
    }


def validate_commit_input(data: dict) -> dict:
    """Validate a radius_commit input (spec 3.4). Rejects float coordinates."""
    if not isinstance(data, dict):
        raise ValueError("commit input must be an object")
    # Float coordinates are rejected, never silently stored.
    for key in ("pleasure", "arousal", "openness", "temperature",
                "dominance"):
        if key in data and data[key] is not None:
            raise ValueError(
                f"{key} as a float coordinate is not allowed; "
                "use *_band (three bands) or leave empty"
            )
    feeling = data.get("feeling")
    if _is_empty(feeling):
        raise ValueError("feeling is required")
    reason = data.get("reason")
    if _is_empty(reason):
        raise ValueError("reason is required")
    return {
        "feeling": feeling.strip(),
        "pleasure_band": validate_band(data.get("pleasure_band"), PLEASURE_BANDS,
                                       "pleasure_band"),
        "arousal_band": validate_band(data.get("arousal_band"), AROUSAL_BANDS,
                                      "arousal_band"),
        "openness_band": validate_band(data.get("openness_band"), OPENNESS_BANDS,
                                       "openness_band"),
        "temperature_band": validate_band(data.get("temperature_band"),
                                          TEMPERATURE_BANDS, "temperature_band"),
        "dominance_band": validate_band(data.get("dominance_band"),
                                        DOMINANCE_BANDS, "dominance_band"),
        "cause": None if _is_empty(data.get("cause")) else data["cause"].strip(),
        "meaning": None if _is_empty(data.get("meaning")) else data["meaning"].strip(),
        "carry": None if _is_empty(data.get("carry")) else data["carry"].strip(),
        "voice": validate_voice(data.get("voice")),
        "reason": reason.strip(),
    }


def new_episode(validated: dict, now: str | None = None) -> dict:
    now = now or utcnow_iso()
    voice = validated.get("voice")
    if voice is not None:
        voice = dict(voice)
        voice["source_episode_id"] = voice.get("source_episode_id")
    return {
        "id": new_episode_id(),
        "feeling": validated["feeling"],
        "pleasure_band": validated.get("pleasure_band"),
        "arousal_band": validated.get("arousal_band"),
        "openness_band": validated.get("openness_band"),
        "temperature_band": validated.get("temperature_band"),
        "dominance_band": validated.get("dominance_band"),
        "cause": validated.get("cause"),
        "meaning": validated.get("meaning"),
        "carry": validated.get("carry"),
        "voice": voice,
        "reason": validated["reason"],
        "created_at": now,
        "updated_at": now,
        "decay_base_at": now,
        "deleted_at": None,
        "deleted_by": None,
        "delete_reason": None,
        "ops_log": [{"op": "created", "at": now, "by": "ai"}],
    }


def episode_public_view(ep: dict, include_deleted: bool = False) -> dict:
    """Public view of an episode. Never exposes hidden scores."""
    voice = ep.get("voice")
    if voice is not None:
        # Old voices stored before v0.4.2 have no base_tone; read as null
        # instead of inventing one. Copy so stored data is never mutated.
        voice = {**voice, "base_tone": voice.get("base_tone")}
    return {
        "id": ep["id"],
        "feeling": ep["feeling"],
        "pleasure_band": ep.get("pleasure_band"),
        "arousal_band": ep.get("arousal_band"),
        "openness_band": ep.get("openness_band"),
        "temperature_band": ep.get("temperature_band"),
        "dominance_band": ep.get("dominance_band"),
        "cause": ep.get("cause"),
        "meaning": ep.get("meaning"),
        "carry": ep.get("carry"),
        "voice": voice,
        "created_at": ep["created_at"],
        "updated_at": ep["updated_at"],
        "deleted_at": ep.get("deleted_at"),
        "deleted_by": ep.get("deleted_by"),
        "delete_reason": ep.get("delete_reason"),
    }
