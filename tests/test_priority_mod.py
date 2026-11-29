"""order 108 先手/属性调整族（修长 +1 / 麻痹 -1）。

结构 `[属性码],[模式],[1],[值]`；属性码 4 = 先手度。
官方 desc：修长「先手+1」（2108017 [4],[2],[1],[1]）、麻痹「敌方先手-1」（2108018 …[-1]）。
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


def _mk(data, iid, speed=50):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        base_stats=StatBlock(hp=500, atk=100, defense=100, spatk=100, spdef=100, speed=speed),
        hp=500, max_hp=500, energy=10,
        move_slots=[MoveSlot(data.moves["7020360"], 0)],
    )


def _engine(data, a, b):
    st = BattleState(battle_id="t108", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return eng


def _apply(data, pet, buff_id):
    from roco_arena.engine import buffs as bm
    bdef = data.buffs[buff_id]
    base = data.buff_bases[str(bdef["buff_base_ids"][0])]
    bm.apply_buff(pet, bdef, base, stacks=1, source_uid="test")


def test_shou_xiu_prior_plus_one(data):
    """修长 buff 21080170 → 先手 +1。"""
    a = _mk(data, "a")
    eng = _engine(data, a, _mk(data, "b"))
    _apply(data, a, "21080170")
    assert bo.order108_priority_mod(data, a) == 1
    pri = eng._priority("player", Action("move", move_slot=0), a, _mk(data, "b"))
    assert pri == float(data.moves["7020360"].priority) + 1


def test_ma_bi_prior_minus_one(data):
    """麻痹 buff 21080180 → 先手 -1。"""
    a = _mk(data, "a")
    eng = _engine(data, a, _mk(data, "b"))
    _apply(data, a, "21080180")
    assert bo.order108_priority_mod(data, a) == -1


def test_no_buff_no_change(data):
    a = _mk(data, "a")
    eng = _engine(data, a, _mk(data, "b"))
    assert bo.order108_priority_mod(data, a) == 0
