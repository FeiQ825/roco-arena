"""自动化流水线回归：一条命令跑全部审计，产物必须幂等。

覆盖：
- audit_all.py --fast --check：快线产物与表一致（2s）
- extract_desc_tables.py --check：模式驱动抽取（传动/巧变）幂等
- 状态快照包含关键章节
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, *args], cwd=ROOT,
                          capture_output=True, text=True, check=False)


def test_audit_all_fast_check():
    proc = _run("data_import/audit_all.py", "--fast", "--check")
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_desc_extractor_check():
    proc = _run("data_import/extract_desc_tables.py", "--check")
    assert proc.returncode == 0, proc.stdout


def test_status_snapshot_sections():
    text = (ROOT / "docs" / "状态快照.md").read_text(encoding="utf-8")
    for section in ("玩家口径覆盖", "Buff 族", "引用图 / 孤儿数据", "缺口族 Top 10", "门禁"):
        assert section in text, section
    # 快照里的技能数与 player_gaps 一致
    import json
    gaps = json.loads((ROOT / "data/game/official/player_gaps.json").read_text(encoding="utf-8"))
    assert str(gaps["summary"]["skills_complete"]) in text
