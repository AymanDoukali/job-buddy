import re

import pytest

from app.ai.eden import AIError, ChatResult
from app.config import AIConfig, TailorConfig
from app.db import get_session
from app.services.cv import latest_record
from app.tailor.schemas import (
    AuditAnswer,
    TailorAnalysis,
    TailorClaim,
    TailorColumn,
    TailorKeyword,
    TailorSuggestion,
    Verdict,
    WriteAnswer,
    WrittenBullet,
    WrittenEntry,
    WrittenProfil,
)
from tests.test_cv_api import cv_env, needs_tex, tex_of  # noqa: F401
from tests.test_cv_core import PROFILE
from tests.test_matching_api import get, post, save_job


def wb(text, facts, priority=3, claims=()):
    return WrittenBullet(
        text=text,
        supporting_fact_ids=list(facts),
        priority=priority,
        transformation_reason="more relevant",
        claims=[TailorClaim(kind=k, span=s) for k, s in claims],
    )


def default_answer() -> WriteAnswer:
    """E1/E2 are the fixture's two jobs, P1/P2 its two projects. Each bullet probes one rule."""
    return WriteAnswer(
        analysis=TailorAnalysis(
            company_summary="Éditeur de logiciels d'IA.",
            values=["rigueur", "livraison"],
            tone="startup",
            target_title="Ingénieur IA appliquée",
            themes=["RAG", "agents"],
            keywords=[
                TailorKeyword(term="RAG", must=True),
                TailorKeyword(term="LangGraph", must=True),
                TailorKeyword(term="Terraform", must=False),
            ],
        ),
        entries=[
            WrittenEntry(
                ref="E1",
                bullets=[
                    wb(  # faithful rewording
                        "Évolution du pipeline RAG vers une architecture RAG agentique, avec tool "
                        "calling vers Jira et Microsoft Teams.",
                        ["E1.1"],
                        5,
                    ),
                    wb(  # the auditor finds an overclaim ("non déployée en production")
                        "Intégration de Langfuse pour l'observabilité en production.", ["E1.3"], 3
                    ),
                    wb(  # an invented figure: refused by code, never sent to the auditor
                        "Développement d'agents pilotant la plateforme, avec 40 % de moins.",
                        ["E1.2"],
                        2,
                    ),
                ],
            ),
            WrittenEntry(
                ref="E2",
                bullets=[
                    wb(
                        "Chatbot RAG hybride (FAISS, BM25, RRF) : 86,7 % de score composite sur 18 "
                        "configurations, déployé avec FastAPI et Docker.",
                        ["E2.1"],
                        5,
                    ),
                    wb(  # stronger framing, declared by the writer
                        "Conception d'un système multi-agents sous LangGraph : 80 % de temps de "
                        "production en moins, 7 agents en parallèle.",
                        ["E2.2"],
                        4,
                        [("emphasis", "Conception")],
                    ),
                    wb(  # an inference: kept from "bold" up
                        "Mise en place de pipelines d'intégration continue sur GitLab.",
                        ["E2.3"],
                        2,
                        [("inference", "pipelines d'intégration continue")],
                    ),
                    wb(
                        "Déploiement du chatbot sous Kubernetes.", ["E2.1"], 1
                    ),  # a tool not in facts
                ],
            ),
            WrittenEntry(
                ref="P1",
                bullets=[
                    wb(
                        "Entraînement de modèles decoder-only de 50–150M paramètres, en cours.",
                        ["P1.1"],
                        4,
                    )
                ],
            ),
            WrittenEntry(  # the master's own wording: nothing to check
                ref="P2",
                bullets=[
                    wb(
                        "Système de ranking ML sur ~490 actions : 18,5 % de rendement annualisé "
                        "(backtest).",
                        ["P2.1"],
                        3,
                    )
                ],
            ),
        ],
        profil=WrittenProfil(
            text="Ingénieure IA spécialisée en systèmes RAG et multi-agents, en recherche d'un "
            "poste d'ingénieure IA appliquée.",
            supporting_fact_ids=["E1.1"],
        ),
        skills=[
            TailorColumn(label="Langages", items=["Python", "SQL", "Kubernetes"]),
            TailorColumn(label="ML / IA", items=["RAG", "LangGraph", "LLM"]),
        ],
        suggestions=[
            TailorSuggestion(
                suggested_claim="Monitoring of the RAG pipeline",
                related_fact_ids=["E1.1"],
                reason="The posting asks for observability.",
            )
        ],
    )


class TailorFakeAI:
    """Scripted writer and auditor; records every prompt it is sent."""

    def __init__(self):
        self.cfg = AIConfig(chat_model="fake/chat", embedding_model="fake/embed")
        self.answer = default_answer()
        self.labels: dict[str, tuple[str, str, str]] = {
            "E1.b2": ("violation", "en production", "the fact says it was not deployed"),
            "E2.b2": ("emphasis", "Conception", "the fact says development"),
            "E2.b3": ("inference", "pipelines d'intégration continue", "CI implies it"),
        }
        self.write_error: AIError | None = None
        self.audit_error: AIError | None = None
        self.calls: list[str] = []
        self.prompts: list[str] = []

    def chat_json(self, messages, schema, *, model=None, temperature=None, timeout=None,
                  max_tokens=None, retries=2):  # fmt: skip
        self.calls.append(schema.__name__)
        self.prompts.append("\n".join(m["content"] for m in messages))
        chat = ChatResult("", "fake/chat", 100, 50, 0.001, 5)
        if schema is WriteAnswer:
            if self.write_error:
                raise self.write_error
            return self.answer, chat
        assert schema is AuditAnswer
        if self.audit_error:
            raise self.audit_error
        keys = re.findall(r'<item key="([^"]+)"', messages[1]["content"])
        results = [
            Verdict(key=k, label=(lab := self.labels.get(k, ("faithful", "", "")))[0],
                    span=lab[1], why=lab[2])
            for k in keys
        ]  # fmt: skip
        return AuditAnswer(results=results), chat


@pytest.fixture
def env(cv_env):  # noqa: F811
    client, _ = cv_env
    client.app.state.tailor_config = TailorConfig()
    ai = TailorFakeAI()
    client.app.state.ai = ai
    return client, ai


def tailor(client, **query):
    q = "&".join(f"{k}={v}" for k, v in query.items())
    return post(client, f"/jobs/{client.job_id}/tailor" + (f"?{q}" if q else ""))


def bullets_of(d):
    return {b["id"]: b for e in d["entries"] for b in e["bullets"]}


@needs_tex
def test_balanced_keeps_the_faithful_flags_the_emphasis_and_refuses_the_rest(env):
    client, ai = env
    r = tailor(client)
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["level"], d["language"], d["audited"], d["stale"]) == ("balanced", "fr", True, False)
    assert ai.calls == ["WriteAnswer", "AuditAnswer"]
    assert d["layout"]["fits"] is True and d["layout"]["pages"] == 1
    b = bullets_of(d)

    assert (b["E1.b1"]["use"], b["E1.b1"]["flags"], b["E1.b1"]["audited"]) == ("tailored", [], True)
    # the auditor's refusal, with its reason
    assert b["E1.b2"]["use"] == "original" and "violation" in b["E1.b2"]["problems"][0]
    assert "not deployed" in b["E1.b2"]["problems"][0]
    # an invented figure is refused by code and never reaches the auditor
    assert b["E1.b3"]["use"] == "original" and "40" in b["E1.b3"]["problems"][0]
    assert b["E1.b3"]["audited"] is False and 'key="E1.b3"' not in ai.prompts[1]
    # emphasis is allowed at this level, shown as a flag the writer declared itself
    assert b["E2.b2"]["use"] == "tailored"
    assert [(f["kind"], f["span"], f["declared"]) for f in b["E2.b2"]["flags"]] == [
        ("emphasis", "Conception", True)
    ]
    # an inference is not (it is from "bold"); a tool the facts lack is refused by code
    assert b["E2.b3"]["use"] == "original" and "inference" in b["E2.b3"]["problems"][0]
    assert 'key="E2.b4"' not in ai.prompts[1]  # refused by code, never sent to the auditor
    assert "E2.b4" not in b  # its fallback (fact E2.1) is already said by E2.b1: not repeated

    assert d["profil"]["use"] == "tailored" and d["profil"]["audited"] is True
    assert d["skills"]["use"] == "tailored"
    assert [c["items"] for c in d["skills"]["tailored"]] == [
        ["Python", "SQL"],
        ["RAG", "LangGraph", "LLM"],
    ]
    assert any("Kubernetes" in p for p in d["skills"]["problems"])
    assert d["flag_counts"] == {"emphasis": 1, "inference": 0, "addition": 0}
    assert d["suggestions"] == []  # only the stretch level offers them
    assert d["cost_usd"] == pytest.approx(0.002)
    assert {k["term"]: (k["in_master"], k["in_cv"]) for k in d["keywords"]} == {
        "RAG": (True, True), "LangGraph": (True, True), "Terraform": (False, False),
    }  # fmt: skip

    tex = tex_of(client, d["id"])
    assert "avec tool calling vers Jira et Microsoft Teams." in tex  # the rewrite
    assert "Intégration de Langfuse pour l'observabilité en production" not in tex
    assert "Kubernetes" not in tex and "40" not in tex.split(r"\begin{document}")[1]
    assert (
        r"\cvprofile{Ingénieure IA spécialisée en systèmes RAG et multi-agents, en recherche" in tex
    )
    pdf = get(client, f"/cv/{d['id']}/pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")


@needs_tex
def test_a_higher_level_keeps_more_and_a_lower_one_keeps_less(env):
    client, ai = env
    ai.labels["E2.b4"] = ("addition", "Kubernetes", "no fact mentions it")
    ai.labels["S:kubernetes"] = ("addition", "Kubernetes", "not a skill of yours")
    ai.labels["E2.b2"] = ("emphasis", "Conception", "")
    bold = tailor(client, level="bold").json()
    b = bullets_of(bold)
    assert b["E2.b3"]["use"] == "tailored"  # the inference is kept...
    assert [(f["kind"], f["declared"]) for f in b["E2.b3"]["flags"]] == [("inference", True)]
    # ...and a name the facts lack is no longer refused by code, the auditor decides: addition = no
    assert "E2.b4" not in b  # refused (and its fallback is already said by E2.b1)
    assert 'key="E2.b4"' in ai.prompts[-1] and 'key="S:kubernetes"' in ai.prompts[-1]
    assert not any("Kubernetes" in c["items"] for c in bold["skills"]["tailored"])
    assert bold["flag_counts"] == {"emphasis": 1, "inference": 1, "addition": 0}

    strict = tailor(client, level="strict").json()
    assert strict["id"] != bold["id"]
    s = bullets_of(strict)
    assert s["E2.b2"]["use"] == "original" and "emphasis" in s["E2.b2"]["problems"][0]
    assert strict["flag_counts"] == {"emphasis": 0, "inference": 0, "addition": 0}

    stretch = tailor(client, level="stretch").json()
    assert [s["suggested_claim"] for s in stretch["suggestions"]] == [
        "Monitoring of the RAG pipeline"
    ]
    assert bullets_of(stretch)["E2.b3"]["use"] == "tailored"  # stretch keeps what bold keeps


@needs_tex
def test_the_same_inputs_give_the_same_draft_without_new_spend(env):
    client, ai = env
    first = tailor(client).json()
    assert tailor(client).json()["id"] == first["id"] and len(ai.calls) == 2
    assert tailor(client, force="true").json()["id"] != first["id"] and len(ai.calls) == 4
    assert tailor(client, level="bold").json()["id"] != first["id"]  # another level = another CV
    client.app.state.tailor_config = TailorConfig(audit=False)  # a setting that shapes the result
    assert tailor(client).json()["id"] != first["id"]


@needs_tex
def test_without_the_fact_checker_only_the_writers_declarations_are_used(env):
    client, ai = env
    ai.audit_error = AIError("network", "The AI provider is unreachable.")
    r = tailor(client)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["audited"] is False and any("fact-checker" in n for n in d["notes"])
    b = bullets_of(d)
    # what the writer declared above the level is dropped...
    assert b["E2.b3"]["use"] == "original"
    # ...and what it did not declare is kept, visibly unchecked
    assert (b["E1.b2"]["use"], b["E1.b2"]["audited"]) == ("tailored", False)
    # a name the facts lack at "bold" is not waved through when nobody could check it
    bold = tailor(client, level="bold").json()
    assert "E2.b4" not in bullets_of(bold)  # refused: nobody could check the name


@needs_tex
def test_turning_the_auditor_off_costs_one_call_less(env):
    client, ai = env
    client.app.state.tailor_config = TailorConfig(audit=False)
    tailor(client)
    assert ai.calls == ["WriteAnswer"]


@needs_tex
def test_legacy_and_new_drafts_do_not_see_each_other_but_autofill_sees_the_newest(env):
    client, ai = env
    d = tailor(client).json()
    assert get(client, f"/jobs/{client.job_id}/cv").status_code == 404  # legacy panel: nothing
    assert get(client, f"/jobs/{client.job_id}/tailor").json()["id"] == d["id"]
    r = client.put(f"/cv/{d['id']}", json={}, headers=client.bearer)
    assert r.status_code == 422  # the legacy editor refuses a new draft
    assert client.put("/tailor/9999", json={}, headers=client.bearer).status_code == 404
    session = next(client.app.dependency_overrides[get_session]())
    assert latest_record(session, client.job_id) is None  # the legacy lookup
    assert latest_record(session, client.job_id, None).engine == "tailor"


@needs_tex
def test_editing_a_draft_rebuilds_the_file_and_refuses_what_was_not_kept(env):
    client, ai = env
    d = tailor(client).json()
    e2 = next(e for e in d["entries"] if e["ref"] == "E2")

    def put(body):
        return client.put(f"/tailor/{d['id']}", json=body, headers=client.bearer)

    r = put({"entries": [{"id": e2["id"], "bullets": [{"id": "E2.b1", "included": False}]}]})
    assert r.status_code == 200, r.text
    assert bullets_of(r.json())["E2.b1"]["included"] is False
    assert "86,7" not in tex_of(client, d["id"])
    assert r.json()["keywords"] and r.json()["layout"]["fits"] is True

    refused = put({"entries": [{"id": e2["id"], "bullets": [{"id": "E2.b3", "use": "tailored"}]}]})
    assert refused.status_code == 422 and "cannot be used" in refused.json()["detail"]
    none_left = [{"id": b["id"], "included": False} for b in e2["bullets"]]
    assert put({"entries": [{"id": e2["id"], "bullets": none_left}]}).status_code == 422
    assert put({"entries": [{"id": e2["id"], "included": False}]}).status_code == 422
    assert put({"entries": [{"id": "nope"}]}).status_code == 422

    back = put({"profil": "original", "skills": "original"})
    assert back.json()["profil"]["use"] == "original"
    assert r"\cvprofile{Ingénieure IA, spécialisée" in tex_of(client, d["id"])
    assert put({"profil": "tailored"}).json()["profil"]["use"] == "tailored"


@needs_tex
def test_identity_and_preferences_never_reach_the_ai(env):
    client, ai = env
    profile = PROFILE.model_dump(mode="json")
    profile["identity"] = {
        "full_name": "Zorglub Secretmann", "email": "zorglub@secret.example", "phone": "0611223344",
        "location": "Quelque part-secret", "links": [],
    }  # fmt: skip
    profile["preferences"] = {"salary_min": 91234}
    assert client.put("/profile", json=profile, headers=client.bearer).status_code == 200
    assert tailor(client).status_code == 200
    sent = "\n".join(ai.prompts)
    for secret in ("Zorglub", "secret.example", "0611223344", "Quelque part-secret", "91234"):
        assert secret not in sent


def test_a_failing_writer_is_an_ai_error_and_stores_nothing(env):
    client, ai = env
    ai.write_error = AIError("rate-limit", "Too many requests.")
    r = tailor(client)
    assert r.status_code == 429 and r.json()["source"] == "ai"
    assert get(client, f"/jobs/{client.job_id}/tailor").status_code == 404


def test_an_empty_profile_is_a_conflict(client):
    client.app.state.ai = TailorFakeAI()
    assert post(client, f"/jobs/{save_job(client)}/tailor").status_code == 409
