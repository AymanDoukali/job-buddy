import sqlite3

from app.config import settings

EXT_ORIGIN = "chrome-extension://" + "a" * 32


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_health_is_public(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_auth_check_requires_token(client):
    assert client.get("/auth/check").status_code == 401
    assert client.get("/auth/check", headers=auth("wrong")).status_code == 401


def test_auth_check_accepts_token(client):
    r = client.get("/auth/check", headers=auth(client.token))
    assert r.status_code == 200


def test_extension_origin_allowed(client):
    r = client.get("/auth/check", headers={**auth(client.token), "Origin": EXT_ORIGIN})
    assert r.status_code == 200


def test_web_page_origin_rejected_even_with_valid_token(client):
    r = client.get("/auth/check", headers={**auth(client.token), "Origin": "https://evil.example"})
    assert r.status_code == 403


def test_cors_preflight_only_for_extension(client):
    req = {
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization",
    }
    ok = client.options("/auth/check", headers={"Origin": EXT_ORIGIN, **req})
    assert ok.headers.get("access-control-allow-origin") == EXT_ORIGIN
    bad = client.options("/auth/check", headers={"Origin": "https://evil.example", **req})
    assert "access-control-allow-origin" not in bad.headers


def test_token_is_persisted(client):
    assert settings.token_path.read_text().strip() == client.token


def test_migrations_create_settings_table(client):
    with sqlite3.connect(settings.db_path) as con:
        tables = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
    assert "settings" in tables
