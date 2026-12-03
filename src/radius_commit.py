"""radius_commit — persist a meaningful change of feeling (spec 3.4).

Duplicate check uses the single combined-similarity function (similarity.py)
against the most recent 3 non-deleted Episodes. Thresholds come from
config only. If the embedding model is unavailable, the duplicate check
itself fails closed (no fake score from any lexical fallback), but the
commit still writes the Episode: recording the feeling is the core, the
duplicate check is only a guard. The return value then says explicitly
duplicate_check: {status: "skipped", reason: "embedding_unavailable"},
logs the skip, and warns in plain words. Recall still fails closed
(spec 10). A prompt-level match warns but never blocks; a <10 minute
gap since the last commit warns but never blocks.
"""

from __future__ import annotations

from datetime import datetime, timezone

from embedding import EmbeddingUnavailableError, cosine
from schema import new_episode, parse_time, utcnow_iso, validate_commit_input
from similarity import classify, combined_similarity, comparable_fields


def _field_similarities(client, a: dict, b: dict, comparable: list) -> dict:
    texts = []
    for f in comparable:
        texts.extend([a[f], b[f]])
    vectors = client.embed(texts)
    sims = {}
    for i, f in enumerate(comparable):
        sims[f] = cosine(vectors[2 * i], vectors[2 * i + 1])
    return sims


def duplicate_check(store, validated: dict, client, config: dict) -> dict | None:
    """Best duplicate match among the last 3 non-deleted Episodes."""
    recent = store.episodes(include_deleted=False)[-config["commit"]["recent_window_count"]:]
    best = None
    for ep in reversed(recent):
        comp = comparable_fields(validated, ep)
        if not comp:
            store.append_log({"op": "similarity_anomaly", "at": utcnow_iso(),
                              "episode_id": ep["id"],
                              "detail": "no comparable fields with new commit"})
            continue
        sims = _field_similarities(client, validated, ep, comp)
        score, capped = combined_similarity(sims, comp, config)
        cand = {"episode_id": ep["id"], "score": round(score, 4),
                "comparable_fields": comp, "capped": capped,
                "classification": classify(score, config)}
        if best is None or cand["score"] > best["score"]:
            best = cand
    return best


def commit(store, data: dict, client, config: dict, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    now_iso = now.astimezone(timezone.utc).isoformat()
    validated = validate_commit_input(data)
    # Duplicate check first. If embedding is unavailable, the check is
    # skipped explicitly (no fake score, no silent skip) and the commit
    # still writes below; recall stays fail-closed.
    dup = None
    dup_check = {"status": "checked", "reason": None}
    warnings = []
    try:
        dup = duplicate_check(store, validated, client, config)
    except EmbeddingUnavailableError as exc:
        dup_check = {"status": "skipped",
                     "reason": "embedding_unavailable",
                     "detail": str(exc)}
        store.append_log({"op": "duplicate_check_skipped", "at": now_iso,
                          "reason": "embedding_unavailable",
                          "detail": str(exc)})
        warnings.append("防重复检查未做：embedding 不可用，这条已照常写入，"
                        "未用任何替代方法打分。")
    if dup is not None:
        if dup["classification"] == "prompt":
            warnings.append(
                f"跟最近的很像（相似度 {dup['score']}，"
                f"可比字段 {dup['comparable_fields']}），确定要写吗？")
        elif dup["classification"] == "log":
            store.append_log({"op": "duplicate_log", "at": now_iso,
                              "score": dup["score"],
                              "comparable_fields": dup["comparable_fields"]})
    last = store.latest_non_deleted()
    if last is not None:
        gap = (now - parse_time(last["created_at"])).total_seconds() / 60.0
        if gap < config["commit"]["min_interval_minutes"]:
            warnings.append(
                f"距离上次 commit 不到 "
                f"{config['commit']['min_interval_minutes']} 分钟，确定要写吗？")
    episode = new_episode(validated, now=now_iso)
    if validated.get("voice") is not None:
        episode["voice"]["source_episode_id"] = episode["id"]
    store.add_episode(episode)
    store.save()
    return {"episode": episode, "duplicate": dup,
            "duplicate_check": dup_check, "warnings": warnings}
