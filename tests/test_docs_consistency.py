"""文档 ↔ 审计产物 一致性门禁（单一事实源）。

只校验新文档集中的关键数字；不要求每份文档都抄数字。
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"


def _summary() -> dict:
    return json.loads((ROOT / "data/game/official/player_gaps.json")
                      .read_text(encoding="utf-8"))["summary"]


def _full() -> dict:
    return json.loads((ROOT / "data/full_coverage.json")
                      .read_text(encoding="utf-8"))["summary"]


def _text(name: str) -> str:
    return (DOCS / name).read_text(encoding="utf-8")


def test_readme_uses_current_player_numbers():
    s = _summary()
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert str(s["pets"]) in text
    assert f"{s['skills_complete']}/{s['skills']}" in text.replace(" ", "")
    assert f"{s['features_complete']}/{s['features']}" in text.replace(" ", "")


def test_readme_uses_current_full_numbers():
    f = _full()
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"ok {f['skill_marks'].get('ok', 0)} / partial {f['skill_marks'].get('partial', 0)}" in text
    assert f"ok {f['feature_marks'].get('ok', 0)} / partial {f['feature_marks'].get('partial', 0)}" in text


def test_fact_source_matches_products():
    s = _summary()
    f = _full()
    text = _text("事实源.md")
    assert str(s["pets"]) in text
    assert f"| {s['skills_complete']} | {s['skills']} |" in text
    assert f"| {s['features_complete']} | {s['features']} |" in text
    assert f"| {f['skill_marks'].get('ok')} | {f['skill_marks'].get('partial')} |" in text
    assert str(s["declared_families"]) in text


def test_goal_matches_products():
    s = _summary()
    text = _text("目标.md")
    assert str(s["pets"]) in text
    assert f"{s['skills_complete']} 技能" in text or f"{s['skills']} 技能" in text
    assert f"{s['features_complete']} 特性" in text


def test_snapshot_matches_products():
    s = _summary()
    text = _text("状态快照.md")
    assert f"| {s['skills_complete']} | {s['skills']} |" in text
    assert f"| {s['features_complete']} | {s['features']} |" in text
    assert str(s["declared_families"]) in text


def test_runbook_has_audit_commands():
    text = _text("运行与验收.md")
    assert "audit_player_gaps.py" in text
    assert "audit_full_coverage.py" in text
    assert "audit_all.py --check" in text


def test_docs_index_points_to_core_docs():
    text = _text("README.md")
    for name in ("事实源.md", "数据与解码.md", "引擎与机制.md",
                 "PVP规则.md", "协议与面板.md", "运行与验收.md",
                 "目标.md", "交接.md", "未解事项.md"):
        assert name in text
