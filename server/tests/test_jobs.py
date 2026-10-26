import pytest

from app.services.jobs import normalize_url

JOB = {
    "source_url": "https://boards.greenhouse.io/acme/jobs/123?utm_source=newsletter#apply",
    "site": "greenhouse",
    "title": "Backend Engineer",
    "company": "Acme",
    "location": "Paris, France",
    "salary_min": 50000,
    "salary_max": 65000,
    "salary_currency": "EUR",
    "salary_period": "year",
    "description_text": "Build APIs with Python and PostgreSQL.",
    "extractor": "json-ld",
    "confidence": "high",
}


def test_jobs_require_token(client):
    assert client.get("/jobs").status_code == 401
    assert client.post("/jobs", json=JOB).status_code == 401


def test_save_then_list_and_get(client):
    r = client.post("/jobs", json=JOB, headers=client.bearer)
    assert r.status_code == 200
    body = r.json()
    assert body["created"] is True
    job_id = body["job"]["id"]
    assert body["job"]["title"] == "Backend Engineer"
    assert body["job"]["salary_max"] == 65000

    assert [j["id"] for j in client.get("/jobs", headers=client.bearer).json()] == [job_id]
    assert client.get(f"/jobs/{job_id}", headers=client.bearer).json()["company"] == "Acme"


def test_same_url_updates_instead_of_duplicating(client):
    first = client.post("/jobs", json=JOB, headers=client.bearer).json()
    # Same posting, tracking params differ, description got edited.
    again = {
        **JOB,
        "source_url": "https://boards.greenhouse.io/acme/jobs/123/?utm_campaign=x",
        "description_text": "Build APIs with Python, PostgreSQL and Kafka.",
    }
    second = client.post("/jobs", json=again, headers=client.bearer).json()
    assert second["created"] is False
    assert second["job"]["id"] == first["job"]["id"]
    assert "Kafka" in second["job"]["description_text"]
    assert len(client.get("/jobs", headers=client.bearer).json()) == 1


def test_same_content_on_another_url_is_deduped(client):
    first = client.post("/jobs", json=JOB, headers=client.bearer).json()
    mirror = {**JOB, "source_url": "https://www.acme.com/careers/backend-engineer"}
    second = client.post("/jobs", json=mirror, headers=client.bearer).json()
    assert second["created"] is False
    assert second["job"]["id"] == first["job"]["id"]


def test_different_jobs_are_kept_apart(client):
    client.post("/jobs", json=JOB, headers=client.bearer)
    other = {
        **JOB,
        "source_url": "https://boards.greenhouse.io/acme/jobs/456",
        "title": "Data Engineer",
        "description_text": "Pipelines.",
    }
    assert client.post("/jobs", json=other, headers=client.bearer).json()["created"] is True
    assert len(client.get("/jobs", headers=client.bearer).json()) == 2


def test_delete(client):
    job_id = client.post("/jobs", json=JOB, headers=client.bearer).json()["job"]["id"]
    assert client.delete(f"/jobs/{job_id}", headers=client.bearer).status_code == 204
    assert client.get(f"/jobs/{job_id}", headers=client.bearer).status_code == 404
    assert client.delete(f"/jobs/{job_id}", headers=client.bearer).status_code == 404


EDIT = {
    "title": "Senior Backend Engineer",
    "company": " Acme Corp ",
    "location": "",
    "remote_mode": "hybrid",
    "salary_min": 60000,
    "salary_max": 70000,
    "salary_currency": "EUR",
    "salary_period": "year",
    "description_text": "Build APIs with Python, PostgreSQL and Kafka.",
}


def test_edit_corrects_fields_and_marks_job_edited(client):
    saved = client.post("/jobs", json={**JOB, "confidence": "low"}, headers=client.bearer).json()[
        "job"
    ]
    assert saved["user_edited"] is False
    r = client.put(f"/jobs/{saved['id']}", json=EDIT, headers=client.bearer)
    assert r.status_code == 200
    job = r.json()
    assert job["title"] == "Senior Backend Engineer"
    assert job["company"] == "Acme Corp"  # trimmed
    assert job["location"] is None  # blank means unknown
    assert job["remote_mode"] == "hybrid"
    assert job["user_edited"] is True
    assert job["confidence"] == "high"  # the user reviewed it
    # what the extractor found about the source stays
    assert job["source_url"] == JOB["source_url"]
    assert job["extractor"] == "json-ld"
    assert client.get(f"/jobs/{saved['id']}", headers=client.bearer).json()["title"] == job["title"]


def test_reanalysing_an_edited_job_keeps_the_users_text(client):
    job_id = client.post("/jobs", json=JOB, headers=client.bearer).json()["job"]["id"]
    client.put(f"/jobs/{job_id}", json=EDIT, headers=client.bearer)
    again = client.post("/jobs", json=JOB, headers=client.bearer).json()
    assert again["created"] is False
    assert again["job"]["id"] == job_id
    assert again["job"]["title"] == "Senior Backend Engineer"
    assert "Kafka" in again["job"]["description_text"]


def test_edit_changes_the_content_hash_so_old_scores_go_stale():
    from app.schemas import JobIn, JobUpdate
    from app.services.jobs import content_hash

    assert content_hash(JobIn(**JOB)) != content_hash(JobUpdate(**EDIT))
    # the same text hashes the same whichever model carries it
    same = {k: JOB[k] for k in ("title", "company", "description_text")}
    assert content_hash(JobIn(**JOB)) == content_hash(JobUpdate(**same))


@pytest.mark.parametrize(
    "patch",
    [{"title": ""}, {"description_text": ""}, {"salary_min": 90000}, {"remote_mode": "moon"}],
)
def test_edit_validation(client, patch):
    job_id = client.post("/jobs", json=JOB, headers=client.bearer).json()["job"]["id"]
    assert (
        client.put(f"/jobs/{job_id}", json={**EDIT, **patch}, headers=client.bearer).status_code
        == 422
    )


def test_edit_unknown_job_and_auth(client):
    assert client.put("/jobs/999", json=EDIT, headers=client.bearer).status_code == 404
    assert client.put("/jobs/1", json=EDIT).status_code == 401


@pytest.mark.parametrize(
    "patch",
    [
        {"title": ""},
        {"description_text": "x" * 60_001},
        {"salary_period": "decade"},
        {"extractor": "magic"},
        {"salary_min": -1},
    ],
)
def test_validation_rejects_bad_payloads(client, patch):
    r = client.post("/jobs", json={**JOB, **patch}, headers=client.bearer)
    assert r.status_code == 422


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://A.com/jobs/1/?utm_source=x&fbclid=y#top", "https://a.com/jobs/1"),
        (
            "https://www.indeed.com/viewjob?jk=abc&from=serp&utm_medium=z",
            "https://www.indeed.com/viewjob?jk=abc",
        ),
        (
            "https://www.linkedin.com/jobs/search/?currentJobId=42&trk=x&keywords=py",
            "https://www.linkedin.com/jobs/search?currentJobId=42&keywords=py",
        ),
    ],
)
def test_normalize_url(raw, expected):
    assert normalize_url(raw) == expected
