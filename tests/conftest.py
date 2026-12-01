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
    # 回放端点默认写 data/replays：测试改到临时目录，避免污染仓库运行时目录。
    from roco_arena.pvp import replay as replay_mod
    monkeypatch.setattr(replay_mod, "REPLAY_DIR", db_file.parent / "replays")
    from fastapi.testclient import TestClient
    from roco_arena.app import app
    with TestClient(app) as c:
        yield c


# ---- 会话级门禁：被引擎吞掉的 Python 异常必须让测试变红 ----
# effects.py 的 resolve 会把单条 effect 的异常转成 effect_failed 事件后继续执行
# （"数据驱动，失败要可见但不致命"）。但 NameError / AttributeError 这类是代码缺陷，
# 不是"效果未支持"：应对！链的 ref 未定义曾让 16 个变体静默失效，全套测试照样绿。
# 这里只计数不改行为；会话结束时若有命中，打印明细并让 pytest 以非零退出。
_PY_EXC = {"NameError", "UnboundLocalError", "AttributeError", "TypeError", "KeyError",
           "IndexError", "ZeroDivisionError", "RecursionError", "ImportError"}
_SWALLOWED: list[tuple[str, str, str]] = []


def pytest_configure(config):
    from roco_arena.engine.effects import EffectContext

    orig_init = EffectContext.__init__

    def init(self, *a, **k):
        orig_init(self, *a, **k)
        inner = self.log

        def log(event, *aa, **kk):
            if isinstance(event, dict) and event.get("kind") == "effect_failed":
                err = str(event.get("error") or "")
                if err.split(":")[0] in _PY_EXC:
                    _SWALLOWED.append((
                        os.environ.get("PYTEST_CURRENT_TEST", "?").split(" (")[0],
                        str(event.get("effect_id") or event.get("effect") or ""),
                        err[:120]))
            return inner(event, *aa, **kk)

        self.log = log

    EffectContext.__init__ = init


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    if not _SWALLOWED:
        return
    terminalreporter.write_sep(
        "-", f"FAIL: {len(_SWALLOWED)} 个 effect_failed 事件是 Python 异常（引擎代码缺陷被吞）")
    seen: set[tuple[str, str, str]] = set()
    for test, effect_id, err in _SWALLOWED:
        if (test, effect_id, err) not in seen:
            seen.add((test, effect_id, err))
            terminalreporter.write_line(f"  {test}  effect={effect_id}  {err}")
    session = getattr(terminalreporter, "_session", None)
    if session is not None and session.exitstatus == 0:
        session.exitstatus = 1
