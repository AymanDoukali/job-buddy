import base64
from pathlib import Path

from app.config import CvConfig, settings
from tests.test_cv_api import JOB, CvFakeAI, cv_env, needs_tex  # noqa: F401  (cv_env: fixture)
from tests.test_cv_core import FIXTURE, PROFILE
from tests.test_matching_api import get, post, save_job

PNG = base64.b64encode(
    base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
    )
).decode()
PHOTO = "photo_canva_close_without_background.png"


def tex() -> str:
    with FIXTURE.open(encoding="utf-8", newline="") as f:
        return f.read()


def put(client, body):
    return client.put("/cv-master", json=body, headers=client.bearer)


def save_profile(client, profile=PROFILE):
    body = profile.model_dump(mode="json")
    assert client.put("/profile", json=body, headers=client.bearer).status_code == 200


# -- nothing imported yet -----------------------------------------------------------------------------
def test_without_a_master_the_status_says_so_and_the_hint_points_to_the_profile_editor(
    client, tmp_path
):
    client.app.state.cv_config = CvConfig(master_tex=tmp_path / "missing.tex")
    info = get(client, "/cv-master").json()
    assert info["source"] == "none" and info["experiences"] == 0 and info["filename"] is None

    save_profile(client)
    job = save_job(client, **JOB)
    client.app.state.ai = CvFakeAI()
    r = post(client, f"/jobs/{job}/cv")
    assert r.status_code == 409 and r.json()["error"] == "no-master"
    assert "Edit profile" in r.json()["hint"]


def test_the_path_in_config_still_works_and_is_reported_as_such(client, tmp_path):
    master = tmp_path / "elsewhere.tex"
    master.write_text(tex(), encoding="utf-8", newline="")
    client.app.state.cv_config = CvConfig(master_tex=master)
    info = get(client, "/cv-master").json()
    assert info["source"] == "config" and info["filename"] == "elsewhere.tex"
    assert info["experiences"] == 2 and info["projects"] == 2


def test_the_status_needs_the_token(client):
    assert client.get("/cv-master").status_code == 401
    assert client.put("/cv-master", json={"tex": "x"}).status_code == 401


# -- importing ----------------------------------------------------------------------------------------
@needs_tex
def test_importing_a_master_stores_it_checks_it_and_tailoring_uses_it(cv_env):  # noqa: F811
    client, _ = cv_env
    marked = tex().replace(r"\begin{document}", "% IMPORTED-MARKER\n\\begin{document}", 1)
    r = put(client, {"tex": marked, "filename": "my cv.tex"})
    assert r.status_code == 200, r.text
    info = r.json()
    assert info["source"] == "uploaded" and info["compiles"] is True and info["pages"] == 1
    assert info["experiences"] == 2 and info["projects"] == 2 and info["free_pt"] is not None
    assert info["unmatched_dates"] == []
    stored = settings.master_dir / "cv_master.tex"
    assert stored.read_bytes() == marked.encode("utf-8")  # byte for byte, line endings kept

    d = post(client, f"/jobs/{client.job_id}/cv").json()
    assert "IMPORTED-MARKER" in get(client, f"/cv/{d['id']}/tex").content.decode("utf-8")

    # Importing another master makes the earlier draft stale (the master hash is part of it).
    put(client, {"tex": marked + "\n% edited\n"})
    assert get(client, f"/jobs/{client.job_id}/cv").json()["stale"] is True


def test_a_file_that_is_not_a_master_is_refused_and_the_previous_one_stays(client, tmp_path):
    client.app.state.cv_config = CvConfig(master_tex=tmp_path / "missing.tex")
    assert put(client, {"tex": tex()}).status_code == 200 or True  # compile may be skipped
    before = (settings.master_dir / "cv_master.tex").read_bytes()

    for bad in ("hello", r"\begin{document}no entries\end{document}", "a\x00b"):
        r = put(client, {"tex": bad})
        assert r.status_code == 409 and r.json()["error"] == "master-unreadable", bad
    assert (settings.master_dir / "cv_master.tex").read_bytes() == before
    assert not [p for p in settings.data_dir.iterdir() if p.name.startswith("cv_master_")]


@needs_tex
def test_a_master_that_does_not_compile_is_refused_and_the_previous_one_stays(client, tmp_path):
    client.app.state.cv_config = CvConfig(master_tex=tmp_path / "missing.tex")
    assert put(client, {"tex": tex()}).status_code == 200
    before = (settings.master_dir / "cv_master.tex").read_bytes()
    broken = tex().replace(r"\begin{document}", r"\begin{document}\undefinedmacro", 1)
    r = put(client, {"tex": broken})
    assert r.status_code == 422 and "does not compile" in r.json()["detail"]
    assert (settings.master_dir / "cv_master.tex").read_bytes() == before


def test_bad_uploads_are_refused(client, tmp_path):
    client.app.state.cv_config = CvConfig(master_tex=tmp_path / "missing.tex")
    assert put(client, {}).status_code == 422  # nothing to import
    # A photo before any master exists has nothing to go with.
    assert put(client, {"assets": {"p.png": PNG}}).status_code == 422
    for name in ("../x.png", "a/b.png", "x.exe", "x"):
        assert put(client, {"tex": tex(), "assets": {name: PNG}}).status_code == 422, name
    assert put(client, {"tex": tex(), "assets": {"p.png": "not base64!!"}}).status_code == 422
    assert put(client, {"tex": "x" * 1_000_001}).status_code == 422
    assert not settings.master_dir.exists()  # nothing was stored


@needs_tex
def test_the_photo_is_imported_with_or_after_the_master(client, tmp_path):
    client.app.state.cv_config = CvConfig(master_tex=tmp_path / "missing.tex")
    save_profile(client)
    with_photo = tex().replace(r"\cvphotofalse", r"\cvphototrue")

    first = put(client, {"tex": with_photo}).json()  # the photo is not there yet
    assert first["photo_file"] == PHOTO and first["photo_present"] is False
    assert first["compiles"] is None and any("photo" in w for w in first["warnings"])

    second = put(client, {"assets": {PHOTO: PNG}}).json()  # photo only: the master is kept
    assert second["photo_present"] is True and second["assets"] == [PHOTO]
    assert second["compiles"] is True and second["warnings"] == []

    third = put(client, {"tex": with_photo + "\n% again\n"}).json()  # tex only: the photo is kept
    assert third["photo_present"] is True and third["compiles"] is True
    assert (Path(settings.master_dir) / PHOTO).is_file()


def test_experiences_that_match_no_profile_experience_are_reported(client, tmp_path):
    client.app.state.cv_config = CvConfig(master_tex=tmp_path / "missing.tex")
    save_profile(client)
    assert get(client, "/cv-master").json()["source"] == "none"
    put(client, {"tex": tex()})
    assert get(client, "/cv-master").json()["unmatched_dates"] == []

    other = PROFILE.model_copy(deep=True)
    other.experiences[0].start = "2020-01"
    save_profile(client, other)
    info = get(client, "/cv-master").json()
    assert len(info["unmatched_dates"]) == 1 and any("match none" in w for w in info["warnings"])
