"""生产路径 species 键空间对齐（P0 回归）。

背景：species 表 id 来自 NRC（`NO.037`），PETBASE 键是官方 pet id（`3316`）。
`_combatant_from_member` 必须经过 species_petbase_map 才能让
特性/本系强化/consume_role_hp 在**生产对局**里生效。
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from roco_arena.engine import EngineData

ROOT = Path(__file__).resolve().parents[1]
MAP_PATH = ROOT / "data" / "game" / "official" / "species_petbase_map.json"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def test_map_is_generated_and_covers_most(data):
    payload = json.loads(MAP_PATH.read_text(encoding="utf-8"))
    counts = payload["counts"]
    assert counts["spirits"] == 461
    assert counts["mapped"] >= 455, counts
    assert counts["unmapped"] <= 6
    # 关键样本：NO.037 燕尾獭 → 官方 petbase + 保守派特性
    row = payload["mapping"]["NO.037"]
    assert row["petbase_id"] in data.petbase
    assert row["feature_id"] in data.features


def test_map_feature_is_valid(data):
    """NRC ability 名映射出的特性必须存在；允许与 petbase 默认特性不同
    （NRC 记录的是该形态可用的另一个特性，生产按 NRC 的来）。"""
    payload = json.loads(MAP_PATH.read_text(encoding="utf-8"))
    bad = []
    mismatch = 0
    for sid, row in payload["mapping"].items():
        pb = data.petbase.get(str(row["petbase_id"])) or {}
        fid = str(row.get("feature_id") or "")
        if not fid or fid not in data.features:
            bad.append((sid, "feature", fid))
        elif pb.get("pet_feature") and str(pb["pet_feature"]) != fid:
            mismatch += 1
    assert not bad, bad[:10]
    # 少数形态 NRC 特性 ≠ petbase 默认（如精英形态），只记录比例
    assert mismatch < 60, mismatch


def test_move_variant_resolved_from_species_pool(db_file, data):
    """重名技能按 PetSkillIndex 变体解析：「防御」=7020780，不是全局首条 7000320。"""
    from roco_arena.services import BattleService
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    try:
        svc = BattleService(conn)
        # NO.317 星尘虫：池内「防御」是 7020780（能耗 1）
        c = svc._combatant_from_member(
            {"species_id": "NO.317", "moves": ["mv0042"], "level": 60}, data)
        # 直接携带官方 id 也必须命中
        c2 = svc._combatant_from_member(
            {"species_id": "NO.317", "moves": ["7020780"], "level": 60}, data)
    finally:
        conn.close()
    assert c.move_slots[0].move.skill_id == "7020780"
    assert c2.move_slots[0].move.skill_id == "7020780"


def test_combatant_applies_pvp_nature(db_file, data):
    """PVP 性格：正向 +20%，负向 -10%（NATURE_CONF，E0）。"""
    from roco_arena.services import BattleService
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    try:
        svc = BattleService(conn)
        move_id = conn.execute("SELECT move_id FROM learnsets LIMIT 1").fetchone()[0]
        m = {"species_id": "NO.037", "moves": [move_id], "level": 60,
             "nature": "胆小"}
        c = svc._combatant_from_member(m, data)
    finally:
        conn.close()
    # NO.037 燕尾獭官方面板 speed 80 / atk 95（胆小：速度↑ 物攻↓）
    assert c.base_stats.speed == round(80 * 1.20)
    assert c.base_stats.atk == round(95 * 0.90)


def test_combatant_uses_official_panel(db_file, data):
    """生产构造走 PETBASE 种族值 + 官方面板公式（effort HP100/其余50）。"""
    from roco_arena.engine.panel import panel_from_petbase
    from roco_arena.services import BattleService
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    try:
        svc = BattleService(conn)
        move_id = conn.execute("SELECT move_id FROM learnsets LIMIT 1").fetchone()[0]
        c = svc._combatant_from_member(
            {"species_id": "NO.037", "moves": [move_id], "level": 60}, data)
    finally:
        conn.close()
    exp = panel_from_petbase(
        data.petbase["3316"], 60, {},
        {"hp": 100, "attack": 50, "defense": 50,
         "special_attack": 50, "special_defense": 50, "speed": 50})
    assert (c.base_stats.hp, c.base_stats.atk, c.base_stats.defense,
            c.base_stats.spatk, c.base_stats.spdef, c.base_stats.speed) == (
        exp["hp"], exp["attack"], exp["defense"],
        exp["special_attack"], exp["special_defense"], exp["speed"])


def test_generated_team_is_player_legal(db_file, data):
    """自动队：合法形态 + 官方池技能 + 默认特性 + 官方进化链不重复。"""
    from roco_arena.services import BattleService, TeamService
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    try:
        ts = TeamService(conn, data)
        team = ts.generate(20261105, 6)
        svc = BattleService(conn, data)
        evo = ts._evolution_chain_map()
        chains = []
        for m in team["members"]:
            c = svc._combatant_from_member(m, data)
            pb = c.species_id
            row = data.petbase[pb]
            assert int(row.get("legal_petbase") or 0) == 1
            assert str(c.ability_id) == str(row.get("pet_feature"))
            pool = set((data.pet_skill_pools or {}).get(pb) or [])
            assert c.move_slots and all(s.move.skill_id in pool for s in c.move_slots)
            chains.append(evo.get(pb) or pb)
    finally:
        conn.close()
    assert len(set(chains)) == 6
    # 蹦蹦种子/草/花（3299/3302/3305）官方同链
    assert evo.get("3299") == evo.get("3305")


def test_combatant_uses_mapped_petbase(db_file, data):
    """BattleService 构造的战斗精灵：species_id 是官方 petbase、特性已解析。"""
    from roco_arena.services import BattleService
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    try:
        svc = BattleService(conn)
        move_id = conn.execute("SELECT move_id FROM learnsets LIMIT 1").fetchone()[0]
        m = {"species_id": "NO.037", "moves": [move_id, move_id], "level": 60}
        c = svc._combatant_from_member(m, data)
    finally:
        conn.close()
    mapped = data.species_petbase_map["NO.037"]
    assert c.species_id == mapped["petbase_id"]
    assert c.ability_id == mapped["feature_id"]
    pb = data.petbase[c.species_id]
    assert c.max_energy == int(pb.get("max_energy") or 10)
    assert c.consume_role_hp == int(pb.get("consume_role_hp") or 1)
    assert c.elements, "应使用官方 pet_elements（中文系别）"


def test_official_nature_id_maps_to_official_direction(db_file, data):
    """协议 nature=11（NATURE_CONF 聪明）：魔攻↑，物攻↓。"""
    from roco_arena.services import BattleService
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    try:
        svc = BattleService(conn)
        move_id = conn.execute("SELECT move_id FROM learnsets LIMIT 1").fetchone()[0]
        c = svc._combatant_from_member(
            {"species_id": "NO.037", "moves": [move_id], "level": 60,
             "nature": 11}, data)
    finally:
        conn.close()
    assert c.nature == "聪明"
    assert c.base_stats.spatk == round(95 * 1.20)
    assert c.base_stats.atk == round(95 * 0.90)


def test_protocol_panel_is_not_natured_twice(db_file, data):
    """协议 base_value 已含性格；有 panel 时不再 apply_nature。"""
    from roco_arena.services import BattleService
    panel = {"hp": 323, "attack": 74, "special_attack": 176,
             "defense": 113, "special_defense": 182, "speed": 104}
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    try:
        svc = BattleService(conn)
        c = svc._combatant_from_member(
            {"species_id": "NO.037", "moves": ["7020360"], "level": 60,
             "nature": 11, "panel": panel}, data)
    finally:
        conn.close()
    assert (c.base_stats.hp, c.base_stats.atk, c.base_stats.spatk,
            c.base_stats.defense, c.base_stats.spdef, c.base_stats.speed) == (
        323, 74, 176, 113, 182, 104)


def test_generated_team_has_talent_values(db_file, data):
    from roco_arena.engine.panel import panel_from_petbase
    from roco_arena.services import BattleService, TeamService
    from roco_arena.core.stats import apply_nature, resolve_nature_name
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    try:
        ts = TeamService(conn, data)
        team = ts.generate(20261105, 6)
        svc = BattleService(conn, data)
        m = team["members"][0]
        c = svc._combatant_from_member(m, data)
    finally:
        conn.close()
    assert isinstance(m.get("talent"), dict) and m["talent"]
    pb = data.petbase[c.species_id]
    raw = panel_from_petbase(pb, c.level, m["talent"], svc.PVP_EFFORT)
    exp = apply_nature({"hp": raw["hp"], "atk": raw["attack"],
                        "defense": raw["defense"], "spatk": raw["special_attack"],
                        "spdef": raw["special_defense"], "speed": raw["speed"]},
                       resolve_nature_name(m["nature"]), pvp=True)
    assert c.base_stats.hp == round(exp["hp"])
    assert c.base_stats.spatk == round(exp["spatk"])
