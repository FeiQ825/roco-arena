"""order 34 回复/能量改写：盗魂铃（回能 -4）/ 伪造账单（治疗反转）。

官方 desc（E0）：
- 盗魂铃 200322「在场时自己回复的能量 -4」
- 伪造账单 7180350「若敌方本回合回复生命，改为失去 2 倍（含溢出的回复量）」
参数 [模式],[数值],[flag]：模式 0 = 回能惩罚，模式 1 = 治疗反转（-30000 → 净 -200%）。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine import buffs as bm


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, ability=None, hp=500, energy=0):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=hp, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=hp, max_hp=hp, energy=energy,
        move_slots=[MoveSlot(data.moves["7020360"], 0)],
    )


def _battle(data, a, b):
    st = BattleState(battle_id="t34", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def _apply(data, target, buff_id):
    bdef = data.buffs[buff_id]
    base = data.buff_bases[str(bdef["buff_base_ids"][0])]
    bm.apply_buff(target, bdef, base, stacks=1, source_uid="src")


def test_dao_hun_ling_energy_penalty(data):
    """盗魂铃：回 5 能量实际只回 1。"""
    a = _mk(data, "a", "200322")
    _battle(data, a, _mk(data, "b"))
    assert a.ability_state.get("energy_penalty") == 4
    a.gain_energy(5)
    assert a.energy == 1


def test_energy_penalty_floors_at_zero(data):
    """回 3 能量、惩罚 4 → 不回也不能为负。"""
    a = _mk(data, "a", "200322")
    _battle(data, a, _mk(data, "b"))
    a.energy = 0
    a.gain_energy(3)
    assert a.energy == 0


def test_wei_zao_zhang_dan_reverses_heal(data):
    """伪造账单：heal(100) 变成失去 200。"""
    a = _mk(data, "a")
    b = _mk(data, "b")
    _battle(data, a, b)
    _apply(data, b, "20340030")
    assert b.ability_state.get("heal_reverse_bp") == -30000
    b.hp = 300
    healed = b.heal(100)
    assert healed == 0 and b.hp == 100


def test_reverse_counts_overflow(data):
    """含溢出：满血时被反转，也要失去 2 倍。"""
    a = _mk(data, "a")
    b = _mk(data, "b")
    _battle(data, a, b)
    _apply(data, b, "20340030")
    assert b.hp == b.max_hp
    b.heal(100)
    assert b.hp == b.max_hp - 200


def test_reverse_expires_at_turn_end(data):
    a = _mk(data, "a")
    b = _mk(data, "b")
    _st, eng = _battle(data, a, b)
    _apply(data, b, "20340030")
    eng._turn_end()
    assert b.ability_state.get("heal_reverse_bp") is None
    b.hp = 300
    assert b.heal(100) == 100 and b.hp == 400


def test_rule_parse(data):
    base = data.buff_bases["2034003"]
    assert bo.order34_rule(base) == {"mode": 1, "value": -30000}
    base0 = data.buff_bases["2034011"]
    assert bo.order34_rule(base0) == {"mode": 0, "value": -4}
