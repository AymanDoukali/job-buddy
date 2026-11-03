"""Saved answers (ask once, reuse) and the tailored CV for upload fields."""

import shutil
from pathlib import Path

import pytest
from sqlalchemy.orm import sessionmaker

from app.apply.plan import CvAttachment, Saved, build_plan
from app.apply.schemas import FormField
from app.config import CvConfig, settings
from app.db import make_engine
from app.models import CvDraftRecord, Job
from app.profile_schema import Profile

PROFILE = Profile.model_validate({"identity": {"full_name": "Camille DUPONT", "email": "c@x.fr"}})
FIXTURE = Path(__file__).parent / "fixtures" / "cv_master_test.tex"
needs_tex = pytest.mark.skipif(shutil.which("xelatex") is None, reason="XeLaTeX is not installed")


def field(label, kind="select", **kw) -> FormField:
    return FormField(id=kw.pop("id", "x"), kind=kind, label=label, **kw)


def plan_one(f: FormField, saved=None, cv=None):
    return build_plan([f], PROFILE, None, 1, saved=saved, cv=cv).proposals[0]


# ------------------------------------------------------------------ saved answers in the plan


def test_a_sensitive_question_is_answered_from_the_saved_answer_for_that_exact_question():
    f = field(
        "Are you legally authorized to work in the EU?", options=["Yes", "No"], fingerprint="aa11"
    )
    asked = plan_one(f)
    assert asked.status == "needs_input"
    used = plan_one(f, saved={"q:aa11": Saved("Yes")})
    assert (used.value, used.status) == ("Yes", "ready")
    assert used.source == "saved answer"
    assert used.sensitive is True


def test_the_saved_answer_is_matched_to_the_options_of_this_form():
    f = field(
        "Êtes-vous autorisé à travailler en France ?", options=["Oui", "Non"], fingerprint="bb22"
    )
    assert plan_one(f, saved={"q:bb22": Saved("Yes")}).value == "Oui"


def test_a_saved_answer_that_does_not_fit_asks_again():
    f = field("Gender", options=["Homme", "Femme"], fingerprint="cc33")
    out = plan_one(f, saved={"q:cc33": Saved("Male")})
    assert out.status == "needs_input"
    assert "Male" in out.note


def test_opposite_wordings_never_share_an_answer():
    """'authorized to work' = yes and 'need sponsorship' = no for the same person."""
    auth = field(
        "Are you legally authorized to work in the EU?", options=["Yes", "No"], fingerprint="aa11"
    )
    sponsor = field("Will you require visa sponsorship?", options=["Yes", "No"], fingerprint="dd44")
    saved = {"q:aa11": Saved("Yes")}
    assert plan_one(auth, saved).value == "Yes"
    assert plan_one(sponsor, saved).status == "needs_input"


def test_stable_topics_are_reused_across_forms():
    saved = {"t:sensitive.gender": Saved("Female")}
    a = field("Gender", options=["Male", "Female", "Decline to self identify"], fingerprint="g1")
    b = field("Civilité", options=["Monsieur", "Madame"], fingerprint="g2")
    assert plan_one(a, saved).value == "Female"
    # a different wording on another form: the answer is looked up by topic, then matched to options
    assert (
        plan_one(b, saved).status == "needs_input"
    )  # "Female" is not "Madame": asks, never guesses


def test_a_saved_question_answer_wins_over_the_profile():
    f = field("Prétentions salariales", "text", fingerprint="s1")
    out = plan_one(f, saved={"q:s1": Saved("52000")})
    assert (out.value, out.source) == ("52000", "saved answer")


def test_saved_checkbox_group():
    f = field(
        "Which languages do you speak?",
        "checkbox-group",
        options=["French", "English"],
        fingerprint="l1",
    )
    out = plan_one(f, saved={"q:l1": Saved(values=["English"])})
    assert out.values == ["English"]


def test_consent_and_skips_ignore_saved_answers():
    consent = field("J'accepte la politique de confidentialité", "checkbox", fingerprint="c1")
    assert plan_one(consent, saved={"q:c1": Saved("Yes")}).status == "user_only"
    pwd = field("Mot de passe", "text", input_type="password", fingerprint="p1")
    assert plan_one(pwd, saved={"q:p1": Saved("x")}).status == "skipped"


# ------------------------------------------------------------------ the CV for upload fields


def cv_field(label="Votre CV", **kw):
    return field(label, "file", **kw)


def test_a_fresh_tailored_cv_is_proposed_for_the_cv_field():
    out = plan_one(cv_field(), cv=CvAttachment("CV-Acme-Dev.pdf", True, 7))
    assert (out.status, out.value, out.draft_id) == ("ready", "CV-Acme-Dev.pdf", 7)


def test_a_stale_cv_is_offered_for_review_with_a_warning():
    out = plan_one(cv_field(), cv=CvAttachment("CV-Acme-Dev.pdf", False, 7))
    assert out.status == "review"
    assert "out of date" in out.note


def test_without_any_cv_the_user_is_told_what_to_do():
    out = plan_one(cv_field(), cv=None)
    assert out.status == "needs_input"
    assert "CV tab" in out.note
    assert "master CV" in out.note


def test_without_a_tailored_cv_the_original_is_attached_and_the_user_is_told():
    out = plan_one(cv_field(), cv=CvAttachment("CV-Camille-Dupont.pdf", True))
    assert out.status == "ready"
    assert (out.cv_kind, out.draft_id, out.value) == ("master", None, "CV-Camille-Dupont.pdf")
    assert "ORIGINAL CV" in out.note
    assert "CV tab" in out.note  # and how to get a tailored one
    assert out.source == "master CV"


def test_a_tailored_cv_is_marked_as_tailored():
    out = plan_one(cv_field(), cv=CvAttachment("CV-Acme-Dev.pdf", True, 7))
    assert out.cv_kind == "tailored"


def test_an_attached_file_is_not_replaced_silently():
    out = plan_one(cv_field(has_value=True), cv=CvAttachment("CV.pdf", True, 7))
    assert out.status == "review"


def test_other_uploads_are_never_given_the_cv():
    cover = field("Lettre de motivation", "file")
    assert plan_one(cover, cv=CvAttachment("CV.pdf", True, 7)).status == "unsupported"
    other = field("Diplôme", "file")
    assert plan_one(other, cv=CvAttachment("CV.pdf", True, 7)).draft_id is None


# ------------------------------------------------------------------ API


def _job(client) -> dict:
    return client.post(
        "/jobs",
        json={
            "source_url": "https://example.com/j/1",
            "canonical_url": "https://example.com/j/1",
            "site": "other",
            "title": "Dev",
            "company": "Globex",
            "description_text": "A job",
            "extractor": "heuristic",
            "confidence": "low",
        },
        headers=client.bearer,
    ).json()["job"]


def test_answers_crud(client):
    body = {
        "answers": [
            {
                "fingerprint": "aa11",
                "topic": "sensitive.work_authorization",
                "label": "Authorized?",
                "value": "Yes",
            },
            {
                "fingerprint": "g1",
                "topic": "sensitive.gender",
                "label": "Gender",
                "value": "Female",
            },
            {"fingerprint": "empty", "topic": "x", "label": "nothing", "value": "  "},
        ]
    }
    assert client.put("/apply/answers", json=body).status_code == 401
    saved = client.put("/apply/answers", json=body, headers=client.bearer).json()
    # per question for both, plus a topic row for the stable gender topic; the empty one is dropped
    assert sorted((a["scope"], a["topic"]) for a in saved) == [
        ("question", "sensitive.gender"),
        ("question", "sensitive.work_authorization"),
        ("topic", "sensitive.gender"),
    ]
    listing = client.get("/apply/answers", headers=client.bearer).json()
    assert len(listing) == 3
    # saving again updates, never duplicates
    again = {
        "answers": [{"fingerprint": "aa11", "topic": "sensitive.work_authorization", "value": "No"}]
    }
    client.put("/apply/answers", json=again, headers=client.bearer)
    listing = client.get("/apply/answers", headers=client.bearer).json()
    assert len(listing) == 3
    assert next(a for a in listing if a["topic"] == "sensitive.work_authorization")["value"] == "No"
    first = listing[0]["id"]
    assert client.delete(f"/apply/answers/{first}", headers=client.bearer).status_code == 204
    assert client.delete(f"/apply/answers/{first}", headers=client.bearer).status_code == 404
    assert len(client.get("/apply/answers", headers=client.bearer).json()) == 2


def test_the_plan_uses_saved_answers(client):
    job = _job(client)
    client.put("/profile", json=PROFILE.model_dump(mode="json"), headers=client.bearer)
    fields = [
        {
            "id": "0:f0",
            "kind": "select",
            "label": "Authorized to work in the EU?",
            "fingerprint": "aa11",
            "options": ["Yes", "No"],
        },
    ]
    url = f"/jobs/{job['id']}/apply/plan"
    first = client.post(url, json={"fields": fields}, headers=client.bearer).json()["proposals"][0]
    assert first["status"] == "needs_input"
    client.put(
        "/apply/answers",
        json={
            "answers": [
                {"fingerprint": "aa11", "topic": "sensitive.work_authorization", "value": "Yes"}
            ]
        },
        headers=client.bearer,
    )
    again = client.post(url, json={"fields": fields}, headers=client.bearer).json()["proposals"][0]
    assert (again["status"], again["value"]) == ("ready", "Yes")


def _use_master(client, tmp_path, present: bool):
    """Point the CV config at a throwaway master (never the user's own file), or at none."""
    master = tmp_path / "master" / "cv_master.tex"
    if present:
        master.parent.mkdir()
        master.write_text(FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
    client.app.state.cv_config = CvConfig(master_tex=master, assets_dir=master.parent)


def test_no_cv_at_all_when_there_is_no_master_and_no_tailored_cv(client, tmp_path):
    _use_master(client, tmp_path, present=False)
    job = _job(client)
    client.put("/profile", json=PROFILE.model_dump(mode="json"), headers=client.bearer)
    fields = [{"id": "0:f0", "kind": "file", "label": "Votre CV"}]
    out = client.post(
        f"/jobs/{job['id']}/apply/plan", json={"fields": fields}, headers=client.bearer
    ).json()["proposals"][0]
    assert out["status"] == "needs_input"


def test_the_original_cv_is_proposed_when_there_is_no_tailored_one(client, tmp_path):
    _use_master(client, tmp_path, present=True)
    job = _job(client)
    client.put("/profile", json=PROFILE.model_dump(mode="json"), headers=client.bearer)
    fields = [{"id": "0:f0", "kind": "file", "label": "Votre CV"}]
    out = client.post(
        f"/jobs/{job['id']}/apply/plan", json={"fields": fields}, headers=client.bearer
    ).json()["proposals"][0]
    assert (out["status"], out["cv_kind"], out["draft_id"]) == ("ready", "master", None)
    assert out["value"] == "CV.pdf" or out["value"].startswith("CV-")
    assert "ORIGINAL CV" in out["note"]


@needs_tex
def test_the_master_pdf_is_built_once_and_served(client, tmp_path):
    _use_master(client, tmp_path, present=True)
    assert client.get("/cv-master/pdf").status_code == 401
    first = client.get("/cv-master/pdf", headers=client.bearer)
    assert first.status_code == 200
    assert first.headers["content-type"] == "application/pdf"
    assert first.content.startswith(b"%PDF")
    cached = list((settings.cv_dir / "master").glob("*.pdf"))
    assert len(cached) == 1
    stamp = cached[0].stat().st_mtime_ns
    again = client.get("/cv-master/pdf", headers=client.bearer)
    assert again.content == first.content
    assert cached[0].stat().st_mtime_ns == stamp  # served from the cache, not rebuilt


def test_the_master_pdf_without_a_master_is_a_clear_error(client, tmp_path):
    _use_master(client, tmp_path, present=False)
    res = client.get("/cv-master/pdf", headers=client.bearer)
    assert res.status_code == 409
    assert res.json()["error"] == "no-master"


def test_the_plan_attaches_the_tailored_cv(client, tmp_path):
    _use_master(client, tmp_path, present=False)
    job = _job(client)
    version = client.put(
        "/profile", json=PROFILE.model_dump(mode="json"), headers=client.bearer
    ).json()["version"]
    fields = [{"id": "0:f0", "kind": "file", "label": "Votre CV"}]
    url = f"/jobs/{job['id']}/apply/plan"
    none = client.post(url, json={"fields": fields}, headers=client.bearer).json()["proposals"][0]
    assert none["status"] == "needs_input"

    engine = make_engine(settings.db_url)
    with sessionmaker(bind=engine, expire_on_commit=False)() as db:
        row = db.get(Job, job["id"])
        rec = CvDraftRecord(
            job_id=job["id"],
            profile_version=version,
            job_hash=row.content_hash,
            master_hash="m",
            language="fr",
            state={"layout": {"fits": True}},
            cost_usd=None,
        )
        db.add(rec)
        db.commit()
        draft_id = rec.id
    engine.dispose()
    # a record without its PDF is not attachable
    assert (
        client.post(url, json={"fields": fields}, headers=client.bearer).json()["proposals"][0][
            "status"
        ]
        == "needs_input"
    )

    pdf_dir = settings.cv_dir / str(draft_id)
    pdf_dir.mkdir(parents=True)
    (pdf_dir / "cv.pdf").write_bytes(b"%PDF-1.4 test")
    out = client.post(url, json={"fields": fields}, headers=client.bearer).json()["proposals"][0]
    assert out["draft_id"] == draft_id
    assert out["value"].startswith("CV-") and out["value"].endswith(".pdf")
    assert out["status"] in {"ready", "review"}  # ready unless the master on disk changed

    # a new profile version makes the CV out of date
    changed = PROFILE.model_copy(update={"summary": "New summary"})
    client.put("/profile", json=changed.model_dump(mode="json"), headers=client.bearer)
    stale = client.post(url, json={"fields": fields}, headers=client.bearer).json()["proposals"][0]
    assert stale["status"] == "review"
    assert "out of date" in stale["note"]
