"""The composer's pure parts: the menu it reads, the validation of its answer, how a selection is
applied. No LaTeX and no AI (the full pipeline with a scripted AI is in test_cv_api.py)."""

from app.cv.compose import (
    Selection,
    _Composition,
    _EntryPick,
    _Pick,
    apply_selection,
    menu_text,
    room_for_more,
    validate,
)
from app.cv.measure import Heights
from app.cv.schemas import CvBullet, CvEntry, CvSkills, CvSummary, Sections, SkillColumn


def bullet(n, ref, *, priority=3, short=True, rejected=False):
    return CvBullet(
        id=f"{ref}.b{n}",
        sources=[f"{ref}.{n}"],
        source_texts=["source"],
        original=f"original {ref} {n}",
        original_latex=f"original {ref} {n}" if n == 1 else None,
        tailored=f"tailored {ref} {n}",
        use="original" if rejected else "tailored",
        included=True,
        priority=priority,
        verification="rejected" if rejected else "verified",
        problems=[],
        judge=None,
        short=f"short {ref} {n}" if short else None,
        short_verification="verified" if short else None,
    )


def entry(ref, kind, bullets, master_index=0):
    return CvEntry(
        id=f"id-{ref}",
        ref=ref,
        kind=kind,
        title=f"Title {ref}",
        subtitle="Acme" if kind == "experience" else "",
        master_index=master_index,
        included=True,
        stack=[],
        stack_original=[],
        bullets=bullets,
    )


def setup():
    """Two jobs and two projects; a bullet costs 24 pt long, 12 pt short."""
    entries = [
        entry("E1", "experience", [bullet(1, "E1"), bullet(2, "E1", rejected=True)]),
        entry("E2", "experience", [bullet(1, "E2", short=False)], master_index=1),
        entry("P3", "project", [bullet(1, "P3")], master_index=0),
        entry("P2", "project", [bullet(1, "P2")], master_index=1),
    ]
    cost, overhead = {}, {}
    for ei, e in enumerate(entries):
        overhead[ei] = 20.0
        for bi, b in enumerate(e.bullets):
            cost[(ei, bi, "original")] = 24.0
            if b.verification == "verified":
                cost[(ei, bi, "tailored")] = 24.0
            if b.short:
                cost[(ei, bi, "short")] = 12.0
    return entries, Heights(master_var=150.0, overhead=overhead, cost=cost, line_pt=12.0)


def comp(*picks, reasoning=""):
    return _Composition(
        entries=[
            _EntryPick(ref=ref, bullets=[_Pick(id=i, use=u) for i, u in bullets])
            for ref, bullets in picks
        ],
        reasoning=reasoning,
    )


GOOD = comp(
    ("E1", [("E1.b1", "tailored"), ("E1.b2", "original")]),
    ("E2", [("E2.b1", "original")]),
    ("P2", [("P2.b1", "short")]),
)


def test_the_menu_shows_every_wording_with_its_measured_height_and_what_is_refused():
    entries, heights = setup()
    text = menu_text(entries, heights)
    assert (
        "## E1 [experience] Title E1 — Acme (always shown) [on the CV today]; header 20.0 pt"
        in text
    )
    assert "## P3 [project] Title P3 (optional)" in text
    assert "- E1.b1 (priority 3)" in text
    assert "tailored: 24.0 pt (2 line(s)): tailored E1 1" in text
    assert "short: 12.0 pt (1 line(s)): short E1 1" in text
    assert "original: 24.0 pt (2 line(s)) [on the CV today]: original E1 1" in text
    # A refused rewrite and a missing short version are not on the menu: the AI cannot pick them.
    assert "tailored E1 2" not in text and "short E2 1" not in text


def test_a_valid_composition_is_costed_from_the_measured_heights():
    entries, heights = setup()
    sel, problems = validate(entries, heights, GOOD, budget=500, max_projects=3)
    assert problems == [] and sel is not None
    # E1: 20 + 24 + 24, E2: 20 + 24, P2: 20 + 12
    assert sel.cost == 144.0
    assert sel.picks[0] == [(0, "tailored"), (1, "original")]
    assert sel.project_order == [3]


def test_over_budget_is_reported_with_the_amount_and_the_biggest_items():
    entries, heights = setup()
    sel, problems = validate(entries, heights, GOOD, budget=100, max_projects=3)
    assert sel is not None and sel.cost == 144.0  # the caller still learns the cost
    assert len(problems) == 1
    msg = problems[0]
    assert "over by 44.0 pt" in msg and "about 3.7 lines" in msg
    assert "E1.b1 as 'tailored' takes 24.0 pt (original: 24.0 pt; short: 12.0 pt)" in msg


def test_a_selection_exactly_at_the_budget_is_accepted():
    entries, heights = setup()
    _, problems = validate(entries, heights, GOOD, budget=144.0, max_projects=3)
    assert problems == []


def test_rule_breaks_are_listed_and_nothing_is_costed():
    entries, heights = setup()

    def problems_of(c, **kw):
        sel, problems = validate(entries, heights, c, budget=500, max_projects=kw.get("n", 3))
        assert sel is None
        return " | ".join(problems)

    # Unknown entry / bullet, a wording that does not exist, duplicates.
    assert "X9 is not an entry" in problems_of(comp(("X9", [("X9.b1", "original")])))
    assert "E1.b9 is not a bullet of E1" in problems_of(comp(("E1", [("E1.b9", "original")])))
    assert "has no 'short' wording (available: original, tailored)" in problems_of(
        comp(
            ("E2", [("E2.b1", "short")]),
            ("E1", [("E1.b1", "original")]),
            ("P2", [("P2.b1", "original")]),
        )
    )
    assert "has no 'tailored' wording" in problems_of(
        comp(
            ("E1", [("E1.b2", "tailored")]),
            ("E2", [("E2.b1", "original")]),
            ("P2", [("P2.b1", "original")]),
        )
    )
    assert "listed twice" in problems_of(comp(("E1", [("E1.b1", "original"), ("E1.b1", "short")])))
    assert "appears twice" in problems_of(
        comp(("E1", [("E1.b1", "original")]), ("E1", [("E1.b2", "original")]))
    )
    # Every job keeps a bullet; 1..N projects.
    missing = problems_of(comp(("E1", [("E1.b1", "original")]), ("P2", [("P2.b1", "original")])))
    assert "E2 (Title E2) is an experience: it must keep at least one bullet" in missing
    no_project = problems_of(comp(("E1", [("E1.b1", "original")]), ("E2", [("E2.b1", "original")])))
    assert "At least one project must be shown" in no_project
    two = comp(
        ("E1", [("E1.b1", "original")]),
        ("E2", [("E2.b1", "original")]),
        ("P2", [("P2.b1", "original")]),
        ("P3", [("P3.b1", "original")]),
    )
    assert "At most 1 projects may be shown, not 2" in problems_of(two, n=1)


def test_a_project_without_bullets_is_simply_left_out():
    entries, heights = setup()
    c = comp(
        ("E1", [("E1.b1", "original")]),
        ("E2", [("E2.b1", "original")]),
        ("P3", []),
        ("P2", [("P2.b1", "original")]),
    )
    sel, problems = validate(entries, heights, c, budget=500, max_projects=3)
    assert problems == [] and sel and sel.project_order == [3] and 2 not in sel.picks


def test_applying_a_selection_orders_sets_wordings_and_keeps_the_masters_job_order():
    entries, heights = setup()
    c = comp(
        ("E2", [("E2.b1", "original")]),
        ("E1", [("E1.b2", "original"), ("E1.b1", "short")]),
        ("P2", [("P2.b1", "tailored")]),
    )
    sel, problems = validate(entries, heights, c, budget=500, max_projects=3)
    assert problems == [] and sel
    out, _ = apply_selection(entries, sel)
    assert [e.ref for e in out] == [
        "E1",
        "E2",
        "P2",
        "P3",
    ]  # jobs first, shown projects, then left out
    e1 = out[0]
    assert [(b.id, b.use, b.included) for b in e1.bullets] == [
        ("E1.b2", "original", True),
        ("E1.b1", "short", True),
    ]
    assert out[2].included and out[2].bullets[0].use == "tailored"
    left_out = out[3]
    assert (
        left_out.included is False and left_out.bullets[0].included is True
    )  # best one stays ticked
    # The input is untouched: the measured indexes stay valid for the next round.
    assert [b.id for b in entries[0].bullets] == ["E1.b1", "E1.b2"] and entries[0].bullets[
        0
    ].use == "tailored"


def test_unpicked_bullets_of_a_shown_entry_are_switched_off_after_the_picked_ones():
    entries, heights = setup()
    c = comp(
        ("E1", [("E1.b2", "original")]),
        ("E2", [("E2.b1", "original")]),
        ("P2", [("P2.b1", "original")]),
    )
    sel, _ = validate(entries, heights, c, budget=500, max_projects=3)
    assert isinstance(sel, Selection)
    e1 = apply_selection(entries, sel)[0][0]
    assert [(b.id, b.included) for b in e1.bullets] == [("E1.b2", True), ("E1.b1", False)]


def test_room_for_more_only_when_something_unused_would_fit():
    entries, heights = setup()
    c = comp(
        ("E1", [("E1.b1", "tailored"), ("E1.b2", "original")]),
        ("E2", [("E2.b1", "original")]),
        ("P2", [("P2.b1", "original")]),
    )
    sel, _ = validate(entries, heights, c, budget=500, max_projects=3)
    # Only the project P3 is unused: its header (20 pt) plus its cheapest wording (12 pt).
    assert room_for_more(entries, heights, sel, free_pt=32.0, max_projects=3)
    assert not room_for_more(entries, heights, sel, free_pt=31.0, max_projects=3)
    # No project slot left: P3 is out of reach, and everything else is already used.
    assert not room_for_more(entries, heights, sel, free_pt=100.0, max_projects=1)


def test_room_for_more_sees_a_fuller_wording_of_a_shortened_bullet():
    entries, heights = setup()
    c = comp(
        ("E1", [("E1.b1", "short"), ("E1.b2", "original")]),
        ("E2", [("E2.b1", "original")]),
        ("P2", [("P2.b1", "original")]),
        ("P3", [("P3.b1", "original")]),
    )
    sel, _ = validate(entries, heights, c, budget=500, max_projects=3)
    assert room_for_more(entries, heights, sel, free_pt=12.0, max_projects=3)  # short -> tailored
    assert not room_for_more(entries, heights, sel, free_pt=11.0, max_projects=3)


# -- the Profil and the Skills block on the menu ---------------------------------------------------
def with_sections():
    entries, heights = setup()
    summary = CvSummary(
        original="Profil d'origine.",
        tailored="Profil adapté à l'offre.",
        short="Profil court.",
        use="tailored",
        verification="verified",
        short_verification="verified",
    )
    skills = CvSkills(
        original=[SkillColumn(label="Langages", items=["Python", "SQL"])],
        tailored=[SkillColumn(label="Langages", items=["Python", "SQL", "Rust"])],
        use="tailored",
        verification="verified",
    )
    heights.section_cost = {
        ("summary", "original"): 36.0,
        ("summary", "tailored"): 36.0,
        ("summary", "short"): 24.0,
        ("skills", "original"): 30.0,
        ("skills", "tailored"): 42.0,
    }
    return entries, heights, Sections(summary, skills)


def test_the_menu_lists_the_profil_and_the_skills_with_their_measured_heights():
    entries, heights, sections = with_sections()
    text = menu_text(entries, heights, sections)
    assert "## PROFIL [summary] (always shown; choose one wording)" in text
    assert "short: 24.0 pt (2 line(s)): Profil court." in text
    assert "original: 36.0 pt (3 line(s)) [on the CV today]: Profil d'origine." in text
    assert "## SKILLS [skills]" in text and "tailored: 42.0 pt" in text
    assert "Langages: Python, SQL, Rust" in text
    assert "short:" not in text.split("## SKILLS")[1].split("## E1")[0]  # no checked short version


def test_section_heights_count_in_the_cost_and_the_budget():
    entries, heights, sections = with_sections()
    c = comp(
        ("E1", [("E1.b1", "tailored"), ("E1.b2", "original")]),
        ("E2", [("E2.b1", "original")]),
        ("P2", [("P2.b1", "short")]),
    )
    sel, problems = validate(entries, heights, c, budget=500, max_projects=3, sections=sections)
    assert problems == [] and sel
    assert (sel.summary_use, sel.skills_use) == ("tailored", "tailored")  # as they are now
    assert sel.cost == 144.0 + 36.0 + 42.0

    c.summary, c.skills = "short", "original"
    sel, _ = validate(entries, heights, c, budget=500, max_projects=3, sections=sections)
    assert sel and sel.cost == 144.0 + 24.0 + 30.0

    sel, problems = validate(entries, heights, c, budget=170, max_projects=3, sections=sections)
    assert sel and "over by 28.0 pt" in problems[0]
    assert (
        "the summary as 'short' takes 24.0 pt (original: 36.0 pt; tailored: 36.0 pt)" in problems[0]
    )


def test_a_wording_the_section_does_not_have_is_refused():
    entries, heights, sections = with_sections()
    c = comp(
        ("E1", [("E1.b1", "original")]),
        ("E2", [("E2.b1", "original")]),
        ("P2", [("P2.b1", "original")]),
    )
    c.skills = "short"
    sel, problems = validate(entries, heights, c, budget=500, max_projects=3, sections=sections)
    assert sel is None
    assert "The skills has no 'short' wording (available: original, tailored)" in problems[0]


def test_applying_a_selection_sets_the_section_wordings_on_copies():
    entries, heights, sections = with_sections()
    c = comp(
        ("E1", [("E1.b1", "original")]),
        ("E2", [("E2.b1", "original")]),
        ("P2", [("P2.b1", "original")]),
    )
    c.summary, c.skills = "short", "original"
    sel, _ = validate(entries, heights, c, budget=500, max_projects=3, sections=sections)
    _, chosen = apply_selection(entries, sel, sections)
    assert (chosen.summary.use, chosen.skills.use) == ("short", "original")
    assert (sections.summary.use, sections.skills.use) == ("tailored", "tailored")  # untouched


def test_room_for_more_sees_a_fuller_section_wording():
    entries, heights, sections = with_sections()
    c = comp(
        ("E1", [("E1.b1", "tailored"), ("E1.b2", "original")]),
        ("E2", [("E2.b1", "original")]),
        ("P2", [("P2.b1", "original")]),
        ("P3", [("P3.b1", "original")]),
    )
    c.summary, c.skills = "short", "original"
    sel, _ = validate(entries, heights, c, budget=500, max_projects=3, sections=sections)
    assert room_for_more(entries, heights, sel, free_pt=12.0, max_projects=3)  # summary 24 -> 36
    assert not room_for_more(entries, heights, sel, free_pt=11.0, max_projects=3)
