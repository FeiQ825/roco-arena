"""order 160 冷光源：上回合双方有人用过翼系 → 本回合冰系技能威力 ×2。

官方 desc（E0）：冷光源 200316「若上回合双方有精灵使用翼系技能，
本回合自己携带的冰系技能威力 +100%」。
参数 [15] = 翼系码；逐回合系别记录由 SideState.turn_elements / last_turn_elements 承担。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine.state import Action

ICE = "7040360"      # 冰系技能（取池内第一个冰系）


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


@pytest.fixture(scope="module")
def ice(data) -> str:
    return next(m.skill_id for m in data.moves.values()
                if m.element == "冰" and m.is_attack() and m.power_params
                and m.power_params[0] > 0)


def _mk(data, iid, ability=None, move="7020360", speed=50):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=600, atk=100, defense=100, spatk=100, spdef=100, speed=speed),
        hp=600, max_hp=600, energy=10,
        move_slots=[MoveSlot(data.moves[move], 0)],
    )


def _battle(data, a, b):
    st = BattleState(battle_id="t160", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_wing_code_maps(data, ice):
    d = data
    assert (d.element_zh2code or {}).get("翼") == 15


def test_no_bonus_without_last_turn_wing(data, ice):
    d = data
    a = _mk(d, "a", "200316", move=ice)
    b = _mk(d, "b")
    st, eng = _battle(d, a, b)
    assert st.sides["player"].last_turn_elements == set()
    assert not bo.order160_active(d, a, set())


def test_bonus_when_last_turn_had_wing(data, ice):
    """把「上回合用过翼系」写进 state 后，冰系技能伤害翻倍。"""
    d = data
    a = _mk(d, "a", "200316", move=ice, speed=200)
    b = _mk(d, "b", speed=10)

    # 基线
    st1, eng1 = _battle(d, _mk(d, "x", "200316", move=ice, speed=200), _mk(d, "y", speed=10))
    eng1.step(Action("move", move_slot=0), Action("gather"))
    base_dmg = 600 - st1.sides["opponent"].active.hp

    # 上回合有翼系
    st2, eng2 = _battle(d, a, b)
    for s in st2.sides.values():
        s.last_turn_elements = {"翼"}
    eng2.step(Action("move", move_slot=0), Action("gather"))
    buffed = 600 - b.hp

    assert base_dmg > 0 and buffed > base_dmg
    assert buffed / base_dmg >= 1.8
