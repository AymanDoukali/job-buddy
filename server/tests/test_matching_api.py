import hashlib

import pytest

from app.ai.eden import AIError, ChatResult, EmbedResult
from app.config import AIConfig, MatchConfig, settings
from app.db import make_engine
from app.matching.llm import (
    JobRequirements,
    _RawBreaker,
    _RawDimension,
    _RawGap,
    _RawRubric,
    _RawStrength,
)

CFG = AIConfig(chat_model="fake/chat", embedding_model="fake/embed")

JOB = {
    "source_url": "https://example.com/jobs/1",
    "site": "other",
    "title": "Ingénieur IA Générative",
    "company": "Acme",
    "location": "Nanterre",
    "employment_type": "CDI",
    "description_text": (
        "Vous développez des applications LLM en Python et Docker. Rust apprécié. "
        "Le poste consiste à traiter des tickets de support de niveau 1."
    ),
    "extractor": "json-ld",
    "confidence": "high",
}
PROFILE = {
    "summary": "Ingénieur IA",
    "identity": {"full_name": "Secret Name", "email": "secret@example.com"},
    "experiences": [
        {
            "id": "exp1",
            "company": "Geoptis",
            "title": "AI Engineer",
            "start": "2023-01",
            "end": "2024-01",
            "bullets": ["Développement d'applications LLM"],
            "skills": ["Python", "Docker"],
        }
    ],
    "preferences": {
        "locations": ["Nancy", "Île-de-France"],
        "contract_types": ["CDI"],
        "deal_breakers": ["Poste sans dimension technique"],
    },
}


def dim(score, ids=("exp1",)):
    return _RawDimension(score=score, reason="because", evidence_ids=list(ids))


def default_rubric():
    return _RawRubric(
        relevant_experience=dim(80),
        proficiency=dim(70),
        seniority=dim(60),
        transferability=dim(90, ids=("ghost",)),  # cites nothing real: capped to 50
        summary="Good fit.",
        relevant_experience_ids=["exp1", "ghost", "summary"],
        strengths=[
            _RawStrength(
                text="Built LLM apps",
                evidence_ids=["exp1"],
                quote="Développement d'applications LLM",
            ),
            _RawStrength(text="Invented id", evidence_ids=["nope"], quote="whatever"),
            _RawStrength(
                text="Fake quote",
                evidence_ids=["exp1"],
                quote="Dirigé une équipe de dix ingénieurs chez Google pendant cinq ans",
            ),
            _RawStrength(text="No quote", evidence_ids=["exp1"], quote=""),
        ],
        gaps=[
            _RawGap(text="No Rust", requirement="Rust", status="confirmed", evidence_ids=["ghost"]),
            _RawGap(
                text="Junior level",
                requirement="5+ years",
                status="confirmed",
                severity="major",
                evidence_ids=["exp1"],
            ),
        ],
        red_flags=[],
        location_fit="match",
        deal_breakers_triggered=[],
    )


class FakeAI:
    """Stands in for EdenClient: deterministic, counts calls, records what it was sent."""

    def __init__(self):
        self.cfg = CFG
        self.embedded: list[str] = []
        self.chat_calls: list[type] = []
        self.prompts: list[str] = []
        self.rubric = default_rubric()
        self.fail_embed: AIError | None = None

    def embed(self, texts, *, model=None):
        if self.fail_embed:
            raise self.fail_embed
        self.embedded += texts
        vectors = []
        for t in texts:  # a stable pseudo-vector per text, with shared words giving similarity
            v = [0.0] * 8
            for w in t.lower().split():
                v[int(hashlib.md5(w.encode()).hexdigest(), 16) % 8] += 1
            vectors.append(v)
        return EmbedResult(vectors=vectors, model=CFG.embedding_model, cost=0.001, latency_ms=1)

    def chat_json(self, messages, schema, *, model=None, retries=2):
        self.chat_calls.append(schema)
        self.prompts.append(" ".join(m["content"] for m in messages))
        chat = ChatResult("", "fake/chat", 1, 1, 0.002, 1)
        if schema is JobRequirements:
            return JobRequirements(
                required_skills=["Python", "Docker", "Rust"], nice_to_have_skills=[]
            ), chat
        return self.rubric, chat


@pytest.fixture
def ai(client):
    fake = FakeAI()
    client.app.state.ai = fake
    return fake


def post(client, path, body=None):
    return client.post(path, json=body, headers=client.bearer)


def get(client, path):
    return client.get(path, headers=client.bearer)


def save_profile(client, profile=PROFILE):
    assert client.put("/profile", json=profile, headers=client.bearer).status_code == 200


def save_job(client, **kw):
    return post(client, "/jobs", {**JOB, **kw}).json()["job"]["id"]


def prefs_of(m):
    return {p["key"]: p for p in m["preferences"]}


def test_match_end_to_end(client, ai):
    save_profile(client)
    job_id = save_job(client)
    r = post(client, f"/jobs/{job_id}/match")
    assert r.status_code == 200, r.text
    m = r.json()

    assert m["profile_version"] == 1 and m["stale"] is False
    assert 0 <= m["score"] <= 100 and m["verdict"] in {"strong", "good", "partial", "weak"}

    # Components: all available, default weights, and their points add up to the base score.
    parts = {c["key"]: c for c in m["components"]}
    assert m["weights_adjusted"] is False and m["notes"] == []
    assert [parts[k]["weight"] for k in ("similarity", "coverage", "rubric")] == [0.25, 0.35, 0.4]
    assert round(sum(c["points"] for c in m["components"])) == m["base_score"]
    assert parts["similarity"]["label"] == "Semantic relevance"

    # AI assessment = weighted mean of the dimensions; the ungrounded one was capped at 50.
    dims = {d["key"]: d for d in m["rubric"]["dimensions"]}
    assert dims["transferability"]["score"] == 50 and dims["transferability"]["grounded"] is False
    assert dims["relevant_experience"]["grounded"] is True
    assert (
        parts["rubric"]["score"]
        == m["rubric"]["fit"]
        == round(80 * 0.35 + 70 * 0.25 + 60 * 0.25 + 50 * 0.15)
    )

    # Coverage: Python and Docker are demonstrated, Rust is undocumented (not "lacking").
    cov = m["coverage"]
    assert parts["coverage"]["score"] == cov["score"] == round(100 * 2 / 3)
    assert {s["skill"]: s["level"] for s in cov["required_matched"]} == {
        "Python": "demonstrated",
        "Docker": "demonstrated",
    }
    assert cov["required_undocumented"] == ["Rust"] and cov["contradicted"] == []

    # Similarity is raw + bounded, and says it is not a match percentage.
    sim = m["similarity"]
    assert sim["mean_top_cosine"] is not None and (sim["bounds_low"], sim["bounds_high"]) == (
        0.3,
        0.7,
    )
    assert {t["id"] for t in sim["top_items"]} <= {
        "summary",
        "exp1",
    }  # the skills list is not embedded

    # Strengths must quote the profile text they cite: invented ids / quotes are dropped.
    assert [s["text"] for s in m["rubric"]["strengths"]] == ["Built LLM apps"]
    assert m["rubric"]["strengths"][0]["quote"] == "Développement d'applications LLM"
    assert m["rubric"]["dropped_ungrounded"] == 3
    # A "confirmed" gap needs a real profile item; otherwise it is only undocumented.
    gaps = {g["requirement"]: g for g in m["rubric"]["gaps"]}
    assert gaps["Rust"]["status"] == "not_documented" and gaps["Rust"]["evidence_ids"] == []
    assert gaps["5+ years"]["status"] == "confirmed" and gaps["5+ years"]["evidence_ids"] == [
        "exp1"
    ]
    assert m["evidence"]["exp1"] == "AI Engineer — Geoptis"

    # Relevant vs total experience: only real experience ids count ("summary" is not one).
    assert m["experience"] == {
        "total_months": 13,
        "relevant_months": 13,
        "relevant_ids": ["exp1"],
        "required_years": None,
    }

    prefs = prefs_of(m)
    assert prefs["location"]["status"] == "ok" and prefs["location"]["basis"] == "ai"
    assert prefs["contract"]["status"] == "ok" and prefs["contract"]["basis"] == "rule"
    assert prefs["deal_breakers"]["status"] == "ok"
    assert m["penalty"] == 0 and m["capped"] is False and m["cap"] is None
    assert m["cost_usd"] == pytest.approx(0.002 + 0.001 + 0.002)

    # Identity never leaves the machine.
    sent = " ".join(ai.embedded + ai.prompts)
    assert "Secret Name" not in sent and "secret@example.com" not in sent


def test_second_call_uses_stored_match_and_force_reuses_caches(client, ai):
    save_profile(client)
    job_id = save_job(client)
    first = post(client, f"/jobs/{job_id}/match").json()
    calls = (len(ai.chat_calls), len(ai.embedded))

    again = post(client, f"/jobs/{job_id}/match").json()
    assert again["created_at"] == first["created_at"]
    assert (len(ai.chat_calls), len(ai.embedded)) == calls  # no AI call at all

    forced = post(client, f"/jobs/{job_id}/match?force=true").json()
    assert forced["created_at"] != first["created_at"]
    # Requirements and every embedding were cached: only the rubric pass ran again.
    assert len(ai.chat_calls) == calls[0] + 1 and len(ai.embedded) == calls[1]
    assert forced["cost_usd"] == pytest.approx(0.002)


def test_profile_change_makes_match_stale_and_new_version_rescores(client, ai):
    save_profile(client)
    job_id = save_job(client)
    post(client, f"/jobs/{job_id}/match")

    edited = {**PROFILE, "summary": "Ingénieur IA et données"}
    save_profile(client, edited)
    stored = get(client, f"/jobs/{job_id}/match").json()
    assert stored["profile_version"] == 1 and stored["stale"] is True
    assert get(client, "/matches").json() == [
        {"job_id": job_id, "score": stored["score"], "verdict": stored["verdict"], "stale": True}
    ]

    fresh = post(client, f"/jobs/{job_id}/match").json()
    assert fresh["profile_version"] == 2 and fresh["stale"] is False
    # Only the changed summary was embedded again, not the experience.
    assert sum("Ingénieur IA et données" in t for t in ai.embedded) == 1
    assert get(client, "/matches").json()[0]["stale"] is False


def test_changed_job_content_makes_match_stale(client, ai):
    save_profile(client)
    job_id = save_job(client)
    post(client, f"/jobs/{job_id}/match")
    save_job(client, description_text=JOB["description_text"] + " Nouvelle mission.")
    assert get(client, f"/jobs/{job_id}/match").json()["stale"] is True


def test_match_from_an_older_scoring_is_ignored_not_crashed_on(client, ai):
    save_profile(client)
    job_id = save_job(client)
    post(client, f"/jobs/{job_id}/match")
    engine = make_engine(settings.db_url)
    with engine.begin() as conn:  # what a row from the previous scoring looks like
        conn.exec_driver_sql("UPDATE job_matches SET result='{\"score\": 50}', scoring_version=1")
    engine.dispose()
    assert get(client, f"/jobs/{job_id}/match").status_code == 404
    assert len(get(client, "/matches").json()) == 1  # the list only needs the stored score
    assert get(client, "/matches").json()[0]["stale"] is True
    assert post(client, f"/jobs/{job_id}/match").json()["stale"] is False  # rescored


# -- deal-breakers: a cap needs confirmation -------------------------------------------------
def test_ai_deal_breaker_without_a_quote_from_the_posting_never_caps(client, ai):
    save_profile(client)
    ai.rubric.deal_breakers_triggered = [
        _RawBreaker(deal_breaker="Poste sans dimension technique", quote=""),
        _RawBreaker(deal_breaker="made up", quote="Le poste est un poste de pure administration"),
    ]
    m = post(client, f"/jobs/{save_job(client)}/match").json()
    breaker = prefs_of(m)["deal_breakers"]
    assert breaker["status"] == "uncertain" and breaker["caps_score"] is False
    assert "made up" not in breaker["detail"] and "not counted" in breaker["detail"]
    assert m["capped"] is False and m["cap"] is None and m["score"] == m["base_score"]


def test_ai_deal_breaker_with_a_quote_found_in_the_posting_caps(client, ai):
    save_profile(client)
    quote = "traiter des tickets de support de niveau 1"
    ai.rubric.deal_breakers_triggered = [
        _RawBreaker(deal_breaker="poste sans dimension technique", quote=quote)
    ]
    m = post(client, f"/jobs/{save_job(client)}/match").json()
    breaker = prefs_of(m)["deal_breakers"]
    assert (breaker["status"], breaker["caps_score"], breaker["basis"]) == ("mismatch", True, "ai")
    assert breaker["evidence"] == quote
    assert m["capped"] is True and m["cap"] == 25 and m["score"] == 25
    assert m["score_before_cap"] == m["base_score"] > 25


def test_keyword_deal_breaker_is_decided_by_rule_and_not_asked_to_the_ai(client, ai):
    profile = {
        **PROFILE,
        "preferences": {**PROFILE["preferences"], "deal_breakers": ["astreinte", "Autre chose"]},
    }
    save_profile(client, profile)
    desc = "Vous développez des applications LLM. Astreinte une semaine sur deux."
    m = post(client, f"/jobs/{save_job(client, description_text=desc)}/match").json()
    breaker = prefs_of(m)["deal_breakers"]
    assert (breaker["status"], breaker["basis"], breaker["caps_score"]) == (
        "mismatch",
        "rule",
        True,
    )
    assert "Astreinte une semaine sur deux." in breaker["evidence"]
    assert "- astreinte" not in ai.prompts[-1] and "- Autre chose" in ai.prompts[-1]

    # The same keyword, negated in the posting, triggers nothing.
    desc = "Vous développez des applications LLM. Pas d'astreinte."
    m = post(client, f"/jobs/{save_job(client, description_text=desc)}/match?force=true").json()
    assert prefs_of(m)["deal_breakers"]["status"] == "ok"


# -- penalties: only confirmed ones ------------------------------------------------------------
def test_confirmed_contract_mismatch_is_penalised_and_explained(client, ai):
    save_profile(client)
    m = post(client, f"/jobs/{save_job(client, employment_type='CDD')}/match").json()
    contract = prefs_of(m)["contract"]
    assert (contract["status"], contract["penalty"], contract["basis"]) == ("mismatch", 15, "rule")
    assert m["penalty"] == 15 and m["score"] == m["base_score"] - 15


def test_guessed_job_fields_are_not_penalised(client, ai):
    save_profile(client)
    job = save_job(client, employment_type="CDD", confidence="low", extractor="heuristic")
    m = post(client, f"/jobs/{job}/match").json()
    contract = prefs_of(m)["contract"]
    assert (contract["status"], contract["penalty"]) == ("uncertain", 0)
    assert m["penalty"] == 0


def test_ai_location_verdict_is_penalised_only_when_the_job_is_onsite(client, ai):
    save_profile(client)
    ai.rubric.location_fit = "no_match"
    silent = post(client, f"/jobs/{save_job(client, location='Lyon')}/match").json()
    loc = prefs_of(silent)["location"]
    assert (loc["status"], loc["penalty"]) == ("uncertain", 0) and silent["penalty"] == 0

    onsite_job = save_job(
        client, source_url="https://example.com/jobs/2", location="Lyon", remote_mode="onsite",
        title="Autre poste", description_text="Une autre description.",
    )  # fmt: skip
    onsite = post(client, f"/jobs/{onsite_job}/match").json()
    loc = prefs_of(onsite)["location"]
    assert (loc["status"], loc["penalty"], loc["basis"]) == ("mismatch", 8, "ai")


# -- unavailable components ------------------------------------------------------------------
def test_job_without_skills_reweights_and_says_so(client, ai):
    save_profile(client)
    original = ai.chat_json

    def no_skills(messages, schema, **kw):
        if schema is JobRequirements:
            ai.chat_calls.append(schema)
            return JobRequirements(), ChatResult("", "fake/chat", 1, 1, 0.002, 1)
        return original(messages, schema, **kw)

    ai.chat_json = no_skills
    m = post(client, f"/jobs/{save_job(client)}/match").json()
    parts = {c["key"]: c for c in m["components"]}
    assert parts["coverage"]["available"] is False and parts["coverage"]["weight"] == 0
    assert m["weights_adjusted"] is True
    assert parts["similarity"]["weight"] == pytest.approx(0.25 / 0.65, abs=1e-3)
    assert any("Skill coverage is unavailable" in n for n in m["notes"])
    assert any("reweighted" in n for n in m["notes"])


def test_bounds_come_from_config_and_saturation_is_reported(client, ai):
    save_profile(client)
    client.app.state.match_config = MatchConfig(cosine_low=-0.5, cosine_high=0.01)
    m = post(client, f"/jobs/{save_job(client)}/match").json()
    sim = m["similarity"]
    assert (sim["bounds_low"], sim["bounds_high"]) == (-0.5, 0.01)
    assert sim["saturated"] == "high" and sim["score"] == 100  # the raw value is still shown
    assert sim["mean_top_cosine"] > 0.01


# -- errors --------------------------------------------------------------------------------------
def test_errors(client, ai):
    job_id = save_job(client)
    # No profile yet: 409 with a hint, and no AI call.
    r = post(client, f"/jobs/{job_id}/match")
    assert r.status_code == 409 and r.json()["error"] == "conflict" and r.json()["hint"]
    assert not ai.chat_calls

    assert get(client, f"/jobs/{job_id}/match").status_code == 404  # not scored yet
    assert post(client, "/jobs/999/match").status_code == 404

    save_profile(client)
    ai.fail_embed = AIError("rate-limit", "Eden AI rate limit reached (retries exhausted).", 429)
    r = post(client, f"/jobs/{job_id}/match")
    assert r.status_code == 429 and r.json()["source"] == "ai"
    assert get(client, f"/jobs/{job_id}/match").status_code == 404  # nothing half-stored


def test_ai_not_configured(client):
    save_profile(client)
    r = post(client, f"/jobs/{save_job(client)}/match")
    assert r.status_code == 503 and r.json()["error"] == "not-configured"


def test_requires_token_and_delete_removes_matches(client, ai):
    save_profile(client)
    job_id = save_job(client)
    post(client, f"/jobs/{job_id}/match")
    assert client.get(f"/jobs/{job_id}/match").status_code == 401
    assert client.get("/matches").status_code == 401
    assert client.delete(f"/jobs/{job_id}", headers=client.bearer).status_code == 204
    assert get(client, "/matches").json() == []
