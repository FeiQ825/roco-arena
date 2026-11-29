"""order 108 属性码扩展：麻痹（先手-1，叠层）+ 友谊满溢应对变体（威力+100%）。

官方数据（E0）：
- 7110250 麻痹 → buff 21080181「先手降低」= order108 [4],[2],[1],[-1]
- 7110251 应对！麻痹 → 21080181 ×1 + 20010030/20010040（物攻/魔攻-10%）×7
  = desc「应对防御：额外使敌方获得双攻-70%」
- 7021231 应对！友谊满溢 → 21080290 = order108 [1],[2],[2],[10000]（威力+100%）
- `7120130 毒雾` 的 effect_order=42 背景见 test_buff_convert.py
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine.state import Action

DEF = "7020780"        # 防御（skill_type=3，守护技）


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, moves, speed=50, ability=None, hp=600):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=hp, atk=100, defense=100, spatk=100, spdef=100, speed=speed),
        hp=hp, max_hp=hp, energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def _battle(data, a, b):
    st = BattleState(battle_id="t108", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_data_anchors(data):
    assert data.moves["7110250"].counter_variant == "7110251"
    assert data.moves["7110251"].is_counter_variant is True
    # 应对变体来 7 层双攻 -10%
    lv = {r["effect_id"]: r.get("level") for r in data.moves["7110251"].effects}
    assert lv.get(20010030) == 7 and lv.get(20010040) == 7


def test_paralysis_lowers_enemy_priority(data):
    """麻痹命中后敌方先手 -1（order 108 code 4），且叠层累加。"""
    a = _mk(data, "a", ["7110250"])
    b = _mk(data, "b", ["7020360"])
    st, eng = _battle(data, a, b)
    enemy = st.sides["opponent"].active
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    assert bo.order108_priority_mod(data, enemy) == -1
    # 再叠一层（模拟应对变体再次施加同一 buff）
    from roco_arena.engine import buffs as bm
    bm.apply_buff(enemy, data.buffs["21080181"], data.buff_bases["2108018"], stacks=1)
    assert bo.order108_priority_mod(data, enemy) == -2


def test_counter_variant_swaps_and_debuffs(data):
    """敌方使用守护技 → 麻痹进入应对模式，执行应对！麻痹：双攻 -70%。"""
    a = _mk(data, "a", ["7110250"], speed=200)
    b = _mk(data, "b", [DEF], speed=10)
    st, eng = _battle(data, a, b)
    enemy = st.sides["opponent"].active
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    kinds = [e.get("kind") for e in st.events]
    assert "counter_success" in kinds
    assert "counter_mode" in kinds
    # 敌方获得 物攻 / 魔攻 -70%
    stacks = {b_.buff_id: b_.stacks for b_ in enemy.active_buffs}
    assert stacks.get("20010030") == 7
    assert stacks.get("20010040") == 7
    # 应对变体整行替换基础技能，先手-1 只在变体行结算一次
    assert stacks.get("21080181") == 1
    assert bo.order108_priority_mod(data, enemy) == -1


def test_counter_variant_power_bp(data):
    """友谊满溢应对变体：order 108 属性码 1 → 本次威力 ×2。"""
    a = _mk(data, "a", ["7021231"], speed=200)
    b = _mk(data, "b", ["7020360"], speed=10)
    st, eng = _battle(data, a, b)
    actor = st.sides["player"].active
    from roco_arena.engine import buffs as bm
    bm.apply_buff(actor, data.buffs["21080290"], data.buff_bases["2108029"])
    assert bo.order108_power_add(data, actor) == (0, 10000)
    # 用伤害模型直接比对：有无该 buff 的威力比
    from roco_arena.engine.damage import DamageContext, DamageModel
    import random
    model = DamageModel(data, {"damage": {"stab": 1.0}})
    mv = data.moves["7021230"]
    enemy = st.sides["opponent"].active
    ctx = DamageContext(attacker=actor, defender=enemy, move=mv, slot=None,
                        field=st.field, data=data, rng=random.Random(1))
    d1 = model.compute(ctx).damage
    ctx2 = DamageContext(attacker=actor, defender=enemy, move=mv, slot=None,
                         field=st.field, data=data, rng=random.Random(1))
    # 移除后重算
    actor.active_buffs = [x for x in actor.active_buffs if x.buff_id != "21080290"]
    d2 = model.compute(ctx2).damage
    assert d1 > d2 * 1.5
