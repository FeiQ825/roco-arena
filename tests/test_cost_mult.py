"""order 141 倾轧：携带技能受能耗变化效果影响翻倍（desc E0）。"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo

COST3 = "7030440"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, pid, iid, ability=None):
    return CombatantState(
        instance_id=iid, species_id=pid, name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=500, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=500, max_hp=500, energy=10,
        move_slots=[MoveSlot(data.moves[COST3], 0)],
    )


def _engine(data, pet):
    st = BattleState(battle_id="t141", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [pet], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [_mk(data, "3002", "b")], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return eng


def test_mult_is_two(data):
    a = _mk(data, "3001", "a", "200112")
    _engine(data, a)
    assert bo.order141_cost_mult(data, a) == 2


def test_discount_doubled(data):
    """-2 能耗在倾轧下变 -4：基础 3 → 0（普通 1）。"""
    a = _mk(data, "3001", "a", "200112")
    eng = _engine(data, a)
    a.ability_state["charge_cost_down"] = 2
    assert eng._energy_cost(a, data.moves[COST3]) == 0


def test_without_ability_normal(data):
    a = _mk(data, "3001", "a")
    eng = _engine(data, a)
    a.ability_state["charge_cost_down"] = 2
    assert eng._energy_cost(a, data.moves[COST3]) == 1
