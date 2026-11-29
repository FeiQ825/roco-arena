"""声明式 Buff 族执行器（buff_family_schemas.yaml + buff_dsl）端到端测试。

验证「加族只改 yaml」的架构真的在执行：
- order 17 BFT_ASSIGN：回合末执行 ref（光合作用"每回合回1能量"）
- order 35 BFT_BUFF_AFTER_SKILL：符合系别/类别技能后施加 payload（氧循环/毒毒粉）
- schema_mismatch：结构不符记事件（不静默错读）
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buffs as bufmod
from roco_arena.engine.buff_dsl import BuffDsl
from roco_arena.engine.state import Action


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _pet(data, uid, move_id="7020360", hp=600, energy=0):
    return CombatantState(
        instance_id=uid, species_id="3001", name=uid, level=60, elements=[],
        base_stats=StatBlock(hp=hp, atk=100, defense=100, spatk=100, spdef=100, speed=100),
        hp=hp, max_hp=hp, energy=energy, max_energy=10,
        move_slots=[MoveSlot(data.moves[move_id], 0)],
    )


def _engine(data, p, f):
    st = BattleState(battle_id="t", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "攻", [p], 0, 4)
    st.sides["opponent"] = SideState("opponent", "守", [f], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def _buff_with_base(data, base_id):
    """找个 buff_base_ids 含指定 base 的 buff id。"""
    for bid, b in data.buffs.items():
        if str(base_id) in {str(x) for x in (b.get("buff_base_ids") or [])}:
            return bid
    return None


def _apply(data, pet, bid):
    bdef = data.buffs[bid]
    base = data.buff_bases[str(bdef["buff_base_ids"][0])]
    bufmod.apply_buff(pet, bdef, base, stacks=1, source_uid="x")


def test_schema_loaded(data):
    """6 个族 schema 已加载（17/40/35/11/64/1）。"""
    for order in ("17", "40", "35", "11", "64", "1"):
        assert order in data.buff_family_schemas
        assert data.buff_family_schemas[order].get("ops")


def test_order17_turn_end_instant(data):
    """order 17 ASSIGN：回合末执行 ref（光合作用族 → +能量 effect 1019001）。"""
    bid = _buff_with_base(data, 2017001)
    assert bid, "应存在含 base 2017001 的 buff"
    p = _pet(data, "p-1", energy=0)
    f = _pet(data, "e-1")
    st, eng = _engine(data, p, f)
    _apply(data, p, bid)

    n0 = len(st.events)
    eng.step(Action("gather"), Action("gather"))
    evs = st.events[n0:]
    # order17 的 effect payload 由 FeatureRuntime.on_turn_end 执行（DSL 只做
    # buff payload），事件名是 buff_turn_end_effect；兼容旧的 dsl_ref_effect。
    ref = [e for e in evs if e["kind"] in ("buff_turn_end_effect", "dsl_ref_effect")]
    assert ref and ref[0]["effect_id"] == "1019001", "回合末应执行 +1 能量 effect"
    assert any(e["kind"] == "energy_gained" for e in evs), "能量应实际增加"


def test_order35_after_skill_payload(data):
    """order 35：草系技能后施加 payload（氧循环族 → 治疗 effect 1005010）。"""
    bid = _buff_with_base(data, 2035003)
    assert bid, "应存在含 base 2035003 的 buff"
    grass = next(m for m in data.moves.values()
                 if m.element == "草" and m.category == "magic")
    p = _pet(data, "p-1", move_id=grass.skill_id, energy=10)
    f = _pet(data, "e-1", hp=9999)
    st, eng = _engine(data, p, f)
    _apply(data, p, bid)

    n0 = len(st.events)
    eng.step(Action("move", move_slot=0), Action("gather"))
    evs = st.events[n0:]
    after = [e for e in evs if e["kind"].startswith("dsl_after_skill")]
    assert after, "草系技能后应触发 order 35"


def test_order35_element_filter(data):
    """order 35 系别过滤：非草系技能不触发。"""
    bid = _buff_with_base(data, 2035003)
    p = _pet(data, "p-1", move_id="7020360", energy=10)   # 抓挠=普通
    f = _pet(data, "e-1")
    st, eng = _engine(data, p, f)
    _apply(data, p, bid)

    n0 = len(st.events)
    eng.step(Action("move", move_slot=0), Action("gather"))
    after = [e for e in st.events[n0:] if e["kind"].startswith("dsl_after_skill")]
    assert not after, "普通系技能不应触发草系条件"


def test_schema_mismatch_reported(data):
    """结构不符记 schema_mismatch（不静默错读）。"""
    dsl = BuffDsl(data)
    # 构造一个 arity 不足的假 base 行
    fake = {"id": "t-fake", "buffbase_order": 17, "buffbase_param": [{"params": [1]}]}
    logs = []
    ok = dsl._arity_ok(data.buff_family_schemas["17"], fake, "t-buff", logs.append)
    assert not ok and logs and logs[0]["kind"] == "schema_mismatch"


def test_immune_family_blocks_buff(data):
    """order 3 BFT_IMMUNE type=6：持有免疫源则拒绝该 buff（首领免疫中毒，E0 desc）。"""
    from roco_arena.engine import buff_orders as bo
    from roco_arena.engine import buffs as bm
    p = _pet(data, "p-1")
    # 找带 "[6],[20070010]"(免疫中毒) 的 buff
    immune_buff = None
    for bid, b in data.buffs.items():
        for x in b.get("buff_base_ids") or []:
            row = data.buff_bases.get(str(x)) or {}
            if row.get("buffbase_order") != 3:
                continue
            grp = [(q.get("params") or [None])[0] for q in row.get("buffbase_param") or []]
            if len(grp) >= 2 and grp[0] == 6 and str(grp[1]) == "20070010":
                immune_buff = bid
                break
        if immune_buff:
            break
    assert immune_buff, "应存在免疫中毒的 buff"
    base = data.buff_bases[str(data.buffs[immune_buff]["buff_base_ids"][0])]
    bm.apply_buff(p, data.buffs[immune_buff], base, stacks=1, source_uid="x")
    assert bo.immune_to_buff(data, p, "20070010") is True, "中毒被免疫"
    # 该 buff 同时免疫灼烧/寄生/冻结（首领免疫 desc 列举多种）
    assert bo.immune_to_buff(data, p, "20070020") is True
    # 列表外的普通 buff 不受影响
    assert bo.immune_to_buff(data, p, "20010010") is False


def test_hit_trigger_family_marked(data):
    """order 19 = 受击触发族（payload=params[6]/目标=params[4]），external 指向引擎实现。"""
    sch = data.buff_family_schemas.get("19")
    assert sch and sch.get("mode") == "external"
    assert "order19_payloads" in str(sch.get("external_module"))
    assert sch.get("ops") == []


def test_energy_cost_add_order32(data):
    """order 32：持有者技能能耗变化（聒噪"+2" / 冰系友善"-1"，E0 desc）。"""
    from roco_arena.engine import buff_orders as bo
    from roco_arena.engine import buffs as bm

    def grp3(bid):
        # buff 可能有多个 base，要取 order 32 的那个
        for x in data.buffs[bid]["buff_base_ids"]:
            base = data.buff_bases.get(str(x)) or {}
            if base.get("buffbase_order") != 32:
                continue
            grp = [(q.get("params") or [None])[0]
                   for q in base.get("buffbase_param") or []]
            return grp[3]
        raise AssertionError(f"{bid} 无 order 32 base")

    move = data.moves["7020360"]
    up = down = None
    for bid, b in data.buffs.items():
        for x in b.get("buff_base_ids") or []:
            row = data.buff_bases.get(str(x)) or {}
            if row.get("buffbase_order") != 32:
                continue
            grp = [(q.get("params") or [None])[0] for q in row.get("buffbase_param") or []]
            if len(grp) >= 4 and isinstance(grp[3], int):
                if grp[3] > 0 and up is None:
                    up = bid
                if grp[3] < 0 and down is None:
                    down = bid
            break
        if up and down:
            break
    assert up and down, "应存在正向与负向能耗 buff"
    p = _pet(data, "p-1")
    assert bo.energy_cost_add(data, p, move) == 0
    for bid in (up, down):
        bdef = data.buffs[bid]
        base = data.buff_bases[str(bdef["buff_base_ids"][0])]
        bm.apply_buff(p, bdef, base, stacks=1, source_uid="x")
    assert bo.energy_cost_add(data, p, move) == grp3(up) + grp3(down)


def test_skill_cooldown_order62(data):
    """order 62：防御技能用后进冷却 1 回合（E0：base 2062006 param[2]=1）。"""
    from roco_arena.engine import buff_orders as bo
    defend = data.moves["7000320"]
    assert bo.self_cooldown_turns(data, defend) == 1
    assert bo.self_cooldown_turns(data, data.moves["7020360"]) == 0

    p = _pet(data, "p-1", move_id="7000320")
    f = _pet(data, "e-1")
    st, eng = _engine(data, p, f)
    n0 = len(st.events)
    eng.step(Action("move", move_slot=0), Action("gather"))
    evs = st.events[n0:]
    assert any(e["kind"] == "skill_cooldown_set" and e["turns"] == 1 for e in evs)
    # 回合末已递减一次 → 剩 1，下回合不可用
    assert p.cooldowns.get(0) == 1
    assert not any(a.is_move and a.move_slot == 0
                   for a in eng.legal_actions("player")), "下回合不能再用防御"
    # 再过一回合恢复
    eng.step(Action("gather"), Action("gather"))
    assert any(a.is_move and a.move_slot == 0
               for a in eng.legal_actions("player")), "两回合后恢复"


def test_skill_rewrite_order132(data):
    """order 132 借用：每回合随机变成己方队伍其他精灵的技能（E0 desc）。"""
    from roco_arena.engine import buffs as bm
    from roco_arena.engine import buff_orders as bo

    p = _pet(data, "p-1", move_id="7020360")      # 抓挠
    mate = _pet(data, "p-2", move_id="7000320")   # 队友带防御
    f = _pet(data, "e-1")
    st = BattleState(battle_id="t", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "攻", [p, mate], 0, 4)
    st.sides["opponent"] = SideState("opponent", "守", [f], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()

    # 找借用 buff（order 132, [2],[2]）
    borrow = None
    for bid, b in data.buffs.items():
        for x in b.get("buff_base_ids") or []:
            row = data.buff_bases.get(str(x)) or {}
            if row.get("buffbase_order") != 132:
                continue
            grp = [(q.get("params") or [None])[0] for q in row.get("buffbase_param") or []]
            if len(grp) >= 2 and grp[0] == 2 and grp[1] == 2:
                borrow = bid
                break
        if borrow:
            break
    assert borrow, "应存在借用类 order 132 buff"
    rule = None
    base = data.buff_bases[str(data.buffs[borrow]["buff_base_ids"][0])]
    bm.apply_buff(p, data.buffs[borrow], base, stacks=1, source_uid="x")
    rule = bo.skill_rewrite_rule(data, p)
    assert rule and rule["scope"] == 2

    before = [s.move.skill_id for s in p.move_slots]
    n0 = len(st.events)
    eng.step(Action("gather"), Action("gather"))
    evs = st.events[n0:]
    rewritten = [e for e in evs if e["kind"] == "skill_rewritten"]
    assert rewritten, "应触发技能替换"
    # 借用 scope=队友技能 → 替换后至少有一个槽位来自队友（防御 7000320）
    after = [s.move.skill_id for s in p.move_slots]
    assert after != before or "7000320" in after, f"技能应被替换: {before} → {after}"
