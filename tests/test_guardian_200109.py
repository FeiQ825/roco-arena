"""200109 守护者：其他己方每层萌化 → 入场全技能能耗 -1。"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buffs as bm


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _pet(data, iid, moves=("7020360",), ability=None):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=600, atk=100, defense=100, spatk=100,
                             spdef=100, speed=50),
        hp=600, max_hp=600, energy=10, max_energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def test_guardian_cost_reduction_from_ally_moe(data):
    a = _pet(data, "a", ("7021150",), ability="200109")     # 逆袭，基础能耗 1
    b = _pet(data, "bench")
    c = _pet(data, "c")
    # 其他己方精灵 2 层萌化
    bm.apply_buff(b, data.buffs["21020040"], data.buff_bases["2102004"],
                  stacks=2, source_uid="team")
    st = BattleState(battle_id="t109", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a, b], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [c], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()

    inst = bm.get_buff(a, "20320380")
    assert inst is not None and inst.stacks == 2
    base = data.moves["7021150"].energy_cost
    assert eng._energy_cost(a, a.move_slots[0].move, a.move_slots[0]) == max(0, base - 2)
    assert any(e.get("kind") == "order40_guardian" for e in st.events)
    assert not any(e.get("kind") == "feature_trigger_unknown"
                   and e.get("feature_id") == "200109" for e in st.events)


def test_guardian_cost_reduction_survives_turn_end(data):
    """入场结算的能耗-1 属持久 buff，回合末 order40 刷新不能清掉。"""
    a = _pet(data, "a", ("7021150",), ability="200109")
    b = _pet(data, "bench")
    c = _pet(data, "c")
    bm.apply_buff(b, data.buffs["21020040"], data.buff_bases["2102004"],
                  stacks=2, source_uid="team")
    st = BattleState(battle_id="t109b", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a, b], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [c], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    assert bm.get_buff(a, "20320380").stacks == 2
    eng._refresh_field_scale()
    inst = bm.get_buff(a, "20320380")
    assert inst is not None and inst.stacks == 2
