"""order 43 先手连击族（咔咔冲刺）。

官方 desc（E0）：咔咔冲刺 200125「若先于敌方行动，行动后获得连击数 +1」。
参数 `[0],[0],[0],[payload],…`：payload 20450052 → base order 45 params[0]=1。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine.state import Action

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, speed=50, ability="200125"):
    return CombatantState(
        instance_id=iid, species_id="3175", name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=600, atk=100, defense=100, spatk=100, spdef=100, speed=speed),
        hp=600, max_hp=600, energy=10,
        move_slots=[MoveSlot(data.moves["7020360"], 0)],
    )


def _battle(data, a_speed, b_speed, ability="200125"):
    a = _mk(data, "a", a_speed, ability)
    b = _mk(data, "b", b_speed, None)
    st = BattleState(battle_id="t43", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return a, st, eng


def test_payload_declared_by_family(data):
    a, st, eng = _battle(data, 200, 10)
    assert bo.order43_first_strike_payloads(data, a) == ["20450052"]


def test_combo_applied_when_acting_first(data):
    """先手行动 → 连击 payload 落到身上，下一击连击 +1。"""
    a, st, eng = _battle(data, 200, 10)
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert any(x.buff_id == "20450052" for x in a.active_buffs)
    assert bo.combo_count_delta(data, a) == 1


def test_not_applied_when_acting_second(data):
    """后手不触发。"""
    a, st, eng = _battle(data, 10, 200)
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert not any(x.buff_id == "20450052" for x in a.active_buffs)
    assert bo.combo_count_delta(data, a) == 0


def test_no_double_count_with_legacy_yaml(data):
    """数据路径命中时不再叠加 yaml 的 combo_on_first_strike（曾经会 +2）。"""
    a, st, eng = _battle(data, 200, 10)
    eng.step(Action("move", move_slot=0), Action("gather"))
    kinds = [e.get("kind") for e in st.events]
    assert "combo_payload_applied" in kinds
    assert "combo_gained" not in kinds          # 旧的 yaml 路径必须让位
    assert a.combo_count == 0 and bo.combo_count_delta(data, a) == 1
