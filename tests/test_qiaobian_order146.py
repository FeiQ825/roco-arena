"""巧变 order146 + 魔术帽 200272 光环回归（E0 desc）。

魔术帽：在场时，场上双方携带的技能获得巧变：同系别技能。
数据链：200272 → order92 光环（side_code=3）→ order64 2064114x →
order146 21460020.. → 使用同系技能后随机变为同系其他技能。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from roco_arena.engine import (
    BattleEngine, BattleState, CombatantState, EngineData, FieldState,
    MoveSlot, SideState, StatBlock,
)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine.state import Action


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _pet(data, uid, ability, move_id):
    return CombatantState(
        instance_id=uid, species_id="3001", name=uid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=1000, atk=100, defense=100,
                             spatk=100, spdef=100, speed=200),
        hp=1000, max_hp=1000, energy=10, max_energy=10,
        move_slots=[MoveSlot(data.moves[move_id], 0)],
    )


def _battle(data, a, b):
    st = BattleState(battle_id="q146", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "攻", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "守", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=7)
    eng.battle_start()
    return st, eng


def test_magic_hat_aura_applies_to_both_sides_and_enables_qiaobian(data):
    a = _pet(data, "a", "200272", "7020360")   # 抓挠（普通）
    b = _pet(data, "b", "none", "7020360")
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))

    # side_code=3 → 双方都获得 order64 巧变光环
    assert any(x.buff_id.startswith("206411") for x in a.active_buffs)
    assert any(x.buff_id.startswith("206411") for x in b.active_buffs)
    # 普通系技能使用后，槽位变为随机普通系巧变技能（不是原技能）
    q = [e for e in st.events if e["kind"] == "qiaobian"]
    assert q and q[0]["from"] == "7020360" and q[0]["pool_id"] == 2
    new = a.move_slots[0].move
    assert new.skill_id != "7020360" and new.element == "普通"


def test_order146_buff_spec_matches_element_and_kind(data):
    a = _pet(data, "a", "none", "7020360")
    bd = data.buffs["21460200"]       # [4],[1] 火系攻击技能
    base = data.buff_bases[str(bd["buff_base_ids"][0])]
    from roco_arena.engine import buffs as bufmod
    bufmod.apply_buff(a, bd, base, stacks=1, source_uid="test")
    fire_attack = data.moves["7040170"]   # 火苗 物攻
    fire_status = data.moves["7000333"]   # 烧热 火系状态
    spec = bo.qiaobian_order146_spec(data, a, fire_attack)
    assert spec and spec["pool_id"] == 4 and spec["kind_code"] == 1
    assert bo.qiaobian_order146_spec(data, a, fire_status) is None


def test_qiming_turns_bug_skill_into_chirp_and_boosts_power(data):
    """齐鸣 280034：虫系技能巧变：虫鸣；携带虫鸣威力 +20（15→35）。"""
    a = _pet(data, "a", "280034", "7130100")   # 啃咬（虫）
    b = _pet(data, "b", "none", "7020360")
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    q = [e for e in st.events if e["kind"] == "qiaobian"]
    assert q and q[0]["from"] == "7130100" and q[0]["to"] == "7130160"
    assert a.move_slots[0].move.name_zh == "虫鸣"

    eng.step(Action("move", move_slot=0), Action("gather"))
    dmg = [e for e in st.events if e["kind"] == "damage_dealt"][-1]
    assert dmg["power"] == pytest.approx(35.0)   # 15 + 齐鸣 20


def test_huandie_200287_multi_base_power_and_qiaobian(data):
    """换碟 200287：同一 buff 的多个 order64 base 都要生效（威力+20 与巧变）。"""
    a = CombatantState(
        instance_id="a", species_id="3730", name="音碟吼", level=60,
        elements=["机械"], ability_id="200287",
        base_stats=StatBlock(hp=1000, atk=100, defense=100,
                             spatk=100, spdef=100, speed=200),
        hp=1000, max_hp=1000, energy=10, max_energy=10,
        move_slots=[MoveSlot(data.moves["7070130"], 0),
                    MoveSlot(data.moves["7070330"], 1)],
    )
    b = _pet(data, "b", "none", "7020360")
    st, eng = _battle(data, a, b)
    assert bo.skill_power_add(data, a, data.moves["7070130"]) == 20
    assert bo.skill_power_add(data, a, data.moves["7070330"]) == 20
    eng.step(Action("move", move_slot=0), Action("gather"))
    q = [e for e in st.events if e["kind"] == "qiaobian"]
    assert q and q[0]["from"] == "7070130" and q[0]["pool_id"] == 18
    assert a.move_slots[0].move.element == "机械"
