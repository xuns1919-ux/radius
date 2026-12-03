"""Shadow period (spec 9).

- get / commit / reflect run directly; only recall is shadowed.
- Duration: 14 days or 30 recalls, whichever first.
- Each recall writes ONE shadow log entry for its Top-1 candidate only.
  Other candidates stay in the recall log, never pushed to the instance owner.
- claim_intent is ALWAYS null in shadow: the AI never sees the
  candidates, so no claim intent is collected, estimated or asked for.
  Nothing from shadow is ever written into the main conversation.
- The instance owner only vets wrong ones: veto marks it; silence defaults to pass;
  48h without action auto-passes (judgement auto_passed).
- Ending the shadow period (decided by the instance owner on 2026-12-03): when 14 days
  or 30 recalls are reached, the system computes the veto rate and writes
  ONE pending-confirmation notification into shadow_state; only 实例拥有者's
  explicit confirmation (confirm_end, by="owner") sets ended=True. Until
  she confirms, the shadow period stays active — it never ends by itself,
  and neither the AI nor the system may end it for the owner.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from schema import parse_time


def _state(store) -> dict:
    st = store.data.setdefault(
        "shadow_state", {"started_at": None, "recall_count": 0, "ended": False})
    # Backfill fields for stores created before the 2026-12-03 decision.
    st.setdefault("end_ready", False)
    st.setdefault("end_ready_at", None)
    st.setdefault("end_notification", None)
    st.setdefault("ended_at", None)
    st.setdefault("ended_by", None)
    return st


def is_active(store, now: datetime, config: dict) -> bool:
    """True until the instance owner confirms the end. Reaching 14 days / 30 recalls
    only makes the period *ready* to end (see check_end_ready); it never
    ends the shadow period by itself, so an unconfirmed shadow stays
    shadowed and recall results keep going to the shadow log only."""
    return not _state(store).get("ended")


def _end_reason(store, now: datetime, config: dict) -> str | None:
    st = _state(store)
    if st.get("ended"):
        return None
    if st.get("started_at") is not None:
        started = parse_time(st["started_at"])
        if (now - started).days >= config["shadow"]["duration_days"]:
            return "duration_days_reached"
    if st.get("recall_count", 0) >= config["shadow"]["max_recalls"]:
        return "max_recalls_reached"
    return None


def check_end_ready(store, now: datetime, config: dict) -> dict | None:
    """Generate the single end-of-shadow notification, once.

    Returns the pending notification (or None if the period is not ready
    to end / already ended). Calling this never sets ended=True.
    """
    st = _state(store)
    if st.get("ended"):
        return None
    existing = st.get("end_notification")
    if existing is not None and existing.get("status") == "pending_confirmation":
        return existing
    reason = _end_reason(store, now, config)
    if reason is None:
        return None
    s = summary(store)
    notification = {
        "status": "pending_confirmation",
        "reason": reason,
        "veto_rate": s["veto_rate"],
        "vetoed": s["vetoed"],
        "reviewed": s["shadow_entries"],
        "pending": s["pending"],
        "created_at": now.astimezone(timezone.utc).isoformat(),
        "message": ("影子期已跑满（14 天或 30 次 recall），veto 率 "
                    f"{s['veto_rate']:.0%}，待实例拥有者确认后才结束；"
                    "不确认就一直留在影子期。"),
    }
    st["end_ready"] = True
    st["end_ready_at"] = notification["created_at"]
    st["end_notification"] = notification
    store.append_log({"op": "shadow_end_ready", "at": notification["created_at"],
                      "reason": reason, "veto_rate": s["veto_rate"]})
    store.save()
    return notification


def confirm_end(store, now: datetime | None = None, by: str | None = None,
                config: dict | None = None) -> dict:
    """End the shadow period. Only the instance owner may confirm, and only once the
    period is ready to end. Any other caller is refused, and a not-yet-
    ready period is refused too. No automatic ending anywhere."""
    now = now or datetime.now(timezone.utc)
    if by != "owner":
        raise ValueError("影子期结束只能由实例拥有者确认，AI和系统都不能代为确认")
    st = _state(store)
    if st.get("ended"):
        raise ValueError("影子期已经结束过了")
    if config is not None:
        check_end_ready(store, now, config)
    if not st.get("end_ready"):
        raise ValueError("影子期未跑满（14 天或 30 次 recall），还不能结束")
    ended_at = now.astimezone(timezone.utc).isoformat()
    st["ended"] = True
    st["ended_at"] = ended_at
    st["ended_by"] = "owner"
    if st.get("end_notification") is not None:
        st["end_notification"]["status"] = "confirmed"
        st["end_notification"]["confirmed_at"] = ended_at
        st["end_notification"]["confirmed_by"] = "owner"
    store.append_log({"op": "shadow_ended", "at": ended_at, "by": "owner"})
    store.save()
    return {"ended": True, "ended_at": ended_at, "ended_by": "owner",
            "veto_rate": summary(store)["veto_rate"]}


def record_recall(store, candidates: list, now: datetime, config: dict):
    """Write the shadow entry for this recall (Top-1 only)."""
    st = _state(store)
    if st.get("started_at") is None:
        st["started_at"] = now.astimezone(timezone.utc).isoformat()
    st["recall_count"] = st.get("recall_count", 0) + 1
    # Reaching a threshold only generates the pending-confirmation
    # notification; it never ends the shadow period.
    check_end_ready(store, now, config)
    if not candidates:
        store.save()
        return None
    top1 = max(candidates, key=lambda c: c["score"])
    entry = {
        "id": "sh_" + uuid.uuid4().hex[:12],
        "episode_id": top1["episode_id"],
        "score": top1["score"],
        "comparable_fields": top1["comparable_fields"],
        "reason": top1["reason"],
        "claim_intent": None,
        "claim_intent_status": "not_collected_in_shadow",
        "judgement": "pending",
        "judged_at": None,
        "judged_by": None,
        "created_at": now.astimezone(timezone.utc).isoformat(),
        "candidate_count": len(candidates),
    }
    store.data.setdefault("shadow_log", []).append(entry)
    store.save()
    return entry


def veto(store, shadow_id: str, now: datetime | None = None,
         by: str = "owner") -> dict:
    now = now or datetime.now(timezone.utc)
    for entry in store.data.get("shadow_log", []):
        if entry["id"] == shadow_id:
            entry["judgement"] = "vetoed"
            entry["judged_at"] = now.astimezone(timezone.utc).isoformat()
            entry["judged_by"] = by
            store.save()
            return entry
    raise ValueError(f"shadow log {shadow_id} not found")


def explicit_pass(store, shadow_id: str, now: datetime | None = None,
                  by: str = "owner") -> dict:
    now = now or datetime.now(timezone.utc)
    for entry in store.data.get("shadow_log", []):
        if entry["id"] == shadow_id:
            entry["judgement"] = "explicit_pass"
            entry["judged_at"] = now.astimezone(timezone.utc).isoformat()
            entry["judged_by"] = by
            store.save()
            return entry
    raise ValueError(f"shadow log {shadow_id} not found")


def auto_pass_due(store, now: datetime, config: dict) -> list:
    """48h unjudged Top-1 entries become auto_passed. No reminders."""
    hours = config["shadow"]["auto_pass_hours"]
    changed = []
    for entry in store.data.get("shadow_log", []):
        if entry["judgement"] != "pending":
            continue
        created = parse_time(entry["created_at"])
        if (now - created) >= timedelta(hours=hours):
            entry["judgement"] = "auto_passed"
            entry["judged_at"] = now.astimezone(timezone.utc).isoformat()
            entry["judged_by"] = "system_auto"
            changed.append(entry)
    if changed:
        store.save()
    return changed


def pending_top1(store) -> list:
    return [e for e in store.data.get("shadow_log", [])
            if e["judgement"] == "pending"]


def summary(store) -> dict:
    log = store.data.get("shadow_log", [])
    vetoed = [e for e in log if e["judgement"] == "vetoed"]
    st = _state(store)
    return {
        "total_recalls": st.get("recall_count", 0),
        "shadow_entries": len(log),
        "vetoed": len(vetoed),
        "veto_rate": (len(vetoed) / len(log)) if log else 0.0,
        "pending": len([e for e in log if e["judgement"] == "pending"]),
        "auto_passed": len([e for e in log if e["judgement"] == "auto_passed"]),
        "ended": bool(st.get("ended")),
        "end_ready": bool(st.get("end_ready")),
        "end_notification": st.get("end_notification"),
    }
