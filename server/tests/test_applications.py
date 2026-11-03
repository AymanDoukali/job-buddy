from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.db import get_session
from app.models import JobMatch


def _job(client, n: int = 1) -> dict:
    return client.post(
        "/jobs",
        json={
            "source_url": f"https://example.com/j/{n}",
            "canonical_url": f"https://example.com/j/{n}",
            "site": "other",
            "title": f"Dev {n}",
            "company": "Globex",
            "description_text": f"A job {n}",
            "extractor": "heuristic",
            "confidence": "low",
        },
        headers=client.bearer,
    ).json()["job"]


def _put(client, job_id: int, body: dict):
    return client.put(f"/jobs/{job_id}/application", json=body, headers=client.bearer)


def _db(client):
    return next(client.app.dependency_overrides[get_session]())


def test_requires_token(client):
    job = _job(client)
    assert client.get("/applications").status_code == 401
    assert client.get(f"/jobs/{job['id']}/application").status_code == 401
    assert client.put(f"/jobs/{job['id']}/application", json={}).status_code == 401


def test_default_is_saved_and_listed_only_once_declared(client):
    job = _job(client)
    got = client.get(f"/jobs/{job['id']}/application", headers=client.bearer)
    assert got.status_code == 200
    body = got.json()
    assert body["status"] == "saved"
    assert body["updated_at"] is None
    assert body["events"] == []
    assert client.get("/applications", headers=client.bearer).json() == []


def test_unknown_job_is_404(client):
    assert client.get("/jobs/99/application", headers=client.bearer).status_code == 404
    assert _put(client, 99, {"status": "applied"}).status_code == 404
    events = client.post("/jobs/99/application/events", json={"note": "x"}, headers=client.bearer)
    assert events.status_code == 404


def test_status_change_adds_timeline_and_stamps_applied_at(client):
    job = _job(client)
    out = _put(client, job["id"], {"status": "applied", "note": "Via the site"}).json()
    assert out["status"] == "applied"
    assert out["applied_at"] is not None
    assert len(out["events"]) == 1
    event = out["events"][0]
    assert (event["kind"], event["from_status"], event["to_status"]) == (
        "status_change",
        "saved",
        "applied",
    )
    assert event["note"] == "Via the site"

    # Same status again: no new entry.
    again = _put(client, job["id"], {"status": "applied"}).json()
    assert len(again["events"]) == 1

    out = _put(client, job["id"], {"status": "interview"}).json()
    assert out["status"] == "interview"
    assert out["events"][0]["to_status"] == "interview"  # newest first
    assert out["applied_at"] is not None  # kept


def test_backdated_application_and_explicit_date(client):
    job = _job(client)
    when = (datetime.now(UTC) - timedelta(days=9)).replace(microsecond=0)
    out = _put(client, job["id"], {"status": "applied", "at": when.isoformat()}).json()
    assert datetime.fromisoformat(out["applied_at"]) == when
    assert datetime.fromisoformat(out["events"][0]["at"]) == when

    other = _job(client, 2)
    day = "2026-05-04T00:00:00+00:00"
    out = _put(client, other["id"], {"status": "applied", "applied_at": day}).json()
    assert datetime.fromisoformat(out["applied_at"]) == datetime.fromisoformat(day)


def test_only_fields_sent_change(client):
    job = _job(client)
    _put(client, job["id"], {"status": "applied", "notes": "Call Anna"})
    out = _put(client, job["id"], {"notes": "Call Anna on Monday"}).json()
    assert out["status"] == "applied"  # not sent: kept
    assert out["notes"] == "Call Anna on Monday"
    assert len(out["events"]) == 1  # a notes edit is not a timeline entry

    cleared = _put(client, job["id"], {"notes": ""}).json()
    assert cleared["notes"] == ""
    no_date = _put(client, job["id"], {"applied_at": None}).json()
    assert no_date["applied_at"] is None
    assert no_date["status"] == "applied"


def test_status_can_go_back_to_saved(client):
    job = _job(client)
    _put(client, job["id"], {"status": "applied"})
    out = _put(client, job["id"], {"status": "saved"}).json()
    assert out["status"] == "saved"
    assert [e["to_status"] for e in out["events"]] == ["saved", "applied"]


def test_validation(client):
    job = _job(client)
    assert _put(client, job["id"], {"status": "hired"}).status_code == 422
    assert _put(client, job["id"], {"notes": "x" * 10_001}).status_code == 422
    assert _put(client, job["id"], {"cv_kind": "other"}).status_code == 422
    bad = client.post(
        f"/jobs/{job['id']}/application/events", json={"note": ""}, headers=client.bearer
    )
    assert bad.status_code == 422


def test_snapshot_of_cv_and_score_when_applying(client):
    job = _job(client)
    db = _db(client)
    db.add(
        JobMatch(
            job_id=job["id"],
            profile_version=3,
            job_hash="h",
            scoring_version=2,
            score=71,
            result={},
        )
    )
    db.commit()
    out = _put(client, job["id"], {"status": "applied", "cv_kind": "tailored", "cv_draft_id": 5})
    body = out.json()
    assert (body["cv_kind"], body["cv_draft_id"]) == ("tailored", 5)
    assert (body["score_at_apply"], body["profile_version"]) == (71, 3)

    # The original CV has no draft: a stray draft id is not kept.
    other = _job(client, 2)
    body = _put(
        client, other["id"], {"status": "applied", "cv_kind": "master", "cv_draft_id": 9}
    ).json()
    assert (body["cv_kind"], body["cv_draft_id"]) == ("master", None)
    assert body["score_at_apply"] is None  # never scored


def test_notes_events_add_and_delete(client):
    job = _job(client)
    when = "2026-06-01T09:00:00+00:00"
    out = client.post(
        f"/jobs/{job['id']}/application/events",
        json={"note": "  Recruiter replied  ", "at": when},
        headers=client.bearer,
    ).json()
    assert out["status"] == "saved"  # a note alone declares no status
    assert [(e["kind"], e["note"]) for e in out["events"]] == [("note", "Recruiter replied")]
    assert datetime.fromisoformat(out["events"][0]["at"]) == datetime.fromisoformat(when)

    event_id = out["events"][0]["id"]
    wrong_job = _job(client, 2)
    url = f"/jobs/{wrong_job['id']}/application/events/{event_id}"
    assert client.delete(url, headers=client.bearer).status_code == 404  # not that job's entry
    url = f"/jobs/{job['id']}/application/events/{event_id}"
    assert client.delete(url, headers=client.bearer).status_code == 204
    assert client.delete(url, headers=client.bearer).status_code == 404
    assert (
        client.get(f"/jobs/{job['id']}/application", headers=client.bearer).json()["events"] == []
    )


def test_list_rows(client):
    first, second, third = _job(client, 1), _job(client, 2), _job(client, 3)
    _put(client, first["id"], {"status": "applied"})
    _put(client, second["id"], {"status": "rejected", "notes": "Too junior"})
    # Newest activity first: touching the first job again moves it up.
    client.post(
        f"/jobs/{first['id']}/application/events",
        json={"note": "Follow-up sent"},
        headers=client.bearer,
    )
    rows = client.get("/applications", headers=client.bearer).json()
    assert [r["job_id"] for r in rows] == [first["id"], second["id"]]  # third: saved, no row
    assert third["id"] not in [r["job_id"] for r in rows]
    by_id = {r["job_id"]: r for r in rows}
    assert by_id[second["id"]]["status"] == "rejected"
    assert by_id[second["id"]]["notes"] == "Too junior"
    assert by_id[second["id"]]["title"] == "Dev 2"
    assert by_id[second["id"]]["score"] is None
    assert len(client.get("/applications?limit=1", headers=client.bearer).json()) == 1


def test_status_change_does_not_touch_the_job(client):
    job = _job(client)
    before = client.get(f"/jobs/{job['id']}", headers=client.bearer).json()
    _put(client, job["id"], {"status": "applied", "notes": "hello"})
    after = client.get(f"/jobs/{job['id']}", headers=client.bearer).json()
    assert after == before  # same updated_at: the Saved order and open panels are unaffected


def test_deleting_the_job_removes_its_application(client):
    job, keep = _job(client, 1), _job(client, 2)
    _put(client, job["id"], {"status": "applied"})
    _put(client, keep["id"], {"status": "applied"})
    assert client.delete(f"/jobs/{job['id']}", headers=client.bearer).status_code == 204

    from app.models import Application, ApplicationEvent

    db = _db(client)
    assert db.scalars(select(Application.job_id)).all() == [keep["id"]]
    assert {e.job_id for e in db.scalars(select(ApplicationEvent))} == {keep["id"]}
    rows = client.get("/applications", headers=client.bearer).json()
    assert [r["job_id"] for r in rows] == [keep["id"]]
