"""How the parts become one 0-100 score. Pure functions: no I/O, easy to test and tune.

    base    = weighted mean of the available parts: similarity, skill coverage, LLM rubric fit
    score   = base - penalties from preference mismatches (at most MAX_PENALTY)
    capped  = a triggered deal-breaker limits the score to DEAL_BREAKER_CAP

A part that cannot be computed (a job listing no skills has no coverage) gives its weight back to
the others instead of counting as zero.
"""

from app.matching.schemas import Component, PrefCheck, Verdict

SCORING_VERSION = 1  # bump when weights or logic change: stored matches then show as stale

WEIGHTS = {"similarity": 0.25, "coverage": 0.35, "rubric": 0.40}
LABELS = {
    "similarity": "Profile similarity",
    "coverage": "Skill coverage",
    "rubric": "AI assessment",
}
MAX_PENALTY = 40
DEAL_BREAKER_CAP = 25


def verdict_for(score: int) -> Verdict:
    if score >= 75:
        return "strong"
    if score >= 60:
        return "good"
    if score >= 40:
        return "partial"
    return "weak"


def combine(
    parts: dict[str, int | None], checks: list[PrefCheck]
) -> tuple[int, int, int, bool, list[Component]]:
    """Returns (score, base_score, penalty, capped, components)."""
    available = {k: v for k, v in parts.items() if v is not None}
    total_weight = sum(WEIGHTS[k] for k in available)
    components = [
        Component(
            key=k,  # type: ignore[arg-type]
            label=LABELS[k],
            score=parts.get(k),
            weight=round(WEIGHTS[k] / total_weight, 3) if k in available and total_weight else 0.0,
        )
        for k in WEIGHTS
    ]
    base = (
        round(sum(v * WEIGHTS[k] for k, v in available.items()) / total_weight)
        if total_weight
        else 0
    )
    penalty = min(MAX_PENALTY, sum(c.penalty for c in checks))
    score = max(0, min(100, base - penalty))
    capped = any(c.caps_score for c in checks) and score > DEAL_BREAKER_CAP
    if capped:
        score = DEAL_BREAKER_CAP
    return score, base, penalty, capped, components
