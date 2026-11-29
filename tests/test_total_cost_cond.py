"""order 72 总技能能耗条件（保守派）。

官方 desc（E0）：保守派 200094「总技能能耗小于 4 时，自己获得双防 +80%」。
参数 [阈值],[0],[payload],[0],[flag]：params[0]=4，payload 20010052（物防/魔防，官方已展开）。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo

CHEAP = ["7020630", "7150180"]          # 魔法增效 0 / 鸣叫 0
EXPENSIVE = ["7030440", "7020390"]      # 棘突 3 / 扫尾 ?


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, ability, moves):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=500, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=500, max_hp=500, energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def _battle(data, pet):
    st = BattleState(battle_id="t72", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [pet], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B",
                                     [_mk(data, "b", None, ["7020360"])], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_rule_parsed(data):
    a = _mk(data, "a", "200094", CHEAP)
    _st, _eng = _battle(data, a)
    rule = bo.order72_total_cost_rule(data, a)
    assert rule and rule["threshold"] == 4 and rule["payloads"] == ["20010052"]


def test_buff_applied_when_total_cost_low(data):
    a = _mk(data, "a", "200094", CHEAP)
    st, eng = _battle(data, a)
    assert any(e.get("kind") == "order72_buff" for e in st.events)
    assert any(x.buff_id == "20010052" for x in a.active_buffs)


def test_not_applied_when_total_cost_high(data):
    a = _mk(data, "a", "200094", EXPENSIVE)
    st, eng = _battle(data, a)
    total = sum(data.moves[m].energy_cost for m in EXPENSIVE)
    assert total >= 4
    assert not any(e.get("kind") == "order72_buff" for e in st.events)
