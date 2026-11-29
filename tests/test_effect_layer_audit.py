"""效果/状态层审计回归（第三方 2026-11-28 指出的写入错误）。

覆盖：
- 状态双表示不再膨胀（buff 总层数被当增量加进 statuses）
- 1001 ET_DAM 血量操作 sub=2 只设置一次（旧实现设置后再扣差值）
- tick_buffs 先判寄生免疫、再走 take_damage（置 fainted）
- apply_buff 合并全部 base 参数、重复施加刷新 source_uid
- 印记随换人转移到入场精灵（官方印记属于队伍）
- order 35 target 0/1=自己，2/3=敌方
- _status_of_buff 精确匹配（子串 2001158 不命中 20011586）
- 1053 分支执行后 return（不再记 effect_unresolved）
- resolve 单条异常不中断其余引用
- trigger_type=7 多组参数里的 effect 引用会被执行
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine.buffs import BuffInstance
from roco_arena.engine import buffs as bm
from roco_arena.engine import marks as markmod
from roco_arena.engine.effects import EffectContext, EffectResolver, _status_of_buff
from roco_arena.engine.state import Action


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, moves=("7020360",), hp=600, ability=None):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=600, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=hp, max_hp=600, energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def _ctx(data, user, target, log=None):
    return EffectContext(user=user, target=target, move=data.moves["7020360"],
                         slot=None, field=FieldState(), data=data, rng=None,
                         log=log or (lambda e: None))


# ---------------- 状态双表示 ----------------

def test_status_does_not_inflate(data):
    u = _mk(data, "u")
    t = _mk(data, "t")
    r = EffectResolver()
    for _ in range(3):
        r.resolve(_ctx(data, u, t), [{"effect_id": "20070010"}], moment=None)
    assert bm.get_buff(t, "20070010").stacks == 3
    assert t.statuses["poison"] == 3          # 不是 1→3→6


# ---------------- 1001 血量操作 ----------------

def test_hp_set_applies_once(data):
    """疏松 1001004「以50%生命开始战斗」：对自己设置 600→300，只设置一次。"""
    u = _mk(data, "u", hp=600)
    t = _mk(data, "t", hp=600)
    EffectResolver().resolve(_ctx(data, u, t), [{"effect_id": "1001004"}], moment=None)
    assert u.hp == 300
    assert t.hp == 600


# ---------------- tick_buffs ----------------

def test_tick_respects_parasite_immunity(data):
    t = _mk(data, "t", hp=600)
    t.ability_state["immune_parasite"] = True
    t.active_buffs.append(BuffInstance(buff_id="20050020", name_zh="寄生",
                                       polarity="negative", stacks=1,
                                       params=[0, 200, 10000, 0, 100]))
    bm.tick_buffs(t, data, lambda e: None)
    assert t.hp == 600


def test_tick_marks_fainted_via_take_damage(data):
    t = _mk(data, "t", hp=10)
    t.active_buffs.append(BuffInstance(buff_id="20050020", name_zh="寄生",
                                       polarity="negative", stacks=1,
                                       params=[0, 200, 10000, 0, 100]))
    outs = []
    bm.tick_buffs(t, data, outs.append)
    assert t.fainted is True and t.hp == 0
    assert any(e["kind"] == "buff_tick" for e in outs)


# ---------------- apply_buff 多 base / 刷新 ----------------

def test_apply_buff_merges_all_bases(data):
    t = _mk(data, "t")
    bdef = data.buffs["20011539"]              # 4 个 base（物攻/魔攻 ×4 = +40%）
    first = data.buff_bases[str(bdef["buff_base_ids"][0])]
    inst = bm.apply_buff(t, bdef, first, stacks=1, source_uid="a")
    single_len = sum(len(p.get("params") or [])
                     for p in first.get("buffbase_param") or [])
    assert len(inst.params) > single_len
    inst2 = bm.apply_buff(t, bdef, first, stacks=1, source_uid="b")
    assert inst2.source_uid == "b"             # 刷新来源


# ---------------- 印记换人 ----------------

def test_marks_follow_switch(data):
    a = _mk(data, "a")
    bench = _mk(data, "bench")
    b = _mk(data, "b")
    st = BattleState(battle_id="tm", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a, bench], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    bm.apply_buff(a, data.buffs["20210040"], data.buff_bases["2021004"], stacks=2)
    eng.step(Action("switch", switch_slot=1), Action("gather"))
    assert bm.get_buff(a, "20210040") is None
    moved = bm.get_buff(bench, "20210040")
    assert moved is not None and moved.stacks == 2
    assert any(e.get("kind") == "team_marks_carried" for e in st.events)


# ---------------- order 35 target ----------------

def test_order35_target_self_and_enemy(data):
    from roco_arena.engine.buff_dsl import BuffDsl
    dsl = BuffDsl(data, rng=None)
    owner = _mk(data, "o")
    enemy = _mk(data, "e")
    # 助燃 200146：火系技能后自己获得双攻（target=0）
    buff = next(bid for bid, b in data.buffs.items()
                if any((data.buff_bases.get(str(x)) or {}).get("id") == 2035018
                       for x in b.get("buff_base_ids") or []))
    bm.apply_buff(owner, data.buffs[buff], data.buff_bases["2035018"], stacks=1)
    dsl.run_after_skill(owner, enemy, data.moves["7040200"], lambda e: None)
    assert bm.get_buff(owner, "20011521") is not None
    assert bm.get_buff(enemy, "20011521") is None


# ---------------- 状态精确匹配 ----------------

def test_status_id_match_is_exact(data):
    # 用不存在的 9 位测试 id，避免与真实状态（20011586=引电）冲突
    data.statuses.setdefault("_audit_status", {
        "official": {"buff_id": "99999990 99999991"}})
    try:
        assert _status_of_buff(data, "99999991") == "_audit_status"
        assert _status_of_buff(data, "9999999") is None     # 子串不命中
    finally:
        data.statuses.pop("_audit_status", None)


# ---------------- 1053 不落 unresolved ----------------

def test_1053_returns_without_unresolved(data):
    logs = []
    u = _mk(data, "u")
    t = _mk(data, "t")                          # 无源 buff → source_stack_zero
    EffectResolver().resolve(_ctx(data, u, t, logs.append),
                             [{"effect_id": "1053001"}], moment=None)
    kinds = [e["kind"] for e in logs]
    assert "source_stack_zero" in kinds
    assert "effect_unresolved" not in kinds


# ---------------- resolve 异常隔离 ----------------

def test_resolve_isolates_failures(data, monkeypatch):
    u = _mk(data, "u")
    t = _mk(data, "t")
    r = EffectResolver()
    logs = []
    calls = {"n": 0}
    orig = EffectResolver._apply_official_buff

    def boom(self, ctx, buff_def, ref):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("boom")
        return orig(self, ctx, buff_def, ref)

    monkeypatch.setattr(EffectResolver, "_apply_official_buff", boom)
    r.resolve(_ctx(data, u, t, logs.append),
              [{"effect_id": "20010010"}, {"effect_id": "20010020"}], moment=None)
    assert any(e["kind"] == "effect_failed" for e in logs)
    assert bm.get_buff(t, "20010020") is not None    # 第二条继续执行


# ---------------- tt=7 多组参数 ----------------

def test_tt7_reads_all_param_groups(data):
    """buff 20230540 的 effect 引用在第 6 组（旧实现只读第 0 组）。"""
    owner = _mk(data, "o")
    bm.apply_buff(owner, data.buffs["20230540"], data.buff_bases["2023054"], stacks=1)
    b = _mk(data, "b")
    st = BattleState(battle_id="tt7", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [owner], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    eng.features.on_turn_end("player")
    assert any(e.get("effect_id") == "1004021"
               and e.get("kind") == "buff_turn_end_effect" for e in st.events)


# ---------------- 概率效果按 rng 掷 ----------------

def test_buff_success_rate_rolls_with_rng(data):
    """success_rate=0 + 有 rng → 必定抵抗；不传 rng（纯审计）按必中。"""
    import random
    u = _mk(data, "u")
    t = _mk(data, "t")
    logs = []
    ctx = EffectContext(user=u, target=t, move=data.moves["7020360"], slot=None,
                        field=FieldState(), data=data, rng=random.Random(1),
                        log=logs.append)
    EffectResolver().resolve(ctx, [{"effect_id": "20010010",
                                    "success_rate": 0}], moment=None)
    assert bm.get_buff(t, "20010010") is None
    assert any(e["kind"] == "buff_resisted" for e in logs)
    # 无 rng → 必中（审计/估算路径）
    EffectResolver().resolve(_ctx(data, u, t),
                             [{"effect_id": "20010010", "success_rate": 0}],
                             moment=None)
    assert bm.get_buff(t, "20010010") is not None


# ---------------- order 107 技能行 refs（生产 NameError 回归） ----------------

def test_payload_families_107_with_move(data):
    """提气 7880033 的 order107 在技能行：_apply_payload_families 必须接受 move。"""
    a = _mk(data, "a", ability="7880033")
    b = _mk(data, "b")
    st = BattleState(battle_id="t107b", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    eng._turn_meta["opponent"] = {"switched": True}
    move = data.moves["7140280"]                 # 提气（带 107 规则）
    eng._apply_payload_families("player", "opponent", a.move_slots[0], True, move)
    assert any(e.get("kind") == "buff_applied" and e.get("buff_id") == "21070040"
               for e in st.events)
