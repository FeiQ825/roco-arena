"""守护技（Skill_Type=3）：本回合减伤 + 回合末到期。

官方 desc（E0）：「防御：减伤70%，应对攻击」「有效预防：减伤50%…」
减伤值来自 order 11 params[4]（负数万分比，见 buff_orders.damage_taken_mult）。
守护技 buff 没有时长字段，语义是「本回合」→ 行动时登记、回合末移除。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine.state import Action

DEFEND = "7020780"       # 防御：减伤 70%
PREVENT = "7021110"      # 有效预防：减伤 50%


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, move, hp=600, speed=50):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        base_stats=StatBlock(hp=hp, atk=100, defense=100, spatk=100, spdef=100, speed=speed),
        hp=hp, max_hp=hp, energy=10,
        move_slots=[MoveSlot(data.moves[move], 0)],
    )


def _battle(data, a, b):
    st = BattleState(battle_id="tdef", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_defense_move_is_defense_category(data):
    """守护技按 Skill_Type=3 归为 defense（不是 status）。"""
    a = _mk(data, "a", DEFEND, speed=200)
    _st, eng = _battle(data, a, _mk(data, "b", "7020360", speed=10))
    assert eng._action_category(data.moves[DEFEND]) == "defense"


def test_defense_reduces_damage_70(data):
    a = _mk(data, "a", DEFEND, speed=200)
    b = _mk(data, "b", "7020360", speed=10)
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    dmg = [e.get("amount") for e in st.events if e.get("kind") == "damage_dealt"]
    assert dmg and dmg[0] == 9          # 31 × 0.3 ≈ 9
    # 回合已结束 → 减伤到期（本回合有效）
    assert bo.damage_taken_mult(data, a) == 1.0


def test_prevent_reduces_damage_50(data):
    a = _mk(data, "a", PREVENT, speed=200)
    st, eng = _battle(data, a, _mk(data, "b", "7020360", speed=10))
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    dmg = [e.get("amount") for e in st.events if e.get("kind") == "damage_dealt"]
    assert dmg and dmg[0] in (15, 16)     # 31 × 0.5


def test_reduction_expires_at_turn_end(data):
    """减伤只持续本回合：第二回合不再减伤。"""
    a = _mk(data, "a", DEFEND, speed=200)
    b = _mk(data, "b", "7020360", speed=10)
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    # 回合末即到期
    assert not any(x.buff_id == "20110110" for x in a.active_buffs)
    assert bo.damage_taken_mult(data, a) == 1.0

    # 第二回合不用防御 → 受到的伤害回到全额
    n0 = len(st.events)
    eng.step(Action("gather"), Action("move", move_slot=0))
    dmg2 = [e.get("amount") for e in st.events[n0:] if e.get("kind") == "damage_dealt"]
    assert dmg2 and dmg2[0] == 31


def test_xue_qi_survives_lethal_damage(data):
    """血气：应对攻击成功后「本回合受到致命伤害保留 1 生命」。"""
    a = _mk(data, "a", "7020800", hp=30, speed=200)
    b = _mk(data, "b", "7020360", speed=10)
    st, eng = _battle(data, a, b)
    a.hp = 10
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    assert a.hp >= 1 and not a.fainted
    assert any(e.get("kind") == "fatal_save" for e in st.events)


def test_wu_wei_zhi_xin_heals_prevented_damage(data):
    """无畏之心：减伤 100%，减免的部分转为回复。"""
    a = _mk(data, "a", "7020810", speed=200)
    b = _mk(data, "b", "7020360", speed=10)
    st, eng = _battle(data, a, b)
    a.hp = 300
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    heals = [e for e in st.events if e.get("kind") == "damage_to_heal"]
    assert heals and heals[0]["amount"] > 0
    assert a.hp > 300


# ---------------- 状态 buff ↔ statuses 同步 ----------------

def test_flame_shield_applies_burn(data):
    """火焰护盾 应对攻击：敌方获得灼烧（buff 与 statuses 必须同步，否则回合末不结算）。"""
    a = _mk(data, "a", "7040300", speed=200)
    b = _mk(data, "b", "7020360", speed=10)
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    assert any(x.buff_id == "20070020" for x in b.active_buffs)
    # 回合末结算过灼烧（tick 事件存在），且 statuses 反映层数
    assert any(e.get("kind") == "status_ticked" and e.get("status") == "burn"
               for e in st.events)
    assert b.hp < b.max_hp
