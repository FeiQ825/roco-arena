"""Paths and environment for roco-arena."""

from __future__ import annotations

import os
from pathlib import Path


def _find_root() -> Path:
    """仓库根：ROCO_ARENA_ROOT > 源码树 > 当前工作目录。"""
    env = os.environ.get("ROCO_ARENA_ROOT")
    if env:
        return Path(env).expanduser().resolve()
    here = Path(__file__).resolve().parents[2]
    if (here / "data").exists() and (here / "configs").exists():
        return here
    cwd = Path.cwd()
    if (cwd / "data").exists():
        return cwd
    return here


ROOT = _find_root()
DATA_DIR = Path(os.environ.get("ROCO_ARENA_DATA", str(ROOT / "data"))).expanduser()
GAME_DIR = DATA_DIR / "game"
WEB_DIR = Path(os.environ.get("ROCO_ARENA_WEB", str(ROOT / "web"))).expanduser()


def db_path() -> Path:
    """Database path, overridable for tests and alternate profiles."""
    return Path(os.environ.get("ROCO_ARENA_DB", str(DATA_DIR / "roco.db"))).expanduser()
