"""order107 敌方换人：重复 payload 按次数施加且行动后不重复触发。"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buffs as bm
from roco_arena.engine.state import Action

FILLER = "7020360"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid: str, moves=None):
    ms = moves or [FILLER]
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        base_stats=StatBlock(hp=600, atk=100, defense=100, spatk=100,
                             spdef=100, speed=50),
        hp=600, max_hp=600, energy=10, max_energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(ms)],
    )


def _battle(data, team_a, team_b):
    st = BattleState(battle_id="t107double", mode_id="1001")
    st.sides["player"] = SideState("player", "A", team_a, 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", team_b, 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_mock_7170240_order107_speed_exactly_seven_stacks(data):
    """嘲弄：敌方换人后，行动中使用嘲弄不得把速度+70 叠成 +80。"""
    a = _mk(data, "a", ["7170240"])
    b = _mk(data, "b", [FILLER])
    bench = _mk(data, "bench", [FILLER])
    st, eng = _battle(data, [a], [b, bench])
    eng.step(Action("move", move_slot=0), Action("switch", switch_slot=1))
    speed = bm.get_buff(a, "20010100")
    assert speed is not None and speed.stacks == 7
    evs = [e for e in st.events if e.get("kind") == "order107_enemy_switched"]
    assert len(evs) == 1 and len(evs[0]["payloads"]) == 7


def test_order107_gather_still_triggers_full_stacks(data):
    """持有者聚能时，敌方换人仍按完整重复次数施加 payload。"""
    a = _mk(data, "a", ["7170240"])
    b = _mk(data, "b", [FILLER])
    bench = _mk(data, "bench", [FILLER])
    st, eng = _battle(data, [a], [b, bench])
    eng.step(Action("gather"), Action("switch", switch_slot=1))
    speed = bm.get_buff(a, "20010100")
    assert speed is not None and speed.stacks == 7
