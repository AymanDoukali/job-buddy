"""Which asks of the posting the CV words, before (the master) and after (the tailored CV).

Pure code, no AI. An ATS and a recruiter's keyword search look for the posting's own terms, so the
question is simple: is "RAG", "LangGraph", "évaluation de systèmes LLM" written somewhere on the CV?
The same alias, whole-token and negation rules as the matching score decide (`mentions`,
`listed_in`). Only keyword-like asks (skills and domains) are counted: a trait such as "candeur"
is not something a parser looks for.
"""

from dataclasses import dataclass, field

from app.cv.brief import JobBrief
from app.cv.evidence import Evidence
from app.cv.latex import MasterCv, split_items, unescape
from app.cv.schemas import AtsItem, AtsReport, CvEntry, Sections
from app.matching.skills import listed_in, mentions

SECTIONS = ("summary", "skills", "bullets")


@dataclass
class CvText:
    """The words of a CV, by the part of the page they are on."""

    summary: str = ""
    skills: list[str] = field(default_factory=list)  # every item of the Skills block and the stacks
    bullets: str = ""

    def where(self, terms: list[str]) -> list[str]:
        found = []
        if self.summary and any(mentions(t, self.summary) for t in terms):
            found.append("summary")
        if self.skills and any(
            listed_in(t, self.skills) or mentions(t, " . ".join(self.skills)) for t in terms
        ):
            found.append("skills")
        if self.bullets and any(mentions(t, self.bullets) for t in terms):
            found.append("bullets")
        return found


def text_of_cv(entries: list[CvEntry], sections: Sections | None) -> CvText:
    """What the tailored CV shows: the Profil and Skills as chosen, the included bullets, stacks."""
    text = CvText()
    if sections is not None and sections.summary is not None:
        text.summary = sections.summary.text
    if sections is not None and sections.skills is not None:
        text.skills = [i for col in sections.skills.columns for i in col.items]
    shown = [e for e in entries if e.included]
    text.skills += [t for e in shown if e.kind == "project" for t in e.stack]
    text.bullets = " . ".join(b.text for e in shown for b in e.bullets if b.included)
    return text


def text_of_master(master: MasterCv, sections: Sections | None) -> CvText:
    text = CvText()
    if master.profile is not None:
        text.summary = unescape(master.profile.args[0])
    if sections is not None and sections.skills is not None:
        text.skills = [i for col in sections.skills.original for i in col.items]
    text.skills += [
        t.strip() for c in master.projects for t in unescape(c.args[1]).split("·") if t.strip()
    ]
    items = [i for c in master.experiences for i in split_items(c.args[4])]
    items += [i for c in master.projects for i in split_items(c.args[2])]
    text.bullets = " . ".join(unescape(i) for i in items)
    return text


def ats_report(
    brief: JobBrief, evidence: dict[str, Evidence], cv: CvText, master: CvText
) -> AtsReport:
    items: list[AtsItem] = []
    for req in brief.requirements:
        if req.kind not in ("skill", "domain"):
            continue
        terms = brief.terms_of(req)
        where = cv.where(terms)
        items.append(
            AtsItem(
                id=req.id,
                term=req.term,
                importance=req.importance,
                level=evidence[req.id].level if req.id in evidence else "none",
                in_master=bool(master.where(terms)),
                in_cv=bool(where),
                where=where,
            )
        )

    def count(importance: str, attr: str) -> int:
        return sum(1 for i in items if i.importance == importance and getattr(i, attr))

    return AtsReport(
        items=items,
        must_total=sum(i.importance == "must" for i in items),
        must_in_master=count("must", "in_master"),
        must_in_cv=count("must", "in_cv"),
        should_total=sum(i.importance == "should" for i in items),
        should_in_master=count("should", "in_master"),
        should_in_cv=count("should", "in_cv"),
    )


def missing_but_provable(report: AtsReport) -> list[AtsItem]:
    """Asks the profile can back that the CV does not word: the reviewer is told about them."""
    return [
        i
        for i in report.items
        if not i.in_cv
        and i.importance != "nice"
        and i.level in ("demonstrated", "listed", "declared")
    ]
