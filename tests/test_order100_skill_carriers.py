"""order 100 mode 3 技能载体：过充电 7110470 / 离岸流 7050550。

- 过充电：聚能至少 1 次后本技能威力永久 +30
  23110480(order100 [21],mode3,payload 23110471) → order40 23110490 →
  23110470(order64 [7],[7110470],[1],[1],[30])。
- 离岸流：使用至少 2 次水系技能后本技能能耗永久 -3
  23105520(order100 [5],mode3,payload 23105510 max2) → order40 23105530 →
  23105500(order64 [7],[7050550],[2],[1],[-3])。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, EngineData, FieldState,
                               SideState)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine import buffs as bm
from roco_arena.engine.state import Action
from tests.helpers import make_pet, make_battle


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def test_overcharge_7110470_gather_grants_power_30(data):
    a = make_pet(data, "3001", "a", ["7110470"], hp=5000)
    b = make_pet(data, "3002", "b", ["7020360"], hp=5000)
    st, eng = make_battle(data, a, b)
    assert bm.get_buff(a, "23110480") is not None      # 技能载体
    assert bm.get_buff(a, "23110471") is None          # 尚未聚能
    eng.step(Action("gather"), Action("gather"))
    cnt = bm.get_buff(a, "23110471")
    assert cnt is not None and cnt.stacks == 1
    assert bm.get_buff(a, "23110470") is not None      # 威力 +30 buff
    assert bo.skill_power_add(data, a, data.moves["7110470"]) == 30


def test_offshore_current_7050550_two_water_uses_reduce_cost_3(data):
    a = make_pet(data, "3001", "a", ["7050550"], hp=5000)
    b = make_pet(data, "3002", "b", ["7020360"], hp=5000)
    st, eng = make_battle(data, a, b)
    assert bm.get_buff(a, "23105520") is not None
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    assert bm.get_buff(a, "23105510").stacks == 1
    assert bm.get_buff(a, "23105500") is None
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    assert bm.get_buff(a, "23105510").stacks == 2
    assert bm.get_buff(a, "23105500") is not None
    # 7050550 基础能耗 5 → 5-3=2
    slot = a.move_slots[0]
    assert bo.skill_cost_add(data, a, slot.move) <= -3 or \
        eng._energy_cost(a, slot.move, slot) == 2


def test_overcharge_entering_after_gather_applies_counter_immediately(data):
    a = make_pet(data, "3001", "a", ["7110470"], hp=5000)
    b = make_pet(data, "3002", "b", ["7020360"], hp=5000)
    st = BattleState(battle_id="t100", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    st.sides["player"].gathers = 2        # 入场前已聚能
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    assert bm.get_buff(a, "23110471") is not None
    assert bm.get_buff(a, "23110470") is not None
