"""order 21 先手威力族全链：风起印记（+20%/层，先手时）+ 扇风（+50%）+ cm=12 施放即结算。

官方数据（E0）：
- 7150130 风起 → buff 20210040（type_id=4 印记，order21 [0],[0],[0],[2000]）
  引用行 cast_moment=12；主动技能里 cm=12 与 cm=11 同为"施放即结算"
  （官方 79 条，含 防御+140%/蓄势待发/回血回能）
- 7150060 扇风 → order21 [0],[2,3],[0],[5000]，先手时 +50%
- marks.yaml: 20210040 kind=power_pct_first per_stack_bp=2000
"""

from __future__ import annotations

import random

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine.damage import DamageContext, DamageModel
from roco_arena.engine.state import Action


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, moves, speed=50, hp=600):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        base_stats=StatBlock(hp=hp, atk=100, defense=100, spatk=100, spdef=100, speed=speed),
        hp=hp, max_hp=hp, energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def _battle(data, a, b):
    st = BattleState(battle_id="t21", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_wind_rise_applies_mark(data):
    a = _mk(data, "a", ["7150130"])
    b = _mk(data, "b", ["7020360"])
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    mark = next((x for x in a.active_buffs if x.buff_id == "20210040"), None)
    assert mark is not None and mark.stacks == 1


def test_mark_power_bonus_when_first(data):
    """风起印记 1 层 + 先手 → 威力 ×1.2；后手不加。"""
    a = _mk(data, "a", ["7150130"])
    b = _mk(data, "b", ["7020360"])
    st, eng = _battle(data, a, b)
    from roco_arena.engine import buffs as bm
    bm.apply_buff(a, data.buffs["20210040"], data.buff_bases["2021004"], stacks=1)
    model = DamageModel(data, {"damage": {"stab": 1.0}})
    move = data.moves["7020360"]
    def dmg(first):
        ctx = DamageContext(attacker=a, defender=b, move=move, slot=None,
                            field=st.field, data=data, rng=random.Random(1),
                            first_strike=first)
        return model.compute(ctx).damage
    assert dmg(True) > dmg(False)


def test_fan_wind_first_strike_bonus(data):
    """扇风：先手 +50%（order21 params[3]=5000），后手无加成。"""
    a = _mk(data, "a", ["7150060"])
    b = _mk(data, "b", ["7020360"])
    st, eng = _battle(data, a, b)
    model = DamageModel(data, {"damage": {"stab": 1.0}})
    move = data.moves["7150060"]
    def dmg(first):
        ctx = DamageContext(attacker=a, defender=b, move=move, slot=None,
                            field=st.field, data=data, rng=random.Random(1),
                            first_strike=first)
        return model.compute(ctx).damage
    assert dmg(True) > dmg(False) * 1.3


def test_cm12_effects_execute_on_use(data):
    """7000320 防御（cm=12）使用后获得防御提升 buff。"""
    a = _mk(data, "a", ["7000320"])
    b = _mk(data, "b", ["7020360"])
    st, eng = _battle(data, a, b)
    before = len(a.active_buffs)
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert len(a.active_buffs) > before
