"""变形活画 200243 回归（E0 desc）。

敌方每有 1 层增益，本次行动技能威力 +10%，速度 +5（平加点）。
数据链：order63 2063008 空 watch 正向增益计数 + order46?动态速度同步。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from roco_arena.engine import (
    BattleEngine, BattleState, CombatantState, EngineData, FieldState,
    MoveSlot, SideState, StatBlock,
)
from roco_arena.engine import buffs as bufmod
from roco_arena.engine.state import Action


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _pet(data, uid, ability="none"):
    return CombatantState(
        instance_id=uid, species_id="3001", name=uid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=1000, atk=100, defense=100,
                             spatk=100, spdef=100, speed=100),
        hp=1000, max_hp=1000, energy=10, max_energy=10,
        move_slots=[MoveSlot(data.moves["7020360"], 0)],
    )


def _battle(data, a, b):
    st = BattleState(battle_id="bh", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "攻", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "守", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_bianxing_power_and_flat_speed_per_enemy_positive_layer(data):
    a = _pet(data, "a", "200243")
    b = _pet(data, "b")
    bufmod.apply_buff(b, data.buffs["20010010"], data.buff_bases["2001001"],
                      stacks=3, source_uid="test")
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    dmg = [e for e in st.events if e["kind"] == "damage_dealt"][0]
    assert dmg["power"] == pytest.approx(35.0 * 1.3)   # 3 层 × +10%
    assert a.effective_speed() == pytest.approx(115.0)  # 3 层 × +5 平加
    assert a.flat_stats.get("speed") == pytest.approx(15.0)
    assert bufmod.get_buff(a, "20011595").stacks == 3


def test_bianxing_no_enemy_gain_no_effect(data):
    a = _pet(data, "a", "200243")
    b = _pet(data, "b")
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    dmg = [e for e in st.events if e["kind"] == "damage_dealt"][0]
    assert dmg["power"] == pytest.approx(35.0)
    assert a.effective_speed() == pytest.approx(100.0)
    assert bufmod.get_buff(a, "20011595") is None
