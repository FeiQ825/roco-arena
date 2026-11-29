from __future__ import annotations

import sqlite3
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _counts(path: Path) -> dict[str, int]:
    conn = sqlite3.connect(path)
    try:
        return {t: conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                for t in ("species", "forms", "moves", "move_tags", "learnsets",
                          "evolution_edges", "type_effectiveness", "config_entries")}
    finally:
        conn.close()


def test_build_db_is_repeatable(tmp_path):
    db = tmp_path / "roco.db"
    for _ in range(2):
        subprocess.run(
            [sys.executable, str(ROOT / "data_import" / "build_db.py"), "--db", str(db), "--force"],
            check=True, capture_output=True, text=True,
        )
        counts = _counts(db)
        assert counts["species"] == 461
        assert counts["moves"] == 491
        assert counts["learnsets"] > 20000
        # 官方系别表 114 条单系关系（type_restraint_official.yaml，E0）
        assert counts["type_effectiveness"] == 114
        assert counts["config_entries"] >= 40


def test_request_connection_can_close_on_another_thread(db_file, monkeypatch):
    """FastAPI 同步依赖的 finalizer 可能被调度到另一个线程执行。

    uvicorn 下真实复现过 ``sqlite3.ProgrammingError``：连接在请求线程创建，
    在 anyio 线程池的另一个线程里关闭。每个请求独享连接，关闭线程检查放开后
    仍然安全，这里固定该行为。
    """
    monkeypatch.setenv("ROCO_ARENA_DB", str(db_file))
    from roco_arena.app import get_conn

    gen = get_conn()
    conn = next(gen)
    assert conn.execute("SELECT 1").fetchone()[0] == 1

    errors: list[BaseException] = []

    def finish() -> None:
        try:
            next(gen)
        except StopIteration:
            pass
        except BaseException as exc:  # pragma: no cover - 失败时用于断言
            errors.append(exc)

    thread = threading.Thread(target=finish)
    thread.start()
    thread.join()
    assert not errors


def test_weight_ranges_imported(tmp_path):
    db = tmp_path / "roco.db"
    subprocess.run(
        [sys.executable, str(ROOT / "data_import" / "build_db.py"), "--db", str(db), "--force"],
        check=True, capture_output=True, text=True,
    )
    conn = sqlite3.connect(db)
    try:
        row = conn.execute(
            "SELECT weight_min, weight_max, height_min, height_max FROM forms WHERE species_id='NO.001'"
        ).fetchone()
        assert row is not None
        assert row[0] is not None and row[1] is not None
        assert row[0] < row[1]
    finally:
        conn.close()
