"""玩家池效果族回归（2026-11-28 全表审计发现的 13 个 partial 技能）。

覆盖 order 42(形态B)/43/44/47/50/52/57/81/83/88 与 rule 27 之外的玩家技能：
焚毁/焚尽/焚烧烙印/反弹/落井下毒/生日蛋糕/杠杆置换/主轴/极限撕裂/
欺诈契约/隐藏条款/假冒/富养化。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buffs as bm
from roco_arena.engine.effects import EffectContext, EffectResolver


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, moves=("7020360",), hp=600, energy=10):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        base_stats=StatBlock(hp=600, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=hp, max_hp=600, energy=energy,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def _ctx(data, user, target, move, logs=None):
    return EffectContext(user=user, target=target, move=data.moves[move],
                         slot=user.move_slots[0], field=FieldState(), data=data,
                         rng=None, log=(logs.append if logs is not None else (lambda e: None)),
                         state=None)


def _apply(data, user, target, move, effect_id):
    r = EffectResolver()
    r.resolve(_ctx(data, user, target, move), [{"effect_id": effect_id}], moment=None)


def _buff(data, pet, bid, stacks=1):
    bdef = data.buffs[bid]
    base = data.buff_bases[str(bdef["buff_base_ids"][0])]
    return bm.apply_buff(pet, bdef, base, stacks=stacks)


# ---------------- order 42 形态B ----------------

def test_fenhui_converts_enemy_marks_to_spatk(data):
    u = _mk(data, "u", ("7040470",))
    t = _mk(data, "t")
    _buff(data, t, "20210040", 3)                    # 敌方 3 层风起印记
    _apply(data, u, t, "7040470", "1042017")
    assert bm.get_buff(t, "20210040") is None
    inst = bm.get_buff(u, "20011582")
    assert inst is not None and inst.stacks == 3      # 每层 → 魔攻+20%


def test_fenjin_converts_own_marks_to_atk(data):
    u = _mk(data, "u", ("7040680",))
    t = _mk(data, "t")
    _buff(data, u, "20210040", 2)
    _apply(data, u, t, "7040680", "1042015")
    assert bm.get_buff(u, "20210040") is None
    inst = bm.get_buff(u, "20010010")
    assert inst is not None and inst.stacks == 10     # 2 层 × 5 份物攻


def test_fenshao_marker_then_burn(data):
    u = _mk(data, "u", ("7040500",))
    t = _mk(data, "t")
    _buff(data, u, "20210040", 2)
    _buff(data, t, "20210040", 3)
    _apply(data, u, t, "7040500", "1050011")          # 驱散双方印记 → 标记 5 层
    marker = bm.get_buff(u, "20011578")
    assert marker is not None and marker.stacks == 5
    assert bm.get_buff(u, "20210040") is None
    assert bm.get_buff(t, "20210040") is None
    _apply(data, u, t, "7040500", "1042014")          # 标记 → 敌方 5×灼烧/层
    burn = bm.get_buff(t, "20070020")
    assert burn is not None and burn.stacks == 25


# ---------------- order 50 转移 ----------------

def test_rebound_transfers_cute(data):
    u = _mk(data, "u", ("7160190",))
    t = _mk(data, "t")
    _buff(data, u, "21020040", 2)
    _apply(data, u, t, "7160190", "1050006")
    assert bm.get_buff(u, "21020040") is None
    inst = bm.get_buff(t, "21020040")
    assert inst is not None and inst.stacks == 2


# ---------------- order 52 翻倍 ----------------

def test_luojing_doubles_enemy_debuffs(data):
    u = _mk(data, "u", ("7120160",))
    t = _mk(data, "t")
    _buff(data, t, "20010030", 2)                     # 敌方物攻-10% ×2
    _apply(data, u, t, "7120160", "1052003")
    assert bm.get_buff(t, "20010030").stacks == 4


def test_birthday_doubles_own_buffs(data):
    u = _mk(data, "u", ("7160160",))
    t = _mk(data, "t")
    _buff(data, u, "20010010", 2)
    _apply(data, u, u, "7160160", "1052006")     # 自身技：target=自己
    assert bm.get_buff(u, "20010010").stacks == 4


# ---------------- order 57 / 83 ----------------

def test_leverage_gains_energy_and_swaps(data):
    u = _mk(data, "u", ("7040200", "7070050", "7020780"))
    u.move_slots[1].slot_index = 1
    t = _mk(data, "t")
    before = [s.move.skill_id for s in u.move_slots]
    u.energy = 5
    r = EffectResolver()
    ctx = EffectContext(user=u, target=t, move=data.moves["7070050"],
                        slot=u.move_slots[1], field=FieldState(), data=data,
                        rng=None, log=lambda e: None, state=None)
    r.resolve(ctx, [{"effect_id": "1057002"}], moment=None)
    after = [s.move.skill_id for s in u.move_slots]
    assert u.energy == 7
    assert before != after and after[0] == before[2]


def test_spindle_locks_position(data):
    u = _mk(data, "u", ("7070160",))
    _apply(data, u, _mk(data, "t"), "7070160", "1083001")
    assert u.move_slots[0].position_locked is True


# ---------------- order 43 / 44 / 47 / 88 ----------------

def test_extreme_tear_self_debuff_above_half(data):
    u = _mk(data, "u", ("7180130",), hp=600)
    _apply(data, u, _mk(data, "t"), "7180130", "1043003")
    assert bm.get_buff(u, "20010030") is not None
    assert bm.get_buff(u, "20010040") is not None


def test_fraud_contract_swaps_buffs(data):
    u = _mk(data, "u", ("7180180",))
    t = _mk(data, "t")
    _buff(data, u, "20010010", 1)
    _buff(data, t, "20010020", 2)
    _apply(data, u, t, "7180180", "1044002")
    assert bm.get_buff(t, "20010010") is not None
    assert bm.get_buff(u, "20010020") is not None


def test_hidden_clause_swaps_skills(data):
    u = _mk(data, "u", ("7180200", "7020360"))
    t = _mk(data, "t", ("7040200", "7020780"))
    _apply(data, u, t, "7180200", "1047002")
    assert [s.move.skill_id for s in u.move_slots] == ["7040200", "7020780"]
    assert [s.move.skill_id for s in t.move_slots] == ["7180200", "7020360"]


def test_fake_copies_hp_ratio(data):
    u = _mk(data, "u", ("7180440",), hp=600)
    t = _mk(data, "t", hp=300)
    _apply(data, u, t, "7180440", "1088001")
    assert u.hp == 300


# ---------------- order 81 场下回能 ----------------

def test_nourish_bench_energy(data):
    u = _mk(data, "u", ("7030510",), energy=10)
    bench = _mk(data, "bench", energy=0)
    foe = _mk(data, "foe")
    st = BattleState(battle_id="t81", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [u, bench], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [foe], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    r = EffectResolver()
    ctx = EffectContext(user=u, target=foe, move=data.moves["7030510"],
                        slot=u.move_slots[0], field=st.field, data=data,
                        rng=None, log=lambda e: None, state=st, user_side="player")
    for ref in data.moves["7030510"].effects:
        r.resolve(ctx, [ref], moment=None)
    assert bench.energy == 3
    assert u.energy == 10                          # 自己不加
