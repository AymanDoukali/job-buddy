"""Kept minimal on purpose (the user's rule until the system is validated): the figure check, the
LaTeX splicing and the page fit, the parts code owns."""

import pytest

from app.cv.compiler import Build
from app.cv.facts import build_pool
from app.cv.latex import parse_master
from app.tailor.fit import fit, order
from app.tailor.guard import figures, new_figures
from app.tailor.render import render
from app.tailor.schemas import TailorBullet, TailorEntry
from tests.test_cv_core import FIXTURE, PROFILE


def test_one_figure_in_every_spelling():
    assert figures("2 000 requêtes") == figures("2,000 requests") == figures("2000") == {"2000"}
    assert figures("86,7 % de score") == figures("86.7%") == {"86.7"}
    assert new_figures("2000 requêtes, 90 %", ["2 000 requêtes par jour"]) == ["90"]


@pytest.fixture
def master():
    return parse_master(FIXTURE.read_text(encoding="utf-8"))


def _entries_of(master, use="master"):
    pool = build_pool(PROFILE, master)
    return [
        TailorEntry(
            id=e.id, ref=e.ref, kind=e.kind, title=e.title, subtitle=e.subtitle,
            master_index=e.master_index, included=True, use=use, stack=e.stack,
            bullets=[TailorBullet(id=f"{e.ref}.b1", text="Pipeline RAG & agents à 100 %",
                                  included=True, priority=5)],
        )
        for e in pool if e.on_cv
    ]  # fmt: skip


def test_the_masters_version_reproduces_the_master_byte_for_byte(master):
    assert render(master, _entries_of(master), None, None) == master.source


def test_a_rewritten_entry_is_escaped_and_the_rest_stays_identical(master):
    entries = _entries_of(master)
    entries[0].use = "tailored"
    out = render(master, entries, None, None)
    assert r"\item Pipeline RAG \& agents à 100 \%" in out
    assert out.startswith(master.source[: master.experiences[0].start])
    assert out.endswith(master.source[master.projects[-1].end :])


def _entries(*spec):
    """spec: (kind, number of bullets) per entry; the writer's order sets the priority."""
    return [
        TailorEntry(
            id=str(ei), ref=f"{kind[0]}{ei}", kind=kind, title="t", subtitle="", master_index=ei,
            included=True, stack=[],
            bullets=[TailorBullet(id=f"{kind[0]}{ei}.b{n}", text="t", included=True,
                                  priority=max(1, 5 - n)) for n in range(count)],
        )
        for ei, (kind, count) in enumerate(spec)
    ]  # fmt: skip


def _fake_compile(entries, capacity, log):
    def compile_():
        log.append(sum(b.included for e in entries for b in e.bullets))
        pages = 1 if log[-1] <= capacity else 2
        return Build(ok=True, pages=pages, used_pt=100.0, text_height_pt=200.0)

    return compile_


BASE = Build(ok=True, pages=1, used_pt=198.0, text_height_pt=200.0)


def test_each_jobs_first_bullet_and_the_first_project_are_pinned():
    pinned, rest = order(_entries(("experience", 3), ("experience", 1), ("project", 2)))
    assert [b.id for b in pinned] == ["e0.b0", "e1.b0", "p2.b0"]
    assert [b.id for b in rest] == ["e0.b1", "p2.b1", "e0.b2"]


def test_the_page_keeps_the_largest_prefix_that_fits_in_few_compiles():
    entries = _entries(("experience", 5), ("experience", 5))
    log: list[int] = []
    build, notes = fit(entries, None, None, BASE, _fake_compile(entries, 7, log))
    assert sum(b.included for e in entries for b in e.bullets) == 7 and build.pages == 1
    assert len(log) <= 6 and "7 of 10" in notes[-1]
