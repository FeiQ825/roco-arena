"""SQLite access helpers.

The web app and CLI use short-lived connections; the battle engine never reads
the database. The first run auto-builds ``data/roco.db`` from the checked-in
tables so a fresh clone works without a manual ``build-db`` step.

Set ``ROCO_ARENA_NO_AUTO_BUILD=1`` to disable implicit builds (CI/read-only
environments); then run ``python -m roco_arena setup`` explicitly.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any, Iterable

from .config import ROOT, db_path
from .schema import SCHEMA_VERSION


def display_path(path: Path) -> str:
    """仓库内路径显示为相对路径，避免把本机绝对路径写进日志。"""
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def _db_is_ready(path: Path) -> bool:
    """DB 存在、schema 匹配，且构建输入（数据表/配置/schema）没有变化。

    ``build_db.py`` 在 meta.data_inputs 里记录每个输入文件的 mtime_ns + size；
    这里只做 stat 比较，不读内容，因此每次 connect 也很便宜。
    """
    if not path.is_file() or path.stat().st_size == 0:
        return False
    try:
        conn = sqlite3.connect(path)
        try:
            rows = dict(conn.execute(
                "SELECT key, value FROM meta WHERE key IN ('schema_version', 'data_inputs')"
            ).fetchall())
        finally:
            conn.close()
    except sqlite3.Error:
        return False

    if rows.get("schema_version") != SCHEMA_VERSION:
        return False
    try:
        inputs = json.loads(rows.get("data_inputs") or "{}")
    except (TypeError, ValueError):
        return False
    if not inputs:
        return False

    for name, expected in inputs.items():
        p = Path(name)
        if not p.is_absolute():
            p = ROOT / name
        try:
            st = p.stat()
        except OSError:
            return False
        if [st.st_mtime_ns, st.st_size] != [int(expected[0]), int(expected[1])]:
            return False
    return True


def _missing_error(path: Path) -> FileNotFoundError:
    return FileNotFoundError(
        f"database not found or outdated: {display_path(path)}\n"
        "Run: python -m roco_arena setup --force\n"
        "Or set ROCO_ARENA_NO_AUTO_BUILD=1 to manage the DB yourself."
    )


def ensure_db(path: Path | None = None, *, force: bool = False) -> Path:
    """确保数据库存在且 schema 版本匹配；必要时调用 build_db.py。

    构建输出被捕获，避免污染 CLI 的 JSON stdout；失败时把 stderr 带回异常。
    """
    p = path or db_path()
    if not force and _db_is_ready(p):
        return p
    if os.environ.get("ROCO_ARENA_NO_AUTO_BUILD"):
        raise _missing_error(p)

    print(f"[roco-arena] building database: {display_path(p)}", file=sys.stderr)
    p.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable,
        str(ROOT / "data_import" / "build_db.py"),
        "--force",
        "--db", str(p),
    ]
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"database build failed:\n{detail}") from None
    if not _db_is_ready(p):
        raise RuntimeError(
            f"database build finished but schema_version != {SCHEMA_VERSION}: "
            f"{display_path(p)}"
        )
    return p


def connect(path: Path | None = None) -> sqlite3.Connection:
    """打开数据库；默认路径缺失/过期时自动重建。"""
    if path is None:
        p = ensure_db()
    else:
        p = path
        if not p.exists():
            raise _missing_error(p)
    # FastAPI 的同步生成器依赖在 yield 后可能被调度到另一个线程执行
    # finalizer；连接不会跨请求共享，因此关闭线程检查是安全的。
    conn = sqlite3.connect(p, check_same_thread=False)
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
