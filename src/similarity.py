"""Combined similarity (spec v0.3 section 3.2) — one function, shared by
recall ranking and commit duplicate checks. No second implementation.

Four steps, in order:
1. Judge emptiness (trimmed empty / null / missing counts as empty).
2. Comparable field set: a field counts only if non-empty on BOTH sides.
   Empty-vs-empty is NOT a match.
3. Normalise only over comparable fields' weights.
4. If only `feeling` is comparable, cap the score at feeling_only_cap.
"""

from __future__ import annotations

FIELDS = ("cause", "meaning", "feeling")


def is_empty(value) -> bool:
    return value is None or (isinstance(value, str) and value.strip() == "")


def comparable_fields(a: dict, b: dict) -> list:
    return [f for f in FIELDS if not is_empty(a.get(f)) and not is_empty(b.get(f))]


def combined_similarity(field_sims: dict, comparable: list, config: dict):
    """field_sims: {field: cosine or None} for comparable fields only.

    Returns (score, capped: bool). An empty comparable set scores 0 and
    flags a data anomaly (feeling is required, so this should not happen).
    """
    sim_cfg = config["similarity"]
    weights = {
        "cause": sim_cfg["weight_cause"],
        "meaning": sim_cfg["weight_meaning"],
        "feeling": sim_cfg["weight_feeling"],
    }
    if not comparable:
        return 0.0, False
    total_w = sum(weights[f] for f in comparable)
    score = sum(field_sims[f] * weights[f] for f in comparable) / total_w
    capped = False
    if comparable == ["feeling"]:
        cap = sim_cfg["feeling_only_cap"]
        if score > cap:
            score = cap
            capped = True
    return max(0.0, min(1.0, score)), capped


def classify(score: float, config: dict) -> str:
    """'prompt' / 'log' / 'ignore' — thresholds read from config only."""
    sim_cfg = config["similarity"]
    if score >= sim_cfg["prompt_threshold"]:
        return "prompt"
    if score >= sim_cfg["log_threshold"]:
        return "log"
    return "ignore"


def similarity_reason(comparable: list) -> str:
    parts = []
    if "cause" in comparable:
        parts.append("场景像")
    if "meaning" in comparable:
        parts.append("意义像")
    if "feeling" in comparable:
        parts.append("措辞像")
    return "、".join(parts) if parts else "无可比字段"
