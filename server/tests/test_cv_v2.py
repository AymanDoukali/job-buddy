# ruff: noqa: F811  (the cv_env fixture is imported from test_cv_api)
"""Pipeline v2: one positioning call, one batched rewrite, risk-based verification.

A scripted AI plays the positioner, the batch writer and the correction step; real XeLaTeX compiles
the fixture master. Two different postings run against the SAME candidate profile, to show that the
positioning (title, angle, which entries carry the CV, how freely they are rewritten) really changes
the CV. With a scripted AI this proves the plumbing, not the quality of a real model."""

import pytest

from app.ai.eden import AIError, ChatResult
from app.cv import checks, risk
from app.cv import metrics as cvmetrics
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
        self.tweak_position = None  # callable(_RawPositioning) -> None, edits the scripted plan
        self.tweak_written = None  # callable(_WrittenAll) -> None, edits the scripted rewrite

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
            plan = positioning_b() if b else positioning_a()
            if self.tweak_position:
                self.tweak_position(plan)
            return plan, chat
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
            if self.tweak_written:
                self.tweak_written(out)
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
    # the recorder also counts the embedding call that ranks the facts by relevance
    assert d["diagnostics"]["pipeline"] == "v2" and d["diagnostics"]["calls"] == len(calls) + 1
    stages = {s["name"]: s for s in d["diagnostics"]["stages"]}
    assert stages["relevance"]["calls"] == 1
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
    cfg = client.app.state.cv_config
    client.app.state.cv_config = cfg.model_copy(update={"judge_all": False})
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


# -- a rewrite must not be worse than its fact ---------------------------------------------------
def test_a_true_but_vaguer_rewrite_is_refused():
    fact = "Benchmark de 18 configurations, 86,7 % de score composite, déploiement FastAPI/Docker."
    ok = "Benchmark de 18 configurations : 86,7 % de score composite, déployé avec FastAPI/Docker."
    assert checks.lost_figure_problems(ok, fact) == []
    assert checks.lost_figure_problems("Benchmark approfondi, score composite élevé.", fact)
    assert checks.filler_problems("Successfully deployed an extensive pipeline", [fact]) != []
    assert checks.filler_problems("Pipeline robuste", ["Pipeline robuste de parsing"]) == []
    assert checks.filler_problems("Déployé avec succès", ["Déployé avec succès en pilote"]) == []
    assert checks.dropped_keyword_problems("Pipeline RAG", ["RAG", "CI/CD"]) != []
    assert checks.dropped_keyword_problems("Pipeline RAG et CI/CD", ["RAG", "CI/CD"]) == []


def test_a_rewrite_that_loses_a_figure_or_a_planned_keyword_goes_back_to_the_original():
    from app.cv.plan import _RawPlan, build_entries

    pool = _pool()
    e2 = next(e for e in pool if e.ref == "E2")
    plan = _RawPlan.model_validate(
        {
            "experiences": [
                {
                    "ref": "E2",
                    "bullets": [
                        {  # figures replaced by adjectives
                            "text": "Chatbot RAG hybride avec un benchmark approfondi et un score élevé.",
                            "sources": ["E2.1"], "priority": 5,
                        },
                        {  # drops the keyword the plan said this fact carries
                            "text": "Système multi-agents : 7 agents, 13 catégories, 80 % de temps en moins.",
                            "sources": ["E2.2"], "priority": 4, "keep": ["LangGraph"],
                        },
                    ],
                }
            ]
        }
    )  # fmt: skip
    entries, _ = build_entries(pool, plan, 5, strict=True)
    bullets = {b.sources[0]: b for e in entries if e.ref == "E2" for b in e.bullets}
    assert bullets["E2.1"].verification == "rejected" and bullets["E2.1"].use == "original"
    assert any("Loses the figure" in p for p in bullets["E2.1"].problems)
    assert bullets["E2.2"].verification == "rejected"
    assert any("Drops the posting keyword" in p for p in bullets["E2.2"].problems)
    assert e2.title  # the pool entry exists


def test_an_entrys_own_title_is_not_a_name_a_rewrite_invents():
    pii = next(e for e in _pool() if e.title.startswith("Détection de PII"))
    facts = [pii.fact("P3.1")] if pii.fact("P3.1") else [f for f in pii.facts if f.kind == "bullet"]
    from app.cv.plan import check_text

    text = "Passerelle locale de détection de PII basée sur spaCy."
    assert any("PII" in p for p in checks.check_bullet(text, [f.text for f in facts], pii.skills))
    assert check_text(text, facts, [], pii.known_terms(), [], strict=True) == []


# -- the page is never left empty for lack of candidates -----------------------------------------
def test_spares_offer_the_unplanned_facts_as_lowest_priority_originals():
    from app.cv.plan import _RawPlan, add_spares, build_entries

    pool = _pool()
    plan = _RawPlan.model_validate(
        {"experiences": [{"ref": "E1", "bullets": [{"text": "Architecture RAG agentique avec "
         "tool calling vers Jira et Microsoft Teams.", "sources": ["E1.1"], "priority": 5}]}]}
    )  # fmt: skip
    entries, _ = build_entries(pool, plan, 5, strict=True)
    e1 = next(e for e in entries if e.ref == "E1")
    assert len(e1.bullets) == 1
    added = add_spares(entries, pool)
    assert added > 0 and len(e1.bullets) == 3  # E1 has three facts; two were not planned
    spare = e1.bullets[-1]
    assert (spare.verification, spare.use) == ("unchanged", "original")
    assert spare.priority in (1, 2) and spare.id == "E1.b3" and spare.sources == ["E1.3"]
    # the master's own bullets come before facts only the profile has
    assert [b.priority for b in e1.bullets[1:]] == sorted(
        (b.priority for b in e1.bullets[1:]), reverse=True
    )
    assert add_spares(entries, pool) == 0  # idempotent: nothing left to offer


@needs_tex
def test_a_thin_plan_still_gives_the_layout_enough_candidates(v2_env):
    client, ai = v2_env
    job_b = save_job(client, **JOB_B)
    d = tailor(client, job_b)
    e1 = next(e for e in d["entries"] if e["ref"] == "E1")
    # The plan asked for ONE bullet of E1 (space: less); its other facts stay on offer.
    assert len(e1["bullets"]) > 1
    assert any(b["verification"] == "unchanged" and b["priority"] <= 2 for b in e1["bullets"])
    c = {s["name"]: s["counters"] for s in d["diagnostics"]["stages"]}["verify"]
    assert c["spares_added"] >= 1
    assert d["layout"]["fits"] is True


# -- the language of the CV ------------------------------------------------------------------------
def test_the_cv_follows_the_masters_language_unless_told_otherwise():
    from types import SimpleNamespace

    from app.config import CvConfig
    from app.cv.latex import parse_master
    from app.cv.versions import signature
    from app.services.cv import cv_language
    from tests.test_cv_core import FIXTURE

    master = parse_master(FIXTURE.read_text(encoding="utf-8"))
    english_job = SimpleNamespace(language="en", description_text="We hire an AI engineer.")
    assert cv_language(CvConfig(), english_job, master) == "fr"  # the default: no translation
    assert cv_language(CvConfig(language="posting"), english_job, master) == "en"
    assert cv_language(CvConfig(language="en"), SimpleNamespace(language="fr",
                       description_text=""), master) == "en"  # fmt: skip
    assert signature(CvConfig(language="en"), "m")["digest"] != signature(CvConfig(), "m")["digest"]


def test_metrics_name_the_new_refusal_rules():
    c = cvmetrics.classify_problem
    assert c("Loses the figure(s) the fact states: 86.7.") == "lost_figure"
    assert c("Drops the posting keyword(s) the fact carries: RAG.") == "dropped_keyword"
    assert c("Uses filler the facts do not support ('successfully').") == "filler"
    assert c("Drops the qualifier 'backtest' that the cited facts carry.") == "qualifier"
    assert c("Claims a scope the cited facts do not state ('at scale').") == "scope"
    assert c("Not checked: the AI judge was unavailable.") == "unjudged"


@needs_tex
def test_by_default_the_judge_reads_every_changed_rewrite_and_the_profil_with_what_it_must_not_claim(
    v2_env,
):
    client, ai = v2_env
    d = tailor(client)
    asked = next(p for (c, _), p in zip(ai.calls, ai.prompts, strict=True) if c is _RawJudgement)
    assert "[E1.b2]" in asked and "[summary]" in asked  # even a plain paraphrase is read
    c = {s["name"]: s["counters"] for s in d["diagnostics"]["stages"]}["judge"]
    assert c["judge_skipped"] == 0 and c["judged"] >= 3
    assert "Must NOT be claimed: Rust" in asked  # an ask no fact of the profile shows


# -- reading the posting by what the job does -----------------------------------------------------
def test_an_ask_written_as_a_phrase_is_found_by_its_short_name():
    from app.cv.position import canonical_variants

    assert canonical_variants("Strong Python skills") == ["Python"]
    assert canonical_variants("Working knowledge of containerization (Docker)") == [
        "containerization",
        "Docker",
    ]
    assert canonical_variants("CI/CD pipelines") == ["CI/CD"]
    assert canonical_variants("Python") == []

    raw = positioning_a()
    raw.requirements[0].term = "Strong Python skills"  # the model wrote a sentence, not a name
    brief, evidence, _ = clean_positioning(
        raw, job_text=JOB["description_text"], language="fr", pool=_pool(), profile=PROFILE,
        max_projects=5,
    )  # fmt: skip
    assert brief.requirements[0].variants == ["Python"]
    assert evidence["R1"].level != "none"  # the profile has Python: not a false gap


def test_education_answers_a_degree_ask_and_keywords_come_from_the_evidence():
    from app.cv.position import _Support, education_facts
    from app.profile_schema import Education

    profile = PROFILE.model_copy(
        update={
            "education": [
                Education(id="edu1", school="École des Mines", degree="Diplôme d'Ingénieur",
                          field="IA", start="2023-09", end="2027-02")
            ]
        }
    )  # fmt: skip
    assert education_facts(profile) == [
        ("EDU1", "Diplôme d'Ingénieur, IA, École des Mines (2023-09 - 2027-02)")
    ]
    posting = JOB["description_text"] + " Master's degree or equivalent required."
    raw = positioning_a()
    raw.requirements.append(
        _RawPositioning.model_validate(
            {"angle": "x", "requirements": [
                _req("R9", "Master's degree", "proof", "must", "Master's degree or equivalent")
            ]}
        ).requirements[0]
    )  # fmt: skip

    def gaps(plan_raw):
        return {
            g.term
            for g in clean_positioning(
                plan_raw, job_text=posting, language="fr", pool=_pool(), profile=profile,
                max_projects=5,
            )[2].gaps
        }  # fmt: skip

    assert "Master's degree" in gaps(raw)  # nothing cited: an honest gap
    raw.support.append(_Support(req_id="R9", fact_ids=["EDU1"], action="maintain"))
    assert "Master's degree" not in gaps(raw)  # the education answers it

    # The keywords a fact carries are decided by code from the evidence, not by the model.
    raw2 = positioning_a()
    for p in raw2.experiences:
        for f in p.facts:
            f.keywords = []
    _, _, strategy = clean_positioning(
        raw2, job_text=JOB["description_text"], language="fr", pool=_pool(), profile=PROFILE,
        max_projects=5,
    )  # fmt: skip
    e11 = next(f for f in strategy.experiences["E1"] if f.fact_id == "E1.1")
    assert "RAG" in e11.keywords  # E1.1 says "pipeline RAG": R2 is shown by that fact


# -- a rewrite keeps what makes it specific, and never claims what the profile cannot back -----------
def test_a_rewrite_that_deletes_the_named_tools_is_refused():
    fact = (
        "Évolution du RAG avec tool calling vers des services externes (Jira et Microsoft Teams)."
    )
    assert (
        checks.lost_names_problems(
            "Évolution du RAG agentique avec tool calling vers Jira et Microsoft Teams.", fact
        )
        == []
    )
    gone = checks.lost_names_problems("Évolution du RAG avec tool calling vers des services.", fact)
    assert gone and "Jira" in gone[0] and "Teams" in gone[0]
    assert checks.lost_names_problems("Rien de nommé ici", "Aucun nom propre dans ce fait") == []
    # losing one name of four is tolerated, two are not
    four = "Pipeline avec Docker, FastAPI, Redis et Celery."
    assert checks.lost_names_problems("Pipeline avec Docker, FastAPI et Redis.", four) == []
    assert checks.lost_names_problems("Pipeline avec Docker et FastAPI.", four) != []


def test_text_may_not_claim_an_ask_no_fact_shows():
    groups = [["Rust", "Rustlang"], ["event-driven architecture", "architecture événementielle"]]
    assert checks.unbacked_problems("Ingénieur IA, RAG et Python", groups) == []
    assert checks.unbacked_problems("Expert Rust et RAG", groups) != []
    assert checks.unbacked_problems("Architecture événementielle", groups) != []


@needs_tex
def test_the_profil_may_use_the_plans_title_but_never_claim_an_unbacked_ask(v2_env):
    client, ai = v2_env

    def title_word(plan):
        plan.target_title = "Ingénieur IA Appliqué"

    def with_title(written):
        written.summary_full = "Ingénieur IA Appliqué spécialisé en systèmes RAG et agents."

    ai.tweak_position, ai.tweak_written = title_word, with_title
    d = tailor(client)
    assert d["summary"]["verification"] == "verified" and "Appliqué" in d["summary"]["tailored"]

    def claims_rust(written):
        written.summary_full = "Ingénieur IA générative avec une expertise Rust et RAG."

    ai.tweak_position, ai.tweak_written = None, claims_rust
    d2 = tailor(client)
    assert d2["summary"]["verification"] == "rejected" and d2["summary"]["use"] == "original"
    assert any("cannot back" in p for p in d2["summary"]["problems"])


# -- ranking the facts by meaning ----------------------------------------------------------------
def test_relevance_ranks_every_fact_and_shrinks_the_pool_the_positioner_reads(tmp_path):
    from sqlalchemy.orm import Session

    import app.models  # noqa: F401
    from app.cv.facts import describe_pool
    from app.cv.relevance import hints, rank_facts
    from app.db import Base, make_engine
    from tests.test_matching_api import FakeAI

    engine = make_engine(f"sqlite:///{(tmp_path / 'r.sqlite').as_posix()}")
    Base.metadata.create_all(engine)
    pool = _pool()
    query = "chatbot RAG hybride FAISS BM25 benchmark configurations"
    with Session(engine) as db:
        ai = FakeAI()
        rel = rank_facts(db, ai, query, pool)
        assert rel is not None
        bullets = [f.id for e in pool for f in e.facts if f.kind == "bullet"]
        assert sorted(rel.rank) == sorted(bullets)
        assert sorted(rel.rank.values()) == list(range(1, len(bullets) + 1))
        assert rel.top(1) == [min(rel.rank, key=rel.rank.get)]
        assert {rel.tier(f) for f in bullets} == {0, 1, 2}
        embedded_once = len(ai.embedded)
        rank_facts(db, ai, query, pool)
        assert len(ai.embedded) == embedded_once  # everything came from the cache
    assert "#1" in hints(rel, pool, 3)

    for e in pool:  # a real profile has long facts: that is where stubs save tokens
        for f in e.facts:
            if f.kind == "bullet" and f.latex is None:
                f.text += " Détail technique supplémentaire." * 12
    full = describe_pool(pool)
    thin = describe_pool(pool, rel.rank, full_per_entry=1)
    assert "(stub)" in thin and "[relevance #" in thin and len(thin) < len(full)
    # facts on the master CV today are never shrunk
    assert all("(stub)" not in ln for ln in thin.splitlines() if "[current CV wording]" in ln)


def test_unplanned_facts_rank_by_relevance_when_a_ranking_exists():
    from app.cv.plan import _RawPlan, add_spares, build_entries
    from app.cv.relevance import Relevance

    pool = _pool()
    plan = _RawPlan.model_validate(
        {"experiences": [{"ref": "E1", "bullets": [{"text": "Architecture RAG agentique avec "
         "tool calling vers Jira et Microsoft Teams.", "sources": ["E1.1"], "priority": 5}]}]}
    )  # fmt: skip
    entries, _ = build_entries(pool, plan, 5, strict=True)
    # E1.3 (observability) is far more relevant to this posting than E1.2
    rel = Relevance(
        score={}, rank={"E1.1": 1, "E1.3": 2, "E1.2": 9, **{f"X{i}": 3 + i for i in range(6)}}
    )
    add_spares(entries, pool, relevance=rel)
    e1 = next(e for e in entries if e.ref == "E1")
    assert [b.sources[0] for b in e1.bullets] == ["E1.1", "E1.3", "E1.2"]
    by_src = {b.sources[0]: b.priority for b in e1.bullets}
    assert by_src["E1.3"] > by_src["E1.2"]


# -- the reviewer reports, it no longer rewrites ----------------------------------------------------
@needs_tex
def test_with_review_repairs_off_the_reviewer_only_reports(v2_env):
    from app.cv.review import _RawIssue, _RawReview
    from app.cv.write import _Written

    client, ai = v2_env
    cfg = client.app.state.cv_config
    client.app.state.cv_config = cfg.model_copy(update={"review_repairs": False})
    ai.review = _RawReview(
        summary="ok", relevance=70, proof=60, clarity=60,
        issues=[_RawIssue(kind="weak_verb", target_id="E1.b1", instruction="Open with Conception")],
    )  # fmt: skip
    ai.repairs = {"E1.1": "Conception d'une architecture RAG agentique."}
    d = tailor(client)
    assert d["review"]["issues"][0]["fixed"] is False
    assert _Written not in [c for c, _ in ai.calls]  # no repair writer was asked
