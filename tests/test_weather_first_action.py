"""order 39 得寸进尺（雨天双攻+100%）与 order 15 噼啪！（首次行动使用次数+1）。

证据：官方 desc（E0）+ 本地参数；
社区实现 NRC_AI（MIT，E3）对两者的原语标注与本实现一致（无能量部分 / 仅天气条件）。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine.state import Action


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, pid, iid, ability=None, speed=50):
    return CombatantState(
        instance_id=iid, species_id=pid, name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=500, atk=100, defense=100, spatk=100, spdef=100, speed=speed),
        hp=500, max_hp=500, energy=10,
        move_slots=[MoveSlot(data.moves["7020360"], 0),
                    MoveSlot(data.moves["7030440"], 1)],
    )


def _battle(data, a, b=None):
    b = b or _mk(data, "3002", "b")
    st = BattleState(battle_id="t", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_order39_rule(data):
    a = _mk(data, "3001", "a", "200213")
    _st, _eng = _battle(data, a)
    rule = bo.order39_weather_rule(data, a)
    assert rule and rule["payloads"] == ["20230920"]


def test_weather_buff_only_in_rain(data):
    """雨天→挂上双攻 buff；雨停→移除。"""
    a = _mk(data, "3001", "a", "200213")
    st, eng = _battle(data, a)
    assert not any(x.buff_id == "20230920" for x in a.active_buffs)

    st.field.weather = "rain"
    eng._apply_weather_buffs()
    assert any(x.buff_id == "20230920" for x in a.active_buffs)

    st.field.weather = None
    eng._apply_weather_buffs()
    assert not any(x.buff_id == "20230920" for x in a.active_buffs)


def test_first_action_bonus_once(data):
    """噼啪！：首次行动 use_count 额外 +1，第二次不再加。"""
    a = _mk(data, "3001", "a", "200162")
    st, eng = _battle(data, a)
    assert a.ability_state.get("first_action_bonus") is True

    eng.step(Action("move", move_slot=0), Action("gather"))
    assert a.move_slots[0].use_count == 2
    assert not a.ability_state.get("first_action_bonus")

    eng.step(Action("move", move_slot=1), Action("gather"))
    assert a.move_slots[1].use_count == 1
