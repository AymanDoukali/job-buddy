"""Scoring one job against one profile version, and storing the result."""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import EdenClient
from app.matching import embeddings
from app.matching.llm import extract_requirements, run_rubric
from app.matching.preferences import PENALTY, check_preferences
from app.matching.schemas import (
    Coverage,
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


def _deal_breaker_check(deal_breakers: list[str], triggered: list[str]) -> PrefCheck:
    if not deal_breakers:
        return PrefCheck(key="deal_breakers", status="n/a", detail="No deal-breakers set.")
    if triggered:
        return PrefCheck(
            key="deal_breakers",
            status="mismatch",
            detail="Triggers: " + "; ".join(triggered),
            caps_score=True,
        )
    return PrefCheck(
        key="deal_breakers",
        status="ok",
        detail=f"None of your {len(deal_breakers)} deal-breaker(s) was detected (AI judgement).",
    )


def _settle_location(check: PrefCheck, fit: str) -> PrefCheck:
    """Replace the text check's 'unknown' with the AI's judgement of cities vs regions."""
    if fit == "match":
        return PrefCheck(key="location", status="ok", detail=check.detail + " AI: within them.")
    if fit == "no_match":
        return PrefCheck(
            key="location",
            status="mismatch",
            detail=check.detail + " AI: outside them.",
            penalty=PENALTY["location"],
        )
    return check


def compute_match(db: Session, client: EdenClient, job: Job, version: ProfileVersion) -> MatchOut:
    profile = Profile.model_validate(version.data)
    items = profile_items(profile)
    jtext = job_text(job)

    # 1. What the job asks for (LLM, cached per job text) and how much of it the profile shows.
    requirements, cost_req = extract_requirements(db, client, jtext)
    cov = skill_coverage(requirements.required_skills, requirements.nice_to_have_skills, profile)

    # 2. Embedding similarity between the job and the profile items (cached per text).
    embed_items = [i for i in items if i.embed]
    sim = Similarity(score=None, mean_top_cosine=None, top_items=[])
    cost_emb = None
    if embed_items:
        embedded = embeddings.embed_cached(
            db, client, [embeddings.JOB_INSTRUCTION + jtext] + [i.text for i in embed_items]
        )
        cost_emb = embedded.cost
        ranked = embeddings.rank_items(
            embedded.vectors[0], embedded.vectors[1:], [i.id for i in embed_items]
        )
        top = ranked[: embeddings.TOP_K]
        mean_top = sum(c for _, c in top) / len(top)
        labels = {i.id: i.label for i in items}
        sim = Similarity(
            score=embeddings.cosine_to_score(mean_top),
            mean_top_cosine=round(mean_top, 4),
            top_items=[TopItem(id=i, label=labels[i], cosine=round(c, 4)) for i, c in top],
        )

    # 3. Preference filters, then the rubric pass which also settles what text cannot.
    prefs = profile.preferences
    checks = check_preferences(job, prefs)
    location = next(c for c in checks if c.key == "location")
    ask_location = location.status == "unknown" and bool(job.location)
    rubric, location_fit, triggered, cost_rub = run_rubric(
        client,
        job_text=jtext,
        items=items,
        requirements=requirements,
        required_missing=cov.required_missing,
        experience_years=experience_months(profile) / 12,
        preferred_locations=prefs.locations,
        ask_location=ask_location,
        job_location=job.location,
        deal_breakers=prefs.deal_breakers,
    )
    if ask_location:
        checks = [_settle_location(c, location_fit) if c.key == "location" else c for c in checks]
    checks.append(_deal_breaker_check(prefs.deal_breakers, triggered))

    score, base, penalty, capped, components = combine(
        {"similarity": sim.score, "coverage": cov.score, "rubric": rubric.fit}, checks
    )

    cited = {i for p in [*rubric.strengths, *rubric.gaps] for i in p.evidence_ids}
    cited |= {i.id for i in sim.top_items}
    cited |= {i for m in [*cov.required_matched, *cov.nice_matched] for i in m.evidence_ids}
    evidence = {i.id: i.label for i in items if i.id in cited}

    cfg = client.cfg
    return MatchOut(
        job_id=job.id,
        profile_version=version.id,
        score=score,
        verdict=verdict_for(score),
        base_score=base,
        penalty=penalty,
        capped=capped,
        components=components,
        similarity=sim,
        coverage=Coverage(
            score=cov.score,
            required_matched=[SkillHit(**vars(m)) for m in cov.required_matched],
            required_missing=cov.required_missing,
            nice_matched=[SkillHit(**vars(m)) for m in cov.nice_matched],
            nice_missing=cov.nice_missing,
        ),
        preferences=checks,
        rubric=rubric,
        evidence=evidence,
        models=Models(chat=cfg.chat_model, embedding=cfg.embedding_model),
        cost_usd=_sum_cost(cost_req, cost_emb, cost_rub),
        created_at=datetime.now(UTC),
    )


def is_stale(row: JobMatch, job: Job, current_version: int) -> bool:
    return (
        row.profile_version != current_version
        or row.job_hash != job.content_hash
        or row.scoring_version != SCORING_VERSION
    )


def to_out(row: JobMatch, job: Job, current_version: int) -> MatchOut:
    out = MatchOut.model_validate(row.result)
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
