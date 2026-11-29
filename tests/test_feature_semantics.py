"""特性语义台账门禁：PVP 可达特性不允许有未覆盖缺口。"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "data" / "game" / "official" / "feature_semantics.json"


def _doc() -> dict:
    return json.loads(DOC.read_text(encoding="utf-8"))


def test_no_reachable_feature_gaps():
    doc = _doc()
    assert doc["summary"]["reachable_missing"] == 0, doc["reachable_missing"]
    assert doc["summary"]["reachable"] >= 260


def test_semantic_fields_present_and_verified_floor():
    """台账必须有语义分级字段（不是仅 order 存在性），且已验证数不回落。"""
    doc = _doc()
    valid = {"verified", "family_verified", "numeric_verified",
             "order_only", "narrative", "missing"}
    for fid, row in doc["features"].items():
        assert row.get("semantic") in valid, (fid, row.get("semantic"))
        assert "dedicated_handler" in row and "tested" in row, fid
        assert "order_entries" in row, fid
    s = doc["summary"]
    assert s["reachable_verified"] >= 120
    assert (s["reachable_verified"] + s["reachable_family_verified"]
            + s["reachable_numeric_verified"]) >= 200
    assert (s["reachable_verified"] + s["reachable_family_verified"]
            + s["reachable_numeric_verified"] + s["reachable_order_only"]
            + s["reachable_narrative"] + s["reachable_missing"]
            == s["reachable"])


def test_reachable_features_have_effect_chain():
    doc = _doc()
    for fid, row in doc["features"].items():
        if not row["reachable"]:
            continue
        if row["status"] == "narrative":
            continue
        assert row["effects"], fid
        for eff in row["effects"]:
            assert eff.get("kind") in ("buff", "effect"), (fid, eff)
            if eff["kind"] == "effect":
                assert eff.get("order") is not None, (fid, eff)
            else:
                # 空列表 = 无 BUFFBASE 的标记 buff（如 23000032 圣龙守护标记），
                # 不产生行为，允许存在。
                assert eff.get("orders") is not None, (fid, eff)


def test_numeric_checks_all_resolved():
    """可达特性的 desc 数值必须逐条有结论（direct/layered/sign/behavior/…）。"""
    doc = _doc()
    valid = {"direct", "layered", "sign", "mixed", "behavior", "unit_mismatch",
             "complement", "data_conflict", "none", "unreachable_text"}
    for fid, row in doc["features"].items():
        st = row["numeric_check"]["status"]
        assert st in valid, (fid, st)
        if row["reachable"]:
            assert st != "unresolved", (fid, row["numeric_check"])
    assert doc["features"]["200271"]["numeric_check"]["status"] == "data_conflict"
    assert doc["features"]["200271"]["numeric_check"].get("note")
    assert doc["features"]["200271"]["numeric_check"]["status"] == "data_conflict"
    assert doc["features"]["200271"]["numeric_check"].get("note")


def test_full_table_runtime_smoke():
    """全表 597 特性运行时冒烟：无异常、无未解析事件。"""
    doc = json.loads((ROOT / "data" / "game" / "official" / "feature_smoke.json")
                     .read_text(encoding="utf-8"))
    s = doc["summary"]
    assert s["features"] == 597
    assert s["exceptions"] == 0, doc.get("exceptions")
    assert s["failed"] == 0, [k for k, v in doc["features"].items()
                              if not v.get("ok")][:20]
    assert s["unresolved_top"] == []


def test_unreachable_have_reason():
    """不可达特性必须逐条归因（不是笼统「非玩家段」）。"""
    doc = _doc()
    total = 0
    for fid, row in doc["features"].items():
        if row["reachable"]:
            assert row.get("unreachable_reason") is None, fid
            continue
        reason = row.get("unreachable_reason")
        assert reason and reason != "unclassified", (fid, reason)
        total += 1
    assert total == doc["summary"]["unreachable"]
    assert sum(doc["summary"]["unreachable_reasons"].values()) == total
