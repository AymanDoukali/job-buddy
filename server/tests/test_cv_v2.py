# ruff: noqa: F811  (the cv_env fixture is imported from test_cv_api)
"""Pipeline v2: one positioning call, one batched rewrite, risk-based verification.

A scripted AI plays the positioner, the batch writer and the correction step; real XeLaTeX compiles
the fixture master. Two different postings run against the SAME candidate profile, to show that the
positioning (title, angle, which entries carry the CV, how freely they are rewritten) really changes
the CV. With a scripted AI this proves the plumbing, not the quality of a real model."""

import pytest

from app.ai.eden import AIError, ChatResult
from app.cv import checks, risk
from app.cv.brief import JobBrief
from app.cv.plan import _RawJudgement, alias_extras
from app.cv.position import _RawPositioning, clean_positioning
from app.cv.strategy import FactPlan
from app.cv.write import _Fixes, _WrittenAll
from tests.test_cv_api import JOB, CvFakeAI, cv_env, needs_tex  # noqa: F401
from tests.test_cv_core import PROFILE
from tests.test_matching_api import get, post, save_job

JOB_B = {
    "description_text": (
        "Nous recrutons un ingénieur MLOps pour industrialiser des modèles de ranking et des "
        "pipelines CI sur GitLab."
    ),
    "language": "fr",
}


def _req(rid, term, kind, importance, quote, variants=()):
    return {
        "id": rid, "term": term, "kind": kind, "importance": importance, "quote": quote,
        "variants": list(variants),
    }  # fmt: skip


def _facts(*specs):
    return [
        {"fact_id": f, "role": r, "lines": 2, "keywords": k} for f, r, k in specs
    ]  # fmt: skip


def positioning_a() -> _RawPositioning:
    """A RAG / agents posting: the experiences carry the CV."""
    return _RawPositioning.model_validate(
        {
            "role_title": "Ingénieur IA",
            "seniority": "mid",
            "duties": ["Construire des systèmes RAG et agents"],
            "proof_expected": ["un système RAG construit"],
            "tone": "direct",
            "requirements": [
                _req("R1", "Python", "skill", "must", "agents en Python"),
                _req(
                    "R2", "RAG", "skill", "must", "systèmes RAG", ["Retrieval-Augmented Generation"]
                ),
                _req("R3", "agents", "domain", "should", "RAG et agents"),
                _req("R4", "Rust", "skill", "must", "ingénieur IA"),
                _req("R5", "Kubernetes expert", "skill", "must", "expert Kubernetes certifié"),
            ],
            "target_title": "Ingénieur IA générative (RAG et agents)",
            "angle": "Agentic RAG engineer who builds and evaluates RAG and agent systems in Python.",
            "themes": [{"name": "Agentic RAG", "requirement_ids": ["R1", "R2", "R3"]}],
            "strengths": ["RAG", "agents", "Python"],
            "takeaway": "Builds agentic RAG systems.",
            "support": [{"req_id": "R2", "fact_ids": ["E1.1", "E2.1"], "action": "emphasize"}],
            "experiences": [
                {
                    "ref": "E1",
                    "priority": 4,
                    "rewrite": "moderate",
                    "space": "same",
                    "bullets_target": 3,
                    "themes": ["Agentic RAG"],
                    "facts": _facts(
                        ("E1.1", "lead", ["RAG"]), ("E1.2", "support", []), ("E1.3", "support", [])
                    ),
                },
                {
                    "ref": "E2",
                    "priority": 5,
                    "rewrite": "heavy",
                    "space": "more",
                    "bullets_target": 2,
                    "themes": ["Agentic RAG"],
                    "facts": _facts(("E2.1", "lead", ["RAG"]), ("E2.2", "support", [])),
                },
            ],  # fmt: skip
            "projects": [
                {"ref": "P3", "priority": 3, "facts": _facts(("P3.1", "lead", []))},
                {"ref": "P2", "priority": 2, "facts": _facts(("P2.1", "support", []))},
                {"ref": "P1", "include": False, "facts": []},
            ],
            "summary_points": ["Agentic RAG engineer"],
            "skills_focus": ["Python", "RAG"],
        }
    )


def positioning_b() -> _RawPositioning:
    """An MLOps / CI posting: the SAME candidate, put forward differently."""
    return _RawPositioning.model_validate(
        {
            "role_title": "Ingénieur MLOps",
            "seniority": "mid",
            "duties": ["Industrialiser des modèles de ranking"],
            "proof_expected": ["pipelines CI"],
            "tone": "pragmatic",
            "requirements": [
                _req("R1", "MLOps", "domain", "must", "ingénieur MLOps"),
                _req("R2", "CI", "skill", "must", "pipelines CI sur GitLab"),
                _req("R3", "ranking", "domain", "should", "modèles de ranking"),
                _req("R4", "GitLab", "skill", "should", "CI sur GitLab"),
            ],
            "target_title": "Ingénieur ML / MLOps",
            "angle": "ML engineer who industrialises ranking models with CI pipelines.",
            "themes": [{"name": "Industrialisation", "requirement_ids": ["R1", "R2", "R4"]}],
            "strengths": ["CI", "GitLab", "ranking"],
            "takeaway": "Ships ML systems with CI.",
            "support": [{"req_id": "R2", "fact_ids": ["E2.3"], "action": "emphasize"}],
            "experiences": [
                {
                    "ref": "E1",
                    "priority": 2,
                    "rewrite": "light",
                    "space": "less",
                    "bullets_target": 1,
                    "facts": _facts(("E1.2", "lead", [])),
                },
                {
                    "ref": "E2",
                    "priority": 5,
                    "rewrite": "heavy",
                    "space": "more",
                    "bullets_target": 3,
                    "facts": _facts(("E2.3", "lead", ["CI", "GitLab"]), ("E2.1", "support", [])),
                },
            ],  # fmt: skip
            "projects": [
                {"ref": "P2", "priority": 5, "facts": _facts(("P2.1", "lead", []))},
                {"ref": "P3", "include": False, "facts": []},
            ],
            "summary_points": ["ML engineer shipping with CI"],
            "skills_focus": ["CI", "GitLab"],
        }
    )


def _bullet(sources, text, keywords=()):
    return {"sources": list(sources), "text": text, "keywords_used": list(keywords)}


def written_a() -> _WrittenAll:
    return _WrittenAll.model_validate(
        {
            "entries": [
                {
                    "ref": "E1",
                    "bullets": [
                        _bullet(["E1.1"], "Architecture RAG agentique avec tool calling vers des "
                                "services externes (Jira, Microsoft Teams).", ["RAG"]),
                        _bullet(["E1.2"], "Agents pilotant la plateforme en langage naturel, avec "
                                "appel d'outils métiers."),
                        # drops the qualifier the fact carries: the checks refuse it
                        _bullet(["E1.3"], "Observabilité avec Langfuse."),
                    ],
                },
                {
                    "ref": "E2",
                    "bullets": [
                        _bullet(["E2.1"], "Chatbot RAG hybride (FAISS + BM25 + RRF), déployé avec "
                                "FastAPI/Docker : 18 configurations évaluées, 86,7 % de score "
                                "composite.", ["RAG"]),
                        _bullet(["E2.2"], "Système multi-agents LangGraph : 7 agents, 13 catégories "
                                "en parallèle, 80 % de temps de production des rapports en moins."),
                    ],
                },
                {
                    "ref": "P3",
                    "stack": ["Python", "spaCy", "Rust"],
                    "bullets": [_bullet(["P3.1"], "Passerelle locale de détection de données "
                                        "personnelles basée sur spaCy (projet en cours).")],
                },
                {
                    "ref": "P2",
                    "stack": ["XGBoost", "Python"],
                    "bullets": [_bullet(["P2.1"], "Ranking ML sur ~490 actions (XGBoost) : 18,5 % "
                                        "de rendement annualisé en backtest.")],
                },
            ],
            "summary_full": "Ingénieur IA générative spécialisé en systèmes RAG et agents.",
            "summary_compact": "Ingénieur IA générative, RAG et agents.",
            "skills_full": [
                {"label": "Langages", "items": ["Python", "SQL"]},
                {"label": "IA / RAG", "items": ["RAG", "LangGraph", "LLM"]},
            ],
            "skills_compact": [
                {"label": "Langages", "items": ["Python"]},
                {"label": "IA / RAG", "items": ["RAG"]},
            ],
        }
    )  # fmt: skip


def written_b() -> _WrittenAll:
    return _WrittenAll.model_validate(
        {
            "entries": [
                {
                    "ref": "E1",
                    "bullets": [_bullet(["E1.2"], "Agents pilotant la plateforme en langage "
                                        "naturel, avec appel d'outils métiers.")],
                },
                {
                    "ref": "E2",
                    "bullets": [
                        _bullet(["E2.3"], "Pipelines CI sur GitLab : mise en place de "
                                "l'intégration continue.", ["CI", "GitLab"]),
                        _bullet(["E2.1"], "Chatbot RAG hybride (FAISS + BM25 + RRF) déployé avec "
                                "FastAPI/Docker : 18 configurations évaluées, 86,7 % de score "
                                "composite."),
                    ],
                },
                {
                    "ref": "P2",
                    "stack": ["XGBoost", "MLflow", "Python"],
                    "bullets": [_bullet(["P2.1"], "Système de ranking ML (XGBoost, MLflow) sur ~490 "
                                        "actions : 18,5 % de rendement annualisé (backtest).")],
                },
            ],
            "summary_full": "Ingénieur ML orienté industrialisation : pipelines CI et ranking.",
            "summary_compact": "Ingénieur ML, CI et ranking.",
            "skills_full": [
                {"label": "Langages", "items": ["Python"]},
                {"label": "Outils", "items": ["Docker", "FastAPI"]},
            ],
            "skills_compact": [],
        }
    )  # fmt: skip


class V2FakeAI(CvFakeAI):
    """The fake AI of the legacy tests, plus the three calls of pipeline v2."""

    def __init__(self):
        super().__init__()
        self.position_error: AIError | None = None
        self.batch_error: AIError | None = None
        self.batch_drop: set[str] = set()  # entries the batch forgets to write
        self.judge_error: AIError | None = None
        self.fixes = {  # bullet id -> the corrected wording
            "E1.b3": "Intégration de Langfuse pour l'observabilité (utilisée, non déployée en "
            "production)."
        }
        self.max_tokens: list[int | None] = []

    def _note(self, messages, schema, model, options):
        self.chat_calls.append(schema)
        self.models_used.append(model)
        self.calls.append((schema, model))
        self.options_used.append(options)
        self.prompts.append(" ".join(m["content"] for m in messages))

    def chat_json(self, messages, schema, *, model=None, retries=2, **options):
        chat = ChatResult("", "fake/chat", 100, 50, 0.002, 1)
        prompt = " ".join(m["content"] for m in messages)
        # the posting decides which scripted job this is (the candidate's own facts mention MLOps)
        b = "ingénieur MLOps pour industrialiser" in prompt.split("</posting>")[0]
        if schema is _RawPositioning:
            self._note(messages, schema, model, options)
            self.max_tokens.append(options.get("max_tokens"))
            if self.position_error:
                raise self.position_error
            return (positioning_b() if b else positioning_a()), chat
        if schema is _WrittenAll:
            b = (
                "Target title for the CV: Ingénieur ML / MLOps" in prompt
            )  # the plan, not the posting
            self._note(messages, schema, model, options)
            self.max_tokens.append(options.get("max_tokens"))
            if self.batch_error:
                raise self.batch_error
            out = written_b() if b else written_a()
            out.entries = [e for e in out.entries if e.ref not in self.batch_drop]
            return out, chat
        if schema is _Fixes:
            self._note(messages, schema, model, options)
            ids = [blk.split("]")[0].lstrip("[") for blk in messages[1]["content"].split("\n\n")]
            return _Fixes(
                fixes=[{"id": i, "text": self.fixes[i]} for i in ids if i in self.fixes]
            ), chat
        if schema is _RawJudgement and self.judge_error:
            self._note(messages, schema, model, options)
            raise self.judge_error
        return super().chat_json(messages, schema, model=model, retries=retries, **options)


@pytest.fixture
def v2_env(cv_env):
    client, _ = cv_env
    ai = V2FakeAI()
    client.app.state.ai = ai
    client.app.state.cv_config = client.app.state.cv_config.model_copy(update={"pipeline": "v2"})
    return client, ai


def tailor(client, job_id=None, force=True):
    r = post(client, f"/jobs/{job_id or client.job_id}/cv" + ("?force=true" if force else ""))
    assert r.status_code == 200, r.text
    return r.json()


def bullets_of(d):
    return {b["id"]: b for e in d["entries"] for b in e["bullets"]}


# -- the whole pipeline ----------------------------------------------------------------------
@needs_tex
def test_v2_positions_writes_in_one_call_and_spends_few_calls(v2_env):
    client, ai = v2_env
    d = tailor(client)
    calls = [c for c, _ in ai.calls]

    # One positioning call and ONE writer call replace brief, strategy, N writers and the editor.
    assert calls.count(_RawPositioning) == 1 and calls.count(_WrittenAll) == 1
    from app.cv.brief import _RawBrief
    from app.cv.edit import _RawEdit
    from app.cv.strategy import RawStrategy
    from app.cv.write import _Written
    from app.matching.llm import JobRequirements

    for legacy in (_RawBrief, RawStrategy, _Written, _RawEdit, JobRequirements):
        assert legacy not in calls
    assert len(calls) <= 6  # positioning, batch, correction, judge, composer attempt, review
    assert d["diagnostics"]["pipeline"] == "v2" and d["diagnostics"]["calls"] == len(calls)
    assert {"position", "write", "verify", "judge"} <= {
        s["name"] for s in d["diagnostics"]["stages"]
    }
    # the big calls are bounded in size
    assert set(ai.max_tokens) == {8000}

    layout = d["layout"]
    assert layout["fits"] is True and layout["pages"] == layout["master_pages"] == 1
    assert d["language"] == "fr" and [e["ref"] for e in d["entries"]][:2] == ["E1", "E2"]

    # The brief and the strategy are derived from the one call: ids renumbered, a quote that is not
    # in the posting drops the ask, the profile's evidence is computed by code.
    asks = {r["term"]: r for r in d["brief"]["requirements"]}
    assert list(asks) == ["Python", "RAG", "agents", "Rust"]  # "Kubernetes expert" has no quote
    assert asks["RAG"]["level"] == "demonstrated" and asks["Rust"]["level"] == "none"
    s = d["strategy"]
    assert s["target_title"].startswith("Ingénieur IA générative") and s["takeaway"]
    plans = {p["ref"]: p for p in s["entries"]}
    assert (plans["E2"]["rewrite"], plans["E2"]["space"], plans["E2"]["priority"]) == (
        "heavy",
        "more",
        5,
    )
    assert any(g["term"] == "Rust" for g in s["gaps"])  # a keyword ask nothing shows


@needs_tex
def test_v2_checks_refuse_a_dropped_qualifier_and_one_correction_call_fixes_it(v2_env):
    client, ai = v2_env
    d = tailor(client)
    by_id = bullets_of(d)
    # E1.b3 dropped "non déployée": refused by the deterministic qualifier check, then corrected
    # by the single batched correction call and re-checked.
    e13 = by_id["E1.b3"]
    assert e13["verification"] == "verified" and e13["problems"] == []
    assert "non déployée" in e13["tailored"]
    assert [c for c, _ in ai.calls].count(_Fixes) == 1
    assert any("a corrected one passed" in n for n in d["notes"])
    counters = {s["name"]: s["counters"] for s in d["diagnostics"]["stages"]}
    assert counters["verify"]["refused_by_checks"] == 1
    assert counters["fix_rejected"]["corrected"] == 1


@needs_tex
def test_v2_unfixable_rewrite_reverts_to_the_original_with_the_reason(v2_env):
    client, ai = v2_env
    ai.fixes = {}  # the correction call has nothing usable
    d = tailor(client)
    e13 = bullets_of(d)["E1.b3"]
    assert (e13["verification"], e13["use"]) == ("rejected", "original")
    assert any("qualifier" in p for p in e13["problems"])
    assert e13["tailored"] == "Observabilité avec Langfuse."  # kept to show what was refused


@needs_tex
def test_v2_only_risky_rewrites_reach_the_judge_and_the_judge_cannot_be_skipped_by_outage(v2_env):
    client, ai = v2_env
    d = tailor(client)
    judge_prompts = [
        p for (c, _), p in zip(ai.calls, ai.prompts, strict=True) if c is _RawJudgement
    ]
    assert len(judge_prompts) == 1  # one call for everything risky, plus the Profil
    asked = judge_prompts[0]
    assert "[E1.b2]" not in asked  # a plain paraphrase of one fact is not worth a judge call
    assert "[summary]" in asked  # the Profil always is
    c = {s["name"]: s["counters"] for s in d["diagnostics"]["stages"]}["judge"]
    assert c["judge_skipped"] >= 1 and c["judged"] >= 1

    # Judge outage: what needed the judge keeps the master's wording, the rest stays verified.
    ai.judge_error = AIError("rate-limit", "slow down")
    d2 = tailor(client)
    by_id = bullets_of(d2)
    unchecked = [
        b for b in by_id.values() if b["problems"] == ["Not checked: the AI judge was unavailable."]
    ]
    assert unchecked and all(b["use"] == "original" for b in unchecked)
    assert by_id["E1.b2"]["verification"] in ("verified", "unchanged")
    assert any("judge could not be reached" in n for n in d2["notes"])
    assert d2["summary"]["use"] == "original"  # an unjudged Profil is never used


@needs_tex
def test_two_postings_put_the_same_candidate_forward_differently(v2_env):
    client, ai = v2_env
    a = tailor(client)
    job_b = save_job(client, **JOB_B)
    b = tailor(client, job_b)

    sa, sb = a["strategy"], b["strategy"]
    assert sa["target_title"] != sb["target_title"] and sa["angle"] != sb["angle"]
    assert a["summary"]["tailored"] != b["summary"]["tailored"]
    assert "RAG" in a["summary"]["tailored"] and "CI" in b["summary"]["tailored"]
    assert a["skills"]["tailored"] != b["skills"]["tailored"]

    # Which entries carry the CV, and how much room each gets, follows the posting.
    ea = {p["ref"]: p for p in sa["entries"]}
    eb = {p["ref"]: p for p in sb["entries"]}
    assert (ea["E1"]["priority"], eb["E1"]["priority"]) == (4, 2)
    assert (ea["E1"]["space"], eb["E1"]["space"]) == ("same", "less")
    assert (ea["E1"]["rewrite"], eb["E1"]["rewrite"]) == ("moderate", "light")
    projects_a = [e["ref"] for e in a["entries"] if e["kind"] == "project" and e["included"]]
    projects_b = [e["ref"] for e in b["entries"] if e["kind"] == "project" and e["included"]]
    assert projects_a != projects_b and projects_b == ["P2"]

    # The wording of the shared entry differs: B leads with CI on GitLab, A with the chatbot.
    texts_a = [
        bl["tailored"] for bl in next(e for e in a["entries"] if e["ref"] == "E2")["bullets"]
    ]
    texts_b = [
        bl["tailored"] for bl in next(e for e in b["entries"] if e["ref"] == "E2")["bullets"]
    ]
    assert texts_a[0].startswith("Chatbot RAG") and texts_b[0].startswith("Pipelines CI")
    # And neither CV invents anything: every kept rewrite passed the checks.
    for d in (a, b):
        assert all(
            bl["verification"] != "rejected" or bl["use"] == "original"
            for e in d["entries"]
            for bl in e["bullets"]
        )


# -- every stage degrades ------------------------------------------------------------------------
@needs_tex
def test_v2_falls_back_to_the_step_by_step_pipeline_when_positioning_fails(v2_env):
    client, ai = v2_env
    ai.position_error = AIError("bad-response", "no structured output")
    d = tailor(client)
    calls = [c for c, _ in ai.calls]
    from app.cv.brief import _RawBrief
    from app.cv.strategy import RawStrategy
    from app.cv.write import _Written

    assert _RawBrief in calls and RawStrategy in calls and _Written in calls
    assert d["layout"]["fits"] is True and d["brief"] is not None
    assert any("could not position the CV in one step" in n for n in d["notes"])
    stages = {s["name"]: s for s in d["diagnostics"]["stages"]}
    assert stages["position"]["counters"]["fallback"] == 1 and stages["position"]["failed"] == 1


@needs_tex
def test_v2_falls_back_to_one_writer_per_entry_when_the_batch_fails(v2_env):
    client, ai = v2_env
    ai.batch_error = AIError("bad-response", "no structured output")
    d = tailor(client)
    from app.cv.edit import _RawEdit
    from app.cv.write import _Written

    calls = [c for c, _ in ai.calls]
    assert calls.count(_Written) == 4 and _RawEdit in calls  # E1, E2, P3, P2 + the editor
    assert any("written one by one" in n for n in d["notes"])
    assert d["layout"]["fits"] is True


@needs_tex
def test_v2_writes_an_entry_the_batch_forgot_with_its_own_writer(v2_env):
    client, ai = v2_env
    ai.batch_drop = {"P2"}
    d = tailor(client)
    from app.cv.write import _Written

    assert [c for c, _ in ai.calls].count(_Written) == 1  # only the forgotten entry
    assert any(e["ref"] == "P2" for e in d["entries"])
    stages = {s["name"]: s for s in d["diagnostics"]["stages"]}
    assert stages["write"]["counters"]["entries_rewritten_one_by_one"] == 1


# -- the draft is tied to the pipeline that made it ---------------------------------------------
@needs_tex
def test_switching_pipeline_regenerates_the_draft(cv_env):
    client, ai = cv_env
    legacy = post(client, f"/jobs/{client.job_id}/cv").json()
    assert legacy["diagnostics"]["pipeline"] == "legacy"
    client.app.state.ai = V2FakeAI()
    client.app.state.cv_config = client.app.state.cv_config.model_copy(update={"pipeline": "v2"})
    v2 = post(client, f"/jobs/{client.job_id}/cv").json()
    assert v2["id"] != legacy["id"] and v2["diagnostics"]["pipeline"] == "v2"
    assert post(client, f"/jobs/{client.job_id}/cv").json()["id"] == v2["id"]
    assert get(client, f"/jobs/{client.job_id}/cv").json()["id"] == v2["id"]


# -- positioning: what is trusted and what is not ----------------------------------------------
def _pool():
    from app.cv.facts import build_pool
    from app.cv.latex import parse_master
    from tests.test_cv_core import FIXTURE

    return build_pool(PROFILE, parse_master(FIXTURE.read_text(encoding="utf-8")))


def test_positioning_drops_unquoted_asks_renumbers_and_recomputes_evidence():
    raw = positioning_a()
    brief, evidence, strategy = clean_positioning(
        raw, job_text=JOB["description_text"], language="fr", pool=_pool(), profile=PROFILE,
        max_projects=5,
    )  # fmt: skip
    assert [r.id for r in brief.requirements] == ["R1", "R2", "R3", "R4"] and brief.dropped == 1
    assert evidence["R2"].level == "demonstrated" and evidence["R4"].level == "none"
    assert strategy.req_actions == {"R2": "emphasize"}  # the model's request ids follow the new ids
    assert [r for r, _ in strategy.projects] == ["P3", "P2"]  # P1 include=false


def test_positioning_ignores_unknown_refs_and_fact_ids_and_dedupes_redundant_facts():
    raw = positioning_a()
    raw.experiences[0].facts += [
        FactPlan(fact_id="E9.9", role="support"),
        FactPlan(fact_id="E1.1", role="support"),
    ]
    raw.experiences.append(raw.experiences[0].model_copy(update={"ref": "E42"}))
    raw.redundant = [["E1.2", "E1.3"]]  # the same proof twice: keep the first only
    _, _, strategy = clean_positioning(
        raw, job_text=JOB["description_text"], language="fr", pool=_pool(), profile=PROFILE,
        max_projects=5,
    )  # fmt: skip
    ids = [p.fact_id for p in strategy.experiences["E1"]]
    assert ids == ["E1.1", "E1.2"]  # no E9.9, no repeat of E1.1, E1.3 dropped as redundant
    assert "E42" not in strategy.experiences and "E42" not in strategy.entry_plans


def test_positioning_with_no_ask_found_in_the_posting_signals_the_fallback():
    raw = positioning_a()
    raw.requirements = [r for r in raw.requirements if r.id == "R5"]
    brief, _, strategy = clean_positioning(
        raw, job_text=JOB["description_text"], language="fr", pool=_pool(), profile=PROFILE,
        max_projects=5,
    )  # fmt: skip
    assert brief.requirements == [] and strategy.source == "master"
    assert isinstance(brief, JobBrief)


# -- the deterministic checks -----------------------------------------------------------------------
def test_legitimate_rewrites_are_no_longer_refused():
    ok = checks.check_bullet
    assert (
        ok("Détection par l'IA, 1000 requêtes, 40ms", ["Détection IA de 1 000 requêtes en 40 ms"])
        == []
    )
    assert ok("Suppression des doublons de documents", ["Dédoublonnage des documents"]) == []
    assert checks.numbers("1 000 et 12 500 000 mais 2024 150") == {
        "1000",
        "12500000",
        "2024",
        "150",
    }
    assert ok("Un nom d'outil, l'Instructor", ["Sorties structurées (Instructor)"]) == []
    # but a real invention is still refused
    assert ok("Détection par l'IA, 2000 requêtes", ["Détection IA de 1 000 requêtes"])
    assert ok("Déploiement sur Kubernetes", ["Déploiement sur Docker"])


def test_posting_spellings_of_a_keyword_the_facts_show_are_not_new_names():
    groups = [
        ["apprentissage par renforcement", "Reinforcement Learning"],
        ["Rust", "Rustlang"],
    ]
    facts = ["Projets d'apprentissage par renforcement"]
    extras = alias_extras(groups, facts)
    assert extras == ["apprentissage par renforcement", "Reinforcement Learning"]  # not Rust
    assert checks.check_bullet("Projets de Reinforcement Learning", facts) != []  # a new name
    assert checks.check_bullet("Projets de Reinforcement Learning", facts, extras) == []
    assert checks.check_bullet("Projets de Rustlang", facts, extras) != []  # still not shown


def test_lost_qualifiers_and_unsupported_scope_are_refused():
    q = checks.qualifier_problems
    assert q("Rendement de 18,5 %", ["Rendement de 18,5 % (backtest)"])
    assert not q("Rendement de 18,5 % en backtest", ["Rendement de 18,5 % (backtest)"])
    assert q("Passerelle de confidentialité", ["Passerelle de confidentialité, en cours"])
    s = checks.scope_problems
    assert s("Pilotage et mise en production d'un outil", ["Développement d'un outil"])
    assert not s("Mise en production d'un outil", ["Mise en production d'un outil interne"])
    assert s("Led a team", ["Built a tool"]) and s("Ownership de la plateforme", ["Outil"])


def test_risk_flags_what_no_check_can_vouch_for_and_skips_plain_paraphrases():
    src = ["Développement d'un système d'agents pilotant la plateforme en langage naturel"]
    plain = "Système d'agents pilotant la plateforme en langage naturel"
    assert risk.risk_reasons(plain, src, []) == []
    merged = risk.risk_reasons(plain, [*src, "Évaluation des réponses"], [])
    assert any("merges" in r for r in merged)
    causal = risk.risk_reasons(plain + ", permettant de réduire les erreurs", src, [])
    assert any("cause and effect" in r for r in causal)
    new_words = risk.risk_reasons("Industrialisation de workflows autonomes évolutifs", src, [])
    assert any("content words are new" in r for r in new_words)
    assert any("in progress" in r for r in risk.risk_reasons(plain, src, [], ongoing=True))
    assert risk.risk_reasons(plain, src, [], known_terms=[]) == []
