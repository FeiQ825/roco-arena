"""剩余 order_only 特性回归：200092/200105/200165/200220/280017/280035。"""

from __future__ import annotations

import pytest

from roco_arena.engine import (
    Action, BattleEngine, BattleState, CombatantState, EngineData, FieldState,
    MoveSlot, SideState, StatBlock,
)
from roco_arena.engine import buffs as bm


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, pid, iid, moves, energy=10, blood=None):
    row = data.petbase[pid]
    return CombatantState(
        instance_id=iid, species_id=pid, name=row.get("name") or pid,
        level=60, elements=["水"], ability_id=str(row.get("pet_feature") or "") or None,
        blood_id=blood,
        base_stats=StatBlock(hp=1000, atk=100, defense=100,
                             spatk=100, spdef=100, speed=100),
        hp=1000, max_hp=1000, energy=energy, max_energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def _battle(data, a, b, bench=None):
    st = BattleState(battle_id="ro", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a] + ([bench] if bench else []), 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_feature_200092_vigilant_exit_on_zero_energy(data):
    a = _mk(data, "3020", "a", ("7030410",), energy=0)
    bench = _mk(data, "3001", "bench", ("7020360",))
    b = _mk(data, "3002", "b", ("7020360",))
    st, eng = _battle(data, a, b, bench)
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert any(e["kind"] == "exit_marked" and e.get("feature") == "警惕"
               for e in st.events)
    assert any(e["kind"] == "switch_in" and e["instance_id"] == "bench"
               for e in st.events)


def test_feature_200105_busy_life_exit_after_defense(data):
    a = _mk(data, "3255", "a", ("7020780", "7020360"))   # 防御
    bench = _mk(data, "3001", "bench", ("7020360",))
    b = _mk(data, "3002", "b", ("7020360",))
    st, eng = _battle(data, a, b, bench)
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert any(e["kind"] == "exit_marked" and e.get("feature") == "奔波命"
               for e in st.events)
    assert any(e["kind"] == "switch_in" and e["instance_id"] == "bench"
               for e in st.events)


def test_feature_200165_overload_protection_exit_after_action(data):
    a = _mk(data, "3195", "a", ("7020360",))
    bench = _mk(data, "3001", "bench", ("7020360",))
    b = _mk(data, "3002", "b", ("7020360",))
    st, eng = _battle(data, a, b, bench)
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert any(e["kind"] == "exit_marked" and e.get("feature") == "防过载保护"
               for e in st.events)
    assert any(e["kind"] == "switch_in" and e["instance_id"] == "bench"
               for e in st.events)


def test_feature_200220_rare_flower_blood_index(data):
    a = _mk(data, "3492", "a", ("7020360",), blood=2)
    b = _mk(data, "3002", "b", ("7020360",))
    st, eng = _battle(data, a, b)
    eng.step(Action("gather"), Action("gather"))
    assert bm.get_buff(a, "20172070") is not None
    assert any(e.get("kind") == "blood_buff_applied" and e.get("buff_id") == "20172070"
               for e in st.events)


def test_feature_280017_sword_ace_allows_slots_1_and_3(data):
    a = _mk(data, "5021", "a", ("7020360", "7020360", "7020360", "7020360"))
    b = _mk(data, "3002", "b", ("7020360",))
    st, eng = _battle(data, a, b)
    slots = [x.move_slot for x in eng.legal_actions("player") if x.kind == "move"]
    assert slots == [0, 2]


def test_feature_280035_force_filter_combo_fixed_to_one(data):
    a = _mk(data, "5057", "a", ("7140070",))   # 散手：2连击
    b = _mk(data, "3002", "b", ("7140070",))
    st, eng = _battle(data, a, b)
    assert eng._total_segments(a, b, data.moves["7140070"]) == 1
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    segs = [e.get("segments") for e in st.events if e.get("kind") == "damage_dealt"]
    assert segs and all(s == 1 for s in segs)
