"""Migration 0008 only ADDS tables: every row the user already has must come through untouched,
both going up and coming back down."""

import sqlite3

from alembic.config import Config

from alembic import command
from app.config import SERVER_DIR

NEW_TABLES = {"applications", "application_events"}


def _config(db_path) -> Config:
    cfg = Config(str(SERVER_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(SERVER_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    return cfg


def _tables(con: sqlite3.Connection) -> set[str]:
    rows = con.execute("select name from sqlite_master where type='table'")
    return {r[0] for r in rows if not r[0].startswith("sqlite_")}


def _filler(declared: str, name: str):
    kind = declared.upper()
    if "INT" in kind or "BOOL" in kind:
        return 7
    if "FLOAT" in kind or "REAL" in kind or "NUMERIC" in kind:
        return 1.5
    if "DATE" in kind or "TIME" in kind:
        return "2026-01-02 03:04:05.000000"
    if "JSON" in kind:
        return '{"keep": "me"}'
    return f"user data in {name}"


def _seed(con: sqlite3.Connection) -> None:
    """One row in every table, every required column filled, so we can compare before/after."""
    for table in sorted(_tables(con) - {"alembic_version"}):
        cols = con.execute(f'pragma table_info("{table}")').fetchall()
        names, values = [], []
        for _cid, name, declared, _notnull, _default, pk in cols:
            if pk and "INT" in declared.upper():
                continue  # autoincrement id
            names.append(f'"{name}"')
            values.append(_filler(declared, name))
        marks = ", ".join("?" for _ in names)
        con.execute(f'insert into "{table}" ({", ".join(names)}) values ({marks})', values)
    con.commit()


def _snapshot(con: sqlite3.Connection) -> dict[str, list[tuple]]:
    return {
        table: sorted(con.execute(f'select * from "{table}"').fetchall(), key=repr)
        for table in sorted(_tables(con) - NEW_TABLES - {"alembic_version"})
    }


def test_0008_keeps_existing_data_up_and_down(tmp_path):
    db = tmp_path / "old.sqlite"
    cfg = _config(db)
    command.upgrade(cfg, "0007")

    con = sqlite3.connect(db)
    assert not NEW_TABLES & _tables(con)
    _seed(con)
    before = _snapshot(con)
    assert before["jobs"] and before["job_matches"] and before["standing_answers"]
    con.close()

    command.upgrade(cfg, "0008")
    con = sqlite3.connect(db)
    assert NEW_TABLES <= _tables(con)
    assert _snapshot(con) == before
    assert con.execute("select count(*) from applications").fetchone()[0] == 0
    con.close()

    command.downgrade(cfg, "0007")
    con = sqlite3.connect(db)
    assert not NEW_TABLES & _tables(con)
    assert _snapshot(con) == before
    con.close()
