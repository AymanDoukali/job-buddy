"""AI answers on application forms: what is checked, what never reaches the model, what is refused.

A fake AI client scripts the model's replies: no test calls Eden."""

import pytest

from app.ai.eden import ChatResult
from app.apply.llm import _RawChoice, _RawDraft, _RawVerdict
from app.config import AIConfig, ApplyConfig
from app.profile_schema import Profile

SECRETS = [
    "Secret Name",
    "secret@example.com",
    "+33 6 11 22 33 44",
    "Secretville",
    "github.com/secret",
    "SECRETNOTICE",
    "123456",
]

PROFILE = Profile.model_validate(
    {
        "summary": "Data engineer building LLM applications.",
        "identity": {
            "full_name": "Secret Name",
            "email": "secret@example.com",
            "phone": "+33 6 11 22 33 44",
            "location": "Secretville",
            "links": [{"label": "GitHub", "url": "https://github.com/secret"}],
        },
        "experiences": [
            {
                "id": "e1",
                "company": "Acme Corp",
                "title": "Data Engineer",
                "start": "2023-09",
                "end": None,
                "bullets": ["Built a RAG pipeline with Python and FastAPI serving 200 users"],
                "skills": ["Python", "FastAPI"],
            }
        ],
        "skills": [{"id": "s1", "name": "Languages", "items": ["Python", "SQL"]}],
        "preferences": {"min_salary": 123456, "notice_period": "SECRETNOTICE"},
    }
)

GOOD = "I built a RAG pipeline with Python and FastAPI at Acme Corp, close to the work Globex does."


class FakeAI:
    cfg = AIConfig(chat_model="fake/chat", embedding_model="fake/embed")

    def __init__(self, drafts=(), verdicts=(), choices=()):
        self.drafts = list(drafts)
        self.verdicts = list(verdicts)
        self.choices = list(choices)
        self.prompts: list[str] = []
        self.calls: list[str] = []

    def chat_json(self, messages, schema, *, model=None, temperature=None, timeout=None, retries=2):
        self.prompts.append(" ".join(m["content"] for m in messages))
        self.calls.append(schema.__name__)
        queue = {"_RawDraft": self.drafts, "_RawVerdict": self.verdicts, "_RawChoice": self.choices}
        return queue[schema.__name__].pop(0), ChatResult("", "fake/chat", 1, 1, 0.001, 1)


def draft(answer=GOOD, ids=("e1",), can=True, reason=""):
    return _RawDraft(can_answer=can, answer=answer, fact_ids=list(ids), reason=reason)


def faithful():
    return _RawVerdict(verdict="faithful")


def save_job(client, language="en", n=1) -> dict:
    return client.post(
        "/jobs",
        json={
            "source_url": f"https://example.com/j/{n}",
            "canonical_url": f"https://example.com/j/{n}",
            "site": "other",
            "title": "Backend Engineer",
            "company": "Globex",
            "description_text": "Globex builds logistics software. You will build Python APIs.",
            "language": language,
            "extractor": "heuristic",
            "confidence": "low",
        },
        headers=client.bearer,
    ).json()["job"]


@pytest.fixture
def setup(client):
    """A saved job (English posting) and a saved profile."""
    client.job = save_job(client)
    client.put("/profile", json=PROFILE.model_dump(mode="json"), headers=client.bearer)
    return client


def ask(client, ai, field, regenerate=False):
    client.app.state.ai = ai
    return client.post(
        f"/jobs/{client.job['id']}/apply/draft",
        json={"field": field, "regenerate": regenerate},
        headers=client.bearer,
    )


WHY = {
    "id": "0:f0",
    "kind": "textarea",
    "label": "Why do you want to work at Globex?",
    "fingerprint": "w1",
}


# ------------------------------------------------------------------ open questions


def test_a_verified_draft_is_proposed_for_review(setup):
    ai = FakeAI(drafts=[draft()], verdicts=[faithful()])
    res = ask(setup, ai, WHY)
    assert res.status_code == 200
    p = res.json()
    assert (p["status"], p["value"], p["ai"]) == ("review", GOOD, "draft")
    assert p["evidence"] == ["Data Engineer — Acme Corp"]
    assert "AI draft" in p["source"]
    assert ai.calls == ["_RawDraft", "_RawVerdict"]


def test_a_message_to_the_recruiter_can_be_drafted_on_request(setup):
    field = {
        "id": "0:f1",
        "kind": "textarea",
        "label": "Pour personnaliser votre message au recruteur cliquez ici !",
        "fingerprint": "m1",
    }
    ai = FakeAI(drafts=[draft()], verdicts=[faithful()])
    res = ask(setup, ai, field)
    assert res.status_code == 200
    assert (res.json()["status"], res.json()["ai"]) == ("review", "draft")


def test_nothing_personal_reaches_the_model(setup):
    ai = FakeAI(drafts=[draft()], verdicts=[faithful()])
    ask(setup, ai, WHY)
    sent = "\n".join(ai.prompts)
    for secret in SECRETS:
        assert secret not in sent
    assert "Acme Corp" in sent  # the facts themselves are sent
    assert "Why do you want to work at Globex?" in sent
    assert "<question>" in sent  # form text is delimited as data, not instructions


def test_a_made_up_figure_is_repaired_once_then_refused(setup):
    bad = draft("I built a RAG pipeline with Python at Acme Corp serving 300 users.")
    ai = FakeAI(drafts=[bad, bad])
    p = ask(setup, ai, WHY).json()
    assert p["status"] == "needs_input"
    assert p["value"] is None
    assert "Figure" in p["note"] and "300" in p["note"]
    assert ai.calls == ["_RawDraft", "_RawDraft"]  # no judge for a draft that failed the checks
    assert "failed these checks" in ai.prompts[1]


def test_a_repaired_draft_is_accepted(setup):
    bad = draft("I built a RAG pipeline with Python at Acme Corp serving 300 users.")
    ai = FakeAI(drafts=[bad, draft()], verdicts=[faithful()])
    p = ask(setup, ai, WHY).json()
    assert (p["status"], p["value"]) == ("review", GOOD)
    assert ai.calls == ["_RawDraft", "_RawDraft", "_RawVerdict"]


def test_a_tool_the_facts_do_not_name_is_refused(setup):
    bad = draft("I built a pipeline with Kubernetes and Python at Acme Corp.")
    p = ask(setup, FakeAI(drafts=[bad, bad]), WHY).json()
    assert p["status"] == "needs_input"
    assert "Kubernetes" in p["note"]


def test_an_outcome_the_facts_do_not_state_is_refused(setup):
    bad = draft("I reduced latency with a RAG pipeline in Python at Acme Corp.")
    p = ask(setup, FakeAI(drafts=[bad, bad]), WHY).json()
    assert p["status"] == "needs_input"
    assert "result" in p["note"].lower()


def test_citing_no_real_fact_is_refused(setup):
    p = ask(setup, FakeAI(drafts=[draft(ids=("zzz",)), draft(ids=())]), WHY).json()
    assert p["status"] == "needs_input"
    assert "cites no fact" in p["note"]


def test_the_model_may_say_it_cannot_answer(setup):
    ai = FakeAI(drafts=[draft("", can=False, reason="Nothing in your profile about this.")])
    p = ask(setup, ai, WHY).json()
    assert p["status"] == "needs_input"
    assert "Nothing in your profile" in p["note"]
    assert ai.calls == ["_RawDraft"]


def test_the_judge_can_refuse_a_draft_that_passed_the_word_checks(setup):
    judge = _RawVerdict(verdict="stronger", reason="a prototype became a product")
    ai = FakeAI(drafts=[draft()], verdicts=[judge])
    p = ask(setup, ai, WHY).json()
    assert p["status"] == "needs_input"
    assert "prototype became a product" in p["note"]
    # and a refusal is not cached: asking again calls the model again
    ai2 = FakeAI(drafts=[draft()], verdicts=[faithful()])
    assert ask(setup, ai2, WHY).json()["status"] == "review"


def test_a_company_claim_not_in_the_posting_is_refused(setup):
    judge = _RawVerdict(verdict="company_claim", reason="Globex is not said to be a leader")
    p = ask(setup, FakeAI(drafts=[draft()], verdicts=[judge]), WHY).json()
    assert p["status"] == "needs_input"


def test_a_verified_answer_is_cached_until_regenerated(setup):
    ai = FakeAI(drafts=[draft()], verdicts=[faithful()])
    first = ask(setup, ai, WHY).json()
    again = ask(setup, ai, WHY).json()
    assert again == first
    assert ai.calls == ["_RawDraft", "_RawVerdict"]  # no new call
    fresh = FakeAI(drafts=[draft()], verdicts=[faithful()])
    ask(setup, fresh, WHY, regenerate=True)
    assert fresh.calls == ["_RawDraft", "_RawVerdict"]


def test_a_new_profile_version_invalidates_the_cache(setup):
    ai = FakeAI(drafts=[draft(), draft()], verdicts=[faithful(), faithful()])
    ask(setup, ai, WHY)
    changed = PROFILE.model_copy(update={"summary": "Another summary"})
    setup.put("/profile", json=changed.model_dump(mode="json"), headers=setup.bearer)
    ask(setup, ai, WHY)
    assert ai.calls.count("_RawDraft") == 2


def test_the_field_limit_is_respected(setup):
    tiny = {**WHY, "maxlength": 60}
    ai = FakeAI()
    p = ask(setup, ai, tiny).json()
    assert p["status"] == "needs_input"
    assert "60 characters" in p["note"]
    assert ai.calls == []  # too short to be worth a call

    limited = {**WHY, "maxlength": 130}
    long_answer = draft(
        GOOD + " " + "I also enjoy working with Python and FastAPI at Acme Corp. " * 3
    )
    p = ask(setup, FakeAI(drafts=[long_answer, long_answer]), limited).json()
    assert p["status"] == "needs_input"
    assert "Too long" in p["note"]


def test_a_cover_letter_gets_its_greeting_and_signature_from_code(setup):
    setup.job = save_job(setup, language="fr", n=2)  # a French posting
    body = draft("J'ai conçu un pipeline RAG avec Python et FastAPI chez Acme Corp.")
    ai = FakeAI(drafts=[body], verdicts=[faithful()])
    field = {"id": "0:f0", "kind": "textarea", "label": "Lettre de motivation", "fingerprint": "l1"}
    p = ask(setup, ai, field).json()
    assert p["status"] == "review"
    assert p["value"].startswith("Madame, Monsieur,\n\n")
    assert "Cordialement,\nSecret Name" in p["value"]
    for secret in SECRETS:
        assert secret not in "\n".join(ai.prompts)  # the name was added after the model call


# ------------------------------------------------------------------ multiple choice


PYTHON_Q = {
    "id": "0:f0",
    "kind": "radio",
    "label": "Have you worked with Python in production?",
    "options": ["Yes", "No"],
    "fingerprint": "q1",
}


def test_an_option_is_chosen_only_with_a_real_quote(setup):
    choice = _RawChoice(option="Yes", fact_id="e1", quote="RAG pipeline with Python and FastAPI")
    p = ask(setup, FakeAI(choices=[choice]), PYTHON_Q).json()
    assert (p["status"], p["value"], p["ai"]) == ("review", "Yes", "choose")
    assert "RAG pipeline with Python" in p["note"]


@pytest.mark.parametrize(
    "choice",
    [
        _RawChoice(option="Yes", fact_id="e1", quote="ten years of Rust in production"),  # invented
        _RawChoice(option="Maybe", fact_id="e1", quote="RAG pipeline with Python and FastAPI"),
        _RawChoice(option="Yes", fact_id="zzz", quote="RAG pipeline with Python and FastAPI"),
        _RawChoice(option="Yes", fact_id="e1", quote=""),
        _RawChoice(option=None, reason="The facts do not say."),
    ],
)
def test_a_choice_without_evidence_is_left_to_the_user(setup, choice):
    p = ask(setup, FakeAI(choices=[choice]), PYTHON_Q).json()
    assert p["status"] == "needs_input"
    assert p["value"] is None


# ------------------------------------------------------------------ what the AI may not touch


@pytest.mark.parametrize(
    "field",
    [
        {
            "id": "x",
            "kind": "select",
            "label": "Are you legally authorized to work in the EU?",
            "options": ["Yes", "No"],
        },
        {"id": "x", "kind": "select", "label": "Gender", "options": ["Male", "Female"]},
        {"id": "x", "kind": "checkbox", "label": "I accept the privacy policy"},
        {"id": "x", "kind": "file", "label": "Votre CV"},
        {"id": "x", "kind": "text", "label": "Prénom"},  # the profile answers it
        {"id": "x", "kind": "text", "label": "Mot de passe", "input_type": "password"},
    ],
)
def test_questions_the_ai_may_not_answer_are_refused_without_a_call(setup, field):
    ai = FakeAI()
    res = ask(setup, ai, field)
    assert res.status_code == 422
    assert ai.calls == []


def test_without_an_ai_configured_the_endpoint_says_so(setup):
    setup.app.state.ai = None
    res = setup.post(
        f"/jobs/{setup.job['id']}/apply/draft", json={"field": WHY}, headers=setup.bearer
    )
    assert res.status_code == 503
    assert res.json()["error"] == "not-configured"


def test_the_endpoint_needs_the_token_a_job_and_a_profile(client):
    body = {"field": WHY}
    assert client.post("/jobs/1/apply/draft", json=body).status_code == 401
    client.app.state.ai = FakeAI()
    assert client.post("/jobs/999/apply/draft", json=body, headers=client.bearer).status_code == 404


# ------------------------------------------------------- the plan flags what the AI can do


def test_the_plan_marks_which_rows_the_ai_can_answer(setup):
    fields = [
        {"id": "0:a", "kind": "textarea", "label": "Pourquoi nous rejoindre ?"},
        {"id": "0:b", "kind": "radio", "label": "Do you know Rust?", "options": ["Yes", "No"]},
        {"id": "0:c", "kind": "select", "label": "Gender", "options": ["Male", "Female"]},
        {"id": "0:d", "kind": "textarea", "label": "Additional comments"},
        {"id": "0:e", "kind": "text", "label": "Prénom"},
    ]
    res = setup.post(
        f"/jobs/{setup.job['id']}/apply/plan", json={"fields": fields}, headers=setup.bearer
    )
    got = {p["id"]: p for p in res.json()["proposals"]}
    assert got["0:a"]["ai"] == "draft"
    assert got["0:b"]["ai"] == "choose"
    assert got["0:c"]["ai"] is None  # sensitive
    assert got["0:d"]["ai"] == "draft"  # optional comments: a button, never an automatic draft
    assert got["0:e"]["ai"] is None  # answered by the profile


# ------------------------------------------------------------------ config


def test_apply_config_roles():
    cfg = ApplyConfig(default_model="m", models={"judge": "j"})
    assert (cfg.model_for("writer"), cfg.model_for("judge")) == ("m", "j")
    with pytest.raises(ValueError, match="unknown role"):
        ApplyConfig(models={"poet": "x"})
