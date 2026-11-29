"""order 76 混血 / order 136 萌化层数 / order 133 周末分支。

官方 desc（E0）：
  7060270 色散「对混血精灵造成伤害+50%」→ 2076005 [5],[0],[1],[5000]
  200192 绒粉星光「敌方血脉是非本系的系别血脉 → 威力+100%」→ 2076004 [5],[0],[1],[10000]
  200182 无忧无虑「可获得的萌化层数不受限制」（默认上限 1，E2 反推）
  200288 拉拉队长「萌化状态下再获得萌化会解除萌化」
  200269 张弛有度 容器 2133001/2133002：1=周末→双攻+40% / 2=其他时间→双防+40%
"""

from __future__ import annotations

import random

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine import buffs as bm
from roco_arena.engine.damage import DamageContext, DamageModel
from roco_arena.engine.effects import EffectContext, EffectResolver

FILLER = "7020360"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, moves, ability=None, blood=None, elements=None):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60,
        elements=elements or [], ability_id=ability, blood_id=blood,
        base_stats=StatBlock(hp=600, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=600, max_hp=600, energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def _battle(data, a, b, rules=None):
    st = BattleState(battle_id="t", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


# ---------------- order 76 ----------------

def test_mixed_blood_detection(data):
    mixed = _mk(data, "m", [FILLER], blood="3", elements=["水"])     # 火血脉 + 水精灵
    pure = _mk(data, "p", [FILLER], blood="4", elements=["水"])      # 水血脉 + 水精灵
    assert bo.is_mixed_blood(data, mixed) is True
    assert bo.is_mixed_blood(data, pure) is False


def test_sediment_50pct_vs_mixed(data):
    a = _mk(data, "a", ["7060270"])
    b = _mk(data, "b", [FILLER], blood="3", elements=["水"])
    st, eng = _battle(data, a, b)
    model = DamageModel(data, {"damage": {"stab": 1.0}})
    move = data.moves["7060270"]
    ctx = DamageContext(attacker=a, defender=b, move=move, slot=None,
                        field=st.field, data=data, rng=random.Random(1))
    d1 = model.compute(ctx).damage
    b.blood_id = "4"
    ctx2 = DamageContext(attacker=a, defender=b, move=move, slot=None,
                         field=st.field, data=data, rng=random.Random(1))
    d2 = model.compute(ctx2).damage
    assert d1 > d2 * 1.3


def test_fluff_starlight_100pct(data):
    a = _mk(data, "a", [FILLER], ability="200192")
    b = _mk(data, "b", [FILLER], blood="3", elements=["水"])
    st, eng = _battle(data, a, b)
    assert bo.order76_bonus_bp(data, a, b, data.moves[FILLER]) == 10000


# ---------------- order 136 ----------------

def _apply_buff_via_resolver(data, user, target, bid):
    r = EffectResolver()
    ctx = EffectContext(user=user, target=target, move=data.moves[FILLER],
                        slot=None, field=FieldState(), data=data, rng=None,
                        log=lambda e: None)
    for _ in range(2):
        r.resolve(ctx, [{"effect_id": bid}], moment=None)


def test_cute_default_cap_one(data):
    user = _mk(data, "u", [FILLER])
    target = _mk(data, "t", [FILLER])
    _apply_buff_via_resolver(data, user, target, "20010791")
    inst = bm.get_buff(target, "20010791")
    assert inst is not None and inst.stacks == 1


def test_cute_uncapped_feature(data):
    user = _mk(data, "u", [FILLER])
    target = _mk(data, "t", [FILLER], ability="200182")
    _apply_buff_via_resolver(data, user, target, "20010791")
    inst = bm.get_buff(target, "20010791")
    assert inst.stacks == 2


def test_cute_dispelled_by_cheerleader(data):
    user = _mk(data, "u", [FILLER])
    target = _mk(data, "t", [FILLER], ability="200288")
    _apply_buff_via_resolver(data, user, target, "20010791")
    assert bm.get_buff(target, "20010791") is None


# ---------------- order 133 ----------------

def test_relaxed_weekend_attack_vs_weekday_defense(data, monkeypatch):
    a = _mk(data, "a", [FILLER], ability="200269")
    b = _mk(data, "b", [FILLER])
    monkeypatch.setenv("ROCO_GAME_TIME", "weekend")
    st, eng = _battle(data, a, b)
    assert abs(a.stages.get("atk", 0) - 0.4) < 1e-9
    assert abs(a.stages.get("defense", 0)) < 1e-9

    a2 = _mk(data, "a2", [FILLER], ability="200269")
    monkeypatch.setenv("ROCO_GAME_TIME", "weekday")
    st2, eng2 = _battle(data, a2, b)
    assert abs(a2.stages.get("defense", 0) - 0.4) < 1e-9
    assert abs(a2.stages.get("atk", 0)) < 1e-9
