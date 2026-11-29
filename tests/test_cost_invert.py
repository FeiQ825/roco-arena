"""order 79 能耗增减反转（对流）。

官方 desc（E0）：对流 200113「自己的能耗增加变为能耗降低；能耗降低变为能耗增加」。
实现：基础能耗不变，所有修正项 delta 整体取反。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo

COST3 = "7030440"      # 棘突 基础能耗 3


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
    st = BattleState(battle_id="t79", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [pet], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [_mk(data, "3002", "b")], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return eng


def test_invert_flag(data):
    a = _mk(data, "3382", "a", "200113")
    _engine(data, a)
    assert bo.order79_invert(data, a) is True


def test_cost_discount_becomes_increase(data):
    """-2 能耗在対流下变 +2：基础 3 → 5（普通是 1）。"""
    a = _mk(data, "3382", "a", "200113")
    eng = _engine(data, a)
    a.ability_state["charge_cost_down"] = 2
    assert eng._energy_cost(a, data.moves[COST3]) == 5

    plain = _mk(data, "3001", "p")
    eng2 = _engine(data, plain)
    plain.ability_state["charge_cost_down"] = 2
    assert eng2._energy_cost(plain, data.moves[COST3]) == 1


def test_base_cost_untouched(data):
    """没有修正项时，能耗就是基础值（反转不改变基础）。"""
    a = _mk(data, "3382", "a", "200113")
    eng = _engine(data, a)
    assert eng._energy_cost(a, data.moves[COST3]) == 3
