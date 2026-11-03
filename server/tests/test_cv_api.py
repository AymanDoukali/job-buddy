import shutil
from pathlib import Path

import pytest

from app.ai.eden import AIError, ChatResult
from app.config import AIConfig, CvConfig, settings
from app.cv.brief import _RawBrief
from app.cv.compose import _Composition, _EntryPick, _Pick
from app.cv.edit import _RawEdit
from app.cv.latex import parse_master
from app.cv.plan import _RawJudgement, _RawPlan, _Verdict
from app.cv.review import _RawReview
from app.cv.strategy import RawStrategy
from app.cv.write import _Written, _WrittenBullet
from app.matching.llm import JobRequirements
from tests.test_cv_core import FIXTURE, PROFILE
from tests.test_matching_api import FakeAI, get, post, save_job

needs_tex = pytest.mark.skipif(shutil.which("xelatex") is None, reason="XeLaTeX is not installed")

JOB = {
    "description_text": "Nous cherchons un ingénieur IA pour des systèmes RAG et agents en Python.",
    "language": "fr",
}


class CvFakeAI(FakeAI):
    """Adds the CV plan and the faithfulness judge to the fake AI of the matching tests."""

    def __init__(self):
        super().__init__()
        self.cfg = AIConfig(chat_model="fake/chat", embedding_model="fake/embed")
        self.judge_says: dict[str, str] = {"Observabilité": "stronger"}
        # What the composer answers, one item per call (the last one repeats). Empty = it fails,
        # so the knapsack solver chooses, which is what most tests below rely on.
        self.compositions: list[_Composition | AIError] = []
        self.compose_prompts: list[str] = []
        self.models_used: list[str | None] = []
        self.options_used: list[dict] = []
        self.calls: list[tuple[type, str | None]] = []  # (schema, model) of every chat call
        self.brief = default_brief()
        self.strategy_error: AIError | None = None
        self.writer_errors: dict[str, AIError] = {}
        self.repairs: dict[str, str] = {}  # fact id -> the wording a reviewer's fix produces
        self.repair_prompts: list[str] = []
        self.edit: _RawEdit | None = (
            None  # None = the editor fails: Profil and Skills stay the master's
        )
        self.review: _RawReview | None = None  # None = the reviewer fails
        self.plan = _RawPlan.model_validate(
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
                            {
                                "text": "Observabilité avec Langfuse en production.",
                                "sources": ["E1.3"],
                                "priority": 2,
                            },
                        ],
                    },
                    {
                        "ref": "E2",
                        "bullets": [
                            {
                                "text": "Chatbot RAG hybride (FAISS + BM25 + RRF) : 18 configurations, 86.7 % de score composite.",
                                "sources": ["E2.1"],
                                "priority": 5,
                            },
                            {
                                "text": "Pipelines CI sur GitLab.",
                                "sources": ["E2.3"],
                                "priority": 1,
                            },
                        ],
                    },
                ],
                "projects": [
                    {
                        "ref": "P3",
                        "stack": ["Python", "spaCy", "Rust"],
                        "bullets": [
                            {
                                "text": "Passerelle locale de détection de données personnelles & spaCy.",
                                "sources": ["P3.1"],
                                "priority": 3,
                            }
                        ],
                    },
                    {
                        "ref": "P2",
                        "stack": ["XGBoost", "Python"],
                        "bullets": [
                            {
                                "text": "Ranking ML sur ~490 actions : 18,5 % de rendement annualisé (backtest).",
                                "sources": ["P2.1"],
                                "priority": 4,
                            }
                        ],
                    },
                ],
            }
        )

    def chat_json(self, messages, schema, *, model=None, retries=2, **options):
        self.chat_calls.append(schema)
        self.models_used.append(model)
        self.calls.append((schema, model))
        self.options_used.append(options)
        self.prompts.append(" ".join(m["content"] for m in messages))
        chat = ChatResult("", "fake/chat", 1, 1, 0.002, 1)
        if schema is JobRequirements:
            return JobRequirements(required_skills=["Python", "RAG"]), chat
        if schema is _RawBrief:
            if isinstance(self.brief, Exception):
                raise self.brief
            return self.brief, chat
        if schema is RawStrategy:
            if self.strategy_error is not None:
                raise self.strategy_error
            return self.strategy(), chat
        if schema is _Written:
            user = messages[1]["content"]
            ref = user.split("<entry>\n")[1].split(" ")[0]
            if ref in self.writer_errors:
                raise self.writer_errors[ref]
            if "Reviewer's instruction for the bullet of " in user:
                fact = user.split("Reviewer's instruction for the bullet of ")[1].split(":")[0]
                self.repair_prompts.append(user)
                text = self.repairs[fact]
                return _Written(bullets=[_WrittenBullet(sources=[fact], full=text)]), chat
            return self.written(ref), chat
        if schema is _RawEdit:
            if self.edit is None:
                raise AIError("bad-response", "The model did not return valid structured output.")
            return self.edit, chat
        if schema is _RawReview:
            if self.review is None:
                raise AIError("bad-response", "The model did not return valid structured output.")
            return self.review, chat
        if schema is _Composition:
            self.compose_prompts.append(" ".join(m["content"] for m in messages))
            n = self.chat_calls.count(_Composition) - 1
            if not self.compositions:
                raise AIError("bad-response", "The model did not return valid structured output.")
            answer = self.compositions[min(n, len(self.compositions) - 1)]
            if isinstance(answer, AIError):
                raise answer
            return answer, chat
        assert schema is _RawJudgement
        verdicts = []
        for block in messages[1]["content"].split("\n\n"):
            bullet_id = block.split("]")[0].lstrip("[")
            bad = next((v for k, v in self.judge_says.items() if k in block), None)
            verdicts.append(
                _Verdict(
                    id=bullet_id,
                    verdict=bad or "faithful",
                    reason="drops the qualifier" if bad else "",
                )
            )
        return _RawJudgement(verdicts=verdicts), chat

    # -- what the pipeline's other AI steps answer, derived from `self.plan` ----------------------
    def strategy(self) -> RawStrategy:
        def entry(p):
            facts = [
                {"fact_id": s, "role": "lead" if n == 0 else "support", "lines": 2}
                for n, b in enumerate(p.bullets)
                for s in b.sources[:1]
            ]
            return {"ref": p.ref, "include": True, "facts": facts}

        return RawStrategy.model_validate(
            {
                "angle": "Show agentic RAG built and used in production.",
                "themes": [{"name": "RAG in production", "requirement_ids": ["R1", "R2"]}],
                "experiences": [entry(p) for p in self.plan.experiences],
                "projects": [entry(p) for p in self.plan.projects],
                "proof_map": [{"requirement_id": "R5", "fact_ids": ["E1.1"]}],
                "summary_points": ["Agentic RAG engineer"],
                "skills_focus": ["Python", "RAG"],
                "gaps": [],
            }
        )

    def written(self, ref: str) -> _Written:
        p = next((e for e in [*self.plan.experiences, *self.plan.projects] if e.ref == ref), None)
        if p is None:  # an entry the scripted plan does not cover
            return _Written()
        return _Written(
            bullets=[
                _WrittenBullet(sources=b.sources, full=b.text, compact=b.short, keywords_used=[])
                for b in p.bullets
            ],
            stack=p.stack,
        )


def default_brief() -> _RawBrief:
    ask = {"variants": [], "kind": "skill", "importance": "must"}
    return _RawBrief.model_validate(
        {
            "role_title": "Ingénieur IA",
            "seniority": "mid",
            "requirements": [
                {"term": "Python", "quote": "agents en Python", **ask},
                {"term": "RAG", "quote": "systèmes RAG", **ask},
                {"term": "agents", "quote": "RAG et agents", **{**ask, "importance": "should"}},
                {
                    "term": "Rust",
                    "quote": "ingénieur IA",  # an ask the profile cannot back: a gap
                    **ask,
                },
                {
                    "term": "système RAG en production",
                    "kind": "proof",
                    "importance": "must",
                    "variants": [],
                    "quote": "systèmes RAG",
                },
            ],
            "duties": ["Construire des systèmes RAG et agents"],
            "proof_expected": ["un système RAG construit"],
            "tone": "direct",
        }
    )


@pytest.fixture
def cv_env(client, tmp_path):
    """A client whose master CV is the test fixture (never the user's own file)."""
    master = tmp_path / "master" / "cv_master.tex"
    master.parent.mkdir()
    master.write_text(FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
    client.app.state.cv_config = CvConfig(
        master_tex=master, assets_dir=master.parent, max_compiles=12, writer_parallelism=1
    )
    ai = CvFakeAI()
    client.app.state.ai = ai
    client.master = master
    assert (
        client.put(
            "/profile", json=PROFILE.model_dump(mode="json"), headers=client.bearer
        ).status_code
        == 200
    )
    client.job_id = save_job(client, **JOB)
    return client, ai


def tex_of(client, draft_id):
    return get(client, f"/cv/{draft_id}/tex").content.decode(
        "utf-8"
    )  # exact bytes, no newline changes


@needs_tex
def test_tailoring_replaces_only_experiences_and_projects_and_keeps_the_page(cv_env):
    client, ai = cv_env
    r = post(client, f"/jobs/{client.job_id}/cv")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["language"] == "fr" and d["stale"] is False
    layout = d["layout"]
    assert layout["fits"] is True and layout["pages"] == layout["master_pages"] == 1
    assert layout["warnings"] == []

    exp1, exp2 = d["entries"][0], d["entries"][1]
    assert [e["ref"] for e in d["entries"]] == ["E1", "E2", "P3", "P2"]  # jobs in master order
    by_id = {b["id"]: b for e in d["entries"] for b in e["bullets"]}

    # A faithful rewording is kept; an invented one is refused and the original wording used.
    ok = by_id["E1.b1"]
    assert (ok["verification"], ok["use"]) == ("verified", "tailored")
    bad = by_id["E1.b2"]
    assert (bad["verification"], bad["use"]) == ("rejected", "original")
    assert any("Kubernetes" in p for p in bad["problems"]) and "Kubernetes" in bad["tailored"]
    assert bad["original"].startswith("Développement d'un système d'agents")
    # The judge catches what words cannot: a qualifier ("non déployée en production") dropped.
    judged = by_id["E1.b3"]
    assert (judged["verification"], judged["use"]) == ("rejected", "original")
    assert "stronger" in judged["problems"][0] and judged["judge"]
    assert exp2["bullets"][0]["verification"] == "verified"  # 86.7 == 86,7

    # A project technology that is not the project's own is left out.
    p3 = d["entries"][2]
    assert p3["stack"] == ["Python", "spaCy"]
    assert any("Rust" in n for n in d["notes"])

    # The LaTeX: everything outside the entries is the master's, byte for byte.
    master = client.master.read_bytes().decode("utf-8")
    tex = tex_of(client, d["id"])
    m = parse_master(master)
    assert tex.startswith(master[: m.experiences[0].start])
    assert tex.endswith(master[m.projects[-1].end :])
    assert "Kubernetes" not in tex and "Rust" not in tex
    assert r"\item Passerelle locale de détection de données personnelles \& spaCy." in tex
    assert "Small Language Model" not in tex  # not chosen for this job
    # Unchanged wording is the master's own LaTeX, not a re-typed copy.
    assert (
        r"\item Développement d'un système d'agents pilotant la plateforme en langage naturel, "
        r"avec appel d'outils métiers." in tex
    )

    pdf = get(client, f"/cv/{d['id']}/pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert pdf.headers["content-type"] == "application/pdf"
    assert exp1["included"] and ai.chat_calls.count(_Written) == 4  # E1, E2, P3, P2


@needs_tex
def test_second_request_reuses_the_draft_and_force_makes_a_new_one(cv_env):
    client, ai = cv_env
    first = post(client, f"/jobs/{client.job_id}/cv").json()
    calls = len(ai.chat_calls)
    again = post(client, f"/jobs/{client.job_id}/cv").json()
    assert again["id"] == first["id"] and len(ai.chat_calls) == calls  # no AI call, no spend
    forced = post(client, f"/jobs/{client.job_id}/cv?force=true").json()
    assert forced["id"] != first["id"]
    assert get(client, f"/jobs/{client.job_id}/cv").json()["id"] == forced["id"]


@needs_tex
def test_editing_switches_wording_and_recompiles(cv_env):
    client, _ = cv_env
    d = post(client, f"/jobs/{client.job_id}/cv").json()
    before = tex_of(client, d["id"])
    assert "Architecture RAG agentique" in before

    edits = {
        "entries": [
            {"id": "exp-cdd", "bullets": [{"id": "E1.b1", "use": "original"}]},
            {"id": "exp-alt", "bullets": [{"id": "E2.b2", "included": False}]},
            {"id": "proj-pii", "included": False},
        ]
    }
    r = client.put(f"/cv/{d['id']}", json=edits, headers=client.bearer)
    assert r.status_code == 200, r.text
    after = r.json()
    assert after["layout"]["fits"] is True
    tex = tex_of(client, d["id"])
    assert "Architecture RAG agentique" not in tex  # back to the original wording
    assert "Évolution du pipeline RAG vers une architecture RAG agentique" in tex
    assert "Pipelines CI sur GitLab" not in tex and "Passerelle locale" not in tex


@needs_tex
def test_edits_that_break_the_rules_are_refused(cv_env):
    client, _ = cv_env
    d = post(client, f"/jobs/{client.job_id}/cv").json()

    def put(body):
        return client.put(f"/cv/{d['id']}", json=body, headers=client.bearer)

    assert put({"entries": [{"id": "exp-cdd", "included": False}]}).status_code == 422
    assert put({"entries": [{"id": "nope"}]}).status_code == 422
    assert (
        put(
            {"entries": [{"id": "exp-cdd", "bullets": [{"id": "x", "use": "original"}]}]}
        ).status_code
        == 422
    )
    # A refused rewrite can never be switched back on.
    refused = put({"entries": [{"id": "exp-cdd", "bullets": [{"id": "E1.b2", "use": "tailored"}]}]})
    assert refused.status_code == 422 and "failed its checks" in refused.json()["detail"]
    every = [{"id": b["id"], "included": False} for b in d["entries"][0]["bullets"]]
    r = put({"entries": [{"id": "exp-cdd", "bullets": every}]})
    assert r.status_code == 422 and "at least one bullet" in r.json()["detail"]


@needs_tex
def test_too_much_content_is_trimmed_and_an_oversized_selection_is_reported(cv_env):
    client, ai = cv_env
    long = (
        "Conception d'un chatbot RAG hybride avec FAISS, BM25 et RRF pour des documents internes. "
        * 2
    )
    for _ in range(6):  # many long candidate bullets for the same job
        ai.plan.experiences[1].bullets.append(
            ai.plan.experiences[1]
            .bullets[0]
            .model_copy(update={"text": long[:230], "priority": 1, "sources": ["E2.1"]})
        )
    d = post(client, f"/jobs/{client.job_id}/cv?force=true").json()
    assert d["layout"]["fits"] and d["layout"]["pages"] == 1
    # Re-including everything may overflow: it is reported, and the PDF is withheld.
    ids = [{"id": b["id"], "included": True} for e in d["entries"] for b in e["bullets"]]
    r = client.put(
        f"/cv/{d['id']}",
        json={
            "entries": [
                {
                    "id": e["id"],
                    "included": True,
                    "bullets": [{"id": b["id"], "included": True} for b in e["bullets"]],
                }
                for e in d["entries"]
            ]
        },
        headers=client.bearer,
    )
    assert r.status_code == 200 and ids
    out = r.json()
    if not out["layout"]["fits"]:
        assert get(client, f"/cv/{d['id']}/pdf").status_code == 409
        assert "Not exportable" in " ".join(out["notes"])
        assert get(client, f"/cv/{d['id']}/tex").status_code == 200


@needs_tex
def test_stale_when_the_profile_changes_and_files_go_with_the_job(cv_env):
    client, _ = cv_env
    d = post(client, f"/jobs/{client.job_id}/cv").json()
    folder = Path(settings.cv_dir) / str(d["id"])
    assert (folder / "cv.pdf").is_file() and (folder / "cv.tex").is_file()

    edited = {**PROFILE.model_dump(mode="json"), "summary": "Changed"}
    assert client.put("/profile", json=edited, headers=client.bearer).status_code == 200
    assert get(client, f"/jobs/{client.job_id}/cv").json()["stale"] is True

    assert client.delete(f"/jobs/{client.job_id}", headers=client.bearer).status_code == 204
    assert not folder.exists()


# -- problems that need no LaTeX -----------------------------------------------------------------
def test_no_profile_no_master_and_no_ai_are_explained(client, tmp_path):
    job = save_job(client, **JOB)
    client.app.state.ai = CvFakeAI()
    assert post(client, f"/jobs/{job}/cv").status_code == 409  # empty profile

    client.put("/profile", json=PROFILE.model_dump(mode="json"), headers=client.bearer)
    client.app.state.cv_config = CvConfig(master_tex=tmp_path / "missing.tex")
    r = post(client, f"/jobs/{job}/cv")
    assert r.status_code == 409 and r.json()["error"] == "no-master" and r.json()["hint"]

    assert get(client, f"/jobs/{job}/cv").status_code == 404
    assert get(client, "/cv/999/pdf").status_code == 404
    client.app.state.ai = None
    r = post(client, f"/jobs/{job}/cv")
    assert r.status_code == 503 and r.json()["error"] == "not-configured"


def test_missing_latex_and_missing_photo_are_explained(client, tmp_path):
    job = save_job(client, **JOB)
    client.app.state.ai = CvFakeAI()
    client.put("/profile", json=PROFILE.model_dump(mode="json"), headers=client.bearer)
    master = tmp_path / "cv_master.tex"
    source = FIXTURE.read_text(encoding="utf-8").replace(r"\cvphotofalse", r"\cvphototrue")
    master.write_text(source, encoding="utf-8")

    client.app.state.cv_config = CvConfig(master_tex=master)
    r = post(client, f"/jobs/{job}/cv")
    assert r.status_code == 409 and r.json()["error"] == "photo-missing"

    master.write_text(FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
    client.app.state.cv_config = CvConfig(master_tex=master, xelatex="no-such-xelatex-binary")
    r = post(client, f"/jobs/{job}/cv")
    assert r.status_code == 503 and r.json()["error"] == "no-latex"


def test_endpoints_need_the_token(client):
    assert client.post("/jobs/1/cv").status_code == 401
    assert client.put("/cv/1", json={}).status_code == 401
    assert client.get("/cv/1/pdf").status_code == 401


# -- measured layout -------------------------------------------------------------------------------
def _crowd_profile_and_plan(client, ai, count=7, free_pt=60):
    """A profile whose second job has many strong facts, all planned at top priority, and a master
    whose page has only about `free_pt` to spare (a spacer fills the rest)."""
    words = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel", "india"]
    profile = PROFILE.model_dump(mode="json")
    profile["experiences"][1]["bullets"] = [
        f"Développement du module {words[i]} de traitement de documents avec Python et FAISS, "
        "intégré au pipeline existant pour les recherches internes des équipes métiers."
        for i in range(count)
    ]
    assert client.put("/profile", json=profile, headers=client.bearer).status_code == 200
    plan = ai.plan.model_dump()
    plan["experiences"][1]["bullets"] = [
        {
            "text": profile["experiences"][1]["bullets"][i],
            "short": f"Développement du module {words[i]} avec Python et FAISS.",
            "sources": [f"E2.{i + 1}"],
            "priority": 5,
        }
        for i in range(count)
    ]
    ai.plan = type(ai.plan).model_validate(plan)

    source = client.master.read_text(encoding="utf-8")
    spacer = 322 - free_pt  # the fixture leaves about 322 pt free on its page
    tight = source.replace("\\end{document}", "\\vspace*{" + f"{spacer}pt" + "}\n\\end{document}")
    client.master.write_text(tight, encoding="utf-8")
    return words


@needs_tex
def test_measured_layout_fits_in_few_compiles_and_shortens_to_keep_strong_bullets(cv_env):
    client, ai = cv_env
    words = _crowd_profile_and_plan(client, ai, count=8, free_pt=40)
    d = post(client, f"/jobs/{client.job_id}/cv?force=true").json()
    assert d["layout"]["fits"] and d["layout"]["pages"] == 1
    note = next(n for n in d["notes"] if n.startswith("Layout:"))
    compiles = int(note.split("measured, ")[1].split(" compile")[0])
    assert compiles <= 3  # was up to a dozen with the drop-one-bullet loop

    exp2 = d["entries"][1]
    shown = [b for b in exp2["bullets"] if b["included"]]
    assert len(shown) >= 5 and exp2["included"]
    assert any(b["use"] == "short" for b in shown)  # one-line versions make room for more
    tex = tex_of(client, d["id"])
    short_texts = [b["short"] for b in shown if b["use"] == "short"]
    assert all(t in tex for t in short_texts)
    assert sum(w in tex for w in words) >= 3
    assert d["layout"]["free_pt"] is not None and d["layout"]["free_pt"] < 30  # the page is used


@needs_tex
def test_a_short_version_can_be_chosen_in_the_panel_and_a_refused_one_cannot(cv_env):
    client, ai = cv_env
    _crowd_profile_and_plan(client, ai, count=4)
    ai.judge_says["module bravo"] = "adds_claim"
    ai.plan.experiences[1].bullets[1].short = "Développement du module bravo avec Python."
    d = post(client, f"/jobs/{client.job_id}/cv?force=true").json()
    by_id = {b["id"]: b for e in d["entries"] for b in e["bullets"]}
    good, refused = by_id["E2.b1"], by_id["E2.b2"]
    assert good["short_verification"] == "verified" and refused["short_verification"] == "rejected"

    def put(body):
        return client.put(f"/cv/{d['id']}", json=body, headers=client.bearer)

    bad = put({"entries": [{"id": "exp-alt", "bullets": [{"id": "E2.b2", "use": "short"}]}]})
    assert bad.status_code == 422 and "one-line version" in bad.json()["detail"]
    ok = put({"entries": [{"id": "exp-alt", "bullets": [{"id": "E2.b1", "use": "short"}]}]})
    assert ok.status_code == 200, ok.text
    assert good["short"] in tex_of(client, d["id"])


# -- the AI chooses the layout -----------------------------------------------------------------------
def composition(*picks, reasoning="Le projet de trading est le plus proche de l'offre."):
    return _Composition(
        entries=[
            _EntryPick(ref=ref, bullets=[_Pick(id=i, use=u) for i, u in bullets])
            for ref, bullets in picks
        ],
        reasoning=reasoning,
    )


GOOD_CHOICE = composition(
    ("E1", [("E1.b1", "tailored"), ("E1.b2", "original")]),
    ("E2", [("E2.b1", "tailored")]),
    ("P2", [("P2.b1", "original")]),
    ("P3", [("P3.b1", "original")]),
)


@needs_tex
def test_the_ai_chooses_bullets_wordings_and_the_order_of_projects(cv_env):
    client, ai = cv_env
    ai.compositions = [GOOD_CHOICE]
    d = post(client, f"/jobs/{client.job_id}/cv").json()
    assert d["layout"]["fits"] and d["layout"]["pages"] == 1
    notes = " ".join(d["notes"])
    assert "chosen by the AI" in notes and "AI layout choice: Le projet de trading" in notes

    by_id = {b["id"]: b for e in d["entries"] for b in e["bullets"]}
    assert by_id["E1.b3"]["included"] is False and by_id["E2.b2"]["included"] is False
    assert by_id["E1.b2"]["included"] and by_id["E1.b2"]["use"] == "original"  # refused rewrite
    tex = tex_of(client, d["id"])
    assert "Pipelines CI sur GitLab" not in tex  # left out by the AI
    assert tex.index("Systematic Trading") < tex.index("Détection de PII")  # the AI's order
    assert [e["ref"] for e in d["entries"]] == ["E1", "E2", "P2", "P3"]

    # The composer saw the measured heights and the posting. The page had room and unused bullets
    # could fit, so it was asked once more; it answered the same, which costs no extra compile.
    assert ai.chat_calls.count(_Composition) == 2
    prompt = ai.compose_prompts[0]
    assert "<menu>" in prompt and " pt (" in prompt and "Budget:" in prompt and "RAG" in prompt
    assert "still free" in ai.compose_prompts[1]
    assert any("(chosen by the AI, measured, 1 compile)" in n for n in d["notes"])
    assert d["models"]["roles"]["composer"] == "fake/chat"
    # requirements, brief, strategy, 4 writers, judge, 2 x composer (the editor and the reviewer
    # fail in this fake, which costs nothing)
    assert d["cost_usd"] == pytest.approx(0.002 * 10)


@needs_tex
def test_an_over_budget_answer_is_corrected_with_the_exact_overshoot(cv_env):
    client, ai = cv_env
    _crowd_profile_and_plan(client, ai, count=8, free_pt=40)
    everything = composition(
        ("E1", [("E1.b1", "tailored")]),
        ("E2", [(f"E2.b{i}", "original") for i in range(1, 9)]),
        ("P2", [("P2.b1", "original")]),
    )
    fitting = composition(
        ("E1", [("E1.b1", "tailored")]),
        ("E2", [(f"E2.b{i}", "short") for i in range(1, 4)]),
        ("P2", [("P2.b1", "original")]),
    )
    ai.compositions = [everything, fitting]
    d = post(client, f"/jobs/{client.job_id}/cv?force=true").json()
    assert d["layout"]["fits"] and d["layout"]["pages"] == 1
    assert ai.chat_calls.count(_Composition) >= 2
    assert "over by" in ai.compose_prompts[1]  # the second call was told how much
    assert any("corrected its layout" in n for n in d["notes"])
    shown = [b for b in d["entries"][1]["bullets"] if b["included"]]
    assert len(shown) == 3 and all(b["use"] == "short" for b in shown)


@needs_tex
def test_an_unusable_or_failing_composer_falls_back_to_the_solver_without_failing(cv_env):
    client, ai = cv_env
    ai.compositions = [composition(("ZZ", [("ZZ.b1", "original")]))]  # never valid
    d = post(client, f"/jobs/{client.job_id}/cv?force=true").json()
    assert d["layout"]["fits"]
    assert any("AI's layout did not fit" in n and "solver chose instead" in n for n in d["notes"])
    assert any(n.startswith("Layout:") and "chosen by the AI" not in n for n in d["notes"])
    assert ai.chat_calls.count(_Composition) == 3  # the first answer and two corrections

    from app.ai.eden import AIError

    ai.compositions = [
        AIError("rate-limit", "Eden AI rate limit reached (retries exhausted).", 429)
    ]
    d = post(client, f"/jobs/{client.job_id}/cv?force=true").json()
    assert d["layout"]["fits"]
    assert any("AI layout step failed" in n and "rate limit" in n for n in d["notes"])


@needs_tex
def test_each_step_uses_its_own_model_and_the_temperature_setting(cv_env):
    client, ai = cv_env
    cfg = client.app.state.cv_config
    client.app.state.cv_config = cfg.model_copy(
        update={
            "default_model": "strong/default",
            "models": {"judge": "strong/judge", "composer": "strong/compose"},
            "temperature": 0.2,
            "ai_timeout_seconds": 99,
        }
    )
    ai.compositions = [GOOD_CHOICE]
    d = post(client, f"/jobs/{client.job_id}/cv").json()
    models = {schema: model for schema, model in ai.calls}
    assert models[JobRequirements] is None  # the matching step keeps the default chat model
    assert models[_RawBrief] == models[RawStrategy] == models[_Written] == "strong/default"
    assert models[_RawEdit] == models[_RawReview] == "strong/default"
    assert models[_RawJudgement] == "strong/judge"
    assert models[_Composition] == "strong/compose"  # every composer call, repairs included
    assert {m for s, m in ai.calls if s is _Composition} == {"strong/compose"}
    for (schema, _), options in zip(ai.calls, ai.options_used, strict=True):
        if schema is not JobRequirements:
            assert options == {"temperature": 0.2, "timeout": 99}
    roles = d["models"]["roles"]
    assert roles["writer"] == "strong/default" and roles["judge"] == "strong/judge"
    assert roles["composer"] == "strong/compose" and d["models"]["chat"] == "fake/chat"


@needs_tex
def test_the_ai_layout_step_can_be_switched_off(cv_env):
    client, ai = cv_env
    cfg = client.app.state.cv_config
    client.app.state.cv_config = cfg.model_copy(update={"ai_compose": False})
    ai.compositions = [GOOD_CHOICE]
    d = post(client, f"/jobs/{client.job_id}/cv").json()
    assert d["layout"]["fits"] and ai.chat_calls.count(_Composition) == 0
    assert "composer" not in d["models"]["roles"]


@needs_tex
def test_the_judge_refuses_a_dropped_qualifier_but_the_prompt_tells_it_omission_is_fine(cv_env):
    client, ai = cv_env
    ai.judge_says["Observabilité"] = "drops_qualifier"
    d = post(client, f"/jobs/{client.job_id}/cv").json()
    judged = {b["id"]: b for e in d["entries"] for b in e["bullets"]}["E1.b3"]
    assert judged["verification"] == "rejected" and "drops qualifier" in judged["problems"][0]
    from app.cv.plan import _JUDGE_SYSTEM

    assert "omission is not a claim" in _JUDGE_SYSTEM and "drops_qualifier" in _JUDGE_SYSTEM
    judge_prompt = next(p for p in ai.prompts if "verify CV bullets" in p)
    assert "Never refuse a bullet for what it leaves out" in judge_prompt


def test_writers_are_asked_to_tailor_in_the_house_style_not_to_cut(cv_env):
    client, ai = cv_env
    post(client, f"/jobs/{client.job_id}/cv")  # no LaTeX needed to read the prompts
    writer = next(p for p in ai.prompts if "You write the bullets of ONE entry" in p)
    writer = " ".join(writer.split())  # the prompt wraps lines
    assert (
        "SAME first word" in writer and "action noun" in writer and "current CV wording" in writer
    )
    assert "Keep every figure, tool, name and qualifier" in writer
    assert "shorten by dropping details" not in writer
