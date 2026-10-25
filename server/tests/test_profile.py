import pytest

PROFILE = {
    "summary": "Ingénieur IA, 4 ans d'expérience.",
    "identity": {
        "full_name": "Camille Martin",
        "email": "camille@example.com",
        "location": "Paris",
        "links": [{"label": "GitHub", "url": "https://github.com/camille"}],
    },
    "experiences": [
        {
            "id": "exp1",
            "company": "Acme",
            "title": "Data Engineer",
            "start": "2022-03",
            "end": None,
            "bullets": ["Pipelines Airflow", "Migration vers dbt"],
            "skills": ["Python", "Airflow"],
        }
    ],
    "projects": [{"id": "p1", "name": "Job Buddy", "bullets": ["Extension Chrome"]}],
    "skills": [{"id": "s1", "name": "Langages", "items": ["Python", "SQL"]}],
    "languages": [{"name": "Français", "level": "Natif"}],
    "preferences": {
        "target_titles": ["Ingénieur IA"],
        "remote_modes": ["hybrid", "remote"],
        "min_salary": 45000,
    },
}


def test_profile_requires_token(client):
    assert client.get("/profile").status_code == 401
    assert client.put("/profile", json=PROFILE).status_code == 401


def test_empty_profile_before_first_save(client):
    r = client.get("/profile", headers=client.bearer)
    assert r.status_code == 200
    body = r.json()
    assert body["version"] == 0
    assert body["updated_at"] is None
    assert body["profile"]["experiences"] == []
    assert body["profile"]["preferences"]["salary_currency"] == "EUR"


def test_save_and_read_back(client):
    saved = client.put("/profile", json=PROFILE, headers=client.bearer).json()
    assert saved["version"] == 1
    got = client.get("/profile", headers=client.bearer).json()
    assert got["version"] == 1
    assert got["profile"]["identity"]["full_name"] == "Camille Martin"
    assert got["profile"]["experiences"][0]["bullets"] == [
        "Pipelines Airflow",
        "Migration vers dbt",
    ]
    assert got["profile"]["experiences"][0]["end"] is None
    assert got["profile"]["preferences"]["remote_modes"] == ["hybrid", "remote"]


def test_each_change_is_a_new_version_and_identical_saves_are_not(client):
    v1 = client.put("/profile", json=PROFILE, headers=client.bearer).json()["version"]
    again = client.put("/profile", json=PROFILE, headers=client.bearer).json()["version"]
    assert again == v1

    changed = {**PROFILE, "summary": "Autre résumé"}
    v2 = client.put("/profile", json=changed, headers=client.bearer).json()
    assert v2["version"] == v1 + 1
    assert (
        client.get("/profile", headers=client.bearer).json()["profile"]["summary"] == "Autre résumé"
    )


@pytest.mark.parametrize(
    "patch",
    [
        {"experiences": [{"id": "", "company": "X"}]},  # id required
        {"experiences": [{"id": "e", "start": "March 2022"}]},  # month format
        {"preferences": {"remote_modes": ["moon"]}},
        {"preferences": {"min_salary": -5}},
        {"summary": "x" * 5_001},
    ],
)
def test_validation_rejects_bad_profiles(client, patch):
    r = client.put("/profile", json={**PROFILE, **patch}, headers=client.bearer)
    assert r.status_code == 422
    assert client.get("/profile", headers=client.bearer).json()["version"] == 0


def test_unknown_fields_are_ignored_not_stored(client):
    client.put("/profile", json={**PROFILE, "secret": "x"}, headers=client.bearer)
    assert "secret" not in client.get("/profile", headers=client.bearer).json()["profile"]
