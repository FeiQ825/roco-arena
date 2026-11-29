"""order 54 吸血族（渴求 50% / 贪婪 100%）。

两条官方 desc 联立定单位：
- 渴求 200139 → base 2054003 [0],[0],[2,3],[0],[5000] → 50%（1/10000）
- 贪婪 7180160 → base 2054001 [0],[0],[0],[0],[1000] → 100%（1/1000）
只在 2054001 上 ×10，不做全局单位猜测。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine import buffs as bm
from roco_arena.engine.state import Action


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, ability=None, hp=600, energy=10, speed=80):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=hp, atk=100, defense=100, spatk=100, spdef=100, speed=speed),
        hp=hp, max_hp=hp, energy=energy,
        move_slots=[MoveSlot(data.moves["7020360"], 0)],
    )


def _battle(data, a, b):
    st = BattleState(battle_id="t54", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_ke_qiu_bp(data):
    a = _mk(data, "a", "200139")
    _battle(data, a, _mk(data, "b"))
    assert bo.order54_drain_bp(data, a) == 5000


def test_tan_lan_bp(data):
    c = _mk(data, "c")
    _battle(data, c, _mk(data, "d"))
    bm.apply_buff(c, data.buffs["20540010"], data.buff_bases["2054001"],
                  stacks=1, source_uid="x")
    assert bo.order54_drain_bp(data, c) == 10000


def test_ke_qiu_heals_half_damage(data):
    """渴求：造成 31 伤害 → 回 15 血（50%）。"""
    a = _mk(data, "a", "200139")
    st, eng = _battle(data, a, _mk(data, "b"))
    a.hp = 300
    eng.step(Action("move", move_slot=0), Action("gather"))
    dmg = [e for e in st.events if e.get("kind") == "damage_dealt"][-1]["amount"]
    assert dmg > 0
    assert a.hp == 300 + int(dmg * 0.5)


def test_no_drain_without_rule(data):
    a = _mk(data, "a")
    st, eng = _battle(data, a, _mk(data, "b"))
    a.hp = 300
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert a.hp == 300
