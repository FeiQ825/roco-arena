"""SQLite access helpers.

The web app and CLI use short-lived connections; the battle engine never reads
the database. Building/importing is done by ``data_import/build_db.py``.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Iterable

from .config import db_path


def connect(path: Path | None = None) -> sqlite3.Connection:
    p = path or db_path()
    if not p.exists():
        raise FileNotFoundError(
            f"database not found: {p}\nRun: python -m roco_arena build-db"
        )
    conn = sqlite3.connect(p)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def rows(conn: sqlite3.Connection, sql: str, params: Iterable[Any] = ()) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, tuple(params)).fetchall()]


def one(conn: sqlite3.Connection, sql: str, params: Iterable[Any] = ()) -> dict | None:
    r = conn.execute(sql, tuple(params)).fetchone()
    return dict(r) if r else None


def scalar(conn: sqlite3.Connection, sql: str, params: Iterable[Any] = ()) -> Any:
    r = conn.execute(sql, tuple(params)).fetchone()
    return r[0] if r else None
