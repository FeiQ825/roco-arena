"""order 148 合拍：与敌方本回合技能逐项比对，每相同 1 项 → 物攻物防永久 +10%。

官方 desc（E0）：合拍 200275。「系别/类型/能耗」三项，payload 20010059。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine.state import Action

SAME = "7020360"      # 抓挠：普通 / physical / cost 1


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, ability=None, move=SAME, speed=50):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=600, atk=100, defense=100, spatk=100, spdef=100, speed=speed),
        hp=600, max_hp=600, energy=10,
        move_slots=[MoveSlot(data.moves[move], 0)],
    )


def _battle(data, a, b):
    st = BattleState(battle_id="t148", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_rule(data):
    a = _mk(data, "a", "200275")
    _battle(data, a, _mk(data, "b"))
    rule = bo.order148_rule(data, a)
    assert rule and rule["payloads"] == ["20010059"] and rule["aspects"] == [1, 2, 3]


def test_three_matches_apply_three_stacks(data):
    """双方同系别/同类型/同能耗 → 3 项全中，payload 施加 3 次。"""
    a = _mk(data, "a", "200275")
    b = _mk(data, "b")
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    evs = [e for e in st.events if e.get("kind") == "order148_match"]
    assert evs and evs[-1]["matched"] == 3
    inst = next((x for x in a.active_buffs if x.buff_id == "20010059"), None)
    assert inst is not None and inst.stacks == 3


def test_no_match_no_buff(data):
    """敌方用聚能（无技能）→ 0 项相同 → 不施加。"""
    a = _mk(data, "a", "200275")
    b = _mk(data, "b")
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert not any(e.get("kind") == "order148_match" for e in st.events)
    assert not any(x.buff_id == "20010059" for x in a.active_buffs)
