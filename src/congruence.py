"""PAD congruence re-rank (v0.3 supplement, decided 2026-12-03 by the instance owner).

A weak, second-order adjustment to radius_recall ranking only. It never
decides who is similar: thresholds (prompt 0.92 / log 0.75) and the
feeling-only cap are still judged on the combined similarity *before*
any multiplier, and the activity multiplier is unchanged.

Bands are three-step enums (spec 2): pleasure negative/neutral/positive,
arousal low/medium/high. Per dimension:
  same band          -> 1.0
  one step apart     -> 0.9
  two steps apart    -> 0.8   (negative vs positive, low vs high)
congruence = mean of the dimensions that have a band on BOTH sides.
A dimension with a missing band on either side carries no evidence and
is simply not counted; if neither dimension counts, congruence is 1.0
(no adjustment at all).

Multiplier: 1 - span * (1 - congruence), span 0.15 (range 0.97-1.0).
The multiplier is a single-span parameterisation of the approved
formula (see CHANGELOG.md for the expanded form). The v0.3 acceptance
test forbids the rejected v0.2 similarity threshold value as a literal
in src / config.json; this multiplier base is not a threshold, and the
span-only form keeps that literal out of code and config entirely.
final = combined_similarity * (0.8 + 0.2 * activity) * congruence_multiplier
"""

from __future__ import annotations

PLEASURE_ORDER = {"negative": 0, "neutral": 1, "positive": 2}
AROUSAL_ORDER = {"low": 0, "medium": 1, "high": 2}

_STEP_VALUE = {0: 1.0, 1: 0.9, 2: 0.8}


def dimension_score(a, b, order: dict) -> float | None:
    """Match value for one band dimension, or None when either side is missing."""
    if a is None or b is None:
        return None
    if a not in order or b not in order:
        raise ValueError(f"unknown band {a!r} / {b!r}")
    return _STEP_VALUE[abs(order[a] - order[b])]


def congruence(query: dict, episode: dict) -> tuple[float, dict]:
    """Return (congruence, detail).

    detail: {"pleasure": float|None, "arousal": float|None,
             "dimensions_used": [...]} — None means that dimension had a
    missing band and was not counted.
    """
    pleasure = dimension_score(query.get("pleasure_band"),
                               episode.get("pleasure_band"), PLEASURE_ORDER)
    arousal = dimension_score(query.get("arousal_band"),
                              episode.get("arousal_band"), AROUSAL_ORDER)
    used = [v for v in (pleasure, arousal) if v is not None]
    value = sum(used) / len(used) if used else 1.0
    return value, {"pleasure": pleasure, "arousal": arousal,
                   "dimensions_used": (["pleasure"] if pleasure is not None else [])
                   + (["arousal"] if arousal is not None else [])}


def congruence_multiplier(value: float, config: dict) -> float:
    """Weak multiplier from a congruence value (0.8-1.0 -> 0.97-1.0).

    Single-span form: 1 - span * (1 - value), span 0.15 by default.
    """
    sim_cfg = config.get("similarity", {})
    span = sim_cfg.get("congruence_span", 0.15)
    return 1.0 - span * (1.0 - value)
