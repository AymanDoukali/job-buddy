"""Cover letter, kept minimal: the checks code owns and the Word file. A fake AI scripts the model;
nothing calls Eden."""

import io
import zipfile
from xml.etree import ElementTree as ET

from app.ai import get_ai
from app.ai.eden import ChatResult
from app.config import TailorConfig
from app.letter.docx import Sheet, render
from app.letter.writer import _Para, _Raw, _Verdict, problems_of, write_letter
from app.matching.texts import profile_items
from tests.test_apply_ai import PROFILE

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class Job:
    remote_mode = employment_type = None
    company = "Globex"
    title = "AI Engineer"
    location = "Paris"
    description_text = (
        "Département Engineering at Globex builds LLM products. "
        "You will ship RAG systems to production with Python."
    )


GOOD = "I built a RAG pipeline with Python and FastAPI at Acme Corp, close to what Globex ships."


def paragraphs_of(data: bytes) -> list[str]:
    root = ET.fromstring(zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml"))
    return ["".join(t.text or "" for t in p.iter(W + "t")) for p in root.iter(W + "p")]


def test_the_word_file_holds_the_letter_and_escapes_it():
    sheet = Sheet(
        language="fr",
        name="Ada Lovelace",
        link="https://www.linkedin.com/in/ada?a=1&b=2",
        contact=["Nancy", "+33 6 00", "ada@example.com"],
        recipient=["Globex", "Département Engineering", "Paris"],
        dateline="Nancy, le 16/12/2026",
        subject="Objet : Candidature <b>R&D</b>",
        greeting="Madame, Monsieur,",
        paragraphs=["Un & deux < trois.", "Fin."],
        closing="Cordialement,",
        signature="Ada Lovelace",
    )
    data = render(sheet)  # parses as XML: the markup in the text did not leak out
    assert zipfile.ZipFile(io.BytesIO(data)).testzip() is None
    text = paragraphs_of(data)
    assert text[0] == "ADA LOVELACE" and "Un & deux < trois." in text
    assert "Objet : Candidature <b>R&D</b>" in text and text[-1] == "Ada Lovelace"
    assert text[2:5] == ["Nancy", "+33 6 00", "ada@example.com"] and text[5:8] == [
        "Globex",
        "Département Engineering",
        "Paris",
    ]
    rels = zipfile.ZipFile(io.BytesIO(data)).read("word/_rels/document.xml.rels").decode()
    assert "linkedin.com/in/ada?a=1&amp;b=2" in rels  # the link is a real, escaped hyperlink


def _items():
    return profile_items(PROFILE)


def test_a_figure_or_tool_the_facts_lack_is_flagged_but_the_postings_words_are_not():
    raw = _Raw(can_write=True, paragraphs=[_Para(text=GOOD, fact_ids=["e1"])])
    assert problems_of(raw, _items(), Job, Job.description_text) == []
    bad = _Raw(
        can_write=True,
        paragraphs=[_Para(text="I served 5000 users with Kubernetes.", fact_ids=["e1"])],
    )
    found = " ".join(problems_of(bad, _items(), Job, Job.description_text))
    assert "5000" in found and "Kubernetes" in found
    ghost = _Raw(can_write=True, paragraphs=[_Para(text=GOOD, fact_ids=["zz"])])
    assert "do not exist" in " ".join(problems_of(ghost, _items(), Job, Job.description_text))


class FakeAI:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts: list[str] = []

    def chat_json(self, messages, schema, **kw):
        self.prompts.append(" ".join(m["content"] for m in messages))
        return self.replies.pop(0), ChatResult("", "fake", 1, 1, 0.0, 1)


def letter(text=GOOD, unit="Département Engineering"):
    return _Raw(
        can_write=True,
        subject="Objet : Candidature au poste d'AI Engineer – Paris",
        unit=unit,
        paragraphs=[_Para(text=text, fact_ids=["e1"])],
    )


def test_a_failing_letter_is_repaired_once_then_kept_with_its_problems():
    bad = letter("I served 5000 users.", unit="Équipe Marketing")
    ai = FakeAI(bad, bad, _Verdict(verdict="adds_claim", paragraph=1, reason="invented users"))
    out = write_letter(ai, TailorConfig(), Job, _items(), "en")
    assert out.ok and len(ai.prompts) == 3  # write, one repair, one judge
    assert out.subject == "Candidature au poste d'AI Engineer – Paris"  # "Objet :" is added by code
    assert out.unit == ""  # the posting never names that team
    assert any("5000" in n for n in out.to_check) and any(
        "invented users" in n for n in out.to_check
    )
    assert "Secret Name" not in " ".join(ai.prompts)  # identity never reaches the model


def test_end_to_end_write_edit_download(client):
    job = {
        "source_url": "https://example.com/jobs/1",
        "site": "greenhouse",
        "title": "AI Engineer",
        "company": "Globex",
        "location": "75001 Paris, France",
        "description_text": Job.description_text,
        "extractor": "json-ld",
        "confidence": "high",
    }
    jid = client.post("/jobs", json=job, headers=client.bearer).json()["job"]["id"]
    assert (
        client.put("/profile", json=PROFILE.model_dump(), headers=client.bearer).status_code == 200
    )
    ai = FakeAI(letter(), _Verdict(verdict="faithful"))
    client.app.dependency_overrides[get_ai] = lambda: ai
    made = client.post(f"/jobs/{jid}/letter", headers=client.bearer)
    assert made.status_code == 200, made.text
    body = made.json()
    assert (
        body["unit"] == "Département Engineering" and body["city"] == "Paris" and not body["stale"]
    )
    assert client.post(f"/jobs/{jid}/letter", headers=client.bearer).json()["paragraphs"] == [GOOD]
    assert len(ai.prompts) == 2  # the second POST reused the stored letter
    edited = client.put(
        f"/jobs/{jid}/letter", json={"paragraphs": ["Mon texte."]}, headers=client.bearer
    ).json()
    assert edited["edited"] and edited["paragraphs"] == ["Mon texte."]
    docx = client.get(f"/jobs/{jid}/letter/docx", headers=client.bearer)
    assert docx.status_code == 200 and "Cover-letter-Globex" in docx.headers["content-disposition"]
    text = paragraphs_of(docx.content)
    assert "SECRET NAME" in text and "Mon texte." in text and "Dear Hiring Team," in text
    assert any(t.startswith("Secretville, ") for t in text)  # the date line, from the profile
    assert client.delete(f"/jobs/{jid}", headers=client.bearer).status_code == 204
    assert client.get(f"/jobs/{jid}/letter", headers=client.bearer).status_code == 404


def test_no_word_means_a_clear_error_not_a_crash(monkeypatch):
    import subprocess

    import pytest
    from fastapi import HTTPException

    from app.letter import pdf

    def missing(*a, **kw):
        raise FileNotFoundError

    monkeypatch.setattr(subprocess, "run", missing)
    with pytest.raises(HTTPException) as err:
        pdf.to_pdf(b"x")
    assert err.value.status_code == 501 and "Word" in err.value.detail
