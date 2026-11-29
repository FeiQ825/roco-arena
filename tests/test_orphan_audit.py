"""孤儿数据流水线回归：引用图可达性 + 台账同步（不靠手工清单）。

门禁含义：
- audit_orphans.py 把「引用图」重算一遍，死代码集合必须与冻结基线一致（新增死代码=新版本引入未解释数据）。
- link_effect_kinds.py --check 保证 effect_kinds.yaml 与证据同步（改了表不重跑生成器 → 红灯）。
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
DEAD_BASELINE = {6, 7, 9, 13, 14, 17, 37, 45, 46, 49, 55, 56, 58, 60, 69, 73, 74, 75, 76, 86}
UNREACHABLE_CHAIN = {49, 69}


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, *args], cwd=ROOT,
                          capture_output=True, text=True, check=False)


def test_orphan_report_reproducible(tmp_path):
    out = tmp_path / "orphan_report.json"
    md = tmp_path / "orphan_report.md"
    proc = _run("data_import/audit_orphans.py", "--out", str(out), "--md", str(md))
    assert proc.returncode == 0, proc.stderr

    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["graph"] == {
        "skills": 2091, "buffs": 3770, "bases": 3434, "effects": 1395,
        "pets": 1315, "root_skills": rep["graph"]["root_skills"],
    }
    assert rep["summary"]["codes"] == 75
    assert rep["summary"]["codes_dead_payload"] == 20

    dead = {int(k) for k, v in rep["codes"].items() if v["classification"] == "dead_payload"}
    assert dead == DEAD_BASELINE, f"死代码集合变化: 新增 {dead - DEAD_BASELINE} 消失 {DEAD_BASELINE - dead}"
    chain = {int(k) for k, v in rep["codes"].items() if v.get("dead_type") == "unreachable_chain"}
    assert chain == UNREACHABLE_CHAIN
    for code, row in rep["codes"].items():
        if row["classification"] == "live":
            assert row["root_descs"], f"code {code} 标 live 却没根技能 desc"
        else:
            assert row["dead"] > 0
            assert not row["root_descs"]
    assert md.exists() and "孤儿数据报告" in md.read_text(encoding="utf-8")


def test_effect_kinds_ledger_matches_evidence(tmp_path):
    out = tmp_path / "orphan_report.json"
    assert _run("data_import/audit_orphans.py", "--out", str(out),
                "--md", str(tmp_path / "r.md")).returncode == 0
    proc = _run("data_import/link_effect_kinds.py", "--report", str(out), "--check")
    assert proc.returncode == 0, "effect_kinds.yaml 与证据不同步：重跑 link_effect_kinds.py\n" + proc.stdout


def test_effect_kinds_ledger_invariants():
    payload = yaml.safe_load((ROOT / "data/game/official/effect_kinds.yaml").read_text(encoding="utf-8"))
    codes = payload["codes"]
    assert len(codes) == 75
    seen = set()
    for row in codes:
        code = row["is_special"]
        seen.add(code)
        assert row["resolution"] in {"live_semantics", "dead_payload", "unreachable_chain"}
        if row["resolution"] == "live_semantics":
            assert row["root_skills"], code
            assert row.get("proposed_kind"), code
        else:
            assert not row.get("proposed_kind"), f"死代码 {code} 不应保留提案"
            assert row.get("evidence"), code
    assert len(seen) == 75, "aoe 快照 is_special 代码应为 75 个"
    assert DEAD_BASELINE <= seen
    assert 1 <= min(seen) and max(seen) <= 99

    kinds = {row["is_special"]: row.get("proposed_kind") for row in codes}
    assert kinds[10] == "energy_overflow_convert"          # 养分回收
    assert kinds[63] == "on_enter_energy_counter"          # 地脉/结晶水/散热
    assert kinds[65] == "revive_payload"                   # 不朽
    assert kinds[72] == "self_leave"                       # 叛逆
    assert kinds[85] == "skill_element_follow_weather"     # 天光


def test_player_gap_report_reproducible(tmp_path):
    """玩家口径缺口产物必须与当前表一致（改表不重跑 → 红灯）。"""
    proc = _run("data_import/audit_player_gaps.py", "--check")
    assert proc.returncode == 0, proc.stdout + proc.stderr

    rep = json.loads((ROOT / "data/game/official/player_gaps.json").read_text(encoding="utf-8"))
    s = rep["summary"]
    assert s["skills_complete"] + s["skill_gaps"] == s["skills"]
    assert s["features_complete"] + s["feature_gaps"] == s["features"]
    assert s["pets"] == 629 and s["skills"] == 608 and s["features"] == 251
    # 每个缺口都必须写清缺什么：未声明族(missing) 或 已声明但未完成(partial)
    for row in rep["skill_gaps"] + rep["feature_gaps"]:
        assert row["missing"] or row.get("partial") or row.get("runtime_partial"), row["id"]
    # 缺口族排名与明细一致
    ranked = {(r["layer"], r["order"]) for r in rep["family_ranking"]}
    listed = {("skill", int(f)) for r in rep["skill_gaps"] for f in r["missing"]} | \
             {("feature", int(f)) for r in rep["feature_gaps"] for f in r["missing"]}
    assert ranked == listed
