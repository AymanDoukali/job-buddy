import logging

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from app.ai import get_ai
from app.ai.eden import AIError

EXT_ORIGIN = "chrome-extension://" + "a" * 32
ENVELOPE = {"detail", "error", "source", "upstream_status", "retryable", "hint"}


def add_route(client, path, fn):
    client.app.add_api_route(path, fn)


def test_ai_error_retryability_and_hints():
    cases = [
        (AIError("rate-limit", "x", 429), True),
        (AIError("network", "x"), True),
        (AIError("bad-response", "x"), True),
        (AIError("http", "x", 503), True),
        (AIError("http", "x", 400), False),
        (AIError("auth", "x", 401), False),
        (AIError("not-configured", "x"), False),
    ]
    for err, retryable in cases:
        assert err.retryable is retryable, err.kind
        assert err.hint  # every kind says what to do
    assert "EDENAI_API_KEY" in AIError("auth", "x").hint
    assert "config.yaml" in AIError("http", "x", 404).hint


@pytest.mark.parametrize(
    ("err", "status", "retryable"),
    [
        (AIError("auth", "Eden AI rejected the API key.", 401), 502, False),
        (AIError("rate-limit", "Eden AI rate limit reached.", 429), 429, True),
        (AIError("network", "Could not reach Eden AI."), 504, True),
        (AIError("bad-response", "Model output invalid."), 502, True),
        (AIError("not-configured", "EDENAI_API_KEY is not set."), 503, False),
        (AIError("http", "Eden AI returned HTTP 400: model not found", 400), 502, False),
        (AIError("http", "Eden AI returned HTTP 503", 503), 502, True),
    ],
)
def test_ai_errors_map_to_the_right_status_and_envelope(client, err, status, retryable):
    def boom():
        raise err

    add_route(client, "/_ai_boom", boom)
    r = client.get("/_ai_boom")
    body = r.json()
    assert r.status_code == status
    assert set(body) == ENVELOPE
    assert body["error"] == err.kind and body["detail"] == err.message
    assert body["retryable"] is retryable and body["hint"] == err.hint
    # A missing key/config is our setup; every other AI failure came from the provider/model.
    assert body["source"] == ("server" if err.kind == "not-configured" else "ai")
    assert body["upstream_status"] == err.status


def test_missing_ai_configuration_is_a_503_with_a_reason(client):
    def needs_ai(ai=Depends(get_ai)):
        return {"ok": True}

    add_route(client, "/_needs_ai", needs_ai)
    r = client.get("/_needs_ai")
    assert r.status_code == 503
    assert r.json()["error"] == "not-configured"
    assert r.json()["source"] == "server" and r.json()["upstream_status"] is None
    assert "EDENAI_API_KEY" in r.json()["detail"]
    assert "server/.env" in r.json()["hint"]


def test_unauthorized_uses_the_envelope_and_says_how_to_pair(client):
    r = client.get("/jobs")
    body = r.json()
    assert r.status_code == 401 and set(body) == ENVELOPE
    assert body["error"] == "unauthorized" and "token" in body["hint"]
    assert body["source"] == "server" and body["upstream_status"] is None


def test_forbidden_origin_uses_the_envelope(client):
    r = client.get("/jobs", headers={**client.bearer, "Origin": "https://evil.example"})
    assert r.status_code == 403 and r.json()["error"] == "forbidden"


def test_not_found_uses_the_envelope(client):
    r = client.get("/jobs/999999", headers=client.bearer)
    assert r.status_code == 404 and r.json()["error"] == "not-found"


def test_validation_errors_name_the_field_but_never_echo_the_input(client):
    secret = "MY-PRIVATE-CV-TEXT"
    bad = {"experiences": [{"id": "e", "company": secret, "start": "March 2022"}]}
    r = client.put("/profile", json=bad, headers=client.bearer)
    body = r.json()
    assert r.status_code == 422 and set(body) == ENVELOPE and body["error"] == "validation"
    assert body["source"] == "server"
    assert "start" in body["detail"]
    assert secret not in r.text and "March 2022" not in r.text


def test_unexpected_errors_are_500_without_leaking_the_message(client, caplog):
    caplog.set_level(logging.DEBUG)

    def bug():
        raise RuntimeError("SECRET-USER-DATA")

    add_route(client, "/_bug", bug)
    quiet = TestClient(client.app, raise_server_exceptions=False)
    r = quiet.get("/_bug")
    body = r.json()
    assert r.status_code == 500 and set(body) == ENVELOPE and body["error"] == "internal"
    assert body["source"] == "server"
    assert "SECRET-USER-DATA" not in r.text
    assert "unhandled RuntimeError on GET /_bug" in caplog.text
    assert "SECRET-USER-DATA" not in "".join(
        rec.getMessage() for rec in caplog.records if rec.name == "app.errors"
    )


def test_database_busy_is_a_retryable_503(client):
    def busy():
        raise OperationalError("SELECT secret", {}, Exception("database is locked"))

    add_route(client, "/_busy", busy)
    r = client.get("/_busy")
    body = r.json()
    assert r.status_code == 503 and body["error"] == "database-busy" and body["retryable"] is True
    assert "SELECT" not in r.text


def test_other_database_errors_are_a_500_without_sql(client):
    def broken():
        raise SQLAlchemyError("INSERT INTO jobs VALUES ('secret')")

    add_route(client, "/_broken", broken)
    quiet = TestClient(client.app, raise_server_exceptions=False)
    r = quiet.get("/_broken")
    assert r.status_code == 500 and r.json()["error"] == "database"
    assert "INSERT" not in r.text and "secret" not in r.text


def test_rejected_pairing_token_and_rejected_ai_key_cannot_be_confused(client):
    """Same word family, unrelated problems: they differ in kind, source and status."""

    def ai_key_rejected():
        raise AIError("auth", "Eden AI rejected the API key.", 401)

    add_route(client, "/_key", ai_key_rejected)
    ours = client.get("/jobs").json()  # no pairing token
    theirs = client.get("/_key").json()
    assert (ours["source"], ours["error"]) == ("server", "unauthorized")
    assert (theirs["source"], theirs["error"]) == ("ai", "auth")
    # The provider's own 401 is reported as data, never as our status.
    assert client.get("/_key").status_code == 502 and theirs["upstream_status"] == 401
    assert client.get("/jobs").status_code == 401
