"""2026-11-29 审计修复回归：只用官方表/官方枚举可自证的规则。

覆盖：
- P0-1 BFT_ATTR_CHANGE(order1) 过滤：中毒/灼烧不再污染六维
- P0-2 生产 runner 必须执行 battle_start（印记模式 + 登场特性）
- P0-3 无 instance_id 时的稳定回退键（不用 id(m) 内存地址）
- P1-2 引电 status 键统一为 charge（官方 buff 20011586）
- P1-3 状态系别免疫（毒/火/草/冰，BUFF_CONF desc）
- P1-4 极性轴 = BUFF_CONF.type + BUFF_TYPE_CONF（不是 type_id）
"""

from __future__ import annotations

import sqlite3

import pytest

from roco_arena.engine import EngineData
from roco_arena.engine import buffs as bm
from roco_arena.engine.effects import EffectContext, stat_attrs_of
from roco_arena.engine.state import Action
from tests.helpers import make_battle, make_pet


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _resolve_buff(data, eng, st, user, target, buff_id):
    ctx = EffectContext(user=user, target=target, move=data.moves["7020360"],
                        slot=None, field=st.field, data=data, rng=eng.rng,
                        log=st.events.append, state=st, user_side="player")
    eng.effect_resolver.resolve(
        ctx, [{"effect_id": buff_id, "result_target_type": 2}], moment=None)
    return ctx


# ---------------- P0-1 ----------------

def test_stat_attrs_only_reads_attr_change_order(data):
    """中毒 base order7 的 [2],[2],[300] 不是物攻 +3%。"""
    assert stat_attrs_of(data, data.buffs["20070010"]) == []
    attrs = stat_attrs_of(data, data.buffs["20010010"])   # order1 物攻+10%
    assert attrs and attrs[0]["stat"] == "atk"
    assert attrs[0]["per_level_bp"] == 1000


def test_poison_does_not_change_stats(data):
    a = make_pet(data, "3006", "a", ["7020360"], elements=["火"])
    b = make_pet(data, "3002", "b", ["7020360"], elements=["水"])
    st, eng = make_battle(data, a, b)
    before = dict(b.stages)
    _resolve_buff(data, eng, st, a, b, "20070010")
    assert any(x.buff_id == "20070010" for x in b.active_buffs)
    assert b.stages == before, "中毒不应修改六维等级"


# ---------------- P0-2 / P0-3（DB 路径） ----------------

def test_service_battle_starts_with_battle_start(db_file):
    from roco_arena.services import BattleService, TeamService
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    try:
        teams = TeamService(conn)
        a = teams.generate(20261129, 3, "A")
        b = teams.generate(20261130, 3, "B")
        svc = BattleService(conn)
        summary = svc.start({"team_a": a["team_id"], "team_b": b["team_id"],
                             "mode": "6001", "seed": 7})
        events = svc.events(summary["battle_id"])
    finally:
        conn.close()
    assert events and events[0]["kind"] == "battle_start"
    assert summary["state_hash"]    # 正常结算并落库


def test_combatant_fallback_instance_id_is_stable(db_file):
    """两个内容相同的 dict 必须得到同一个实例键（旧实现 id(m) 会不同）。"""
    from roco_arena.services import BattleService
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    try:
        move_id = conn.execute("SELECT move_id FROM learnsets LIMIT 1").fetchone()[0]
        svc = BattleService(conn)
        data = svc._engine_data()
        m1 = {"species_id": "NO.037", "moves": [move_id], "level": 60}
        m2 = dict(m1)
        c1 = svc._combatant_from_member(m1, data)
        c2 = svc._combatant_from_member(m2, data)
    finally:
        conn.close()
    assert c1.instance_id == c2.instance_id


# ---------------- P1-2 ----------------

def test_charge_status_ticks_official_damage(data):
    a = make_pet(data, "3006", "a", ["7020360"], elements=["火"])
    b = make_pet(data, "3002", "b", ["7020360"], elements=["水"])
    st, eng = make_battle(data, a, b)
    st.field.weather = "thunder"
    st.field.weather_turns = 8
    hp0 = a.hp

    eng.step(Action("gather"), Action("gather"))
    assert a.statuses.get("charge") == 1
    eng.step(Action("gather"), Action("gather"))
    assert a.statuses.get("charge") == 0
    assert a.hp == hp0 - int(a.max_hp * 0.25)
    ticks = [e for e in st.events if e.get("kind") == "status_ticked"
             and e.get("status") == "charge"]
    assert ticks and ticks[-1]["consumed"] == 2


def test_charge_immunity_for_electric(data):
    a = make_pet(data, "3006", "a", ["7020360"], elements=["电"])
    b = make_pet(data, "3002", "b", ["7020360"], elements=["水"])
    st, eng = make_battle(data, a, b)
    st.field.weather = "thunder"
    st.field.weather_turns = 8
    eng.step(Action("gather"), Action("gather"))
    assert a.statuses.get("charge", 0) == 0


# ---------------- P1-3 ----------------

def test_poison_element_immunity(data):
    a = make_pet(data, "3006", "a", ["7020360"], elements=["火"])
    toxic = make_pet(data, "3017", "t", ["7020360"], elements=["草", "毒"])
    st, eng = make_battle(data, a, toxic)
    _resolve_buff(data, eng, st, a, toxic, "20070010")
    assert not any(x.buff_id == "20070010" for x in toxic.active_buffs)
    assert any(e.get("kind") == "buff_immune_element"
               and e.get("status") == "poison" for e in st.events)


@pytest.mark.parametrize("buff_id,element", [
    ("20070020", "火"),   # 灼烧：火系免疫
    ("20050010", "草"),   # 寄生：草系免疫
    ("20580010", "冰"),   # 冻结：冰系免疫
])
def test_other_status_element_immunities(data, buff_id, element):
    a = make_pet(data, "3006", "a", ["7020360"], elements=["火"])
    t = make_pet(data, "3002", "t", ["7020360"], elements=[element])
    st, eng = make_battle(data, a, t)
    _resolve_buff(data, eng, st, a, t, buff_id)
    assert not any(x.buff_id == buff_id for x in t.active_buffs)


# ---------------- P1-4 ----------------

def test_polarity_uses_official_buff_type(data):
    # BUFF_TYPE_CONF：1 增益 / 2 减益 / 3 其他 / 4 印记
    assert data.buffs["20010010"]["polarity"] == "positive"
    assert data.buffs["20070010"]["polarity"] == "negative"
    assert data.buffs["20010057"]["polarity"] == "neutral"
    # 20010013：BUFF_CONF.type=4（印记）但 type_id=3 → 必须按印记处理
    assert data.buffs["20010013"]["polarity"] == "mark"
    a = make_pet(data, "3006", "a", ["7020360"], elements=["火"])
    inst = bm.apply_buff(a, data.buffs["20010013"],
                         data.buff_bases["2001001"])
    assert inst is not None and inst.polarity == "mark"


# ---------------- BFT_IMMUNE type4 / type3 ----------------

def test_immune_negative_buff_type4(data):
    """20010044「免疫负面效果」base [4],[2]：拒绝减益，放行增益。"""
    a = make_pet(data, "3006", "a", ["7020360"], elements=["火"])
    t = make_pet(data, "3002", "t", ["7020360"], elements=["水"])
    st, eng = make_battle(data, a, t)
    bm.apply_buff(t, data.buffs["20010044"],
                  data.buff_bases[str(data.buffs["20010044"]["buff_base_ids"][0])],
                  source_uid=t.instance_id)
    _resolve_buff(data, eng, st, a, t, "20070010")   # 减益 → 免疫
    assert not any(x.buff_id == "20070010" for x in t.active_buffs)
    _resolve_buff(data, eng, st, a, t, "20010010")   # 增益 → 正常
    assert any(x.buff_id == "20010010" for x in t.active_buffs)


def test_immune_effect_id_type3(data):
    """20030340 的 base [3],[1047002]：目标免疫交换技能效果。"""
    from roco_arena.engine.effects import EffectContext
    a = make_pet(data, "3006", "a", ["7020360", "7020360"], elements=["火"])
    t = make_pet(data, "3002", "t", ["7020360"], elements=["水"])
    st, eng = make_battle(data, a, t)
    bm.apply_buff(t, data.buffs["20030340"],
                  data.buff_bases[str(data.buffs["20030340"]["buff_base_ids"][0])],
                  source_uid=t.instance_id)
    before = [s.move.skill_id for s in a.move_slots]
    ctx = EffectContext(user=a, target=t, move=data.moves["7020360"], slot=None,
                        field=st.field, data=data, rng=eng.rng,
                        log=st.events.append, state=st, user_side="player")
    eng.effect_resolver.resolve(ctx, [{"effect_id": "1047002"}], moment=None)
    assert [s.move.skill_id for s in a.move_slots] == before
    assert any(e.get("kind") == "buff_immune_effect" for e in st.events)


def test_immune_order_type5_blocks_pet_transe(data):
    """BFT_IMMUNE type5 参数=48(BFT_PET_TRANSE)：免疫吹飞/强制离场。"""
    a = make_pet(data, "3006", "a", ["7020360"], elements=["火"])
    t = make_pet(data, "3002", "t", ["7020360"], elements=["水"])
    st, eng = make_battle(data, a, t)
    bm.apply_buff(t, data.buffs["20030010"],
                  data.buff_bases[str(data.buffs["20030010"]["buff_base_ids"][0])],
                  source_uid=t.instance_id)
    _resolve_buff(data, eng, st, a, t, "20460010")   # order48 闪电脱离
    assert not any(x.buff_id == "20460010" for x in t.active_buffs)
    assert any(e.get("kind") == "buff_immune" for e in st.events)
