import pytest

from app.config import TailorConfig
from app.cv.compiler import Build
from app.cv.facts import build_pool
from app.cv.latex import parse_master, unescape
from app.tailor.audit import decide
from app.tailor.fit import fit, order
from app.tailor.guard import figures, new_figures, new_names
from app.tailor.prompt import (
    AuditItem,
    WriteInput,
    audit_messages,
    fill,
    level_text,
    signature,
    write_messages,
)
from app.tailor.render import render
from app.tailor.schemas import TailorBullet, TailorClaim, TailorEntry, Verdict
from tests.test_cv_core import FIXTURE, PROFILE

LEVELS = ("strict", "balanced", "bold", "stretch")


# -- guard ------------------------------------------------------------------------------------
def test_one_figure_in_every_spelling():
    assert figures("2 000 requêtes") == figures("2,000 requests") == figures("2000") == {"2000"}
    assert figures("86,7 % de score") == figures("86.7%") == {"86.7"}
    assert figures("latence sous 40ms, ~490 actions, 18,5 %") == {"40", "490", "18.5"}
    assert figures("0,850") == {"0.85"}  # a decimal, not a thousand
    assert figures("de 09/2026 à 02/2027") == {"9", "2026", "2", "2027"}


def test_a_figure_the_facts_do_not_contain_is_found():
    facts = ["Chatbot traitant 2 000 requêtes par jour, 86,7 % de score."]
    assert new_figures("traitant 2000 requêtes quotidiennes, 86.7 % de score", facts) == []
    assert new_figures("traitant plus de 3 000 requêtes, 90 % de score", facts) == ["90", "3000"]


FACTS = [
    "Développement d'une API FastAPI de scoring de documents, déployée sous Docker (CI).",
    "Chatbot RAG hybride (FAISS + BM25 + RRF), LLM locaux.",
]


@pytest.mark.parametrize(
    "text",
    [
        "API Python (FastAPI, Docker) de scoring de documents",  # Python: the entry's own skill
        "Chatbot RAG hybride avec FAISS/BM25 et des LLMs",  # plural, composite
        "Détection par l'IA, comparée à l'AI de référence",  # IA = AI
        "Réponse sous 40ms, pour 150M de paramètres",  # figures, not names
        "Tâches et/ou rapports, par ex. via e.g. un script",  # not tool names
    ],
)
def test_names_the_facts_show_are_not_invented(text):
    assert new_names(text, [*FACTS, "Python IA"]) == []


@pytest.mark.parametrize(
    ("text", "bad"),
    [
        ("API FastAPI déployée sur Kubernetes", ["Kubernetes"]),
        ("Pipelines CI/CD sous GitLab", ["CI/CD", "GitLab"]),  # CD is not in the facts
        ("Index Terraform et Qwen3", ["Terraform", "Qwen3"]),  # (lower case ones: the auditor)
        ("Services Node.js et C++", ["Node.js", "C++"]),
    ],
)
def test_a_technical_name_the_facts_lack_is_found(text, bad):
    assert new_names(text, FACTS) == bad


# -- prompts ----------------------------------------------------------------------------------
def _write_input(level="balanced"):
    return WriteInput(
        language="fr", level=level, company="Globex", posting="Ingénieur IA", facts="E1.1: x",
        education="EDU1: diplôme", profile_skills="Python, SQL", master_profil="Profil.",
        master_skills="Langages: Python", n_columns=2, max_projects=4, profil_chars=300,
    )  # fmt: skip


@pytest.mark.parametrize("level", LEVELS)
def test_the_writer_gets_only_its_level_and_no_blank_is_left(level):
    system = write_messages(_write_input(level))[0]["content"]
    assert "{{" not in system
    others = [lv for lv in LEVELS if lv != level]
    assert f"## {level.upper()}" in system
    assert not any(f"## {o.upper()}" in system for o in others)
    assert "<text" not in system  # the markup left in levels.md by the editor
    assert "Rules for the fact-checking judge" not in system
    assert "Universal restrictions" in system  # the floor is always there
    assert "written in French" in system and "exactly 2 columns" in system


def test_the_auditor_gets_the_judges_rules_for_the_same_level():
    items = [AuditItem("E1.b1", "bullet", "t", ["E1.1: f"]), AuditItem("profil", "profil", "p", [])]
    system, user = (m["content"] for m in audit_messages("bold", items, "E1.1: f"))
    assert "Rules for the fact-checking judge" in system and "## BOLD" in system
    assert "## STRICT" not in system
    assert '<item key="E1.b1" item_type="bullet">' in user
    assert "<profile_facts>" in user  # a Profil item needs the whole picture


def test_bullets_alone_do_not_carry_the_whole_profile():
    items = [AuditItem("E1.b1", "bullet", "t", ["E1.1: f"])]
    assert "<profile_facts>" not in audit_messages("balanced", items, "x")[1]["content"]


def test_an_unfilled_blank_is_an_error_not_a_silent_prompt():
    with pytest.raises(ValueError, match="nope"):
        fill("hello {{nope}}")
    assert "{{" not in level_text("strict", judge=True)


def test_the_signature_follows_the_level_the_models_and_the_prompts():
    base = signature(TailorConfig(), "balanced", "fr", 5)
    assert base == signature(TailorConfig(), "balanced", "fr", 5)
    assert base != signature(TailorConfig(), "bold", "fr", 5)
    assert base != signature(TailorConfig(model="x/y"), "balanced", "fr", 5)
    assert base != signature(TailorConfig(audit=False), "balanced", "fr", 5)
    assert base != signature(TailorConfig(), "balanced", "en", 5)


# -- what each level keeps --------------------------------------------------------------------
ITEM = AuditItem("E1.b1", "bullet", "text", ["E1.1: fact"])


@pytest.mark.parametrize(
    ("label", "kept_at"),
    [
        ("faithful", LEVELS),
        ("emphasis", ("balanced", "bold", "stretch")),
        ("inference", ("bold", "stretch")),
        ("addition", ()),  # at stretch it is only a suggestion, never in the CV
        ("violation", ()),
    ],
)
def test_the_acceptance_table_of_the_levels(label, kept_at):
    for level in LEVELS:
        d = decide(level, ITEM, Verdict(key="E1.b1", label=label, span="s", why="because"))
        assert d.kept is (level in kept_at), (level, label)
        assert d.audited is True
        if d.kept and label != "faithful":
            assert [(f.kind, f.span, f.declared) for f in d.flags] == [(label, "s", False)]
        if not d.kept:
            assert d.flags == [] and label in d.problem and "because" in d.problem


def test_a_flag_says_whether_the_writer_declared_it():
    item = AuditItem("k", "bullet", "t", [], claims=[TailorClaim(kind="emphasis", span="s")])
    d = decide("balanced", item, Verdict(key="k", label="emphasis", span="s"))
    assert d.flags[0].declared is True


def test_without_an_auditor_the_writers_own_declaration_is_all_there_is():
    plain = AuditItem("k", "bullet", "t", [])
    assert decide("strict", plain, None).kept and decide("strict", plain, None).audited is False

    def claim(kind):
        return AuditItem("k", "bullet", "t", [], claims=[TailorClaim(kind=kind, span="x")])

    assert decide("balanced", claim("emphasis"), None).kept
    assert not decide("strict", claim("emphasis"), None).kept
    assert not decide("balanced", claim("inference"), None).kept
    assert decide("bold", claim("inference"), None).kept
    assert not decide("stretch", claim("addition"), None).kept


# -- rendering --------------------------------------------------------------------------------
@pytest.fixture
def master():
    return parse_master(FIXTURE.read_text(encoding="utf-8"))


def _bullet(id_, text, priority=3, *, latex=None, use="tailored"):
    return TailorBullet(
        id=id_, facts=["x"], source_texts=["x"], original=unescape(latex or f"orig {id_}"),
        original_latex=latex, text=text, use=use, included=True, priority=priority,
    )  # fmt: skip


def _master_entries(master):
    """Every entry of the fixture master, with the master's own bullets, all 'original'."""
    pool = build_pool(PROFILE, master)
    entries = []
    for e in pool:
        if not e.on_cv:
            continue
        bullets = [
            _bullet(f"{e.ref}.b{n}", "", latex=f.latex, use="original")
            for n, f in enumerate((f for f in e.facts if f.latex), start=1)
        ]
        entries.append(
            TailorEntry(
                id=e.id, ref=e.ref, kind=e.kind, title=e.title, subtitle=e.subtitle,
                master_index=e.master_index, included=True, stack=e.stack, bullets=bullets,
            )
        )  # fmt: skip
    return entries


def test_an_all_original_answer_reproduces_the_master_byte_for_byte(master):
    assert render(master, _master_entries(master), None, None) == master.source


def test_only_the_rewritten_entry_changes_and_its_text_is_escaped(master):
    entries = _master_entries(master)
    entries[0].bullets[0] = _bullet("E1.b1", "Pipeline RAG & agents à 100 %", use="tailored")
    out = render(master, entries, None, None)
    assert r"\item Pipeline RAG \& agents à 100 \%" in out
    before, after = master.source, out
    assert after.startswith(before[: master.experiences[0].start])  # preamble and header intact
    assert after.endswith(before[master.projects[-1].end :])  # nothing after the projects moved
    assert before.count(r"\item") - 1 == after.count(r"\item") - 1  # one replaced, none added


# -- fit --------------------------------------------------------------------------------------
def _entries(*spec):
    """spec: (kind, [priorities]) per entry."""
    entries = []
    for ei, (kind, priorities) in enumerate(spec):
        bullets = [_bullet(f"{kind[0]}{ei}.b{bi}", "t", p) for bi, p in enumerate(priorities)]
        entries.append(
            TailorEntry(
                id=str(ei), ref=f"{kind[0]}{ei}", kind=kind, title="t", subtitle="",
                master_index=ei,
                included=True, stack=[], bullets=bullets,
            )
        )  # fmt: skip
    return entries


def _fake_compile(entries, capacity, log):
    def compile_():
        log.append(sum(b.included for e in entries for b in e.bullets))
        n = log[-1]
        return Build(ok=True, pages=1 if n <= capacity else 2, used_pt=100.0, text_height_pt=200.0)

    return compile_


BASE = Build(ok=True, pages=1, used_pt=198.0, text_height_pt=200.0)


def test_the_strongest_bullet_of_each_experience_and_the_best_project_are_pinned():
    entries = _entries(("experience", [2, 5, 3]), ("experience", [1]), ("project", [4, 5]),
                       ("project", [3]))  # fmt: skip
    pinned, rest = order(entries)
    assert [b.id for b in pinned] == [
        "e0.b1",
        "e1.b0",
        "p2.b1",
    ]  # priority 5, only one, best project
    assert [b.id for b in rest] == [
        "p2.b0",
        "e0.b2",
        "p3.b0",
        "e0.b0",
    ]  # 4, then 3 (job first), 3, 2


def test_the_page_gets_the_largest_prefix_that_fits_in_few_compiles():
    entries = _entries(("experience", [5, 4, 3, 2, 1]), ("experience", [5, 4, 3, 2, 1]))
    log: list[int] = []
    build, notes = fit(entries, None, None, BASE, _fake_compile(entries, 7, log))
    shown = {b.id for e in entries for b in e.bullets if b.included}
    assert len(shown) == 7 and build.pages == 1
    assert {"e0.b0", "e1.b0", "e0.b1", "e1.b1", "e0.b2", "e1.b2"} <= shown  # priority 5, 4, 3 first
    assert len(log) <= 6  # a binary search, not one compile per bullet
    assert "7 of 10" in notes[-1]


def test_nothing_is_dropped_when_everything_fits():
    entries = _entries(("experience", [5, 4]), ("project", [3]))
    fit(entries, None, None, BASE, _fake_compile(entries, 99, []))
    assert all(b.included for e in entries for b in e.bullets)


def test_a_tailored_profil_that_overflows_gives_way_to_the_masters():
    from app.tailor.schemas import TailorProfil

    entries = _entries(("experience", [5, 4]))
    profil = TailorProfil(original="orig", text="long", use="tailored")

    def compile_():
        n = sum(b.included for e in entries for b in e.bullets)
        over = profil.use == "tailored"  # the page only fits with the master's Profil
        return (
            Build(ok=True, pages=2 if over else 1, used_pt=1.0, text_height_pt=2.0) if n else None
        )

    build, notes = fit(entries, profil, None, BASE, compile_)
    assert profil.use == "original" and build.pages == 1
    assert any("Profil" in n for n in notes)


def test_if_even_the_pinned_bullets_do_not_fit_it_says_so():
    entries = _entries(("experience", [5, 4]), ("experience", [5]))
    build, notes = fit(entries, None, None, BASE, _fake_compile(entries, 1, []))
    assert build.pages == 2 and "do not fit" in notes[-1]
