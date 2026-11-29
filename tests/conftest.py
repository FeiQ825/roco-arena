from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def db_file(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("roco") / "roco.db"
    subprocess.run(
        [sys.executable, str(ROOT / "data_import" / "build_db.py"), "--db", str(path), "--force"],
        check=True, capture_output=True, text=True,
    )
    return path


@pytest.fixture()
def client(db_file: Path, monkeypatch):
    monkeypatch.setenv("ROCO_ARENA_DB", str(db_file))
    monkeypatch.setenv("ROCO_ARENA_CUSTOM_DIR", str(db_file.parent / "custom"))
    from fastapi.testclient import TestClient
    from roco_arena.app import app
    with TestClient(app) as c:
        yield c
