from pathlib import Path

import pytest

from app.cv import build as cvbuild
from app.cv.checks import check_bullet, named_terms, numbers
from app.cv.compiler import Build
from app.cv.facts import build_pool, describe_pool
from app.cv.latex import (
    escape,
    find_calls,
    normalize_text,
    parse_dates,
    parse_master,
    replace_run,
    split_items,
    unescape,
)
from app.cv.measure import available_uses, build_probes, parse_measures, read_heights
from app.cv.plan import _RawPlan, build_entries
from app.cv.schemas import CvBullet, CvEntry
from app.profile_schema import Profile

FIXTURE = Path(__file__).parent / "fixtures" / "cv_master_test.tex"

PROFILE = Profile.model_validate(
    {
        "experiences": [
            {
                "id": "exp-cdd",
                "company": "Acme",
                "title": "Ingénieur IA Générative",
                "start": "2026-09",
                "end": "2027-02",
                "bullets": [
                    "Évolution du pipeline RAG vers une architecture RAG agentique, avec tool "
                    "calling vers des services externes (Jira et Microsoft Teams).",
                    "Développement d'un système d'agents pilotant la plateforme en langage "
                    "naturel, avec appel d'outils métiers.",
                    "Intégration de Langfuse pour l'observabilité (utilisée, non déployée en "
                    "production).",
                ],
                "skills": ["Agentic AI", "Jira", "Microsoft Teams", "Langfuse"],
            },
            {
                "id": "exp-alt",
                "company": "Acme",
                "title": "Ingénieur IA / GenAI alternant",
                "start": "2025-09",
                "end": "2026-09",
                "bullets": [
                    "Conception d'un chatbot RAG hybride (FAISS + BM25 + RRF) : benchmark de 18 "
                    "configurations, 86,7 % de score composite, déploiement FastAPI/Docker.",
                    "Système multi-agents sous LangGraph, réduisant de 80 % le temps de "
                    "production des rapports : 7 agents, 13 catégories traitées en parallèle.",
                    "Mise en place de pipelines CI sur GitLab.",
                ],
                "skills": ["Python", "LangGraph", "FastAPI", "Docker", "FAISS", "BM25", "RRF"],
            },
        ],
        "projects": [
            {
                "id": "proj-slm",
                "name": "Construction d'un Small Language Model (SLM)",
                "description": "Recherche indépendante en cours, entraînement sur Modal.",
                "bullets": [
                    "Conception et entraînement de modèles decoder-only de 50–150M paramètres."
                ],
                "skills": ["Python", "PyTorch", "Modal"],
            },
            {
                "id": "proj-trading",
                "name": "Systematic Trading — Machine Learning & MLOps",
                "description": "Résultats issus de backtests, pas de performance réelle.",
                "bullets": [
                    "Système de ranking ML sur ~490 actions : 18,5 % de rendement annualisé (backtest)."
                ],
                "skills": ["Python", "XGBoost", "MLflow"],
            },
            {
                "id": "proj-pii",
                "name": "Détection de PII en français",
                "description": "Projet personnel en cours.",
                "bullets": ["Passerelle locale de détection de données personnelles avec spaCy."],
                "skills": ["Python", "spaCy"],
            },
        ],
    }
)


@pytest.fixture
def master():
    return parse_master(FIXTURE.read_text(encoding="utf-8"))


# -- LaTeX text ---------------------------------------------------------------------------------
def test_escape_makes_text_inert_and_matches_the_masters_style():
    assert escape("86,7 % de R&D") == r"86,7 \% de R\&D"  # "86,7 \%" is how the master writes it
    assert escape("a_b #1 $5 {x}") == r"a\_b \#1 \$5 \{x\}"
    hostile = escape(r"\input{/etc/passwd} \write18{rm -rf} ~ ^")
    assert "\\input" not in hostile.replace(r"\textbackslash{}input", "")  # no live command
    assert hostile.startswith(r"\textbackslash{}input\{/etc/passwd\}")
    assert normalize_text("« l’IA… » → ok") == '" l\'IA... " -> ok'


def test_unescape_inverts_what_the_master_uses():
    raw = r"86,7 \% de score \& co, 50--150M \textperiodcentered\ Python"
    assert unescape(raw) == "86,7 % de score & co, 50–150M · Python"


def test_find_calls_skips_definitions_comments_and_handles_nesting():
    src = (
        r"\begin{document}"
        "\n"
        r"% \cvexperience{a}{b}{c}{d}{e}"
        "\n"
        r"\cvexperience{1}{t {bold} \%}{c}{d}{ \item x \item y }"
        "\n"
        r"\cvexperience"
        "\n  {2}\n  {t}  % note\n  {c}\n  {d}\n  { "
        r"\item z }"
        "\n"
    )
    calls = find_calls(src, "cvexperience", 5, src.index(r"\begin{document}"))
    assert [c.args[0] for c in calls] == ["1", "2"]
    assert calls[0].args[1] == r"t {bold} \%"
    assert split_items(calls[0].args[4]) == ["x", "y"]


def test_parse_dates():
    assert parse_dates("09/2026 -- 02/2027") == ("2026-09", "2027-02")
    assert parse_dates("06/2025 -- Présent") == ("2025-06", None)
    assert parse_dates("no dates") is None


def test_master_parses_and_writing_each_entry_back_reproduces_it_exactly(master):
    assert (len(master.experiences), len(master.projects)) == (2, 2)
    assert master.photo_on is False
    src = master.source
    out = replace_run(src, master.experiences, [src[c.start : c.end] for c in master.experiences])
    again = parse_master(out)
    out = replace_run(out, again.projects, [out[c.start : c.end] for c in again.projects])
    assert out == src


def test_replace_run_changes_only_the_entries(master):
    src = master.source
    out = replace_run(src, master.projects, ["\\cvproject{only}{one}{\\item x}"])
    first, last = master.projects[0], master.projects[-1]
    assert out[: first.start] == src[: first.start]
    assert out.endswith(src[last.end :])
    assert len(parse_master(out).projects) == 1


# -- fact checks ----------------------------------------------------------------------------------
def test_numbers_unify_decimal_comma_and_ignore_trailing_zeros():
    assert numbers("86,7 % et 18,50 % sur 490 actions") == {"86.7", "18.5", "490"}


def test_named_terms_skip_the_first_word_but_catch_names():
    terms = named_terms("Évolution du pipeline RAG avec FastAPI et Jira (Microsoft Teams) : tests")
    assert terms == ["RAG", "FastAPI", "Jira", "Microsoft", "Teams"]


SRC = [
    "Conception d'un chatbot RAG hybride (FAISS + BM25 + RRF) : benchmark de 18 configurations, "
    "86,7 % de score composite, déploiement FastAPI/Docker.",
    "Système multi-agents sous LangGraph, réduisant de 80 % le temps de production des rapports.",
]
SKILLS = ["Python", "LangGraph", "FastAPI", "Docker", "FAISS", "BM25", "RRF"]


def test_a_faithful_rewrite_passes_including_translation_and_aliases():
    assert check_bullet("Hybrid RAG chatbot (FAISS + BM25 + RRF): 18 configurations benchmarked, "
                        "86.7% composite score, deployed with FastAPI and Docker.", SRC, SKILLS) == []  # fmt: skip
    # The posting says "Retrieval-Augmented Generation": an alias of RAG, so allowed.
    assert (
        check_bullet(
            "Chatbot Retrieval-Augmented Generation hybride avec FAISS, BM25 et RRF.", SRC, SKILLS
        )
        == []
    )
    assert (
        check_bullet(
            "Multi-agents sous LangGraph, réduisant de 80 % le temps de production.", SRC, SKILLS
        )
        == []
    )


@pytest.mark.parametrize(
    ("text", "fragment"),
    [
        ("Chatbot RAG hybride, 90 % de score composite.", "Figure(s)"),
        ("Chatbot RAG hybride déployé sur Kubernetes.", "Kubernetes"),
        ("Chatbot RAG hybride avec FAISS, 12 configurations testées.", "12"),
        ("Chatbot RAG hybride et amélioration de la latence de moitié.", "result"),
        ("Système multi-agents sous LangGraph et PyTorch.", "PyTorch"),
        ("x" * 300, "Too long"),
        ("", "empty"),
    ],
)
def test_invented_figures_names_results_and_length_are_refused(text, fragment):
    problems = check_bullet(text, SRC, SKILLS)
    assert problems and any(fragment in p for p in problems), problems


def test_an_outcome_word_is_fine_when_a_cited_fact_has_one():
    # "réduisant" is in the second source, so "réduction" in the same family is not invented.
    assert (
        check_bullet(
            "LangGraph multi-agents : réduction de 80 % du temps de production.", SRC, SKILLS
        )
        == []
    )
    # ... but the first source states no result, so claiming one about the chatbot is refused.
    assert check_bullet("Chatbot RAG hybride, réduction de la latence.", SRC[:1], SKILLS)


# -- the pool -------------------------------------------------------------------------------------
def test_pool_maps_master_wording_to_profile_facts_and_flags_ongoing_work(master):
    pool = {e.ref: e for e in build_pool(PROFILE, master)}
    assert set(pool) == {"E1", "E2", "P1", "P2", "P3"}
    e1 = pool["E1"]
    assert e1.master_index == 0 and e1.on_cv
    assert [f.latex is not None for f in e1.facts] == [True, True, False]  # 3rd is not on the CV
    # The slightly different dash in the project's name does not hide it from the master.
    assert pool["P2"].master_index == 1 and pool["P2"].on_cv
    assert pool["P3"].call is None  # a project the master does not show
    assert pool["P1"].ongoing and pool["P3"].ongoing and not pool["P2"].ongoing
    assert pool["P1"].stack == ["Python", "PyTorch", "Modal"]
    text = describe_pool(list(pool.values()))
    assert "[current CV wording]" in text and "ONGOING" in text and "E1.3" in text


def test_a_master_only_bullet_becomes_its_own_fact(master):
    profile = PROFILE.model_copy(deep=True)
    profile.experiences[0].bullets.pop(0)  # the profile no longer has the master's first bullet
    e1 = build_pool(profile, master)[0]
    assert [f.id for f in e1.facts if f.latex is not None] == ["E1.1", "E1.m1"]


# -- entries from a plan -------------------------------------------------------------------------
def test_unsupported_rewrites_revert_to_the_original_and_say_why(master):
    pool = build_pool(PROFILE, master)
    plan = _RawPlan.model_validate(
        {
            "experiences": [
                {
                    "ref": "E1",
                    "bullets": [
                        {
                            "text": "Architecture RAG agentique avec tool calling vers Jira et Microsoft Teams.",
                            "sources": ["E1.1"],
                            "priority": 5,
                        },
                        {
                            "text": "Agents pilotant la plateforme avec Kubernetes, 40 % plus rapide.",
                            "sources": ["E1.2"],
                            "priority": 4,
                        },
                        {"text": "Bullet citing nothing real.", "sources": ["E9.9"], "priority": 3},
                    ],
                }
            ],
            "projects": [
                {
                    "ref": "P3",
                    "bullets": [
                        {
                            "text": "Détection locale de données personnelles avec spaCy.",
                            "sources": ["P3.1"],
                            "priority": 3,
                        }
                    ],
                    "stack": ["Python", "spaCy", "Rust"],
                },
                {"ref": "E1", "bullets": []},  # not a project: ignored
            ],
        }
    )
    entries, notes = build_entries(pool, plan, max_projects=5)
    assert [e.ref for e in entries] == ["E1", "E2", "P3"]
    b1, b2 = entries[0].bullets
    assert (b1.verification, b1.use) == ("verified", "tailored")
    assert (b2.verification, b2.use) == ("rejected", "original")
    assert any("Kubernetes" in p for p in b2.problems) and b2.tailored != b2.original
    assert b2.original.startswith("Développement d'un système d'agents")
    # E2 was not planned at all: it keeps what the CV says today.
    assert [b.verification for b in entries[1].bullets] == ["unchanged", "unchanged"]
    assert entries[2].stack == ["Python", "spaCy"]  # Rust is not one of the project's technologies
    assert any("Rust" in n for n in notes) and any("cited no known fact" in n for n in notes)


# -- rendering -------------------------------------------------------------------------------------
def _entries(master, **overrides):
    pool = build_pool(PROFILE, master)
    plan = _RawPlan.model_validate({"experiences": [], "projects": []})
    entries, _ = build_entries(pool, plan, 5)  # every experience as the CV has it today
    return entries


def test_an_untouched_selection_renders_the_master_exactly(master):
    entries = _entries(master)
    assert cvbuild.render_cv(master, entries) == master.source


def test_rendering_a_change_touches_only_that_entry_and_escapes_text(master):
    entries = _entries(master)
    b = entries[1].bullets[0]
    b.tailored, b.use, b.verification = (
        "Chatbot RAG & 86,7 % de score_composite",
        "tailored",
        "verified",
    )
    out = cvbuild.render_cv(master, entries)
    assert r"\item Chatbot RAG \& 86,7 \% de score\_composite" in out
    first_exp = master.experiences[0]
    assert out[: first_exp.start] == master.source[: first_exp.start]  # preamble, header: unchanged
    assert out.endswith(master.source[master.projects[-1].end :])  # skills etc.: unchanged
    assert master.source[first_exp.start : first_exp.end] in out  # the first entry: its own text
    assert out.count(r"\cvexperience") == master.source.count(r"\cvexperience")


def test_new_projects_use_the_masters_macro_and_escaped_stack(master):
    entries = _entries(master)
    pool = {e.ref: e for e in build_pool(PROFILE, master)}
    plan = _RawPlan.model_validate(
        {
            "projects": [
                {
                    "ref": "P3",
                    "stack": ["spaCy", "Python"],
                    "bullets": [
                        {
                            "text": "Passerelle locale de détection de données personnelles & spaCy.",
                            "sources": ["P3.1"],
                            "priority": 3,
                        }
                    ],
                }
            ]
        }
    )
    proj, _ = build_entries(list(pool.values()), plan, 5)
    out = cvbuild.render_cv(master, [*entries[:2], *proj[2:]])
    assert (
        "\\cvproject\n    {Détection de PII en français}\n    {spaCy \\textperiodcentered\\ Python}"
        in out
    )
    assert r"\item Passerelle locale de détection de données personnelles \& spaCy." in out
    assert "Systematic Trading" not in out  # projects not chosen are not shown


# -- fitting (compile stubbed) --------------------------------------------------------------------
def _bullet(i, priority, text="x" * 90):
    return CvBullet(
        id=f"b{i}", sources=[f"E1.{i}"], source_texts=[text], original=text, original_latex=None,
        tailored=text, use="tailored", included=True, priority=priority,
        verification="verified", problems=[], judge=None,
    )  # fmt: skip


def _entry(ref, kind, bullets, included=True):
    return CvEntry(
        id=ref, ref=ref, kind=kind, title=ref, subtitle="", master_index=None, included=included,
        stack=[], stack_original=[], bullets=bullets,
    )  # fmt: skip


def test_drop_one_removes_the_lowest_priority_and_keeps_every_job_alive():
    e1 = _entry("E1", "experience", [_bullet(1, 5), _bullet(2, 1)])
    e2 = _entry("E2", "experience", [_bullet(3, 2)])
    entries = [e1, e2]
    assert cvbuild.drop_one(entries) and not e1.bullets[1].included
    assert not cvbuild.drop_one(entries)  # E1 and E2 would be left without a bullet
    assert [b.included for b in e1.bullets] == [True, False] and e2.bullets[0].included


def test_drop_one_removes_a_whole_project_with_its_last_bullet_but_keeps_one_project():
    exp = _entry("E1", "experience", [_bullet(1, 5)])
    p1 = _entry("P1", "project", [_bullet(2, 1)])
    p2 = _entry("P2", "project", [_bullet(3, 2)])
    entries = [exp, p1, p2]
    assert cvbuild.drop_one(entries) and not p1.included  # emptied => the project goes
    assert not cvbuild.drop_one(entries) and p2.included  # the last project stays


def test_restore_puts_back_the_most_important_removed_bullet_of_a_shown_entry():
    e = _entry("E1", "experience", [_bullet(1, 5), _bullet(2, 3), _bullet(3, 4)])
    e.bullets[1].included = e.bullets[2].included = False
    got = cvbuild.restore_one([e])
    assert got and got[1].id == "b3"  # priority 4 beats 3
    hidden = _entry("P1", "project", [_bullet(4, 5)], included=False)
    hidden.bullets[0].included = False
    assert cvbuild.restore_one([hidden]) is None  # an entry that was dropped stays dropped


def _stub(limit, free=40.0):
    """A fake compiler: the document is 'too long' when its text exceeds `limit` characters."""
    calls = []

    def compile_fn(source):
        calls.append(len(source))
        pages = 2 if len(source) > limit else 1
        return Build(ok=True, pages=pages, used_pt=770.0, text_height_pt=770.0 + free, pdf=None)

    compile_fn.calls = calls
    return compile_fn


def test_fit_drops_lowest_priority_until_it_fits_and_reports_it(master):
    entries = _entries(master)
    long = "mot " * 40
    for e in entries:
        for i, b in enumerate(e.bullets):
            b.tailored, b.use, b.priority = long + str(i), "tailored", 5 - i
    # Add a low-priority extra to each job, which must go first.
    for e in entries:
        e.bullets.append(_bullet(9, 1, long))
        e.bullets[-1].id = e.ref + ".extra"
    size = len(cvbuild.render_cv(master, entries))
    result = cvbuild.fit(master, entries, _stub(limit=size - 50), 1, 10)
    assert result.build.pages == 1
    # All extras tie at priority 1: the later job loses its extra first, and that was enough.
    assert not entries[1].bullets[-1].included and entries[0].bullets[-1].included
    assert any("left out" in n for n in result.notes)
    assert result.compiles <= 10


def test_fit_gives_up_cleanly_when_nothing_more_can_go(master):
    entries = _entries(master)
    result = cvbuild.fit(master, entries, _stub(limit=10), 1, 6)
    assert result.build.pages == 2  # reported as not fitting, not hidden
    assert result.compiles <= 6


def test_fit_uses_spare_room_for_removed_bullets_and_reverts_when_one_does_not_fit(master):
    entries = _entries(master)
    entries[1].bullets.append(_bullet(9, 4, "mot " * 30))
    entries[1].bullets[-1].included = False
    big = len(cvbuild.render_cv(master, entries))
    # Room for the extra bullet: it is restored.
    cvbuild.fit(master, entries, _stub(limit=big + 2000, free=60.0), 1, 10)
    assert entries[1].bullets[-1].included
    # No room: it is tried, refused, and stays out.
    entries[1].bullets[-1].included = False
    ok = len(cvbuild.render_cv(master, entries))
    cvbuild.fit(master, entries, _stub(limit=ok + 5, free=60.0), 1, 10)
    assert not entries[1].bullets[-1].included


# -- one-line versions and measuring -----------------------------------------------------------------
def test_a_short_version_is_checked_like_the_rewrite_and_dropped_when_pointless(master):
    pool = build_pool(PROFILE, master)
    plan = _RawPlan.model_validate(
        {
            "experiences": [
                {
                    "ref": "E1",
                    "bullets": [
                        {
                            "text": "Architecture RAG agentique avec tool calling vers Jira et Teams.",
                            "short": "Architecture RAG agentique avec tool calling vers Jira.",
                            "sources": ["E1.1"],
                            "priority": 5,
                        },
                        {
                            "text": "Système d'agents pilotant la plateforme en langage naturel.",
                            "short": "Système d'agents pilotant la plateforme, 40 % plus rapide.",  # invented
                            "sources": ["E1.2"],
                            "priority": 4,
                        },
                        {
                            "text": "Intégration de Langfuse pour l'observabilité.",
                            "short": "Intégration de Langfuse pour l'observabilité (utilisée, non déployée en "
                            "production) dans toute la plateforme existante.",  # longer
                            "sources": ["E1.3"],
                            "priority": 2,
                        },
                    ],
                }
            ]
        }
    )
    entries, _ = build_entries(pool, plan, 5)
    ok, bad, longer = entries[0].bullets
    assert (ok.short, ok.short_verification, ok.short_problems) == (
        "Architecture RAG agentique avec tool calling vers Jira.",
        "verified",
        [],
    )
    assert bad.short_verification == "rejected" and any("40" in p for p in bad.short_problems)
    assert longer.short is None and longer.short_verification is None  # not shorter: not offered


def test_a_short_use_renders_the_short_text_and_a_refused_one_is_not_offered(master):
    entries = _entries(master)
    b = entries[0].bullets[0]
    b.short, b.short_verification, b.use = "Version courte & nette", "verified", "short"
    assert r"\item Version courte \& nette" in cvbuild.render_cv(master, entries)
    assert b.text == "Version courte & nette"
    assert available_uses(b) == ["original", "short"]
    b.short_verification = "rejected"
    assert available_uses(b) == ["original"]


def test_probe_document_and_log_reading(master):
    entries = _entries(master)
    probes = build_probes(master, entries)
    assert probes.source.count(r"\end{document}") == 1
    assert probes.source.index(r"\begin{document}") < probes.source.index("CVM:d1")
    assert master.source[master.experiences[0].start : master.experiences[0].end] in probes.source
    log = "\n".join(
        f"CVM:{key}:{h}pt:{d}pt" for key, (h, d) in {"d1": (8.4, 0.0), "d2": (22.0, 0.0)}.items()
    )
    assert parse_measures(log + "\nnoise CVM:bad") == {"d1": (8.4, 0.0), "d2": (22.0, 0.0)}
    assert read_heights(probes, log) is None  # a missing measurement is never guessed
