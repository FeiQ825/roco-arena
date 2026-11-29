"""50 回合上限判胜：先比剩余魔力，再比全队剩余血量，仍相等平局。"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock, Action)
from roco_arena.engine.panel import panel_from_petbase


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, pid, iid):
    row = data.petbase[pid]
    panel = panel_from_petbase(row, 60)
    return CombatantState(
        instance_id=iid, species_id=pid, name=row.get("name") or pid, level=60,
        elements=[], ability_id=str(row.get("pet_feature") or "") or None,
        base_stats=StatBlock(hp=panel["hp"], atk=panel["attack"],
                             defense=panel["defense"],
                             spatk=panel["special_attack"],
                             spdef=panel["special_defense"],
                             speed=panel["speed"]),
        hp=panel["hp"], max_hp=panel["hp"], energy=10,
        move_slots=[MoveSlot(data.moves["7020360"], 0)])


def _battle(data, a, b):
    st = BattleState(battle_id="tlimit", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_timeout_compares_mp_first(data):
    a, b = _mk(data, "3002", "a"), _mk(data, "3002", "b")
    st, eng = _battle(data, a, b)
    st.sides["player"].available_hp = 3
    st.sides["opponent"].available_hp = 2
    assert eng._timeout_winner() == "player"


def test_timeout_compares_hp_when_mp_equal(data):
    a, b = _mk(data, "3002", "a"), _mk(data, "3002", "b")
    st, eng = _battle(data, a, b)
    st.sides["player"].available_hp = 2
    st.sides["opponent"].available_hp = 2
    a.hp = 100
    b.hp = 200
    assert eng._timeout_winner() == "opponent"


def test_timeout_draw_when_mp_and_hp_equal(data):
    a, b = _mk(data, "3002", "a"), _mk(data, "3002", "b")
    st, eng = _battle(data, a, b)
    st.sides["player"].available_hp = 2
    st.sides["opponent"].available_hp = 2
    a.hp = b.hp = 100
    assert eng._timeout_winner() is None


def test_step_finishes_at_turn_limit_with_judgement(data):
    """集成：超过 max_turns 时按判胜规则结束，而不是直接平局。"""
    a, b = _mk(data, "3002", "a"), _mk(data, "3002", "b")
    st, eng = _battle(data, a, b)
    eng.max_turns = 1
    st.sides["player"].available_hp = 3
    st.sides["opponent"].available_hp = 2
    st.turn = 1
    eng.step(Action("gather"), Action("gather"))
    assert st.finished
    assert st.winner == "player"
    assert any(e["kind"] == "turn_limit_judgement" for e in st.events)
