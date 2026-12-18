"""SKILL_CONF.energy_rule 动态能耗规则（E0 desc 锚定）。

锚点（desc 原文 → 数组）：
  7020420 冲撞 [7,-1,1]「回合结束时，本技能能耗永久-1」→ rule 3
  7020540 重击 [2,1,1]「每次使用后，本技能能耗永久+1」→ rule 4
  7050190 水炮 [5,-1,1] → rule 4
  7020810 无畏之心 [5,2,1]「应对攻击：…本技能能耗永久+2」→ rule 4（仅应对成功）
  7020600 蓄能轰击 [6,2,0,0,-2,1,1]「每使用1次其他普通系技能…-2」→ rule 5
  7050580 跳水 [4,5,0,0,-1,1,1]「每次使用其他水系技能后…-1」→ rule 5（2026-12-18 新增）
  7050200 水刃 [4,-3,1,0]「应对状态：本技能能耗永久-3」→ rule 8
  7050210 天洪 [7,-6,1,0] → rule 8
  7140170 气沉丹田 [10,-3,1,1]「每次应对后…-3，使用后能耗重置」→ rule 9
  7180150 彼岸之手 [10,1000,-1,0]「自己每失去10%生命…-1」→ rule 10
  7080230 硬化 [2,1,0,-2,0,0]「若上次使用攻击技则…-2」→ rule 14
  7050510 清洗 [0,3,0,2,0,-1] / 7050570 间歇泉 [4,3,0,2,0,-1]
     「自己每有1层减益…-1」→ rule 19（资源码 2）
  7120100 毒液渗透 [5,0,2,28,0,-1]「敌方每有1层中毒…-1」→ rule 19（28）
  7190240 四维降解 [7,0,2,26,0,-1]「敌方每有1层印记…-1」→ rule 19（26）
  7080140 岩土暴击 [8,0,-1,1,1]「每被攻击1次…永久-1」→ rule 26
  7160370 蹦跶 [3,0,2,0,-1,0,0]「自己有减益时…-1」→ rule 29
  7190470 月蚀 [5,2,1,2,50,1,-3]「若敌方生命低于50%…-3」→ rule 37
  7180380 限时特惠 [6,2,1,-1]「敌方每有1只力竭精灵…-1」→ rule 40
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buffs as bm
from roco_arena.engine.state import Action

FILLER = "7020360"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, moves, hp=600, max_hp=600, speed=50):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        ability_id=None,
        base_stats=StatBlock(hp=max_hp, atk=100, defense=100, spatk=100,
                             spdef=100, speed=speed),
        hp=hp, max_hp=max_hp, energy=10, max_energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def _battle(data, a, b):
    st = BattleState(battle_id="ter", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def _cost(eng, pet, i=0):
    return eng._energy_cost(pet, pet.move_slots[i].move, pet.move_slots[i])


# ---------------- rule 3 / 4 / 5 ----------------

def test_round_end_cost_down_rule3(data):
    a = _mk(data, "a", ["7020420"])          # 冲撞
    b = _mk(data, "b", [FILLER])
    st, eng = _battle(data, a, b)
    assert _cost(eng, a) == 7
    eng._turn_end()
    assert _cost(eng, a) == 6


def test_use_self_cost_delta_rule4(data):
    b = _mk(data, "b", [FILLER])
    a = _mk(data, "a", ["7020540"])          # 重击 每次使用后 +1
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert _cost(eng, a) == 3
    a2 = _mk(data, "a2", ["7050190"])         # 水炮 每次使用后 -1
    st, eng = _battle(data, a2, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert _cost(eng, a2) == 4


def test_fearless_heart_only_on_counter_success(data):
    b = _mk(data, "b", [FILLER], speed=1)
    a = _mk(data, "a", ["7020810"], speed=99)   # 无畏之心 应对攻击
    st, eng = _battle(data, a, b)
    assert _cost(eng, a) == 5
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    assert any(e["kind"] == "counter_success" for e in st.events)
    assert _cost(eng, a) == 7
    # 对手用变化技 → 应对不成立 → 不加能耗
    b2 = _mk(data, "b2", ["7030100"], speed=1)
    a2 = _mk(data, "a2", ["7020810"], speed=99)
    st, eng = _battle(data, a2, b2)
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    assert not any(e["kind"] == "counter_success" for e in st.events)
    assert _cost(eng, a2) == 5


def test_useskill_cost_delta_rule5_new_skill_shuitiao(data):
    """跳水 7050580：每次使用其他水系技能后，本技能能耗永久-1。"""
    a = _mk(data, "a", ["7050580", "7050160"])   # 跳水 + 甩水（水系）
    b = _mk(data, "b", [FILLER])
    st, eng = _battle(data, a, b)
    assert _cost(eng, a) == 4
    eng.step(Action("move", move_slot=1), Action("gather"))
    assert _cost(eng, a) == 3
    # 使用自己（同槽）不触发
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert _cost(eng, a) == 3
    # 非水系技能不触发
    a2 = _mk(data, "a2", ["7050580", FILLER])
    st, eng = _battle(data, a2, b)
    eng.step(Action("move", move_slot=1), Action("gather"))
    assert _cost(eng, a2) == 4


def test_useskill_cost_delta_rule5_xuneng(data):
    """蓄能轰击 7020600：每使用1次其他普通系技能，本技能能耗永久-2。"""
    a = _mk(data, "a", ["7020600", FILLER])
    b = _mk(data, "b", [FILLER])
    st, eng = _battle(data, a, b)
    assert _cost(eng, a) == 6
    eng.step(Action("move", move_slot=1), Action("gather"))
    assert _cost(eng, a) == 4


# ---------------- rule 8 / 9 ----------------

def test_counter_selfstress_rule8(data):
    """水刃（应对状态）：应对成功 → 本技能能耗永久-3。"""
    a = _mk(data, "a", ["7050200"], speed=99)
    b = _mk(data, "b", ["7030100"], speed=1)     # 变化技
    st, eng = _battle(data, a, b)
    assert _cost(eng, a) == 4
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    assert any(e["kind"] == "counter_success" for e in st.events)
    assert _cost(eng, a) == 1


def test_qichengtantian_counter_cost_and_reset_rule9(data):
    """气沉丹田：每次应对后 -3，使用后能耗重置。"""
    a = _mk(data, "a", ["7140170"])
    b = _mk(data, "b", [FILLER])
    st, eng = _battle(data, a, b)
    a.counter_successes = 2
    assert _cost(eng, a) == 4                    # 10 - 2*3
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert _cost(eng, a) == 10                   # 使用后重置
    a.counter_successes = 3
    assert _cost(eng, a) == 7                    # 重置后新累计 1 次：10 - 3


# ---------------- rule 10 / 14 / 19 / 26 / 29 / 37 / 40 ----------------

def test_hp_change_cost_rule10(data):
    b = _mk(data, "b", [FILLER])
    a = _mk(data, "a", ["7180150"], hp=300, max_hp=600)   # 失去 50% → 5 档
    st, eng = _battle(data, a, b)
    assert _cost(eng, a) == 5


def test_last_attack_cost_rule14(data):
    a = _mk(data, "a", ["7080230"])              # 硬化
    b = _mk(data, "b", [FILLER])
    st, eng = _battle(data, a, b)
    assert _cost(eng, a) == 2
    st.sides["player"].last_move_id = FILLER     # 上次用攻击技
    assert _cost(eng, a) == 0


def test_resource_stacks_rule19(data):
    b = _mk(data, "b", [FILLER])
    # 毒液渗透：敌方每层中毒 -1
    a = _mk(data, "a", ["7120100"])
    st, eng = _battle(data, a, b)
    b.statuses["poison"] = 2
    assert _cost(eng, a) == 3
    # 四维降解：敌方每层印记 -1
    a2 = _mk(data, "a2", ["7190240"])
    st, eng = _battle(data, a2, b)
    bm.apply_buff(b, data.buffs["20940010"], data.buff_bases["2094001"], stacks=2)
    assert _cost(eng, a2) == 5
    # 间歇泉：自己每层减益 -1
    a3 = _mk(data, "a3", ["7050570"])
    st, eng = _battle(data, a3, b)
    bm.apply_buff(a3, data.buffs["20070010"], data.buff_bases["2007001"], stacks=2)
    assert _cost(eng, a3) == 2


def test_attacked_cost_rule26(data):
    a = _mk(data, "a", ["7080140"])              # 岩土暴击
    b = _mk(data, "b", [FILLER])
    st, eng = _battle(data, a, b)
    assert _cost(eng, a) == 8
    eng.step(Action("gather"), Action("move", move_slot=0))
    assert _cost(eng, a) == 7


def test_self_debuff_cost_rule29(data):
    a = _mk(data, "a", ["7160370"])              # 蹦跶
    b = _mk(data, "b", [FILLER])
    st, eng = _battle(data, a, b)
    assert _cost(eng, a) == 3
    bm.apply_buff(a, data.buffs["20070010"], data.buff_bases["2007001"], stacks=1)
    assert _cost(eng, a) == 2


def test_enemy_hp_threshold_cost_rule37(data):
    a = _mk(data, "a", ["7190470"])              # 月蚀
    b = _mk(data, "b", [FILLER])
    st, eng = _battle(data, a, b)
    assert _cost(eng, a) == 5
    b.hp = 200
    assert _cost(eng, a) == 2


def test_enemy_fainted_cost_rule40(data):
    a = _mk(data, "a", ["7180380"])              # 限时特惠
    b = _mk(data, "b", [FILLER])
    b2 = _mk(data, "b2", [FILLER])
    st, eng = _battle(data, a, b)
    st.sides["opponent"].team.append(b2)
    b2.hp = 0
    b2.fainted = True
    assert _cost(eng, a) == 5
