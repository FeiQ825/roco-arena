"""order 8「无视敌方系别抵抗」回归（E0 desc + 官方 effect 1008001）。

锚点：
- 应对！虫击 7130151「应对状态：威力2倍，无视敌方系别抵抗」→ effect 1008001
- 草虫冲击 7130350「敌方本回合更换精灵：威力+90 且无视抵抗」
  → order107 挂 20640880 → order64 payload 1008001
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
from roco_arena.engine import buff_orders as bo
from roco_arena.engine import buffs as bufmod
from roco_arena.engine.state import Action


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _pet(data: EngineData, uid: str, species: str, move_id: str) -> CombatantState:
    return CombatantState(
        instance_id=uid, species_id=species, name=uid, level=60,
        elements=list(data.pet_elements.get(species) or []),
        ability_id="none",
        base_stats=StatBlock(hp=1000, atk=100, defense=100,
                             spatk=100, spdef=100, speed=200),
        hp=1000, max_hp=1000, energy=10, max_energy=10,
        move_slots=[MoveSlot(data.moves[move_id], 0)],
    )


def _battle(data, player, opponent):
    st = BattleState(battle_id="o8", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "攻", [player], 0, 4)
    st.sides["opponent"] = SideState("opponent", "守", [opponent], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_type_chart_ignore_resistance_keeps_weakness(data):
    # 虫打火应抵抗 0.5；无视抵抗后为 1.0；虫打被虫克制系仍保留克制
    assert data.type_chart.multiplier("虫", ["火"]) == pytest.approx(0.5)
    assert data.type_chart.multiplier(
        "虫", ["火"], ignore_resistance=True) == pytest.approx(1.0)
    assert data.type_chart.multiplier(
        "虫", ["草"], ignore_resistance=True) > 1.0


def test_counter_bug_strike_declares_ignore_resistance(data):
    move = data.moves["7130151"]
    actor = _pet(data, "a", "3001", "7130151")
    assert bo.ignore_resistance_for_move(data, actor, move) is True
    # 非 order8 技能不应误判
    plain = data.moves["7020360"]
    assert bo.ignore_resistance_for_move(data, actor, plain) is False


def test_grass_bug_impact_ignores_resistance_with_switch_buff(data):
    """草虫冲击配 20640880（敌方换人触发）→ 虫打火由 0.5 提升为 1.0。"""
    events = []
    for with_buff in (False, True):
        a = _pet(data, "a", "3001", "7130350")
        b = _pet(data, "b", "3003", "7020360")   # 火花（火系，抵抗虫）
        st, eng = _battle(data, a, b)
        if with_buff:
            bd = data.buffs["20640880"]
            bufmod.apply_buff(a, bd, data.buff_bases["2064088"],
                              stacks=1, source_uid="test")
        eng.step(Action("move", move_slot=0), Action("gather"))
        dmg = [e for e in st.events if e["kind"] == "damage_dealt"][0]
        events.append(dmg)
        assert not [e for e in st.events if e["kind"] == "effect_unresolved"
                    and e.get("effect_id") == "1008001"]
    assert events[0]["type_mult"] == pytest.approx(0.5)
    assert events[0]["ignore_resistance"] is False
    assert events[1]["type_mult"] == pytest.approx(1.0)
    assert events[1]["ignore_resistance"] is True
