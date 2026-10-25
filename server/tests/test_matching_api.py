import hashlib

import pytest

from app.ai.eden import AIError, ChatResult, EmbedResult
from app.config import AIConfig
from app.matching.llm import JobRequirements, _RawPoint, _RawRubric

CFG = AIConfig(chat_model="fake/chat", embedding_model="fake/embed")

JOB = {
    "source_url": "https://example.com/jobs/1",
    "site": "other",
    "title": "Ingénieur IA Générative",
    "company": "Acme",
    "location": "Nanterre",
    "employment_type": "CDI",
    "description_text": "Vous développez des applications LLM en Python et Docker. Rust apprécié.",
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


class FakeAI:
    """Stands in for EdenClient: deterministic, counts calls, records what it was sent."""

    def __init__(self):
        self.cfg = CFG
        self.embedded: list[str] = []
        self.chat_calls: list[type] = []
        self.prompts: list[str] = []
        self.rubric = _RawRubric(
            fit=80,
            summary="Good fit.",
            strengths=[
                _RawPoint(text="Built LLM apps", evidence_ids=["exp1"]),
                _RawPoint(text="Invented strength", evidence_ids=["nope"]),
            ],
            gaps=[_RawPoint(text="No Rust", evidence_ids=["ghost", "exp1"])],
            red_flags=[],
            location_fit="match",
            deal_breakers_triggered=[],
        )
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


def test_match_end_to_end(client, ai):
    save_profile(client)
    job_id = save_job(client)
    r = post(client, f"/jobs/{job_id}/match")
    assert r.status_code == 200, r.text
    m = r.json()

    assert m["profile_version"] == 1 and m["stale"] is False
    assert 0 <= m["score"] <= 100 and m["verdict"] in {"strong", "good", "partial", "weak"}
    parts = {c["key"]: c for c in m["components"]}
    assert parts["rubric"]["score"] == 80
    assert parts["coverage"]["score"] == round(100 * 2 / 3)  # Python + Docker, not Rust
    assert m["coverage"]["required_missing"] == ["Rust"]
    assert m["similarity"]["top_items"] and m["similarity"]["mean_top_cosine"] is not None

    # Strengths must cite the profile: the invented one is dropped, and bad ids are removed.
    assert [s["text"] for s in m["rubric"]["strengths"]] == ["Built LLM apps"]
    assert m["rubric"]["dropped_ungrounded"] == 1
    assert m["rubric"]["gaps"][0]["evidence_ids"] == ["exp1"]
    assert m["evidence"]["exp1"] == "AI Engineer — Geoptis"

    prefs = {p["key"]: p for p in m["preferences"]}
    assert prefs["location"]["status"] == "ok" and "AI: within" in prefs["location"]["detail"]
    assert prefs["contract"]["status"] == "ok"
    assert prefs["deal_breakers"]["status"] == "ok"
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


def test_deal_breaker_caps_score_and_unknown_names_are_ignored(client, ai):
    save_profile(client)
    ai.rubric.fit = 95
    ai.rubric.deal_breakers_triggered = ["poste sans dimension technique", "made up"]
    m = post(client, f"/jobs/{save_job(client)}/match").json()
    assert m["score"] == 25 and m["capped"] is True
    breaker = next(p for p in m["preferences"] if p["key"] == "deal_breakers")
    assert breaker["status"] == "mismatch" and "made up" not in breaker["detail"]


def test_location_no_match_and_contract_mismatch_apply_penalties(client, ai):
    save_profile(client)
    ai.rubric.location_fit = "no_match"
    m = post(client, f"/jobs/{save_job(client, employment_type='CDD')}/match").json()
    assert m["penalty"] == 30  # location 15 + contract 15
    assert m["score"] == m["base_score"] - 30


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
