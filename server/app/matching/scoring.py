"""How the parts become one 0-100 score. Pure functions: no I/O, easy to test and tune.

    base    = weighted mean of the AVAILABLE parts: semantic relevance, coverage, AI assessment
    penalty = points for CONFIRMED preference mismatches (at most MAX_PENALTY)
    score   = base - penalty, then limited to DEAL_BREAKER_CAP if a deal-breaker is confirmed

A part that cannot be computed (a job listing no skills has no coverage) gives its weight back to
the others instead of counting as zero, and the result says so (`notes`, `weights_adjusted`).

What each part may count (the audit that keeps them from adding the same evidence twice):

  semantic relevance  topical/wording closeness of the posting to experiences, projects, education
                      and summary. It never sees the skills list (that is coverage's job).
  skill coverage      which required skills the profile documents, and how strongly. Only names,
                      no depth, no level.
  AI assessment       depth, relevance, seniority and transfer. It is told not to lower its scores
                      for undocumented skills, not to reward wording closeness, and to ignore every
                      preference (location, contract, salary, work mode, deal-breakers).

They still share raw material (the same experience bullets feed all three), so they are correlated;
`python -m app.evaluate report` measures how much on your own rated jobs.
"""

from dataclasses import dataclass

from app.matching.schemas import Component, PrefCheck, Verdict

SCORING_VERSION = 2  # bump when weights or logic change: stored matches then show as stale

WEIGHTS = {"similarity": 0.25, "coverage": 0.35, "rubric": 0.40}
LABELS = {
    "similarity": "Semantic relevance",
    "coverage": "Skill coverage",
    "rubric": "AI assessment",
}
DESCRIPTIONS = {
    "similarity": (
        "How close the posting's topics and wording are to your experiences, projects and "
        "education. Not a match percentage."
    ),
    "coverage": (
        "Share of the skills the job asks for that your profile documents, weighted by how "
        "strong the evidence is. Undocumented does not mean you lack the skill."
    ),
    "rubric": (
        "The AI's judgement of relevant experience, proficiency, seniority and transferable "
        "skills, from your profile only."
    ),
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


@dataclass
class Combined:
    score: int
    base: int
    penalty: int
    capped: bool
    score_before_cap: int
    cap: int | None
    components: list[Component]
    weights_adjusted: bool
    notes: list[str]


def combine(
    parts: dict[str, int | None],
    checks: list[PrefCheck],
    unavailable: dict[str, str] | None = None,
) -> Combined:
    """`unavailable` maps a part to the reason it has no score, for the notes."""
    unavailable = unavailable or {}
    available = {k: v for k, v in parts.items() if v is not None}
    total_weight = sum(WEIGHTS[k] for k in available)

    components: list[Component] = []
    for k in WEIGHTS:
        weight = WEIGHTS[k] / total_weight if k in available and total_weight else 0.0
        components.append(
            Component(
                key=k,  # type: ignore[arg-type]
                label=LABELS[k],
                description=DESCRIPTIONS[k],
                score=parts.get(k),
                default_weight=WEIGHTS[k],
                weight=round(weight, 3),
                points=round(weight * available[k], 1) if k in available else 0.0,
                available=k in available,
            )
        )
    base = (
        round(sum(v * WEIGHTS[k] for k, v in available.items()) / total_weight)
        if total_weight
        else 0
    )

    # Only a confirmed mismatch carries a penalty; the checks guarantee that, and we enforce it.
    penalty = min(MAX_PENALTY, sum(c.penalty for c in checks if c.status == "mismatch"))
    before_cap = max(0, min(100, base - penalty))
    cap_hit = any(c.caps_score and c.status == "mismatch" for c in checks)
    capped = cap_hit and before_cap > DEAL_BREAKER_CAP
    score = DEAL_BREAKER_CAP if capped else before_cap

    adjusted = any(abs(c.weight - c.default_weight) > 1e-6 for c in components if c.available)
    notes = []
    for k, why in unavailable.items():
        if k not in available:
            notes.append(f"{LABELS[k]} is unavailable ({why}).")
    if adjusted:
        shares = ", ".join(f"{c.label} {c.weight * 100:g}%" for c in components if c.available)
        notes.append(f"The base score uses only the available parts, reweighted: {shares}.")

    return Combined(
        score=score,
        base=base,
        penalty=penalty,
        capped=capped,
        score_before_cap=before_cap,
        cap=DEAL_BREAKER_CAP if cap_hit else None,
        components=components,
        weights_adjusted=adjusted,
        notes=notes,
    )
