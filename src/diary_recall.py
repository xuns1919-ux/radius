"""radius_diary_recall — vector recall over diary entries (added 2026-12-03,
approved by the instance owner as a v0.3 supplement).

Diary entries live in the external daily_log service and are only
ever read through src/diary.py (radius_diary_read's path). This module
adds similarity search on top of that read path: the query (feeling,
optionally cause / meaning) and every entry's content are embedded with
the same embedding module as Episode recall, and ranked by cosine
similarity through the shared similarity.combined_similarity.

Thresholds and the feeling-only cap are the same as Episode recall:
score >= prompt_threshold (0.92) is the prompt band, >= log_threshold
(0.75) the log band, below that is dropped; a query with only `feeling`
is capped at feeling_only_cap (0.74) by combined_similarity itself.
Diary recall is read-only: it writes nothing to the diary service and
no shadow entry. There is no decay / activity multiplier for diary
entries — a diary entry does not age out of being recalled.

Vector cache: entry vectors are cached in <data_dir>/diary_vectors.json
so a recall does not re-embed all entries every time. The cache key is
the entry slot (date | time | entry_index); each record stores the
vector, the sha256 of the content, and the diary_ref. A changed content
hash invalidates that entry (re-embed); slots that no longer exist are
pruned. The cache stores vectors and references only — never diary
content. A model change drops the whole cache.
"""

from __future__ import annotations

import hashlib
import json
import os

from diary import MAX_RECENT_DAYS, MAX_RECENT_ENTRIES
from embedding import cosine
from similarity import (FIELDS, classify, combined_similarity,
                        comparable_fields, is_empty, similarity_reason)

CACHE_FILENAME = "diary_vectors.json"
CACHE_VERSION = 1
EMBED_CHUNK = 64


def _slot_key(entry: dict) -> str:
    ref = entry.get("diary_ref") or {}
    raw = "|".join((str(ref.get("date", "")), str(ref.get("time", "")),
                    str(ref.get("entry_index", ""))))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _content_hash(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


class DiaryVectorCache:
    """Vector cache for diary entries, one JSON file in the data dir."""

    def __init__(self, data_dir: str):
        self.path = os.path.join(data_dir, CACHE_FILENAME)
        self.data = {"version": CACHE_VERSION, "model": None, "entries": {}}
        self._dirty = False
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                loaded = json.load(fh)
            if (isinstance(loaded, dict)
                    and loaded.get("version") == CACHE_VERSION
                    and isinstance(loaded.get("entries"), dict)):
                self.data = loaded
        except (OSError, ValueError):
            self.data = {"version": CACHE_VERSION, "model": None, "entries": {}}

    def save(self):
        if not self._dirty:
            return
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.data, fh, ensure_ascii=False)
        os.replace(tmp, self.path)
        self._dirty = False

    def vectors_for(self, entries: list, client) -> dict:
        """Return {slot_key: vector} for the given entries.

        Reuses cached vectors whose content hash still matches; embeds
        only the missing / changed / wrong-dimension ones, in chunks.
        Prunes slots that are no longer among the entries.
        """
        model = getattr(client, "model", None)
        if self.data.get("model") != model:
            self.data = {"version": CACHE_VERSION, "model": model,
                         "entries": {}}
            self._dirty = True
        cached = self.data["entries"]
        wanted = {}
        to_embed = []
        for entry in entries:
            key = _slot_key(entry)
            content = entry.get("content") or ""
            digest = _content_hash(content)
            record = cached.get(key)
            if (isinstance(record, dict)
                    and record.get("content_sha256") == digest
                    and isinstance(record.get("vector"), list)
                    and record["vector"]):
                wanted[key] = record["vector"]
            else:
                to_embed.append((key, entry, digest))
        if to_embed:
            texts = [entry.get("content") or "" for _, entry, _ in to_embed]
            vectors = _embed_all(client, texts)
            for (key, entry, digest), vec in zip(to_embed, vectors):
                cached[key] = {
                    "vector": [round(float(x), 6) for x in vec],
                    "content_sha256": digest,
                    "diary_ref": entry.get("diary_ref"),
                }
                wanted[key] = cached[key]["vector"]
            self._dirty = True
        stale = [k for k in cached if k not in wanted]
        if stale:
            for k in stale:
                del cached[k]
            self._dirty = True
        self.save()
        return wanted


def _embed_all(client, texts: list) -> list:
    """Embed unique texts in chunks; returns vectors aligned with `texts`."""
    unique = list(dict.fromkeys(texts))
    vectors = {}
    for i in range(0, len(unique), EMBED_CHUNK):
        chunk = unique[i:i + EMBED_CHUNK]
        for text, vec in zip(chunk, client.embed(chunk)):
            vectors[text] = vec
    return [vectors[t] for t in texts]


def diary_recall(adapter, query: dict, client, config: dict, data_dir: str,
                 recent_days: int = MAX_RECENT_DAYS,
                 max_entries: int = MAX_RECENT_ENTRIES) -> dict:
    """Recall diary entries similar to the query feeling.

    query: {"feeling": required, "cause": optional, "meaning": optional}.
    Returns candidates sorted by score desc, each with score,
    final_score (= score; no decay / activity for diary), classification,
    capped, comparable_fields, reason, diary_ref, date, time, content.
    """
    if not isinstance(query, dict) or is_empty(query.get("feeling")):
        raise ValueError("radius_diary_recall: feeling is required")
    recent = adapter.read_recent_diary(recent_days=recent_days,
                                       max_entries=max_entries)
    entries = recent["entries"]
    # A diary entry's only text is its content, so the comparable set is
    # just the query's non-empty fields; combined_similarity then applies
    # the same weights, renormalisation and feeling-only cap as recall.
    dummy = {f: "x" for f in FIELDS}
    comp = comparable_fields(query, dummy)
    cache = DiaryVectorCache(data_dir)
    vectors = cache.vectors_for(entries, client)
    query_vecs = {}
    if comp:
        query_vecs = dict(zip(comp, _embed_all(
            client, [query[f] for f in comp])))
    log_threshold = config["similarity"]["log_threshold"]
    candidates = []
    for entry in entries:
        key = _slot_key(entry)
        entry_vec = vectors.get(key)
        if entry_vec is None:
            continue
        field_sims = {f: cosine(query_vecs[f], entry_vec) for f in comp}
        score, capped = combined_similarity(field_sims, comp, config)
        if score < log_threshold:
            continue
        ref = entry.get("diary_ref") or {}
        candidates.append({
            "score": round(score, 4),
            "final_score": round(score, 4),
            "classification": classify(score, config),
            "capped": capped,
            "comparable_fields": comp,
            "reason": similarity_reason(comp),
            "diary_ref": ref,
            "date": ref.get("date"),
            "time": entry.get("time"),
            "content": entry.get("content"),
        })
    candidates.sort(key=lambda c: c["score"], reverse=True)
    return {
        "candidates": candidates,
        "total_entries": len(entries),
        "total_found": recent.get("total_found", len(entries)),
        "recent_days": recent.get("recent_days", recent_days),
        "max_entries": recent.get("max_entries", max_entries),
        "truncated": recent.get("truncated", False),
        "query_fields": comp,
        "note": "这是过去的日记，不是你现在的状态",
    }
