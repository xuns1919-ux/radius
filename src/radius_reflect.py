"""radius_reflect — assess whether the current state is still accurate.

Read-only: this module never writes to the store (spec 3.3).
"""

from __future__ import annotations

from radius_get import get_current

DECISIONS = ("unchanged", "changed", "uncertain")


def reflect(store, decision: str, suggested: dict | None = None,
            reason: str = "") -> dict:
    if decision not in DECISIONS:
        raise ValueError(f"decision must be one of {DECISIONS}")
    current = get_current(store)
    result = {
        "decision": decision,
        "reason": reason,
        "current": current,
        "assessment": "",
        "suggested": None,
    }
    if decision == "unchanged":
        result["assessment"] = "当前状态仍然准确，不需要更新。"
    elif decision == "changed":
        result["assessment"] = "当前状态已变化，建议用 commit 写一条新状态。"
        result["suggested"] = suggested or {}
    else:  # uncertain
        result["assessment"] = "说不清，先放着，不要求进一步操作。"
    return result
