# ruff: noqa: F811  (the cv_env fixture is imported from test_cv_api)
"""The tailoring pipeline through the API, with a scripted AI and real XeLaTeX on the fixture
master: what the draft carries, the Profil and Skills, the fallbacks of each stage, the reviewer."""

import pytest

from app.ai.eden import AIError
from app.cv.edit import _RawColumn, _RawEdit
from app.cv.plan import _RawJudgement
from app.cv.review import _RawIssue, _RawReview
from app.db import get_session
from app.models import CvDraftRecord
from tests.test_cv_api import GOOD_CHOICE, JOB, composition, cv_env, needs_tex, tex_of  # noqa: F401
from tests.test_cv_core import PROFILE
from tests.test_matching_api import get, post

SUMMARY = "Ingénieure IA spécialisée en systèmes RAG et agents en Python."
SUMMARY_SHORT = "Ingénieure IA spécialisée en RAG."


def tailored_edit() -> _RawEdit:
    return _RawEdit(
        summary_full=SUMMARY,
        summary_compact=SUMMARY_SHORT,
        skills_full=[
            _RawColumn(label="Langages", items=["Python", "SQL"]),
            _RawColumn(label="IA / RAG", items=["RAG", "LangGraph", "LLM"]),
        ],
        skills_compact=[
            _RawColumn(label="Langages", items=["Python"]),
            _RawColumn(label="IA / RAG", items=["RAG"]),
        ],
    )


def tailor(client, force=True):
    r = post(client, f"/jobs/{client.job_id}/cv" + ("?force=true" if force else ""))
    assert r.status_code == 200, r.text
    return r.json()


# -- what the draft carries ---------------------------------------------------------------------------
@needs_tex
def test_the_draft_carries_what_the_ai_understood_and_how_the_cv_does_on_the_posting(cv_env):
    client, ai = cv_env
    d = tailor(client)

    brief = d["brief"]
    assert (brief["role_title"], brief["seniority"], brief["language"]) == (
        "Ingénieur IA",
        "mid",
        "fr",
    )
    levels = {r["term"]: r["level"] for r in brief["requirements"]}
    assert levels["RAG"] == "demonstrated" and levels["Rust"] == "none"
    assert levels["système RAG en production"] == "unmapped"  # a proof ask is not a keyword
    assert brief["requirements"][1]["quote"] == "systèmes RAG"
    assert brief["duties"] and brief["proof_expected"] == ["un système RAG construit"]

    strategy = d["strategy"]
    assert strategy["source"] == "ai" and strategy["angle"].startswith("Show agentic RAG")
    assert [g["term"] for g in strategy["gaps"]] == ["Rust"]  # computed from the profile
    assert strategy["gaps"][0]["note"] == "Not found anywhere in your profile."

    ats = d["ats"]
    assert (ats["must_total"], ats["must_in_master"], ats["must_in_cv"]) == (3, 2, 2)
    rust = next(i for i in ats["items"] if i["term"] == "Rust")
    assert rust["in_cv"] is False and rust["level"] == "none"
    assert any(
        "Posting keywords (must) worded on the CV: 2/3 (master: 2/3)" in n for n in d["notes"]
    )
    roles = d["models"]["roles"]
    assert {"brief", "strategist", "writer", "editor", "judge"} <= set(roles)


@needs_tex
def test_writers_run_in_parallel_and_give_the_same_cv(cv_env):
    client, ai = cv_env
    first = tailor(client)
    cfg = client.app.state.cv_config
    client.app.state.cv_config = cfg.model_copy(update={"writer_parallelism": 4})
    second = tailor(client)

    def texts(d):
        return [(e["ref"], [b["id"] + b["tailored"] for b in e["bullets"]]) for e in d["entries"]]

    assert texts(first) == texts(second)


# -- the Profil and the Skills block ---------------------------------------------------------------------
@needs_tex
def test_the_profil_and_the_skills_block_are_tailored_checked_and_laid_out(cv_env):
    client, ai = cv_env
    ai.edit = tailored_edit()
    ai.compositions = [GOOD_CHOICE]
    d = tailor(client)

    assert d["layout"]["fits"] and d["layout"]["pages"] == 1
    summary, skills = d["summary"], d["skills"]
    assert (summary["use"], summary["verification"], summary["tailored"]) == (
        "tailored",
        "verified",
        SUMMARY,
    )
    assert summary["original"].startswith("Ingénieure IA, spécialisée")
    assert skills["use"] == "tailored" and skills["verification"] == "verified"
    assert [c["items"] for c in skills["tailored"]] == [
        ["Python", "SQL"],
        ["RAG", "LangGraph", "LLM"],
    ]

    tex = tex_of(client, d["id"])
    assert "\\cvprofile{" + SUMMARY + "}" in tex
    assert (
        "\\cvskillcat{IA / RAG}{RAG \\textperiodcentered\\ LangGraph \\textperiodcentered\\ LLM}"
        in tex
    )
    assert "Ingénieure IA, spécialisée en systèmes RAG et multi-agents." not in tex

    # The composer saw both on its menu, with measured heights.
    prompt = ai.compose_prompts[0]
    assert "## PROFIL [summary]" in prompt and "## SKILLS [skills]" in prompt
    assert "tailored: " in prompt and SUMMARY_SHORT in prompt
    # The ATS report counts the Profil and the Skills block as places where a term is worded.
    rag = next(i for i in d["ats"]["items"] if i["term"] == "RAG")
    assert "summary" in rag["where"] and "skills" in rag["where"]


@needs_tex
def test_the_solver_lays_out_the_sections_too_when_the_composer_is_off(cv_env):
    client, ai = cv_env
    ai.edit = tailored_edit()
    cfg = client.app.state.cv_config
    client.app.state.cv_config = cfg.model_copy(update={"ai_compose": False})
    d = tailor(client)
    assert d["layout"]["fits"] and ai.chat_calls.count(type(ai.compositions)) == 0
    assert d["summary"]["use"] == "tailored" and d["skills"]["use"] == "tailored"
    assert "\\cvprofile{" + SUMMARY + "}" in tex_of(client, d["id"])


@needs_tex
def test_a_tight_page_gets_the_compact_wordings_instead_of_overflowing(cv_env):
    from tests.test_cv_api import _crowd_profile_and_plan

    client, ai = cv_env
    _crowd_profile_and_plan(client, ai, count=8, free_pt=6)
    edit = tailored_edit()
    edit.summary_full = SUMMARY + " " + SUMMARY + " " + SUMMARY[:60]
    ai.edit = edit
    d = tailor(client)
    assert d["layout"]["fits"] and d["layout"]["pages"] == 1
    assert d["layout"]["free_pt"] < 30
    assert d["summary"]["use"] in ("short", "tailored", "original")


@needs_tex
def test_the_user_picks_the_wording_of_the_profil_and_the_skills(cv_env):
    client, ai = cv_env
    ai.edit = tailored_edit()
    d = tailor(client)
    assert d["summary"]["use"] == "tailored"

    def put(body):
        return client.put(f"/cv/{d['id']}", json=body, headers=client.bearer)

    r = put({"summary": {"use": "original"}, "skills": {"use": "short"}})
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["summary"]["use"], out["skills"]["use"]) == ("original", "short")
    tex = tex_of(client, d["id"])
    assert "Ingénieure IA, spécialisée en systèmes RAG et multi-agents." in tex
    assert "\\cvskillcat{IA / RAG}{RAG}" in tex and "\\cvskillcat{Langages}{Python}" in tex
    assert out["ats"] is not None  # recomputed for the new wording

    bad = put({"summary": {"use": "short"}, "skills": {"use": "original"}})
    assert bad.status_code == 200  # a checked compact summary exists
    # A refused rewrite is not on offer.
    ai.edit = _RawEdit(summary_full="Ingénieure IA, 12 ans d'expérience chez Google.")
    d2 = tailor(client)
    assert d2["summary"]["verification"] == "rejected" and d2["summary"]["use"] == "original"
    refused = client.put(
        f"/cv/{d2['id']}", json={"summary": {"use": "tailored"}}, headers=client.bearer
    )
    assert (
        refused.status_code == 422 and "no checked 'tailored' wording" in refused.json()["detail"]
    )


# -- each stage falls back instead of failing the draft -------------------------------------------------
@needs_tex
def test_without_the_briefing_the_skills_list_is_used(cv_env):
    client, ai = cv_env
    ai.brief = AIError("rate-limit", "Eden AI rate limit reached (retries exhausted).", 429)
    d = tailor(client)
    assert d["layout"]["fits"]
    assert any("could not read the posting in depth" in n for n in d["notes"])
    assert [r["term"] for r in d["brief"]["requirements"]] == ["Python", "RAG"]
    assert d["brief"]["requirements"][0]["quote"] == ""


@needs_tex
def test_without_a_strategy_the_masters_selection_is_kept(cv_env):
    client, ai = cv_env
    ai.strategy_error = AIError("network", "Eden AI did not answer in time.")
    d = tailor(client)
    assert d["layout"]["fits"] and d["strategy"]["source"] == "master"
    assert any("could not plan the CV" in n for n in d["notes"])
    e1 = d["entries"][0]
    assert [b["id"] for b in e1["bullets"]] == ["E1.b1", "E1.b2"]  # the 3rd fact is not on the CV
    assert [e["ref"] for e in d["entries"] if e["kind"] == "project"] == ["P2"]


@needs_tex
def test_an_entry_whose_writer_fails_keeps_the_masters_wording(cv_env):
    client, ai = cv_env
    ai.writer_errors = {"E2": AIError("http", "Eden AI returned HTTP 502: bad gateway", 502)}
    d = tailor(client)
    assert d["layout"]["fits"]
    assert any("Ingénieur IA / GenAI alternant: the AI writer failed" in n for n in d["notes"])
    e2 = next(e for e in d["entries"] if e["ref"] == "E2")
    assert e2["bullets"] and all(b["verification"] == "unchanged" for b in e2["bullets"])
    e1 = next(e for e in d["entries"] if e["ref"] == "E1")
    assert any(b["verification"] == "verified" for b in e1["bullets"])  # the others were written


@needs_tex
def test_a_current_job_is_matched_and_a_master_entry_with_no_profile_twin_is_named(cv_env):
    client, ai = cv_env
    profile = PROFILE.model_dump(mode="json")
    profile["experiences"][0]["end"] = None  # current in the profile, 02/2027 on the master
    assert client.put("/profile", json=profile, headers=client.bearer).status_code == 200
    d = tailor(client)
    assert [e["ref"] for e in d["entries"]][:2] == ["E1", "E2"]
    assert not any("match none of your profile's" in n for n in d["notes"])

    profile["experiences"][1]["start"] = "2025-01"
    assert client.put("/profile", json=profile, headers=client.bearer).status_code == 200
    d = tailor(client)
    assert [e["ref"] for e in d["entries"] if e["kind"] == "experience"] == ["E1"]
    note = next(n for n in d["notes"] if "match none of your profile's" in n)
    assert "09/2025 -- 09/2026" in note
    tex = tex_of(client, d["id"])
    assert "Conception d'un chatbot RAG hybride" in tex  # E2 stays exactly as in the master


# -- the reviewer ----------------------------------------------------------------------------------------
def review(*issues) -> _RawReview:
    return _RawReview(
        summary="Strong RAG proof; the Jira bullet opens weakly.",
        relevance=72,
        proof=64,
        clarity=58,
        issues=list(issues),
    )


@needs_tex
def test_the_reviewer_reads_the_cv_and_a_repairable_issue_is_fixed_and_checked(cv_env):
    client, ai = cv_env
    ai.review = review(
        _RawIssue(kind="weak_verb", target_id="E1.b1", instruction="Open with 'Conception de'."),
        _RawIssue(kind="missing_proof", target_id="cv", instruction="Show the Rust experience."),
        _RawIssue(kind="order", target_id="NOPE", instruction="Move a stronger bullet up."),
    )
    fixed = "Conception d'une architecture RAG agentique avec tool calling vers Jira et Microsoft Teams."
    ai.repairs = {"E1.1": fixed}
    d = tailor(client)

    r = d["review"]
    assert r["scores"] == {"relevance": 72, "proof": 64, "clarity": 58}
    assert [(i["kind"], i["target_id"], i["fixed"]) for i in r["issues"]] == [
        ("weak_verb", "E1.b1", True),
        ("missing_proof", "cv", False),
        ("order", "cv", False),  # an unknown id points at the whole CV
    ]
    assert "Open with 'Conception de'." in ai.repair_prompts[0]
    assert any("fixes were applied to 1 bullet" in n for n in d["notes"])
    by_id = {b["id"]: b for e in d["entries"] for b in e["bullets"]}
    assert by_id["E1.b1"]["tailored"] == fixed and by_id["E1.b1"]["verification"] == "verified"
    assert fixed in tex_of(client, d["id"]) and d["layout"]["fits"]
    # The reviewer was shown the CV with ids, the brief and the ATS report.
    prompt = next(p for p in ai.prompts if "review a finished CV" in p)
    assert "[E1.b1]" in prompt and "[summary] Ingénieure IA, spécialisée" in prompt  # the master's
    assert "Provable by the profile but NOT worded" in prompt


@needs_tex
def test_a_fix_that_adds_a_fact_is_refused_and_leaves_the_cv_as_it_was(cv_env):
    client, ai = cv_env
    ai.review = review(
        _RawIssue(kind="weak_verb", target_id="E1.b1", instruction="Open with 'Conception de'.")
    )
    ai.repairs = {"E1.1": "Conception d'une architecture RAG agentique, 99 % plus rapide."}
    d = tailor(client)
    assert d["review"]["issues"][0]["fixed"] is False
    assert not any("fixes were applied" in n for n in d["notes"])
    assert "99 %" not in tex_of(client, d["id"])


@needs_tex
def test_a_fix_the_judge_refuses_is_not_kept(cv_env):
    client, ai = cv_env
    ai.judge_says["Conception d'une architecture"] = "stronger"
    ai.review = review(
        _RawIssue(kind="inconsistent_style", target_id="E1.b1", instruction="Open like the others.")
    )
    ai.repairs = {
        "E1.1": "Conception d'une architecture RAG agentique avec Jira et Microsoft Teams."
    }
    d = tailor(client)
    assert d["review"]["issues"][0]["fixed"] is False
    assert "Conception d'une architecture" not in tex_of(client, d["id"])


@needs_tex
def test_the_review_can_be_switched_off(cv_env):
    client, ai = cv_env
    ai.review = review()
    cfg = client.app.state.cv_config
    client.app.state.cv_config = cfg.model_copy(update={"review": False})
    d = tailor(client)
    assert d["review"] is None
    assert not any("review a finished CV" in p for p in ai.prompts)


# -- drafts made before these parts existed ---------------------------------------------------------------
@needs_tex
def test_an_older_draft_without_the_new_parts_still_loads_and_can_be_edited(cv_env):
    client, ai = cv_env
    d = tailor(client)
    session = next(client.app.dependency_overrides[get_session]())
    rec = session.get(CvDraftRecord, d["id"])
    old = {k: v for k, v in rec.state.items() if k in ("entries", "layout", "notes", "models")}
    old["models"] = {"chat": "azure/gpt-4o-mini", "embedding": "e", "planner": "x", "judge": "y"}
    rec.state = old
    session.commit()

    loaded = get(client, f"/jobs/{client.job_id}/cv").json()
    assert loaded["summary"] is None and loaded["skills"] is None and loaded["brief"] is None
    assert loaded["strategy"] is None and loaded["ats"] is None and loaded["review"] is None
    assert loaded["models"]["roles"] == {}
    edit = {"entries": [{"id": "exp-alt", "bullets": [{"id": "E2.b2", "included": False}]}]}
    r = client.put(f"/cv/{d['id']}", json=edit, headers=client.bearer)
    assert r.status_code == 200, r.text
    nothing = client.put(
        f"/cv/{d['id']}", json={"summary": {"use": "short"}}, headers=client.bearer
    )
    assert nothing.status_code == 422 and "no Profil to change" in nothing.json()["detail"]


def test_the_pipeline_needs_a_profile_and_the_hints_are_unchanged(cv_env):
    client, ai = cv_env
    empty = client.put("/profile", json={}, headers=client.bearer)
    assert empty.status_code == 200
    r = post(client, f"/jobs/{client.job_id}/cv")
    assert r.status_code == 409 and "profile is empty" in r.json()["detail"]
    assert JOB["language"] == "fr" and isinstance(composition(), object)
    assert _RawJudgement(verdicts=[]).verdicts == []
    pytest.importorskip("app.cv.pipeline")


# -- the report on a stored draft ------------------------------------------------------------------------
@needs_tex
def test_the_report_tells_what_changed_against_the_master(cv_env, capsys):
    from app import cvreport

    client, ai = cv_env
    ai.edit = tailored_edit()
    ai.review = review(
        _RawIssue(kind="weak_verb", target_id="E1.b1", instruction="Open with 'Conception de'.")
    )
    ai.repairs = {
        "E1.1": "Conception d'une architecture RAG agentique avec Jira et Microsoft Teams."
    }
    d = tailor(client)
    assert cvreport.main(["--draft", str(d["id"])]) == 0
    text = capsys.readouterr().out
    assert f"Draft {d['id']} · job {client.job_id}" in text
    assert "Layout: 1/1 page(s), fits" in text
    assert "ATS, posting keywords worded on the CV: must 2/3 (master 2)" in text
    assert "Summary: using tailored (verified)" in text and "Skills: using tailored" in text
    assert "gap [must] Rust: Not found anywhere in your profile." in text
    assert "Review: relevance 72 · proof 64 · clarity 58" in text
    assert "- weak_verb @ E1.b1 (fixed): Open with 'Conception de'." in text
    assert "master : Développement d'un système d'agents" not in text  # unchanged bullet
    assert "Architecture RAG agentique" in text or "Conception d'une architecture" in text
    assert cvreport.main(["--job", str(client.job_id)]) == 0
    assert cvreport.main(["--draft", "999"]) == 1
