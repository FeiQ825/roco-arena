"""order 43（ET_BUFF_BY_HP）：按血量条件施加 payload。

官方结构（E0）：[阈值万分比],[高于阈值载荷],[目标码],[低于阈值载荷],[目标码]。
目标码是占位技能 2999xxx 的 desc：299901 对自己赋予 BUFF / 299902 对对手赋予 BUFF /
299903 对自己赋予 EFFECT / 299904 对对手赋予 EFFECT。
载荷里 buff 出现几次就挂几层；effect 递归执行（可继续按阈值分支）。

官方 desc 锚点：
- 撕咬 7180110「3 连击，若自己生命低于 50%，本次技能连击数 +2」
- 极限撕裂 7180130「若自己生命高于 50%，使用后自己获得双攻 -50%」
- 困兽 7180410「若自己生命低于 50%，本次攻击吸血 50%」
- 嫁祸链 1043005 → 1043006 → 1043007「每失去 25% 生命，连击数 +2」（+2 / +4 / +6）
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine.effects import EffectContext
from roco_arena.engine.state import Action

BITE = "7180110"        # 撕咬
TEAR = "7180130"        # 极限撕裂
TRAP = "7180410"        # 困兽
COMBO_BUFF = "21080150"     # 连击数（order108 属性码 3）


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, move, spd=50, hp=600):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        base_stats=StatBlock(hp=hp, atk=100, defense=100, spatk=100, spdef=100, speed=spd),
        hp=hp, max_hp=hp, energy=10,
        move_slots=[MoveSlot(data.moves[move], 0)],
    )


def _state(data, a, b):
    st = BattleState(battle_id="t43hp", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    return st


def _run(data, move, hp_frac):
    a = _mk(data, "a", move, spd=200)
    b = _mk(data, "b", "7020360", spd=10, hp=2000)
    st = _state(data, a, b)
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    a.hp = int(a.max_hp * hp_frac)
    n0 = len(st.events)
    eng.step(Action("move", move_slot=0), Action("gather"))
    return a, b, st.events[n0:]


def _stacks(pet, buff_id):
    return sum(x.stacks for x in pet.active_buffs if x.buff_id == buff_id)


def _resolve(data, st, eng, user, target, effect_id):
    ctx = EffectContext(user=user, target=target, move=data.moves["7020360"], slot=None,
                        field=st.field, data=data, rng=eng.rng, log=eng.log,
                        state=st, user_side="player")
    n0 = len(st.events)
    eng.effect_resolver.resolve(ctx, [{"effect_id": effect_id}], moment=None)
    return st.events[n0:]


def test_rule_parsed(data):
    r = bo.order43_hp_rule(data, data.moves[BITE])
    assert r and r["threshold"] == 5000
    assert r["below"]["effects"] == ["1032002"] and r["below"]["target"] == "self"
    assert r["above"] == {"buffs": [], "effects": [], "target": "self"}

    r2 = bo.order43_hp_rule(data, data.moves[TEAR])
    assert r2 and r2["above"]["buffs"] == ["20010030"] * 5 + ["20010040"] * 5
    assert r2["below"]["buffs"] == [] and r2["below"]["effects"] == []

    r3 = bo.order43_hp_rule(data, data.moves[TRAP])
    assert r3 and r3["below"]["buffs"] == ["20540023"] and r3["above"]["buffs"] == []


def test_turn_side_only_takes_refs_the_resolver_skips(data):
    """cm=11 的 order43 引用由解释器执行；turn 侧只接 cm=7，否则同一行挂两次。"""
    assert bo.order43_hp_rule(data, data.moves[TEAR], moments={7}) is None
    assert bo.order43_hp_rule(data, data.moves[BITE], moments={7}) is not None


def test_bite_extra_hits_when_low_hp(data):
    """低血 3 连击 → 5 连击。"""
    a, b, evs = _run(data, BITE, 0.3)
    seg = [e.get("segments") for e in evs if e.get("kind") == "damage_dealt"]
    assert seg and seg[0] == 5
    assert any(e.get("kind") == "hp_condition_payload" for e in evs)


def test_bite_normal_when_high_hp(data):
    a, b, evs = _run(data, BITE, 0.8)
    seg = [e.get("segments") for e in evs if e.get("kind") == "damage_dealt"]
    assert seg and seg[0] == 3
    assert not any(e.get("kind") == "hp_condition_payload" for e in evs)


def test_tear_debuff_when_high_hp(data):
    """官方：双攻 -50% = 物攻降 ×5 + 魔攻降 ×5；只允许施加一次。"""
    a, b, evs = _run(data, TEAR, 0.8)
    assert _stacks(a, "20010030") == 5 and _stacks(a, "20010040") == 5
    applied = [e for e in evs if e.get("kind") in ("hp_condition_payload", "hp_threshold_payload")]
    assert len(applied) == 1 and applied[0]["branch"] == "above"


def test_tear_no_debuff_when_low_hp(data):
    a, b, evs = _run(data, TEAR, 0.3)
    assert not any(x.buff_id in ("20010030", "20010040") for x in a.active_buffs)


def test_trap_lifesteal_only_when_low_hp(data):
    """困兽：低于 50% 才有吸血 50%（20540023）；高血不触发。

    旧实现把 299901 当"高于阈值"比较码，分支取反：高血挂吸血、低血什么都不给。
    """
    a, b, evs = _run(data, TRAP, 0.3)
    assert _stacks(a, "20540023") == 1
    assert any(e.get("kind") == "hp_condition_payload" and e.get("branch") == "below"
               for e in evs)

    a, b, evs = _run(data, TRAP, 0.8)
    assert _stacks(a, "20540023") == 0
    assert not any(e.get("kind") == "hp_condition_payload" for e in evs)


@pytest.mark.parametrize("hp_frac,tier", [(0.9, 0), (0.6, 2), (0.4, 4), (0.2, 6)])
def test_jia_huo_chain_tiers(data, hp_frac, tier):
    """嫁祸链 1043005 → 1043006 → 1043007：每失去 25% 生命连击 +2 / +4 / +6。"""
    a = _mk(data, "a", "7020360", spd=200)
    b = _mk(data, "b", "7020360", spd=10, hp=2000)
    st = _state(data, a, b)
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    a.hp = int(a.max_hp * hp_frac)
    evs = _resolve(data, st, eng, a, b, "1043005")
    assert _stacks(a, COMBO_BUFF) == tier
    assert not any(e.get("kind") in ("effect_failed", "effect_unresolved") for e in evs)


def test_order43_target_codes_route_payload(data):
    """目标码按占位技能 desc 路由（E0）：299904 对对手赋予 EFFECT / 299902 对对手赋予 BUFF /
    299901 对自己赋予 BUFF。

    1043001 没有任何引用方，这里只拿它验证结构路由：高于 50% → 中毒给对手；
    低于 → 最好的伙伴给对手。旧实现只认 299901，给对手的分支整行丢弃。
    """
    rule = bo.order43_parse(data, [p["params"] for p in data.effects["1043001"]["effect_param"]])
    assert rule["above"]["target"] == "enemy" and rule["below"]["target"] == "enemy"
    assert bo.order43_parse(data, [[5000], [20010030], [299901], [20540023], [299901]])["below"]["target"] == "self"

    a = _mk(data, "a", "7020360", spd=200)
    b = _mk(data, "b", "7020360", spd=10, hp=2000)
    st = _state(data, a, b)
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()

    a.hp = int(a.max_hp * 0.8)
    evs = _resolve(data, st, eng, a, b, "1043001")
    assert _stacks(b, "20070010") == 1 and _stacks(a, "20070010") == 0
    assert any(e.get("kind") == "hp_threshold_payload" and e.get("target") == "b" for e in evs)

    b.active_buffs.clear()
    a.hp = int(a.max_hp * 0.4)
    evs = _resolve(data, st, eng, a, b, "1043001")
    assert _stacks(b, "20070010") == 0 and _stacks(b, "20010011") == 1
