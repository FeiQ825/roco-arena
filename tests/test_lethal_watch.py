"""order 130 致死预判（预警 / 哨兵）。

官方 desc（E0）：
- 预警 200222「若敌方技能足够击败自己，回合开始时自己获得速度+50」
- 哨兵 200262「同上，行动后脱离」
实现：回合开始用真实 DamageModel 估算敌方单技能最大伤害，≥ 自身 HP 才施加 payload。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine.state import Action


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, ability=None, hp=600, energy=10):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=hp, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=hp, max_hp=hp, energy=energy,
        move_slots=[MoveSlot(data.moves["7020360"], 0)],
    )


def _battle(data, a, b):
    st = BattleState(battle_id="t130", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_payloads(data):
    a = _mk(data, "a", "200222")
    _battle(data, a, _mk(data, "b"))
    assert bo.order130_payloads(data, a) == ["20011529"]

    c = _mk(data, "c", "200262")
    _battle(data, c, _mk(data, "d"))
    assert "20011533" in bo.order130_payloads(data, c)


def test_estimate_uses_real_damage_model(data):
    a = _mk(data, "a", "200222", hp=100)
    _st, eng = _battle(data, a, _mk(data, "b", hp=600))
    est = eng._estimate_max_incoming("player")
    assert est > 0            # 敌方抓挠能打出伤害


def test_triggers_when_lethal(data):
    """HP 20 < 敌方 31 伤害 → 触发速度 buff。"""
    a = _mk(data, "a", "200222", hp=20)
    st, eng = _battle(data, a, _mk(data, "b", hp=600))
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    evs = [e for e in st.events if e.get("kind") == "lethal_watch"]
    assert evs and evs[0]["incoming"] >= 20
    assert any(x.buff_id == "20011529" for x in a.active_buffs)


def test_no_trigger_when_safe(data):
    """HP 600 > 31 → 不触发。"""
    a = _mk(data, "a", "200222", hp=600)
    st, eng = _battle(data, a, _mk(data, "b", hp=600))
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    assert not any(e.get("kind") == "lethal_watch" for e in st.events)
    assert not any(x.buff_id == "20011529" for x in a.active_buffs)


def test_sentinel_marks_exit_after_action(data):
    """哨兵：触发时 payload 含 order35 脱离 buff → 置 exit_after_action；行动后转 pending_exit。"""
    a = _mk(data, "a", "200262", hp=20)
    st, eng = _battle(data, a, _mk(data, "b", hp=600))
    eng._apply_lethal_watch()
    assert a.ability_state.get("exit_after_action") is True

    eng._execute_action("player", Action("move", move_slot=0),
                        "opponent", Action("wait"), is_first=True)
    assert a.pending_exit is True
    assert any(e.get("kind") == "exit_marked" and e.get("reason") == "order130_sentinel"
               for e in st.events)


def test_yu_jing_does_not_mark_exit(data):
    """预警没有脱离 payload → 不置离场。"""
    a = _mk(data, "a", "200222", hp=20)
    st, eng = _battle(data, a, _mk(data, "b", hp=600))
    eng._apply_lethal_watch()
    assert not a.ability_state.get("exit_after_action")
