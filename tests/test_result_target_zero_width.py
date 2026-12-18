"""0x188 result_target_type 回填：仅过滤零宽/空白噪声，不跨越语义改动。"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _skill(sid: str) -> dict:
    doc = json.loads((ROOT / "data" / "game" / "official" / "skills.json")
                     .read_text(encoding="utf-8"))
    return next(s for s in doc["skills"] if s["skill_id"] == sid)


def test_zero_width_desc_difference_still_backfills_target():
    raw = json.loads((ROOT / "data" / "raw" / "current_version" / "SKILL_CONF.json")
                     .read_text(encoding="utf-8"))["RocoDataRows"]
    old = json.loads((ROOT / "data" / "raw" / "aoe" / "BinData" / "SKILL_CONF.json")
                     .read_text(encoding="utf-8"))["RocoDataRows"]
    # 同频 7021220 / 焚尽 7040680：当前版与 aoe 描述只差零宽字符/空白。
    assert raw["7021220"]["desc"] != old["7021220"]["desc"]
    assert all(e.get("target") == 1 for e in _skill("7021220")["effects"])
    assert raw["7040680"]["desc"] != old["7040680"]["desc"]
    assert [e.get("target") for e in _skill("7040680")["effects"]] == [1, 1]


def test_numeric_change_with_same_target_words_still_backfills():
    raw = json.loads((ROOT / "data" / "raw" / "current_version" / "SKILL_CONF.json")
                     .read_text(encoding="utf-8"))["RocoDataRows"]
    old = json.loads((ROOT / "data" / "raw" / "aoe" / "BinData" / "SKILL_CONF.json")
                     .read_text(encoding="utf-8"))["RocoDataRows"]
    # 示弱 7160170：150 → 130 仅数值变化，目标词仍为「自己」，官方 target=1 可回填。
    assert raw["7160170"]["desc"] != old["7160170"]["desc"]
    assert [e.get("target") for e in _skill("7160170")["effects"]] == [1, 1]
    # 孢子 7030260：1 层→3 层，目标词仍为「敌方」。
    assert [e.get("target") for e in _skill("7030260")["effects"]] == [2]


def test_target_word_change_is_not_backfilled():
    raw = json.loads((ROOT / "data" / "raw" / "current_version" / "SKILL_CONF.json")
                     .read_text(encoding="utf-8"))["RocoDataRows"]
    old = json.loads((ROOT / "data" / "raw" / "aoe" / "BinData" / "SKILL_CONF.json")
                     .read_text(encoding="utf-8"))["RocoDataRows"]
    # 微型斥候 7070280：旧文案带「自己」，当前文案删掉；目标语义词集合变化，
    # 保守不回填旧 result_target_type（由运行时启发式处理）。
    assert raw["7070280"]["desc"] != old["7070280"]["desc"]
    assert all(e.get("target") is None for e in _skill("7070280")["effects"])
