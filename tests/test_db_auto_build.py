"""Database bootstrap: missing/stale DB auto-builds; opt-out is honored."""

from __future__ import annotations

import json
import sqlite3

import pytest

from roco_arena.db import _db_is_ready, connect
from roco_arena.schema import SCHEMA_VERSION


def _meta_version(path) -> str | None:
    conn = sqlite3.connect(path)
    try:
        row = conn.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()
    finally:
        conn.close()
    return row[0] if row else None


def test_connect_auto_builds_missing_db(tmp_path, monkeypatch):
    db = tmp_path / "auto.db"
    monkeypatch.setenv("ROCO_ARENA_DB", str(db))
    monkeypatch.delenv("ROCO_ARENA_NO_AUTO_BUILD", raising=False)

    conn = connect()
    try:
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )}
        assert {"meta", "official_skills", "official_petbase"} <= tables
        assert conn.execute("SELECT count(*) FROM official_skills").fetchone()[0] > 0
    finally:
        conn.close()

    assert db.exists()
    assert _meta_version(db) == SCHEMA_VERSION


def test_connect_rebuilds_stale_schema(tmp_path, monkeypatch):
    db = tmp_path / "old.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
    conn.execute("INSERT INTO meta VALUES ('schema_version', '0')")
    conn.commit()
    conn.close()

    monkeypatch.setenv("ROCO_ARENA_DB", str(db))
    monkeypatch.delenv("ROCO_ARENA_NO_AUTO_BUILD", raising=False)

    conn = connect()
    try:
        assert conn.execute("SELECT count(*) FROM official_skills").fetchone()[0] > 0
    finally:
        conn.close()
    assert _meta_version(db) == SCHEMA_VERSION


def test_no_auto_build_opt_out(tmp_path, monkeypatch):
    db = tmp_path / "absent.db"
    monkeypatch.setenv("ROCO_ARENA_DB", str(db))
    monkeypatch.setenv("ROCO_ARENA_NO_AUTO_BUILD", "1")

    with pytest.raises(FileNotFoundError, match="database not found"):
        connect()
    assert not db.exists()


def test_ready_rejects_changed_input(tmp_path):
    data = tmp_path / "input.json"
    data.write_text('{"v": 1}', encoding="utf-8")
    st = data.stat()

    db = tmp_path / "db.sqlite"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
    conn.execute("INSERT INTO meta VALUES ('schema_version', ?)", (SCHEMA_VERSION,))
    conn.execute("INSERT INTO meta VALUES ('data_inputs', ?)", (json.dumps({
        str(data): [st.st_mtime_ns, st.st_size],
    }),))
    conn.commit()
    conn.close()

    assert _db_is_ready(db) is True

    data.write_text('{"v": 2, "changed": true}', encoding="utf-8")
    assert _db_is_ready(db) is False

