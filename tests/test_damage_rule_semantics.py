"""伤害插件族语义回归（第三方审计 2026-11-28 指出的 P0/P1/P2 项）。

官方 desc 锚点：
- rule 18 穿膛/背袭：判**敌方**能量（E0）
- rule 36 是三种语义：魔能爆消耗能量 / 逆袭「能耗每+1 威力+50」/ 涌泉·叠浪「能耗每-1 威力+10」
- rule 35 以重制重「敌方体重越高威力越高」——档位表本身方向已给，不能落 else 恒 80
- rule 10 燃尽判**敌方**失去生命；垂死反击/血契/彗星判自己
- rule 32 落雷「每次入场永久+40」——entry_count 必须有人驱动
- rule 9 能量刃「每应对成功1次永久+90」——counter_successes 必须有人驱动
- rule 19 资源码 26 = 敌方印记层数
- rule 4/13「每次使用后」= 行动前次数，首次不吃加成
- rule 29 应对冻结翻倍只结算一次（不在伤害函数里改状态）
- 估算路径 dry_run：不得扣能量/改状态
"""

from __future__ import annotations

import random

import pytest

from roco_arena.engine import EngineData, FieldState, StatBlock
from tests.helpers import make_battle, make_pet
from roco_arena.engine import buffs as bm
from roco_arena.engine.damage import DamageContext, DamageModel
from roco_arena.engine.state import Action


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


_FIXED_STATS = StatBlock(hp=600, atk=100, defense=100,
                         spatk=100, spdef=100, speed=50)


def _mk(data, iid, moves=("7020360",), energy=10, hp=600, weight=None):
    return make_pet(data, "3001", iid, moves, energy=energy, hp=hp,
                    stats=_FIXED_STATS, weight_kg=weight)


def _battle(data, a, b):
    return make_battle(data, a, b)


def _power(data, move_id, att, dfn, **kw):
    model = DamageModel(data, {"damage": {"stab": 1.0}})
    ctx = DamageContext(attacker=att, defender=dfn, move=data.moves[move_id],
                        slot=att.move_slots[0], field=FieldState(), data=data,
                        rng=random.Random(1), **kw)
    return model.compute(ctx).power


# ---------------- rule 18 ----------------

def test_rule18_reads_defender_energy(data):
    att = _mk(data, "a", ("7170110",), energy=0)      # 背袭
    high = _mk(data, "b1", energy=10)
    zero = _mk(data, "b2", energy=0)
    assert _power(data, "7170110", att, high) == 40.0      # 敌方 10 能量 → 不触发
    assert _power(data, "7170110", att, zero) == 800.0     # 敌方 0 能量 → 20×
    # 自己能量不参与判定
    rich = _mk(data, "a2", ("7170110",), energy=10)
    assert _power(data, "7170110", rich, high) == 40.0


# ---------------- rule 36 ----------------

def test_rule36_counter_cost_up_no_energy_loss(data):
    att = _mk(data, "a", ("7021150",), energy=10)      # 逆袭 基础能耗 1
    dfn = _mk(data, "b")
    assert _power(data, "7021150", att, dfn, actual_cost=1) == 55.0
    assert _power(data, "7021150", att, dfn, actual_cost=3) == 155.0
    assert att.energy == 10                            # 不消耗能量


def test_rule36_cost_down(data):
    att = _mk(data, "a", ("7050390",), energy=10)      # 涌泉 基础能耗 6
    dfn = _mk(data, "b")
    assert _power(data, "7050390", att, dfn, actual_cost=6) == 90.0
    assert _power(data, "7050390", att, dfn, actual_cost=4) == 110.0
    assert att.energy == 10


def test_rule36_manengbao_consumes_and_dry_run_does_not(data):
    att = _mk(data, "a", ("7020550",), energy=10)
    dfn = _mk(data, "b")
    assert _power(data, "7020550", att, dfn) == 2000.0
    assert att.energy == 0
    att2 = _mk(data, "a2", ("7020550",), energy=10)
    assert _power(data, "7020550", att2, dfn, dry_run=True) == 2000.0
    assert att2.energy == 10                           # 估算不扣能量


# ---------------- rule 35 ----------------

def test_rule35_heavy_beats_heavy_scales_with_defender_weight(data):
    att = _mk(data, "a", ("7021000",), weight=100)     # 以重制重
    light = _mk(data, "b1", weight=5)
    heavy = _mk(data, "b2", weight=120)
    assert _power(data, "7021000", att, light) == 90.0
    assert _power(data, "7021000", att, heavy) == 160.0


# ---------------- rule 10 ----------------

def test_rule10_prophet_of_ruin_reads_enemy_hp(data):
    att = _mk(data, "a", ("7040460",))                 # 燃尽
    dfn = _mk(data, "b", hp=600)
    full = _power(data, "7040460", att, dfn)
    dfn.hp = 100
    hurt = _power(data, "7040460", att, dfn)
    assert full == 155.0
    assert hurt == 75.0                                # 80% 失去 → -10×8


def test_rule10_self_subject_still_attacker(data):
    att = _mk(data, "a", ("7020560",), hp=600)         # 垂死反击（自己）
    dfn = _mk(data, "b")
    att.hp = 300
    assert _power(data, "7020560", att, dfn) == 80.0 + 5 * 10


# ---------------- rule 32 ----------------

def test_rule32_entry_count_drives_power(data):
    a = _mk(data, "a", ("7110230",))                   # 落雷
    b = _mk(data, "b")
    st, eng = _battle(data, a, b)
    assert a.move_slots[0].entry_count == 1
    assert _power(data, "7110230", a, b) == 75.0       # 35 + 40
    # 换下再上：入场次数 +1
    st.sides["player"].team.append(_mk(data, "bench"))
    eng.step(Action("switch", switch_slot=0 + 1), Action("gather"))
    st2 = st.sides["player"]
    st2.active_index = 0
    eng.features.on_enter("player")
    assert a.move_slots[0].entry_count == 2


# ---------------- rule 9 ----------------

def test_rule9_counter_success_drives_power(data):
    """能量刃本身不是应对技：精灵用别的应对技成功后，能量刃永久 +90。"""
    a = _mk(data, "a", ("7090140", "7020570"))         # 极寒领域(应对状态) + 能量刃
    b = _mk(data, "b", ("7020630",))                   # 魔法增效（状态技）
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    assert a.counter_successes == 1
    assert _power(data, "7020570", a, b) == 80.0 + 90.0


# ---------------- rule 19 ----------------

def test_rule19_mark_stacks(data):
    att = _mk(data, "a", ("7190440",))                 # 天体吸积
    dfn = _mk(data, "b")
    bm.apply_buff(dfn, data.buffs["20210040"], data.buff_bases["2021004"], stacks=3)
    assert _power(data, "7190440", att, dfn) == 20.0 + 20.0 * 3


# ---------------- rule 4 / 13 使用后 ----------------

def test_rule4_first_use_has_no_growth(data):
    a = _mk(data, "a", ("7040200",))                   # 吹火 50 +20/次
    b = _mk(data, "b")
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    p1 = [e for e in st.events if e.get("kind") == "damage_dealt"][-1]["power"]
    eng.step(Action("move", move_slot=0), Action("gather"))
    p2 = [e for e in st.events if e.get("kind") == "damage_dealt"][-1]["power"]
    assert p1 == 50.0
    assert p2 == 70.0


# ---------------- rule 29 冻结翻倍只一次 ----------------

def test_rule29_freeze_double_once_per_action(data):
    a = _mk(data, "a", ("7090140",))                   # 极寒领域（应对状态）
    b = _mk(data, "b", ("7020630",))
    b.statuses["freeze"] = 2
    a.combo_count = 2                                  # 强制 3 段
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    seg = [e for e in st.events if e.get("kind") == "damage_dealt"][-1]["segments"]
    assert seg == 3
    assert b.statuses["freeze"] == 4                   # 只翻一次，不是 2→4→8
    assert any(e.get("kind") == "freeze_doubled" for e in st.events)


# ---------------- 估算路径无副作用 ----------------

def test_estimate_has_no_side_effects(data):
    a = _mk(data, "a")
    b = _mk(data, "b", ("7020550",), energy=10)        # 魔能爆
    st, eng = _battle(data, a, b)
    eng._estimate_max_incoming("player")
    assert b.energy == 10


# ---------------- 彗星 使用后消耗全部生命 ----------------

def test_comet_consumes_all_hp(data):
    a = _mk(data, "a", ("7021060",))                   # 彗星
    b = _mk(data, "b")
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert a.hp == 0 or a.fainted
    assert any(e.get("kind") == "self_hp_consumed" for e in st.events)
