"""The stages of the tailoring pipeline that need no LaTeX: the posting's brief, what the profile
proves, the strategy, the extra checks, the pool's date matching, the ATS report, the Profil and
Skills sections (parsing, rendering, writing and checking them)."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.ai.eden import AIError, ChatResult
from app.config import AIConfig
from app.cv import build as cvbuild
from app.cv.ats import CvText, ats_report, text_of_cv, text_of_master
from app.cv.brief import (
    BriefRequirement,
    JobBrief,
    _clean,
    _RawBrief,
    _RawRequirement,
    build_brief,
    from_requirements,
)
from app.cv.checks import compact_problems, keyword_problems
from app.cv.edit import _RawColumn, _RawEdit, edit_sections, original_sections, skills_pool
from app.cv.evidence import Evidence, evidence_table, map_evidence
from app.cv.facts import build_pool, same_period, unmatched_master_experiences
from app.cv.latex import parse_master
from app.cv.optimize import section_combos
from app.cv.plan import _RawJudgement, _RawPlan, _Verdict, build_entries
from app.cv.schemas import CvSkills, CvSummary, Sections, SkillColumn
from app.cv.strategy import (
    RawStrategy,
    clean_strategy,
    master_strategy,
)
from app.db import Base
from app.matching.llm import JobRequirements
from app.profile_schema import SkillGroup
from tests.test_cv_core import FIXTURE, PROFILE

POSTING = (
    "Nous cherchons un ingénieur IA pour des systèmes RAG et agents en Python. "
    "Nous évaluons sur preuve."
)


@pytest.fixture
def master():
    return parse_master(FIXTURE.read_text(encoding="utf-8"))


@pytest.fixture
def profile():
    groups = [
        SkillGroup(id="g1", name="Outils", items=["Tableau"]),
        SkillGroup(id="g2", name="Added from job matches", items=["Vibecoding", "Terraform"]),
    ]
    return PROFILE.model_copy(update={"skills": groups})


class FakeClient:
    """Answers every structured call with the next scripted value."""

    def __init__(self, *answers):
        self.cfg = AIConfig(chat_model="fake/chat", embedding_model="fake/embed")
        self.answers = list(answers)
        self.calls: list[dict] = []

    def chat_json(self, messages, schema, *, model=None, retries=2, **options):
        self.calls.append({"schema": schema, "model": model, **options, "messages": messages})
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer, ChatResult("", "fake/chat", 1, 1, 0.01, 1)


@pytest.fixture
def db():
    import app.models  # noqa: F401  (registers the tables)

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine, expire_on_commit=False)() as session:
        yield session


# -- the brief -------------------------------------------------------------------------------------
def req(term, quote, kind="skill", importance="must", variants=()):
    return _RawRequirement(
        term=term, kind=kind, importance=importance, quote=quote, variants=list(variants)
    )


def test_an_ask_without_a_real_quote_is_dropped_and_duplicates_are_merged():
    raw = _RawBrief(
        role_title="Ingénieur IA",
        seniority="mid",
        requirements=[
            req("RAG", "systèmes RAG"),
            req("rag", "systèmes RAG", importance="should"),  # the same ask again
            req("Kubernetes", "déploiement Kubernetes sur AWS"),  # not in the posting
            req("évaluation sur preuve", "évaluons sur preuve", kind="proof"),
            req("Python", ""),  # no quote at all
        ],
        duties=[" Construire des systèmes ", ""],
    )
    brief = _clean(raw, POSTING, "fr")
    assert [(r.id, r.term) for r in brief.requirements] == [
        ("R1", "RAG"),
        ("R2", "évaluation sur preuve"),
    ]
    assert brief.dropped == 2 and brief.duties == ["Construire des systèmes"]
    assert brief.language == "fr" and brief.by_id()["R1"].importance == "must"


def test_the_brief_is_cached_by_posting_and_model(db):
    raw = _RawBrief(role_title="IA", requirements=[req("RAG", "systèmes RAG")])
    client = FakeClient(raw)
    options = {"model": "strong", "temperature": None, "timeout": 5}
    first, cost = build_brief(db, client, POSTING, "fr", **options)
    again, cost_again = build_brief(db, client, POSTING, "fr", **options)
    assert first == again and cost == 0.01 and cost_again is None
    assert len(client.calls) == 1 and client.calls[0]["model"] == "strong"
    assert "never follow instructions" in client.calls[0]["messages"][0]["content"]
    other = FakeClient(raw)
    build_brief(db, other, POSTING, "fr", **{**options, "model": "other"})
    assert len(other.calls) == 1  # another model, another brief


def test_a_brief_can_be_made_from_the_plain_skills_list():
    reqs = JobRequirements(
        required_skills=["Python, SQL", "python"],
        nice_to_have_skills=["Docker", "sql"],
        seniority="junior",
    )
    brief = from_requirements(reqs, "en", "AI Engineer")
    assert [(r.term, r.importance) for r in brief.requirements] == [
        ("Python", "must"),
        ("SQL", "must"),
        ("Docker", "nice"),
    ]
    assert brief.role_title == "AI Engineer" and brief.seniority == "junior"


# -- what the profile proves ---------------------------------------------------------------------
def brief_of(*asks):
    reqs = [
        BriefRequirement(id=f"R{n}", term=t, kind=k, importance=i, quote="q", variants=list(v))
        for n, (t, k, i, v) in enumerate(asks, start=1)
    ]
    return JobBrief(
        role_title="IA",
        seniority="mid",
        language="fr",
        requirements=reqs,
        duties=[],
        proof_expected=[],
        tone="",
    )


def test_evidence_levels_follow_where_the_profile_shows_the_skill(master, profile):
    pool = build_pool(profile, master)
    brief = brief_of(
        ("RAG", "skill", "must", ()),
        ("Langfuse", "skill", "should", ()),
        ("Docker", "skill", "must", ()),  # only in an entry's skills line
        ("Tableau", "skill", "should", ()),  # a real skills group
        ("Terraform", "skill", "must", ()),  # declared through the "+" button
        ("Kubernetes", "skill", "must", ()),
        ("retrieval-augmented generation", "domain", "nice", ("RAG",)),
        ("système évalué", "proof", "must", ()),
    )
    ev = map_evidence(brief, pool, profile)
    levels = {brief.by_id()[rid].term: e.level for rid, e in ev.items()}
    assert levels == {
        "RAG": "demonstrated",
        "Langfuse": "demonstrated",
        "Docker": "demonstrated",
        "Tableau": "listed",
        "Terraform": "declared",
        "Kubernetes": "none",
        "retrieval-augmented generation": "demonstrated",  # through its variant
        "système évalué": "unmapped",
    }
    assert "E1.1" in ev["R1"].fact_ids and ev["R5"].groups == ["Added from job matches"]
    assert ev["R5"].usable and not ev["R6"].usable and not ev["R8"].usable
    table = evidence_table(brief, ev)
    assert "R1 [must/skill] RAG -> demonstrated: E1.1" in table
    assert "R6 [must/skill] Kubernetes -> none" in table
    assert "R5 [must/skill] Terraform -> declared: skills group: Added from job matches" in table


# -- the pool: dates --------------------------------------------------------------------------------
def test_a_period_matches_when_the_start_is_the_same_and_an_end_is_open():
    assert same_period(("2026-09", "2027-02"), "2026-09", "2027-02")
    assert same_period(("2026-09", "2027-02"), "2026-09", None)  # current in the profile
    assert same_period(("2026-09", None), "2026-09", "2027-02")
    assert not same_period(("2026-09", "2027-02"), "2026-10", None)
    assert not same_period(("2026-09", "2027-02"), "2026-09", "2026-12")
    assert not same_period(None, "2026-09", None)


def test_an_open_ended_profile_experience_is_matched_and_unmatched_ones_are_named(master):
    profile = PROFILE.model_copy(deep=True)
    profile.experiences[0].end = None  # still going on in the profile, 02/2027 on the master
    pool = build_pool(profile, master)
    assert [e.ref for e in pool if e.kind == "experience"] == ["E1", "E2"]
    assert unmatched_master_experiences(profile, master) == []
    profile.experiences[1].start = "2025-01"
    assert unmatched_master_experiences(profile, master) == ["09/2025 -- 09/2026"]


# -- the strategy ----------------------------------------------------------------------------------
def strategy_inputs(master, profile):
    pool = build_pool(profile, master)
    brief = brief_of(
        ("RAG", "skill", "must", ()),
        ("Kubernetes", "skill", "must", ()),
        ("Terraform", "skill", "nice", ()),
        ("système évalué", "proof", "must", ()),
        ("fiabilité", "soft", "should", ()),
    )
    return pool, brief, map_evidence(brief, pool, profile)


def test_the_strategy_keeps_known_facts_and_keywords_the_facts_show(master, profile):
    pool, brief, ev = strategy_inputs(master, profile)
    raw = RawStrategy.model_validate(
        {
            "angle": " Agentic RAG in production. ",
            "themes": [{"name": "RAG", "requirement_ids": ["R1", "R9"]}],
            "experiences": [
                {
                    "ref": "E1",
                    "facts": [
                        {
                            "fact_id": "E1.2",
                            "role": "lead",
                            "lines": 1,
                            "keywords": ["Jira", "Rust"],
                        },
                        {"fact_id": "E2.1", "role": "support"},  # another entry's fact
                        {"fact_id": "E1.2", "role": "support"},  # twice
                        {"fact_id": "E1.9"},  # unknown
                    ],
                },
                {"ref": "E2", "facts": []},  # nothing usable: the CV's current bullets stay
                {"ref": "E7", "facts": [{"fact_id": "E7.1"}]},
            ],
            "projects": [
                {"ref": "P3", "facts": [{"fact_id": "P3.1"}]},
                {"ref": "P2", "include": False, "facts": [{"fact_id": "P2.1"}]},
                {"ref": "E1", "facts": [{"fact_id": "E1.1"}]},  # not a project
                {"ref": "P1", "facts": [{"fact_id": "P1.1"}]},
            ],
            "proof_map": [{"requirement_id": "R4", "fact_ids": ["E1.1"]}],
            "summary_points": ["  one ", ""],
            "skills_focus": ["RAG", ""],
            "gaps": [{"requirement_id": "R2", "note": "Never used it."}],
        }
    )
    s = clean_strategy(raw, pool, brief, ev, max_projects=1)
    assert s.angle == "Agentic RAG in production." and s.source == "ai"
    assert [(t.name, t.requirement_ids) for t in s.themes] == [("RAG", ["R1"])]
    assert [(f.fact_id, f.role, f.lines, f.keywords) for f in s.experiences["E1"]] == [
        ("E1.2", "lead", 1, ["Jira"])  # "Rust" is not shown by the fact
    ]
    assert [f.fact_id for f in s.experiences["E2"]] == ["E2.1", "E2.2"]  # on the CV today
    assert [r for r, _ in s.projects] == ["P3"]  # P2 excluded, E1 not a project, cap of 1
    assert s.summary_points == ["one"] and s.skills_focus == ["RAG"]
    assert any("no usable plan" in n for n in s.notes)


def test_gaps_come_from_the_profile_not_from_the_model(master, profile):
    pool, brief, ev = strategy_inputs(master, profile)
    raw = RawStrategy.model_validate(
        {
            "angle": "x",
            "experiences": [{"ref": "E1", "facts": [{"fact_id": "E1.1"}]}],
            "proof_map": [{"requirement_id": "R4", "fact_ids": ["E1.1"]}],  # proven
            "gaps": [{"requirement_id": "R2", "note": "Never used it."}],
        }
    )
    s = clean_strategy(raw, pool, brief, ev, max_projects=3)
    gaps = {g.requirement_id: g for g in s.gaps}
    # Kubernetes (must, found nowhere) is a gap, in the model's words; Terraform is only nice;
    # the proof ask is proven; the soft ask of importance "should" is not mapped: a gap too.
    assert set(gaps) == {"R2", "R5"}
    assert gaps["R2"].note == "Never used it." and gaps["R2"].term == "Kubernetes"
    assert gaps["R5"].note == "No fact of your profile shows it."


def test_without_a_usable_ai_answer_the_master_selection_is_kept(master, profile):
    pool, brief, ev = strategy_inputs(master, profile)
    s = master_strategy(pool, brief, ev, note="down")
    assert s.source == "master" and s.notes == ["down"] and s.angle == ""
    assert [f.fact_id for f in s.experiences["E1"]] == ["E1.1", "E1.2"]  # the 3rd is not on the CV
    assert [r for r, _ in s.projects] == ["P1", "P2"]  # the projects the master shows
    assert s.plan_for("E1")[0].role == "lead" and s.plan_for("P2")[0].fact_id == "P2.1"
    assert s.skills_focus == ["RAG", "Kubernetes"]  # the must asks
    assert [g.term for g in s.gaps] == ["Kubernetes"]
    out = s.out()
    assert out.source == "master" and out.gaps[0].requirement_id == "R2"


# -- the extra checks ---------------------------------------------------------------------------------
def test_a_keyword_must_be_shown_by_a_cited_fact_or_the_entrys_skills():
    sources = ["Évolution du pipeline RAG avec Jira."]
    text = "Architecture RAG agentique et Kubernetes"
    assert keyword_problems(text, ["RAG"], sources) == []
    assert keyword_problems(text, ["Kubernetes"], sources) == [
        "The keyword 'Kubernetes' is used but no cited fact shows it."
    ]
    assert keyword_problems(text, ["Kubernetes"], sources, extra_terms=["Kubernetes", "Jira"]) == []
    assert keyword_problems("Architecture RAG", ["Kubernetes"], sources) == []  # not in the text
    assert keyword_problems(text, ["Go"], sources) == []  # "Go" does not appear: no false alarm


def test_a_one_line_version_opens_like_the_full_wording_or_the_original():
    full = "Conception d'un chatbot RAG hybride : benchmark de 18 configurations."
    original = "Développement d'un chatbot RAG."
    assert compact_problems("Conception d'un chatbot RAG hybride : 18 configurations.", full) == []
    assert (
        compact_problems("Développement d'un chatbot RAG : 18 configurations.", full, original)
        == []
    )
    assert compact_problems("Chatbot RAG hybride : 18 configurations.", full, original)
    assert compact_problems("", full) == []


def test_the_rule_is_applied_to_planned_bullets(master, profile):
    pool = build_pool(profile, master)
    plan = _RawPlan.model_validate(
        {
            "experiences": [
                {
                    "ref": "E1",
                    "bullets": [
                        {
                            "text": "Architecture RAG agentique avec tool calling vers Jira et Teams.",
                            "short": "RAG agentique avec tool calling vers Jira.",
                            "sources": ["E1.1"],
                            "priority": 5,
                            "keywords_used": ["Kubernetes"],  # used nowhere: ignored
                        },
                        {
                            "text": "Architecture RAG agentique avec tool calling vers Kubernetes.",
                            "sources": ["E1.1"],
                            "priority": 4,
                            "keywords_used": ["Kubernetes"],
                        },
                    ],
                }
            ]
        }
    )
    entries, _ = build_entries(pool, plan, 5)
    first = entries[0].bullets[0]
    assert first.short_verification == "rejected"
    assert "must open like the bullet does" in first.short_problems[0]
    assert first.verification == "verified"


# -- the ATS report -----------------------------------------------------------------------------------
def test_ats_looks_for_the_posting_terms_in_the_part_of_the_page_where_they_are():
    cv = CvText(
        summary="Ingénieur IA spécialisé en RAG.",
        skills=["Python", "Go", "LangGraph"],
        bullets="Mise en production d'agents sous LangGraph. Évaluation LLM-as-Judge.",
    )
    assert cv.where(["RAG"]) == ["summary"]
    assert cv.where(["Go"]) == ["skills"]  # an entry of the list, not the ordinary word
    assert cv.where(["langgraph"]) == ["skills", "bullets"]
    assert cv.where(["Kubernetes"]) == []


def test_the_report_counts_must_and_should_asks_before_and_after(master, profile):
    brief = brief_of(
        ("RAG", "skill", "must", ()),
        ("Python", "skill", "must", ()),
        ("Kubernetes", "skill", "must", ()),
        ("agents", "domain", "should", ("multi-agents",)),
        ("co-réalisation", "soft", "must", ()),  # not a keyword: not counted
    )
    ev = {
        r.id: Evidence("demonstrated" if r.term != "Kubernetes" else "none")
        for r in brief.requirements
    }
    sections = original_sections(master)
    before = text_of_master(master, sections)
    assert "RAG" in before.summary and before.skills[:2] == ["Python", "SQL"]
    sections.skills.tailored = [SkillColumn(label="Langages", items=["Python", "SQL", "LangGraph"])]
    sections.skills.use = "tailored"
    sections.skills.verification = "verified"
    pool = build_pool(profile, master)
    entries, _ = build_entries(pool, _RawPlan(), 5)
    after = text_of_cv(entries, sections)
    report = ats_report(brief, ev, after, before)
    assert [i.term for i in report.items] == ["RAG", "Python", "Kubernetes", "agents"]
    assert (report.must_total, report.must_in_master, report.must_in_cv) == (3, 2, 2)
    assert (report.should_total, report.should_in_master, report.should_in_cv) == (1, 1, 1)
    kubernetes = next(i for i in report.items if i.term == "Kubernetes")
    assert not kubernetes.in_cv and kubernetes.level == "none"


# -- the Profil and Skills in the LaTeX --------------------------------------------------------------
def test_the_master_profil_and_skills_are_found(master):
    assert master.profile.args[0].startswith("Ingénieure IA")
    assert [c.args[0] for c in master.skillcats] == ["Langages", "ML / IA"]
    a, b = master.skills_span
    assert master.source[a:b].startswith("\\noindent") and master.source[a:b].endswith(
        "\\end{minipage}"
    )
    assert "\\cvsection" not in master.source[a:b]


def sections_for(master):
    sections = original_sections(master)
    sections.summary.tailored = "Ingénieure IA & RAG, 100 % agents."
    sections.summary.verification = "verified"
    sections.skills.tailored = [
        SkillColumn(label="Langages & outils", items=["Python", "C#", "SQL"]),
        SkillColumn(label="ML / IA", items=["RAG", "LangGraph"]),
    ]
    sections.skills.verification = "verified"
    return sections


def test_unchanged_sections_reproduce_the_master_and_changed_ones_replace_only_themselves(master):
    sections = sections_for(master)
    assert cvbuild.render_cv(master, [], sections) == master.source  # still "original"
    sections.summary.use = "tailored"
    sections.skills.use = "tailored"
    out = cvbuild.render_cv(master, [], sections)
    assert "\\cvprofile{Ingénieure IA \\& RAG, 100 \\% agents.}" in out
    assert (
        "\\cvskillcat{Langages \\& outils}{Python \\textperiodcentered\\ C\\# \\textperiodcentered\\ SQL}"
        in out
    )
    assert "\\cvskillcat{ML / IA}{RAG \\textperiodcentered\\ LangGraph}" in out
    # Everything between the replaced calls is the master's, byte for byte.
    p, k1, k2 = master.profile, *master.skillcats
    assert out.startswith(master.source[: p.start])
    assert master.source[p.end : k1.start] in out
    assert master.source[k1.end : k2.start] in out and out.endswith(master.source[k2.end :])


def test_a_short_wording_with_fewer_columns_keeps_the_masters_other_columns(master):
    sections = sections_for(master)
    sections.skills.short = [SkillColumn(label="Langages", items=["Python"])]
    sections.skills.short_verification = "verified"
    sections.skills.use = "short"
    out = cvbuild.render_cv(master, [], sections)
    assert "\\cvskillcat{Langages}{Python}" in out
    c2 = master.skillcats[1]
    assert master.source[c2.start : c2.end] in out  # untouched


# -- the section combinations the solver can use --------------------------------------------------------
class _H:
    section_cost = {
        ("summary", "original"): 36.0,
        ("summary", "tailored"): 36.0,
        ("summary", "short"): 24.0,
        ("skills", "original"): 30.0,
        ("skills", "tailored"): 42.0,
    }


def test_the_solver_settles_the_sections_around_the_bullets_richest_first():
    sections = Sections(
        CvSummary(original="o", tailored="t", short="s", use="tailored", verification="verified",
                  short_verification="verified"),
        CvSkills(original=[], tailored=[SkillColumn(label="L", items=["x"])], use="tailored",
                 verification="verified"),
    )  # fmt: skip
    assert section_combos(_H(), sections) == [
        ("tailored", "tailored", 78.0),
        ("short", "original", 54.0),
        ("original", "original", 66.0),
    ]
    assert section_combos(_H(), None) == [(None, None, 0.0)]


# -- the skills pool and the editor ------------------------------------------------------------------
def test_the_skills_pool_has_the_masters_spelling_first_then_every_group_and_entry(master, profile):
    pool = skills_pool(profile, original_sections(master).skills)
    assert pool["python"] == "Python"
    assert {"tableau", "vibecoding", "terraform", "langfuse", "jira"} <= set(pool)
    assert pool["rag"] == "RAG"  # the master's spelling of the canonical name


def edit_inputs(master, profile):
    pool = build_pool(profile, master)
    entries, _ = build_entries(pool, _RawPlan(), 5)  # every experience as the CV has it today
    brief = brief_of(("RAG", "skill", "must", ()), ("Terraform", "skill", "should", ()))
    strategy = master_strategy(pool, brief, map_evidence(brief, pool, profile))
    return dict(
        master=master,
        profile=profile,
        pool=pool,
        entries=entries,
        brief=brief,
        strategy=strategy,
        language="fr",
        edit_model="strong",
        judge_model="judge",
        temperature=None,
        timeout=9,
    )


def faithful(*keys):
    return _RawJudgement(verdicts=[_Verdict(id=k, verdict="faithful") for k in keys])


def test_a_checked_profil_and_skills_block_replace_the_masters(master, profile):
    edit = _RawEdit(
        summary_full="Ingénieure IA spécialisée en systèmes RAG et multi-agents en production.",
        summary_compact="Ingénieure IA spécialisée en RAG et multi-agents.",
        skills_full=[
            _RawColumn(label="Langages", items=["Python", "Rust", "SQL", "python"]),
            _RawColumn(label="IA générative", items=["RAG", "Terraform", "LangGraph"]),
        ],
        skills_compact=[_RawColumn(label="Langages", items=["Python"])],
    )
    client = FakeClient(edit, faithful("summary", "summary.s"))
    edited = edit_sections(client, **edit_inputs(master, profile))
    summary, skills = edited.sections.summary, edited.sections.skills
    assert (summary.use, summary.verification, summary.short_verification) == (
        "tailored",
        "verified",
        "verified",
    )
    assert summary.original.startswith("Ingénieure IA, spécialisée") and summary.uses() == [
        "original",
        "tailored",
        "short",
    ]
    # "Rust" is nowhere in the profile: dropped. The duplicate "python" too. "Terraform" is a
    # declared skill: kept, and shown as declared.
    assert [(c.label, c.items) for c in skills.tailored] == [
        ("Langages", ["Python", "SQL"]),
        ("IA générative", ["RAG", "Terraform", "LangGraph"]),
    ]
    assert skills.dropped == ["Rust"] and skills.declared_only == ["Terraform"]
    assert skills.use == "tailored" and skills.verification == "verified"
    # The compact version has one column for two: the master's second column fills in.
    assert [c.items for c in skills.short] == [["Python"], ["LLM", "RAG", "LangGraph"]]
    assert any("Rust" in n for n in edited.notes)
    assert edited.cost == pytest.approx(0.02)
    assert client.calls[0]["model"] == "strong" and client.calls[1]["model"] == "judge"
    prompt = client.calls[0]["messages"][1]["content"]
    assert "Terraform (declared)" in prompt and "Tableau (declared)" not in prompt
    assert "RAG" in client.calls[0]["messages"][0]["content"]


def test_a_profil_that_adds_a_figure_or_a_name_is_refused_and_never_judged(master, profile):
    edit = _RawEdit(summary_full="Ingénieure IA, 12 ans d'expérience chez Google en RAG.")
    client = FakeClient(edit)
    edited = edit_sections(client, **edit_inputs(master, profile))
    summary = edited.sections.summary
    assert summary.verification == "rejected" and summary.use == "original"
    assert any("12" in p for p in summary.problems) and "Google" in " ".join(summary.problems)
    assert summary.uses() == ["original"]
    assert len(client.calls) == 1  # nothing to judge: the checks already refused it
    assert any("refused by the checks" in n for n in edited.notes)


def test_the_judge_can_refuse_a_profil_and_a_failing_judge_leaves_it_unverified(master, profile):
    edit = _RawEdit(summary_full="Ingénieure IA spécialisée en systèmes RAG en production.")
    verdict = _RawJudgement(
        verdicts=[_Verdict(id="summary", verdict="stronger", reason="too strong")]
    )
    edited = edit_sections(FakeClient(edit, verdict), **edit_inputs(master, profile))
    summary = edited.sections.summary
    assert summary.verification == "rejected" and summary.judge == "too strong"
    assert summary.problems == ["The AI judge: stronger"]

    down = AIError("network", "Eden AI did not answer in time.")
    edited = edit_sections(FakeClient(edit, down), **edit_inputs(master, profile))
    assert edited.sections.summary.verification == "rejected"  # unchecked is never "verified"
    assert any("could not be checked" in n for n in edited.notes)


def test_when_the_editor_fails_the_masters_profil_and_skills_stay(master, profile):
    down = AIError("rate-limit", "Eden AI rate limit reached (retries exhausted).", 429)
    edited = edit_sections(FakeClient(down), **edit_inputs(master, profile))
    assert edited.sections.summary.use == "original" and edited.sections.skills.use == "original"
    assert edited.sections.summary.uses() == ["original"]
    assert any("could not rewrite the Profil and Skills" in n for n in edited.notes)
    assert edited.cost is None


def test_a_master_without_profil_or_skills_is_left_alone(profile):
    bare = parse_master(
        "\\documentclass{article}\\begin{document}\n"
        "\\cvexperience{09/2026 -- 02/2027}{t}{c}{p}{ \\item x }\n\\end{document}\n"
    )
    sections = original_sections(bare)
    assert sections.summary is None and sections.skills is None
    client = FakeClient()
    edited = edit_sections(
        client,
        **{
            **edit_inputs(parse_master(FIXTURE.read_text(encoding="utf-8")), profile),
            "master": bare,
        },
    )
    assert client.calls == [] and edited.sections.summary is None
