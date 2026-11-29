"""首次入场类特性 + order64 scope=4（系别条件）回归。

* 疏松 200005 / 铃兰晚钟 200223：只在第一次入场执行，换人再上场不重复；
* 大雪球 20641090 / 大火球 20641080：scope=4 + 系别码，使用对应系技能才施加 payload。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine import buffs as bm
from roco_arena.engine.panel import panel_from_petbase


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, pid, iid, ability=None):
    row = data.petbase[pid]
    panel = panel_from_petbase(row, 60)
    return CombatantState(
        instance_id=iid, species_id=pid, name=row.get("name") or pid, level=60,
        elements=[], ability_id=ability or str(row.get("pet_feature") or "") or None,
        base_stats=StatBlock(hp=panel["hp"], atk=panel["attack"],
                             defense=panel["defense"],
                             spatk=panel["special_attack"],
                             spdef=panel["special_defense"],
                             speed=panel["speed"]),
        hp=panel["hp"], max_hp=panel["hp"], energy=10,
        move_slots=[MoveSlot(data.moves["7020360"], 0)],
    )


def _battle(data, a, b):
    st = BattleState(battle_id="tfi", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_bellflower_only_first_entry(data):
    """铃兰晚钟 200223：首次入场失去一半当前生命，再次入场不重复。"""
    a, b = _mk(data, "3506", "a"), _mk(data, "3002", "b")
    assert a.ability_id == "200223"
    st, eng = _battle(data, a, b)
    assert a.hp == max(1, a.max_hp // 2)
    hp = a.hp
    eng.features.on_enter("player")
    assert a.hp == hp


def test_loosen_only_first_entry(data):
    """疏松 200005：首次登场以 50% 生命开始，再次登场不重复设置。"""
    a = _mk(data, "3002", "a", ability="200005")
    b = _mk(data, "3002", "b")
    st, eng = _battle(data, a, b)
    assert a.hp == max(1, a.max_hp // 2)
    hp = a.hp
    eng.features.on_enter("player")
    assert a.hp == hp


def test_snowball_scope4_ice_payload(data):
    """大雪球 20641090：scope=4 + 冰系码，冰系技能命中后施加计数 buff。"""
    a = _mk(data, "3531", "a")
    bm.apply_buff(a, data.buffs["20641090"], data.buff_bases["2064109"], stacks=1)
    ice = next(m for m in data.moves.values() if m.element == "冰")
    payloads = bo.skill_payloads(data, a, ice)
    assert payloads == [([20011580], 0, 12, "20641090")]
    fire = next(m for m in data.moves.values() if m.element == "火")
    assert bo.skill_payloads(data, a, fire) == []


def test_fireball_scope4_fire_payload(data):
    """大火球 20641080：scope=4 + 火系码，火系技能命中后施加计数 buff。"""
    a = _mk(data, "3572", "a")
    bm.apply_buff(a, data.buffs["20641080"], data.buff_bases["2064108"], stacks=1)
    fire = next(m for m in data.moves.values() if m.element == "火")
    assert bo.skill_payloads(data, a, fire) == [([20011579], 0, 12, "20641080")]
    ice = next(m for m in data.moves.values() if m.element == "冰")
    assert bo.skill_payloads(data, a, ice) == []


def test_first_skill_swift_priority(data):
    """起飞加速 200093：本场首次使用的技能先手 +1。"""
    from roco_arena.engine.state import Action
    a = _mk(data, "3002", "a", ability="200093")
    b = _mk(data, "3002", "b")
    st, eng = _battle(data, a, b)
    action = Action("move", move_slot=0)
    p_swift = eng._priority("player", action, a, b)
    a.ability_id = None
    p_normal = eng._priority("player", action, a, b)
    assert p_swift == p_normal + 1


def test_fireball_free_after_two_diff_fire(data):
    """大火球 200292：2 次不同火系技能后，下次技能无需蓄力。"""
    from roco_arena.engine.state import Action
    fires = [m for m in data.moves.values()
             if m.element == "火" and m.is_attack() and m.energy_cost <= 3]
    assert len(fires) >= 2
    a = _mk(data, "3572", "a")
    b = _mk(data, "3002", "b")
    a.move_slots = [MoveSlot(fires[0], 0), MoveSlot(fires[1], 1)]
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    eng.step(Action("move", move_slot=1), Action("gather"))
    assert a.charge_free >= 1
    assert any(e.get("kind") == "charge_free_granted" for e in st.events)


def test_snowball_freezes_after_two_diff_ice(data):
    """大雪球 200291：2 次不同冰系技能后，敌方获得 4 层冻结。"""
    from roco_arena.engine.state import Action
    charged = set((data.charge or {}).get("charged_moves") or {})
    ices = [m for m in data.moves.values()
            if m.element == "冰" and m.is_attack() and m.energy_cost <= 3
            and m.skill_id not in charged]
    assert len(ices) >= 2
    a = _mk(data, "3531", "a")
    b = _mk(data, "3002", "b")
    b.max_hp = 99999
    b.hp = 99999
    a.move_slots = [MoveSlot(ices[0], 0), MoveSlot(ices[1], 1)]
    a.energy = 99
    a.max_energy = 99
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    eng.step(Action("move", move_slot=1), Action("gather"))
    inst = bm.get_buff(b, "20580010")
    assert inst is not None and inst.stacks >= 4
    assert any(e.get("kind") == "snowball_freeze" for e in st.events)
