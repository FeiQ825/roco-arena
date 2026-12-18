"""玩家特性收尾回归：圣火骑士 200247 / 思维之盾 200248 / 深层侵蚀 280039。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from roco_arena.engine import (
    BattleEngine, BattleState, CombatantState, EngineData, FieldState,
    MoveSlot, SideState, StatBlock,
)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine import buffs as bufmod
from roco_arena.engine.state import Action

GUARD = "7000320"       # 防御
COST6 = "7090140"       # 极寒领域（6 费魔攻）


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _pet(data, uid, move_id="7020360", ability="none"):
    return CombatantState(
        instance_id=uid, species_id="3001", name=uid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=1000, atk=100, defense=100,
                             spatk=100, spdef=100, speed=100),
        hp=1000, max_hp=1000, energy=10, max_energy=10,
        move_slots=[MoveSlot(data.moves[move_id], 0)],
    )


def _battle(data, a, b):
    st = BattleState(battle_id="cf", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "攻", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "守", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_holy_fire_knight_next_attack_double(data):
    """圣火骑士 200247：应对成功 → 回合末挂 20230353（下次攻击威力×2）。"""
    a = _pet(data, "a", ability="200247")
    b = _pet(data, "b")
    st, eng = _battle(data, a, b)
    eng._apply_counter_triggers("player", data.moves[GUARD], True)
    eng._turn_end()
    assert bufmod.get_buff(a, "20230353") is not None
    flat, mult, consume = bo.order23_power_bonus(data, a, data.moves["7020360"])
    assert flat == 0 and mult == pytest.approx(2.0)
    assert "20230353" in consume


def test_thought_shield_reduces_next_cost_by_five(data):
    """思维之盾 200248：应对成功 → 下次行动全技能能耗 -5（6→1）。"""
    a = _pet(data, "a", COST6, ability="200248")
    b = _pet(data, "b")
    st, eng = _battle(data, a, b)
    move = a.move_slots[0].move
    assert eng._energy_cost(a, move, a.move_slots[0]) == 6
    eng._apply_counter_triggers("player", data.moves[GUARD], True)
    eng._turn_end()
    assert bufmod.get_buff(a, "20320271") is not None
    assert eng._energy_cost(a, move, a.move_slots[0]) == 1


def test_deep_erosion_doubles_poison_mark_into_poison(data):
    """深层侵蚀 280039：敌方 2 层中毒印记 → 4 层中毒。"""
    a = _pet(data, "a", ability="280039")
    b = _pet(data, "b")
    bufmod.apply_buff(b, data.buffs["20070011"], data.buff_bases["2007001"],
                      stacks=2, source_uid="test")
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    scal = [e for e in st.events if e["kind"] == "stack_scaling_applied"
            and e.get("effect_id") == "1053033"]
    assert scal and scal[0]["src_stacks"] == 2
    assert scal[0]["applied_layers"] == 4 and scal[0]["target"] == "b"
