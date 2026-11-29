"""order 6 正位宝剑：仅可以使用 1 号位技能（desc E0）。

参数 [允许位次],[1],[buff],[禁止位次 1-based] —— 两处自证（允许第1位 / 禁止2~4位）。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, ability=None, moves=None):
    moves = moves or ["7020360", "7030440", "7020390", "7030200"]
    return CombatantState(
        instance_id="a", species_id="3001", name="a", level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=500, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=500, max_hp=500, energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def _engine(data, pet):
    st = BattleState(battle_id="t6", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [pet], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B",
                                     [CombatantState(
                                         instance_id="b", species_id="3002", name="b", level=60,
                                         elements=[], ability_id=None,
                                         base_stats=StatBlock(hp=500, atk=100, defense=100,
                                                              spatk=100, spdef=100, speed=50),
                                         hp=500, max_hp=500, energy=10,
                                         move_slots=[MoveSlot(data.moves["7020360"], 0)])], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return eng


def test_restriction_parsed(data):
    a = _mk(data, "200208")
    _engine(data, a)
    assert bo.slot_restriction(data, a) == {0}


def test_only_first_slot_legal(data):
    a = _mk(data, "200208")
    eng = _engine(data, a)
    slots = {x.move_slot for x in eng.legal_actions("player") if x.is_move}
    assert slots == {0}


def test_all_slots_when_no_ability(data):
    a = _mk(data, None)
    eng = _engine(data, a)
    slots = {x.move_slot for x in eng.legal_actions("player") if x.is_move}
    assert slots == {0, 1, 2, 3}
