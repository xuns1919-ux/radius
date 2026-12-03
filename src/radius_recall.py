"""radius_recall — retrieve similar past feelings (spec 3.2, 4).

Runs in shadow mode: results are written to the shadow log and are NOT
injected into any conversation. A candidate's voice is never included
here; voice only appears after an explicit claim (claim_candidate).

Ranking: combined similarity first, activity only as a weak multiplier:
final = combined * (0.8 + 0.2 * activity). The multiplier range 0.8-1.0
was decided by the instance owner on 2026-12-03 (CHANGELOG): activity only breaks
near-ties, it must not let a newer but less similar record outrank an
older, more similar one. Activity never decides similarity on its own.
Default recall excludes inactive Episodes (activity < inactive_threshold);
an exact query (episode_id / keyword) may still find them.

PAD congruence re-rank (v0.3 supplement, decided 2026-12-03 by the instance owner):
after the activity multiplier, final is multiplied once more by a weak
congruence multiplier (1 - 0.15 * (1 - congruence), range 0.97-1.0)
that compares the query's pleasure/arousal bands with the candidate's.
Thresholds (prompt 0.92 / log 0.75) and the feeling-only cap are still
judged on the combined similarity BEFORE any multiplier, so re-ranking
can reorder candidates but never moves one between prompt / log / ignore.
"""

from __future__ import annotations

from datetime import datetime, timezone

from congruence import congruence, congruence_multiplier
from decay import activity, is_inactive, refresh_activity
from embedding import cosine
from schema import utcnow_iso
from shadow import record_recall as shadow_record
from similarity import (classify, combined_similarity, comparable_fields,
                        similarity_reason)
from voice import effective_voice


def _batch_field_similarities(client, query: dict, episodes: list, comp_map: dict):
    texts = []
    index = []
    for ep in episodes:
        for f in comp_map[ep["id"]]:
            index.append((ep["id"], f))
            texts.extend([query[f], ep[f]])
    if not texts:
        return {}
    vectors = client.embed(texts)
    sims = {}
    for i, (eid, f) in enumerate(index):
        sims[(eid, f)] = cosine(vectors[2 * i], vectors[2 * i + 1])
    return sims


def recall(store, query: dict, client, config: dict,
           now: datetime | None = None, exact: bool = False,
           episode_id: str | None = None, keyword: str | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    if episode_id:
        ep = store.get_episode(episode_id, include_deleted=False)
        exact = True
        if ep is None:
            return {"candidates": [], "shadow": None,
                    "note": "这是旧感觉，不是你现在的状态",
                    "dismiss_option": "都不适用"}
        return {"candidates": [{
            "episode_id": ep["id"], "score": None, "final_score": None,
            "comparable_fields": [], "reason": "按 episode_id 精确查询",
            "activity": None, "classification": "exact",
            "voice_included": False}], "shadow": None,
            "note": "这是旧感觉，不是你现在的状态",
            "dismiss_option": "都不适用"}
    episodes = store.episodes(include_deleted=False)
    current_id = query.get("episode_id")
    episodes = [e for e in episodes if e["id"] != current_id]
    if keyword:
        exact = True
        episodes = [e for e in episodes
                    if keyword in (e.get("feeling") or "")
                    or keyword in (e.get("cause") or "")
                    or keyword in (e.get("meaning") or "")]
    comp_map = {}
    for ep in episodes:
        comp = comparable_fields(query, ep)
        if comp:
            comp_map[ep["id"]] = comp
    sims = _batch_field_similarities(client, query, episodes, comp_map)
    candidates = []
    for ep in episodes:
        comp = comp_map.get(ep["id"])
        if not comp:
            store.append_log({"op": "similarity_anomaly", "at": utcnow_iso(),
                              "episode_id": ep["id"],
                              "detail": "no comparable fields with query"})
            continue
        field_sims = {f: sims[(ep["id"], f)] for f in comp}
        score, capped = combined_similarity(field_sims, comp, config)
        if score < config["similarity"]["log_threshold"]:
            continue
        act = activity(ep, now, config)
        if not exact and is_inactive(ep, now, config):
            continue
        act_mult = 0.8 + 0.2 * act
        cong, cong_detail = congruence(query, ep)
        cong_mult = congruence_multiplier(cong, config)
        final = score * act_mult * cong_mult
        candidates.append({
            "episode_id": ep["id"],
            "score": round(score, 4),
            "final_score": round(final, 4),
            "comparable_fields": comp,
            "reason": similarity_reason(comp),
            "activity": round(act, 4),
            "classification": classify(score, config),
            "capped": capped,
            "congruence": round(cong, 4),
            "congruence_multiplier": round(cong_mult, 4),
            "congruence_detail": cong_detail,
            "ranking_detail": (
                f"final = score {score:.4f} x activity {act_mult:.4f} "
                f"x congruence {cong_mult:.4f} = {final:.4f} "
                f"(pleasure {cong_detail['pleasure']}, "
                f"arousal {cong_detail['arousal']})"),
            "voice_included": False,
        })
    candidates.sort(key=lambda c: c["final_score"], reverse=True)
    seen = set()
    deduped = []
    for cand in candidates:
        if cand["episode_id"] in seen:
            continue
        seen.add(cand["episode_id"])
        deduped.append(cand)
    # A recall hit refreshes decay from 1.0 (spec 4).
    for cand in deduped:
        ep = store.get_episode(cand["episode_id"])
        if ep is not None:
            refresh_activity(ep, now)
    store.save()
    shadow_entry = shadow_record(store, deduped, now, config)
    return {
        "candidates": deduped,
        "shadow": shadow_entry,
        "note": "这是旧感觉，不是你现在的状态",
        "dismiss_option": "都不适用",
    }


def claim_candidate(store, episode_id: str, now: datetime | None = None) -> dict:
    """Jinshan actively claims a recall candidate in the current dialogue.

    Only now may the episode's voice be brought out (spec 5, 6).
    """
    now = now or datetime.now(timezone.utc)
    ep = store.get_episode(episode_id, include_deleted=False)
    if ep is None:
        raise ValueError(f"episode {episode_id} not found or deleted")
    voice = effective_voice(ep)
    claim = {"episode_id": episode_id,
             "claimed_at": now.astimezone(timezone.utc).isoformat(),
             "voice_included": voice is not None}
    store.data.setdefault("recall_claims", []).append(claim)
    store.save()
    return {"episode_id": episode_id, "voice": voice, "claimed_at": claim["claimed_at"]}
