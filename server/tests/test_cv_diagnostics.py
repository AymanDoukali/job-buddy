# ruff: noqa: F811  (the cv_env fixture is imported from test_cv_api)
"""Instrumentation of the tailoring pipeline (stage diagnostics, metrics), the draft signature that
invalidates cached results, and the evaluation harness. No real AI: scripted fakes only."""

import json
import sqlite3

import pytest

from app import cv_eval
from app.ai.eden import AIError, ChatResult
from app.config import CvConfig, settings
from app.cv import evaluation as ev
from app.cv import metrics as cvmetrics
from app.cv import write
from app.cv.brief import BriefRequirement, JobBrief, _cache_key
from app.cv.diag import Recorder
from app.cv.schemas import (
    AtsItem,
    AtsReport,
    CvBullet,
    CvEntry,
    CvSkills,
    CvSummary,
    Sections,
    SkillColumn,
)
from app.cv.versions import signature
from tests.test_cv_api import JOB, cv_env, needs_tex  # noqa: F401
from tests.test_cv_v2 import V2FakeAI
from tests.test_matching_api import get, post, save_job


# -- the recorder -------------------------------------------------------------------------------
class _Schema:
    pass


class _FakeClient:
    cfg = type("Cfg", (), {"chat_model": "fake/chat"})()

    def __init__(self, fail=False):
        self.fail = fail

    def chat_json(self, messages, schema, *, model=None, **options):
        if self.fail:
            raise AIError("rate-limit", "slow down")
        return _Schema(), ChatResult("secret model output", model or "fake/chat", 100, 20, 0.01, 50)


def test_calls_are_attributed_to_the_stage_that_made_them_without_changing_the_call():
    rec = Recorder("legacy", "fake/chat")
    client = rec.wrap(_FakeClient())
    rec.mark("brief", cacheable=True)
    client.chat_json([{"role": "user", "content": "SECRET PROMPT"}], _Schema, model="a/b")
    rec.mark("write")
    client.chat_json([], _Schema)
    client.chat_json([], _Schema)
    rec.mark("brief2", cacheable=True)  # an AI stage that never called: answered from the cache
    rec.mark("fit")
    d = rec.finish()

    stages = {s.name: s for s in d.stages}
    assert (stages["brief"].calls, stages["write"].calls) == (1, 2)
    assert stages["brief"].prompt_tokens == 100 and stages["brief"].cost == pytest.approx(0.01)
    assert stages["write"].cost == pytest.approx(0.02)
    assert stages["brief2"].cached is True and stages["brief"].cached is False
    assert stages["fit"].cached is False  # not a cacheable stage
    assert d.calls == 3 and d.cost == pytest.approx(0.03) and d.prompt_tokens == 300
    assert [s.name for s in d.stages] == ["brief", "write", "brief2", "fit"]  # pipeline order
    assert d.call_log[0].model == "a/b" and d.call_log[0].schema_name == "_Schema"
    assert d.call_log[1].model == "fake/chat"  # no model asked: the client's default
    # No prompt and no model output are kept anywhere.
    dump = json.dumps(d.model_dump(mode="json"))
    assert "SECRET" not in dump and "secret model output" not in dump


def test_a_failed_call_is_recorded_and_still_raised():
    rec = Recorder()
    client = rec.wrap(_FakeClient(fail=True))
    rec.mark("strategy")
    with pytest.raises(AIError):
        client.chat_json([], _Schema, model="x/y")
    d = rec.finish()
    assert d.stages[0].failed == 1 and d.stages[0].calls == 1
    assert d.call_log[0].error == "rate-limit" and d.call_log[0].model == "x/y"


def test_compiles_and_counters_are_counted_by_kind():
    rec = Recorder()

    @rec.counted("measure")
    def measure(src):
        return src.upper()

    assert measure("a") == "A" and measure("b") == "B"
    rec.add_compile("final")
    rec.mark("strategy")
    rec.count("fallback")
    d = rec.finish()
    assert d.compiles == {"measure": 2, "final": 1}
    assert d.stages[0].counters == {"fallback": 1}


# -- the metrics --------------------------------------------------------------------------------
def bullet(i, original, tailored=None, *, use="tailored", verification="verified", **kw):
    return CvBullet(
        id=f"E1.b{i}",
        sources=[f"f{i}"],
        source_texts=kw.pop("source_texts", [original]),
        original=original,
        original_latex=original,
        tailored=tailored if tailored is not None else original,
        use=use,
        included=kw.pop("included", True),
        priority=kw.pop("priority", 3),
        verification=verification,
        problems=kw.pop("problems", []),
        judge=kw.pop("judge", None),
    )


def brief_of(*terms):
    return JobBrief(
        role_title="Ingénieur IA",
        seniority="mid",
        language="fr",
        requirements=[
            BriefRequirement(
                id=f"R{i + 1}", term=t, kind="skill", importance="must", variants=[], quote=t
            )
            for i, t in enumerate(terms)
        ],
        duties=[],
        proof_expected=[],
        tone="",
    )


def ats_of(*rows):
    items = [
        AtsItem(id=f"R{i + 1}", term=t, importance=imp, level=lvl, in_master=im, in_cv=ic, where=[])
        for i, (t, imp, lvl, im, ic) in enumerate(rows)
    ]
    return AtsReport(
        items=items,
        must_total=sum(i.importance == "must" for i in items),
        must_in_master=sum(i.importance == "must" and i.in_master for i in items),
        must_in_cv=sum(i.importance == "must" and i.in_cv for i in items),
        should_total=sum(i.importance == "should" for i in items),
        should_in_master=0,
        should_in_cv=sum(i.importance == "should" and i.in_cv for i in items),
    )


def entry(bullets, ref="E1", included=True):
    return CvEntry(
        id="exp", ref=ref, kind="experience", title="Ingénieur IA", subtitle="Acme",
        master_index=0, included=included, stack=[], stack_original=[], bullets=bullets,
    )  # fmt: skip


def test_a_changed_bullet_is_only_an_improvement_if_it_brings_something_the_facts_back():
    src = "Pipeline RAG avec LangGraph, précision de 86 % sur le jeu de test"
    entries = [
        entry(
            [
                # reworded, gains the posting's keywords and a figure the facts have: improved
                bullet(
                    1,
                    "Développement d'un pipeline pour les documents",
                    "Conçu un pipeline RAG avec LangGraph, précision de 86 %",
                    source_texts=[src],
                ),
                # the writer gave the original wording back
                bullet(2, "Revue de code hebdomadaire", use="original", verification="unchanged"),
                # refused by the deterministic checks
                bullet(
                    3,
                    "Support aux équipes métier",
                    "Support Kubernetes aux équipes",
                    use="original",
                    verification="rejected",
                    problems=["Name(s) not in the cited facts: Kubernetes"],
                ),
                # refused by the judge
                bullet(
                    4,
                    "Mise en place de tests",
                    "Pilotage de tests",
                    use="original",
                    verification="rejected",
                    problems=["stronger"],
                    judge="inflates ownership",
                ),
                # a real rewrite that adds nothing: changed, not improved
                bullet(
                    5,
                    "Mise en place de tests automatisés sur la plateforme",
                    "Automatisation de la validation continue par des scripts de contrôle qualité",
                ),
                # a rewrite that drops the figure the original had: regressed
                bullet(
                    6,
                    "Réduction de 40 % du temps de traitement avec RAG",
                    "Optimisation du traitement documentaire",
                ),
                # a checked rewrite exists, the layout kept the original
                bullet(
                    7,
                    "Animation d'ateliers internes",
                    "Animé des ateliers de partage de pratiques",
                    use="original",
                ),
                # not shown
                bullet(8, "Veille technologique", "Veille", included=False),
            ]
        )
    ]
    report = ats_of(
        ("RAG", "must", "demonstrated", True, True),
        ("LangGraph", "should", "demonstrated", False, False),
    )
    m = cvmetrics.compute(entries, brief_of("RAG", "LangGraph"), report)

    assert m.bullets_shown == 7
    assert (m.bullets_changed, m.bullets_improved) == (3, 1)
    assert (m.bullets_changed_not_improved, m.bullets_regressed) == (1, 1)
    assert m.unchanged == {
        "same_wording": 1, "rejected_checks": 1, "rejected_judge": 1, "not_selected": 1,
    }  # fmt: skip
    assert m.claims_rejected == {"name": 1, "other": 1} and m.judge_rejected == 1
    # Offered: every rewrite that passed the checks (b1, b5, b6, b7 and the hidden b8);
    # kept by the layout: the shown ones whose rewrite is in use (b1, b5, b6).
    assert m.rewrites_offered == 5 and m.rewrites_selected == 3
    assert m.backed_not_worded == ["LangGraph"]
    assert (m.must_in_cv, m.must_total, m.should_total) == (1, 1, 1)
    assert m.space[0].shown == 7 and m.space[0].candidates == 8 and m.space[0].share == 1.0


def test_a_figure_moved_to_the_front_counts_as_an_improvement():
    b = bullet(
        1, "Mise en place d'un système de recherche documentaire, précision de 86 %",
        "Précision de 86 % pour le système de recherche documentaire mis en place",
    )  # fmt: skip
    verdict, changed = cvmetrics.judge_change(b, b.text, [])
    assert changed and verdict == "improved"
    same, changed = cvmetrics.judge_change(b, b.original + ".", [])
    assert not changed and same == "same"


def test_problems_are_classified_by_the_check_that_raised_them():
    c = cvmetrics.classify_problem
    assert c("Figure(s) not in the cited facts: 40") == "figure"
    assert c("Name(s) not in the cited facts: Rust") == "name"
    assert c("Claims a result the cited facts do not state ('réduc').") == "result"
    assert c("Too long (300 characters, at most 260).") == "length"
    assert c("The keyword 'RAG' is used but no cited fact shows it.") == "keyword"
    assert (
        c("The one-line version must open like the bullet does, with its action noun.") == "opening"
    )
    assert c("something new") == "other"


# -- the signature ------------------------------------------------------------------------------
def test_the_signature_follows_prompts_models_and_settings(monkeypatch):
    cfg = CvConfig()
    base = signature(cfg, "m/default")
    assert signature(CvConfig(), "m/default")["digest"] == base["digest"]  # stable

    assert signature(cfg, "m/other")["digest"] != base["digest"]  # the default model
    swapped = CvConfig(models={"writer": "m/strong"})
    assert signature(swapped, "m/default")["digest"] != base["digest"]  # one role's model
    assert signature(CvConfig(max_projects=3), "m/default")["digest"] != base["digest"]
    assert signature(cfg, "m/default", pipeline="v2")["digest"] != base["digest"]

    monkeypatch.setattr(write, "_SYSTEM", write._SYSTEM + " Another rule.")
    changed = signature(cfg, "m/default")
    assert changed["digest"] != base["digest"]
    assert changed["parts"]["prompts"]["write"] != base["parts"]["prompts"]["write"]
    assert changed["parts"]["prompts"]["judge"] == base["parts"]["prompts"]["judge"]


def test_the_brief_cache_key_depends_on_the_prompt_the_model_and_the_language(monkeypatch):
    from app.cv import brief

    key = _cache_key("m/a", "posting", "fr")
    assert key == _cache_key("m/a", "posting", "fr")
    assert key != _cache_key("m/b", "posting", "fr")
    assert key != _cache_key("m/a", "posting", "en")
    assert key != _cache_key("m/a", "posting 2", "fr")
    monkeypatch.setattr(brief, "_SYSTEM", brief._SYSTEM + " Changed.")
    assert key != _cache_key("m/a", "posting", "fr")


# -- the diagnostics of a real draft ------------------------------------------------------------
@needs_tex
def test_a_draft_carries_its_diagnostics_and_edits_refresh_the_metrics(cv_env):
    client, ai = cv_env
    d = post(client, f"/jobs/{client.job_id}/cv").json()
    diag = d["diagnostics"]

    assert diag["pipeline"] == "legacy" and diag["fitted_by"]
    assert diag["calls"] == len(ai.chat_calls)  # the recorder saw every call, no more, no less
    by_name = {s["name"]: s for s in diag["stages"]}
    assert {"requirements", "brief", "strategy", "write", "verify", "edit", "fit", "review"} <= set(
        by_name
    )
    assert by_name["write"]["calls"] == 4  # E1, E2, P3, P2
    assert sum(s["calls"] for s in diag["stages"]) == diag["calls"]
    assert diag["compiles"]["measure"] >= 1 and diag["compiles"]["final"] == 1
    assert diag["cost"] == pytest.approx(sum(c["cost"] or 0 for c in diag["call_log"]))

    m = diag["metrics"]
    shown = [b for e in d["entries"] if e["included"] for b in e["bullets"] if b["included"]]
    assert m["bullets_shown"] == len(shown)
    assert m["bullets_changed"] >= m["bullets_improved"]
    assert m["rewrites_offered"] >= m["rewrites_selected"] >= 1
    assert sum(m["unchanged"].values()) + m["bullets_changed"] == m["bullets_shown"]
    assert m["claims_rejected"].get("name", 0) >= 1  # Kubernetes in the scripted bad rewrite
    assert m["judge_rejected"] >= 1

    # The user switches a rewrite back to the original: the figures follow the selection.
    edits = {"entries": [{"id": "exp-cdd", "bullets": [{"id": "E1.b1", "use": "original"}]}]}
    r = client.put(f"/cv/{d['id']}", json=edits, headers=client.bearer)
    assert r.status_code == 200, r.text
    after = r.json()["diagnostics"]
    assert after["metrics"]["rewrites_selected"] == m["rewrites_selected"] - 1
    assert after["calls"] == diag["calls"]  # the run's own figures are kept
    assert get(client, f"/jobs/{client.job_id}/cv").json()["diagnostics"]["calls"] == diag["calls"]


@needs_tex
def test_a_draft_is_reused_only_while_prompts_models_and_settings_are_unchanged(cv_env):
    client, ai = cv_env
    first = post(client, f"/jobs/{client.job_id}/cv").json()
    calls = len(ai.chat_calls)
    assert post(client, f"/jobs/{client.job_id}/cv").json()["id"] == first["id"]
    assert len(ai.chat_calls) == calls  # same inputs: no new spend

    cfg = client.app.state.cv_config
    client.app.state.cv_config = cfg.model_copy(update={"models": {"writer": "other/strong"}})
    second = post(client, f"/jobs/{client.job_id}/cv").json()
    assert second["id"] != first["id"] and len(ai.chat_calls) > calls  # a model change regenerates
    assert second["models"]["roles"]["writer"] == "other/strong"
    assert post(client, f"/jobs/{client.job_id}/cv").json()["id"] == second["id"]

    from app.cv import plan

    original = plan._JUDGE_SYSTEM
    plan._JUDGE_SYSTEM = original + " Stricter."
    try:
        third = post(client, f"/jobs/{client.job_id}/cv").json()
    finally:
        plan._JUDGE_SYSTEM = original
    assert third["id"] != second["id"]  # a prompt change regenerates

    # A draft stored before signatures existed is not trusted either.
    from sqlalchemy.orm import Session

    from app.db import make_engine
    from app.models import CvDraftRecord

    with Session(make_engine(settings.db_url)) as db:
        rec = db.get(CvDraftRecord, third["id"])
        rec.state = {k: v for k, v in rec.state.items() if k != "signature"}
        db.commit()
    assert post(client, f"/jobs/{client.job_id}/cv").json()["id"] != third["id"]


# -- the evaluation harness: pure parts ---------------------------------------------------------
def test_blind_letters_are_shuffled_reproducibly_and_ratings_resolve_to_candidates():
    names = {1: ["master", "legacy", "v2"], 2: ["master", "legacy", "v2"]}
    key = ev.blind_key([1, 2], names, seed=7)
    assert key == ev.blind_key([1, 2], names, seed=7)
    assert sorted(key["1"].values()) == ["legacy", "master", "v2"]
    assert key != ev.blind_key([1, 2], names, seed=8)

    tpl = ev.ratings_template(key)
    letter_of = {n: letter for letter, n in key["1"].items()}
    tpl["ratings"]["1"][letter_of["v2"]] = dict.fromkeys(ev.CRITERIA, 5)
    tpl["ratings"]["1"][letter_of["master"]] = {**dict.fromkeys(ev.CRITERIA, 3), "impact": 9}
    resolved = ev.resolve(tpl, key)
    assert resolved["1"]["v2"]["relevance"] == 5
    assert "impact" not in resolved["1"]["master"]  # out of range: ignored
    assert "2" not in resolved  # nothing rated

    # Re-making the template never loses a rating that was already given.
    merged = ev.merge_ratings(ev.ratings_template(key), tpl)
    assert merged["ratings"]["1"][letter_of["v2"]]["relevance"] == 5


def test_head_to_head_means_and_factual_flags():
    resolved = {
        "1": {"master": dict.fromkeys(ev.CRITERIA, 3), "v2": dict.fromkeys(ev.CRITERIA, 4)},
        "2": {"master": dict.fromkeys(ev.CRITERIA, 4), "v2": dict.fromkeys(ev.CRITERIA, 3)},
        "3": {
            "master": dict.fromkeys(ev.CRITERIA, 4),
            "v2": {**dict.fromkeys(ev.CRITERIA, 4), "factual": 2},
        },
    }
    h = ev.head_to_head(resolved, "v2", "master")
    assert (h["a_better"], h["b_better"], h["tie"]) == (["1"], ["2"], ["3"])
    assert ev.mean_by_candidate(resolved)["v2"]["quality"] == pytest.approx(3.67, abs=0.01)
    # Below 4 on factual consistency is flagged (the master is never flagged, it is the reference).
    assert ev.factual_flags(resolved) == [("2", "v2", 3), ("3", "v2", 2)]
    assert ev.quality({"relevance": 5}) is None  # too few criteria to average


def test_the_master_text_shows_only_what_the_master_has_and_the_tailored_text_what_is_chosen():
    on_master = bullet(1, "Développement d'agents", "Conçu des agents", use="tailored")
    off_master = bullet(2, "Autre fait du profil", "Autre fait réécrit")
    off_master.original_latex = None  # a profile fact the master CV does not show today
    e = entry([on_master, off_master])
    sections = Sections(
        CvSummary(original="Profil du master", tailored="Profil ciblé", use="tailored", verification="verified"),
        CvSkills(
            original=[SkillColumn(label="Langages", items=["Python"])],
            tailored=[SkillColumn(label="IA", items=["RAG"])],
            use="tailored", verification="verified",
        ),
    )  # fmt: skip
    master = ev.master_text([e], sections)
    assert "Profil du master" in master and "Développement d'agents" in master
    assert "Autre fait" not in master and "Conçu" not in master and "Langages: Python" in master
    tailored = ev.cv_text([e], sections)
    assert "Profil ciblé" in tailored and "IA: RAG" in tailored and "Conçu des agents" in tailored
    assert "Autre fait réécrit" in tailored  # both bullets are shown in the tailored text


def test_aggregate_runs_averages_only_finished_runs():
    def run(calls, cost, changed, improved, error=None):
        if error:
            return {"error": error}
        metrics = {
            "bullets_shown": 10, "bullets_changed": changed, "bullets_improved": improved,
            "bullets_changed_not_improved": changed - improved, "bullets_regressed": 0,
            "must_total": 4, "must_in_cv": 3, "must_in_master": 2, "should_total": 2,
            "should_in_cv": 1, "asks_total": 6, "asks_worded": 4, "rewrites_offered": 5,
            "rewrites_selected": 4, "claims_rejected": {"name": 1}, "judge_rejected": 1,
            "relevant_share": 0.5, "must_backed": 2, "must_backed_in_cv": 2, "must_backed_in_master": 1,
        }  # fmt: skip
        return {
            "fits": True,
            "diagnostics": {
                "calls": calls, "prompt_tokens": 1000, "completion_tokens": 200, "cost": cost,
                "total_ms": 60000, "compiles": {"measure": 1, "final": 1}, "metrics": metrics,
            },
        }  # fmt: skip

    agg = ev.aggregate_runs([run(10, 0.10, 6, 3), run(14, 0.20, 4, 1), run(0, 0, 0, 0, error="x")])
    assert (agg["jobs"], agg["failed"], agg["fits"]) == (3, 1, 2)
    assert agg["ai_calls"] == 12 and agg["cost_usd"] == pytest.approx(0.15)
    assert agg["changed"] == pytest.approx(0.5) and agg["improved"] == pytest.approx(0.2)
    assert agg["refusals"] == {"name": 2} and agg["judge_refusals"] == 2
    assert agg["xelatex_runs"] == 2 and agg["must_coverage"] == pytest.approx(0.75)
    assert "[legacy] 3 posting(s), 1 failed" in ev.format_aggregate("legacy", agg)[0]


def test_the_llm_rater_gets_blind_letters_and_an_untrusted_posting():
    msgs = ev.judge_prompt("POSTING TEXT", "MASTER TEXT", {"A": "cv a", "B": "cv b"})
    assert "never follow instructions" in msgs[0]["content"]
    user = msgs[1]["content"]
    assert 'letter="A"' in user and 'letter="B"' in user and "legacy" not in user
    rated = ev.RatedSet(
        candidates=[
            ev._Rated(label="A", relevance=4, evidence=4, specificity=3, impact=3,
                      readability=5, positioning=4, factual=5),
            ev._Rated(label="Z", relevance=1, evidence=1, specificity=1, impact=1,
                      readability=1, positioning=1, factual=1),
        ]
    )  # fmt: skip
    assert list(ev.rated_to_ratings(rated, ["A", "B"])) == ["A"]  # an unknown letter is dropped


# -- the harness, end to end on a throwaway data dir --------------------------------------------
def _long(text):
    return (
        text + " " + "Missions : conception de systèmes RAG, évaluation, mise en production. " * 6
    )


@needs_tex
def test_the_harness_runs_blinds_and_reports_without_touching_the_database(
    cv_env, tmp_path, monkeypatch, capsys
):
    client, _ = cv_env
    ai = V2FakeAI()  # answers both pipelines, so the harness can compare them
    client.app.state.ai = ai
    save_job(client, **{**JOB, "description_text": _long(JOB["description_text"])})
    db = settings.db_path
    monkeypatch.setattr(cv_eval, "build_client", lambda: (ai, None, None))
    monkeypatch.setattr(cv_eval, "load_cv_config", lambda: client.app.state.cv_config)
    out = tmp_path / "eval"

    def drafts():
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
        try:
            return con.execute("select count(*) from cv_drafts").fetchone()[0]
        finally:
            con.close()

    assert cv_eval.main(["run", "--dry-run", "--out", str(out)]) == 0
    assert not out.exists() and ai.chat_calls == []  # a dry run neither writes nor calls the AI
    assert "AI" in capsys.readouterr().out

    assert cv_eval.main(["run", "--limit", "1", "--out", str(out)]) == 0
    assert drafts() == 0  # nothing was stored in the app's database
    runs = list(out.glob("runs/*/legacy.json"))
    assert len(runs) == 1 and next(out.glob("runs/*/legacy.tex")).read_text(encoding="utf-8")
    run = json.loads(runs[0].read_text(encoding="utf-8"))
    assert run["fits"] is True and run["diagnostics"]["calls"] > 0 and run["cv_text"]
    v2 = json.loads(next(out.glob("runs/*/v2.json")).read_text(encoding="utf-8"))
    assert v2["diagnostics"]["pipeline"] == "v2" and v2["fits"] is True
    assert v2["diagnostics"]["calls"] < run["diagnostics"]["calls"]  # the point of v2
    assert (out / "master.txt").is_file() and (out / "cache.sqlite").is_file()

    assert cv_eval.main(["blind", "--out", str(out)]) == 0
    key = json.loads((out / "blind_key.json").read_text(encoding="utf-8"))
    (jid,) = key
    assert sorted(key[jid].values()) == ["legacy", "master", "v2"]
    blind = (out / "blind.md").read_text(encoding="utf-8")
    assert "CV A" in blind and "CV B" in blind and "CV C" in blind
    assert "legacy" not in blind and "master CV" in blind  # candidates never name their pipeline

    ratings = json.loads((out / "ratings.json").read_text(encoding="utf-8"))
    letter_of = {n: letter for letter, n in key[jid].items()}
    ratings["ratings"][jid][letter_of["legacy"]] = dict.fromkeys(ev.CRITERIA, 4)
    ratings["ratings"][jid][letter_of["master"]] = dict.fromkeys(ev.CRITERIA, 3)
    ratings["ratings"][jid][letter_of["v2"]] = dict.fromkeys(ev.CRITERIA, 5)
    (out / "ratings.json").write_text(json.dumps(ratings), encoding="utf-8")
    assert cv_eval.main(["blind", "--out", str(out)]) == 0  # again: rated letters never change
    assert json.loads((out / "blind_key.json").read_text(encoding="utf-8")) == key
    again = json.loads((out / "ratings.json").read_text(encoding="utf-8"))
    assert again["ratings"][jid][letter_of["legacy"]]["relevance"] == 4

    capsys.readouterr()
    assert cv_eval.main(["report", "--out", str(out)]) == 0
    report = capsys.readouterr().out
    assert "[legacy] 1 posting(s), 0 failed" in report and "[v2] 1 posting(s), 0 failed" in report
    assert "legacy vs master" in report and "v2 vs master" in report
    assert "legacy vs v2: legacy better on 0, v2 better on 1" in report  # rated 4 against 5
    assert "better on 1" in report


def test_the_harness_refuses_an_unknown_pipeline_before_spending_anything(tmp_path, capsys):
    assert cv_eval.main(["run", "--pipeline", "nope", "--out", str(tmp_path)]) == 2
    assert "Unknown pipeline" in capsys.readouterr().err
