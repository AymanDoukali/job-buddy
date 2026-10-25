"""Scoring one job against one profile version, and storing the result."""

from datetime import UTC, datetime

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import EdenClient
from app.config import MatchConfig
from app.matching import embeddings
from app.matching.llm import extract_requirements, run_rubric
from app.matching.preferences import check_preferences, rule_deal_breakers, settle_location
from app.matching.schemas import (
    Coverage,
    ExperienceSummary,
    MatchOut,
    MatchSummary,
    Models,
    PrefCheck,
    Similarity,
    SkillHit,
    TopItem,
)
from app.matching.scoring import SCORING_VERSION, combine, verdict_for
from app.matching.skills import skill_coverage
from app.matching.texts import experience_months, job_text, profile_items
from app.models import Job, JobMatch, ProfileVersion
from app.profile_schema import Profile


def _sum_cost(*costs: float | None) -> float | None:
    known = [c for c in costs if c is not None]
    return sum(known) if known else None


def _deal_breaker_check(
    deal_breakers: list[str],
    by_rule: list[tuple[str, str]],
    by_ai: list[tuple[str, str]],
    uncertain: list[str],
) -> PrefCheck:
    """A cap needs a confirmed deal-breaker: a keyword the posting states, or an AI verdict that
    quotes the posting. An AI claim with no verifiable quote is shown but never caps the score."""
    if not deal_breakers:
        return PrefCheck(key="deal_breakers", status="n/a", detail="No deal-breakers set.")
    confirmed = [
        *(f"{d} (the posting says: “{s}”)" for d, s in by_rule),
        *(f"{d} (AI, quoting the posting: “{q}”)" for d, q in by_ai),
    ]
    if confirmed:
        return PrefCheck(
            key="deal_breakers",
            status="mismatch",
            detail="Triggered: " + "; ".join(confirmed),
            caps_score=True,
            basis="rule" if by_rule else "ai",
            evidence=(by_rule or by_ai)[0][1],
        )
    if uncertain:
        return PrefCheck(
            key="deal_breakers",
            status="uncertain",
            detail=(
                f"Possibly triggered: {'; '.join(uncertain)}. The AI could not quote the posting "
                "to support it, so it is not counted."
            ),
            basis="ai",
        )
    return PrefCheck(
        key="deal_breakers",
        status="ok",
        detail=f"None of your {len(deal_breakers)} deal-breaker(s) was found in the posting.",
    )


def compute_match(
    db: Session, client: EdenClient, job: Job, version: ProfileVersion, cfg: MatchConfig
) -> MatchOut:
    profile = Profile.model_validate(version.data)
    items = profile_items(profile)
    labels = {i.id: i.label for i in items}
    jtext = job_text(job)
    prefs = profile.preferences

    # 1. What the job asks for (LLM, cached per job text) and how much of it the profile documents.
    requirements, cost_req = extract_requirements(db, client, jtext)
    cov = skill_coverage(requirements.required_skills, requirements.nice_to_have_skills, profile)

    # 2. Semantic relevance: embeddings of the job and of the profile's prose (cached per text).
    embed_items = [i for i in items if i.embed]
    sim = Similarity(
        score=None,
        mean_top_cosine=None,
        top_items=[],
        bounds_low=cfg.cosine_low,
        bounds_high=cfg.cosine_high,
        saturated=None,
    )
    cost_emb = None
    if embed_items:
        embedded = embeddings.embed_cached(
            db, client, [embeddings.JOB_INSTRUCTION + jtext] + [i.text for i in embed_items]
        )
        cost_emb = embedded.cost
        ranked = embeddings.rank_items(
            embedded.vectors[0], embedded.vectors[1:], [i.id for i in embed_items]
        )
        top = ranked[: cfg.top_k]
        mean_top = sum(c for _, c in top) / len(top)
        sim.score = embeddings.cosine_to_score(mean_top, cfg.cosine_low, cfg.cosine_high)
        sim.mean_top_cosine = round(mean_top, 4)
        sim.saturated = embeddings.saturation(mean_top, cfg.cosine_low, cfg.cosine_high)
        sim.top_items = [TopItem(id=i, label=labels[i], cosine=round(c, 4)) for i, c in top]

    # 3. Preferences. Rules first: explicit values, and keyword deal-breakers in the posting.
    checks = check_preferences(job, prefs)
    location = next(c for c in checks if c.key == "location")
    ask_location = location.status == "uncertain" and bool(job.location)
    by_rule = rule_deal_breakers(job, prefs.deal_breakers)
    ruled = {d for d, _ in by_rule}
    ask_breakers = [d for d in prefs.deal_breakers if d not in ruled]

    # 4. The AI assessment, which also judges what rules cannot (cities vs regions, descriptive
    #    deal-breakers) and must back those judgements with quotes.
    ai = run_rubric(
        client,
        job_text=jtext,
        items=items,
        requirements=requirements,
        undocumented=cov.required_undocumented,
        total_experience_years=experience_months(profile) / 12,
        preferred_locations=prefs.locations,
        ask_location=ask_location,
        job_location=job.location,
        deal_breakers=ask_breakers,
    )
    rubric = ai.rubric
    if ask_location:
        checks = [
            settle_location(c, job, ai.location_fit) if c.key == "location" else c for c in checks
        ]
    checks.append(
        _deal_breaker_check(
            prefs.deal_breakers, by_rule, ai.confirmed_breakers, ai.uncertain_breakers
        )
    )

    unavailable = {}
    if cov.score is None:
        unavailable["coverage"] = "the posting lists no specific skills"
    if sim.score is None:
        unavailable["similarity"] = "your profile has no experience, project, education or summary"
    combined = combine(
        {"similarity": sim.score, "coverage": cov.score, "rubric": rubric.fit}, checks, unavailable
    )

    cited = {i for p in [*rubric.strengths, *rubric.gaps] for i in p.evidence_ids}
    cited |= {i for d in rubric.dimensions for i in d.evidence_ids}
    cited |= {i.id for i in sim.top_items} | set(ai.relevant_ids)
    cited |= {i for m in [*cov.required_matched, *cov.nice_matched] for i in m.evidence_ids}
    evidence = {i: labels[i] for i in cited if i in labels}

    cfg_ai = client.cfg
    return MatchOut(
        job_id=job.id,
        profile_version=version.id,
        score=combined.score,
        verdict=verdict_for(combined.score),
        base_score=combined.base,
        penalty=combined.penalty,
        capped=combined.capped,
        score_before_cap=combined.score_before_cap,
        cap=combined.cap,
        components=combined.components,
        weights_adjusted=combined.weights_adjusted,
        notes=combined.notes,
        similarity=sim,
        coverage=Coverage(
            score=cov.score,
            required_matched=[SkillHit(**vars(m)) for m in cov.required_matched],
            required_undocumented=cov.required_undocumented,
            nice_matched=[SkillHit(**vars(m)) for m in cov.nice_matched],
            nice_undocumented=cov.nice_undocumented,
            contradicted=cov.contradicted,
        ),
        preferences=checks,
        rubric=rubric,
        experience=ExperienceSummary(
            total_months=experience_months(profile),
            relevant_months=experience_months(profile, only_ids=set(ai.relevant_ids)),
            relevant_ids=ai.relevant_ids,
            required_years=requirements.min_years_experience,
        ),
        evidence=evidence,
        models=Models(chat=cfg_ai.chat_model, embedding=cfg_ai.embedding_model),
        cost_usd=_sum_cost(cost_req, cost_emb, ai.cost),
        created_at=datetime.now(UTC),
    )


def is_stale(row: JobMatch, job: Job, current_version: int) -> bool:
    return (
        row.profile_version != current_version
        or row.job_hash != job.content_hash
        or row.scoring_version != SCORING_VERSION
    )


def to_out(row: JobMatch, job: Job, current_version: int) -> MatchOut | None:
    """The stored match, or None if it was written by an older scoring whose shape has changed."""
    try:
        out = MatchOut.model_validate(row.result)
    except ValidationError:
        return None
    out.stale = is_stale(row, job, current_version)
    return out


def store(db: Session, job: Job, out: MatchOut) -> JobMatch:
    row = db.scalar(
        select(JobMatch).where(
            JobMatch.job_id == job.id, JobMatch.profile_version == out.profile_version
        )
    )
    if row is None:
        row = JobMatch(job_id=job.id, profile_version=out.profile_version)
        db.add(row)
    row.job_hash = job.content_hash
    row.scoring_version = SCORING_VERSION
    row.score = out.score
    row.result = out.model_dump(mode="json")
    row.cost_usd = out.cost_usd
    row.created_at = out.created_at
    db.commit()
    db.refresh(row)
    return row


def latest_for_job(db: Session, job_id: int) -> JobMatch | None:
    return db.scalar(
        select(JobMatch)
        .where(JobMatch.job_id == job_id)
        .order_by(JobMatch.profile_version.desc())
        .limit(1)
    )


def summaries(db: Session, jobs: list[Job], current_version: int) -> list[MatchSummary]:
    """The newest match of each job that has one."""
    rows = db.scalars(
        select(JobMatch)
        .where(JobMatch.job_id.in_([j.id for j in jobs]))
        .order_by(JobMatch.profile_version.desc())
    )
    newest: dict[int, JobMatch] = {}
    for row in rows:
        newest.setdefault(row.job_id, row)
    return [
        MatchSummary(
            job_id=job.id,
            score=newest[job.id].score,
            verdict=verdict_for(newest[job.id].score),
            stale=is_stale(newest[job.id], job, current_version),
        )
        for job in jobs
        if job.id in newest
    ]
