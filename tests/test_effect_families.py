"""effect 族与新机制端到端测试（天气/连击数/先手层数/驱散/治疗/能量/队伍系别）。

官方锚定（E0 desc）：
- 落雨 7050250"将天气改为雨天，持续8回合"（effect 1028001）
- 汇流"雨天的回合数延长4回合"（effect 1092002/1092004）
- 追打"1连击"（1032001）/ 乱打"5连击"（1032005）/ 指指点点"10连击"（1032010）
- 咔咔冲刺（特性 200125）"若先于敌方行动，行动后获得连击数+1"
- 无差别过滤（特性 200209）"在场时，所有精灵连击数固定为2"
- 野性感官（特性 200249）"应对成功后，下次行动先手+1"
- 食腐 7130310"驱散敌方印记"（effect 1004008）
- 聚盐 7030500"每次连击自己回复8%生命"（effect 1005008）
- 抓挠 7020360"自己回复1能量"（effect 1019001）
- 翼系友善（1023001）"若队伍中存在翼系精灵，速度提升20%"
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buffs as bufmod
from roco_arena.engine.state import Action

RAIN = "7050250"        # 落雨：改雨天 8 回合
CONFLUENCE = "7050530"  # 汇流：雨天延长 4 回合
CHASE = "7020470"       # 追打：1连击
BRAWL = "7020500"       # 乱打：5连击
WING_BLADE = "7130290"  # 翅刃：驱散敌方所有印记（cast_moment=11）
SALT = "7030500"        # 聚盐：回复8%生命
SCRATCH = "7020360"     # 抓挠：回复1能量
PLAIN = "7020360"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _pet(data, uid, species, move_id, hp=600, speed=100, energy=10, elements=None):
    return CombatantState(
        instance_id=uid, species_id=species, name=uid, level=60,
        elements=list(elements or []),
        base_stats=StatBlock(hp=hp, atk=100, defense=100, spatk=100, spdef=100, speed=speed),
        hp=hp, max_hp=hp, energy=energy, max_energy=10,
        move_slots=[MoveSlot(data.moves[move_id], 0)],
    )


def _state(data, player, foe, bench_p=None, bench_f=None):
    st = BattleState(battle_id="t", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "攻", [player] + (bench_p or []), 0, 4)
    st.sides["opponent"] = SideState("opponent", "守", [foe] + (bench_f or []), 0, 4)
    st.field = FieldState()
    return st


def _engine(data, player, foe):
    st = _state(data, player, foe)
    eng = BattleEngine(st, data, seed=3)
    eng.battle_start()
    return st, eng


def test_weather_set_rain(data):
    """落雨：天气改为雨天，持续 8 回合（effect 1028001，E0）。"""
    p = _pet(data, "p-1", "3001", RAIN)
    f = _pet(data, "e-1", "3002", PLAIN)
    st, eng = _engine(data, p, f)

    n0 = len(st.events)
    eng.step(Action("move", move_slot=0), Action("gather"))
    evs = st.events[n0:]
    w = [e for e in evs if e["kind"] == "weather_set"]
    assert w and w[0]["weather"] == "rain" and w[0]["remaining_turns"] == 8
    assert st.field.weather == "rain"
    # 回合末递减 1 → 7
    assert st.field.weather_turns == 7


def test_weather_extend(data):
    """汇流：雨天回合数延长 4 回合（effect 1092002/1092004，E0）。"""
    p = _pet(data, "p-1", "3001", CONFLUENCE)
    f = _pet(data, "e-1", "3002", PLAIN)
    st, eng = _engine(data, p, f)
    st.field.weather = "rain"
    st.field.weather_turns = 3

    n0 = len(st.events)
    eng.step(Action("move", move_slot=0), Action("gather"))
    evs = st.events[n0:]
    ext = [e for e in evs if e["kind"] == "weather_extended"]
    assert ext and ext[0]["added"] == 4
    assert st.field.weather_turns == 6, "3+4-1(回合末递减)"


def test_combo_segments_from_family(data):
    """1032 连击族：乱打 5 连击 → 5 段伤害（E0 desc）。"""
    p = _pet(data, "p-1", "3001", BRAWL, energy=10)
    f = _pet(data, "e-1", "3002", PLAIN, hp=9999)
    st, eng = _engine(data, p, f)

    n0 = len(st.events)
    eng.step(Action("move", move_slot=0), Action("gather"))
    dmg = [e for e in st.events[n0:] if e["kind"] == "damage_dealt"]
    assert dmg and dmg[0]["segments"] == 5, "乱打=5连击"


def test_combo_count_gain_on_first_strike(data):
    """咔咔冲刺（species 3175）：先手行动后连击数+1（E0）→ 后续技能段数+1。"""
    p = _pet(data, "p-1", "3175", PLAIN, speed=200)   # 高速保证先手
    f = _pet(data, "e-1", "3002", PLAIN, speed=50)
    st, eng = _engine(data, p, f)

    n0 = len(st.events)
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    # order 43 数据驱动：连击以 order45 buff 的形式挂上（payload 20450052），
    # 不再直接改 combo_count；倍率由 combo_count_delta 读取
    from roco_arena.engine import buff_orders as _bo
    applied = [e for e in st.events[n0:] if e["kind"] == "combo_payload_applied"]
    assert applied and applied[0]["buff_id"] == "20450052"
    assert _bo.combo_count_delta(data, p) == 1
    # 下一击段数 = 1 基础 + 1 连击数
    n1 = len(st.events)
    eng.step(Action("move", move_slot=0), Action("gather"))
    dmg = [e for e in st.events[n1:] if e["kind"] == "damage_dealt"]
    assert dmg and dmg[0]["segments"] == 2


def test_combo_fix_overrides_all(data):
    """无差别过滤（species 3490）：全场连击数固定为 2（E0）。"""
    p = _pet(data, "p-1", "3490", PLAIN)
    f = _pet(data, "e-1", "3002", PLAIN, hp=9999)
    st, eng = _engine(data, p, f)
    p.combo_count = 5   # 正常应是 1+5=6 段

    n0 = len(st.events)
    eng.step(Action("move", move_slot=0), Action("gather"))
    dmg = [e for e in st.events[n0:] if e["kind"] == "damage_dealt"]
    assert dmg and dmg[0]["segments"] == 2, "固定为2覆盖累计"


def test_priority_grant_after_counter(data):
    """野性感官（species 查表）：应对成功 → 下次行动先手+1（E0）。"""
    p = _pet(data, "p-1", "3001", PLAIN)
    f = _pet(data, "e-1", "3002", PLAIN)
    st, eng = _engine(data, p, f)
    # 直接验证授予路径（应对检测需配对技能）
    eng._grant_free_on_counter("player")
    assert int(p.ability_state.get("priority_mod", 0)) == 0, "物种 3001 无野性感官"
    # 换成带野性感官的物种
    row = next((pid for pid, r in data.petbase.items()
                if str(r.get("pet_feature")) == "200249"), None)
    assert row, "野性感官物种应存在"
    p2 = _pet(data, "p-2", row, PLAIN)
    st2, eng2 = _state(data, p2, _pet(data, "e-2", "3002", PLAIN)), None
    eng2 = BattleEngine(st2, data, seed=3)
    eng2.battle_start()
    eng2._grant_free_on_counter("player")
    assert int(p2.ability_state.get("priority_mod", 0)) == 1


def test_dispel_removes_enemy_marks(data):
    """翅刃 7130290"驱散敌方所有印记"（1004137, cast_moment=11, E0）。"""
    p = _pet(data, "p-1", "3001", WING_BLADE)
    f = _pet(data, "e-1", "3002", PLAIN)
    st, eng = _engine(data, p, f)
    # 给敌方挂攻击印记 20230022（翅刃驱散列表成员）
    bdef = data.buffs.get("20230022")
    assert bdef, "20230022 应在 BUFF_CONF"
    base = data.buff_bases[str((bdef.get("buff_base_ids") or [None])[0])]
    bufmod.apply_buff(f, bdef, base, stacks=2, source_uid="x")

    n0 = len(st.events)
    eng.step(Action("move", move_slot=0), Action("gather"))
    dis = [e for e in st.events[n0:] if e["kind"] == "buff_dispelled"]
    assert dis, "应触发驱散"
    assert bufmod.get_buff(f, "20230022") is None, "印记被全部驱散"


def test_heal_family_percent(data):
    """聚盐：每次自己回复8%生命（1005008，E0）。"""
    p = _pet(data, "p-1", "3001", SALT, hp=600)
    f = _pet(data, "e-1", "3002", PLAIN)
    st, eng = _engine(data, p, f)
    p.hp = 300

    n0 = len(st.events)
    eng.step(Action("move", move_slot=0), Action("gather"))
    heal = [e for e in st.events[n0:] if e["kind"] == "heal" and e.get("effect_id") == "1005008"]
    assert heal, "聚盐应触发 1005008 治疗"
    assert heal[0]["amount"] == 48, "600×8%=48"


def test_energy_family(data):
    """抓挠：自己回复1能量（1019001，E0）。"""
    p = _pet(data, "p-1", "3001", SCRATCH, energy=0)
    f = _pet(data, "e-1", "3002", PLAIN)
    st, eng = _engine(data, p, f)

    n0 = len(st.events)
    eng.step(Action("move", move_slot=0), Action("gather"))
    gain = [e for e in st.events[n0:]
            if e["kind"] == "energy_gained" and e.get("effect_id") == "1019001"]
    assert gain and gain[0]["amount"] == 1


def test_team_element_synergy(data):
    """翼系友善（1023001）：队伍中存在翼系精灵 → 速度提升 buff（E0）。

    友善族特性无物种引用（疑似废弃），用注入形态验证机制本体。
    """
    data.petbase.setdefault("t-wing", {"id": "t-wing", "name": "测试翼友善",
                                       "pet_feature": 200071})
    data.pet_elements.setdefault("t-wing", ["翼"])
    p = _pet(data, "p-1", "t-wing", PLAIN, elements=["翼"])
    f = _pet(data, "e-1", "3002", PLAIN)
    st = _state(data, p, f)
    n0 = len(st.events)
    eng = BattleEngine(st, data, seed=3)
    eng.battle_start()   # 队伍系别效果在登场时触发
    applied = [e for e in st.events[n0:]
               if e["kind"] == "team_synergy" and e.get("element") == "翼"]
    assert applied, "队伍有翼系 → 施加友善 buff"
    assert applied[0]["members"] == 1


def test_turn_end_effect_mark_heal(data):
    """治疗印记 20170010 → 回合末执行 1005005（回复，E0 base param 引用）。"""
    from roco_arena.engine import marks as markmod
    p = _pet(data, "p-1", "3001", PLAIN, hp=600)
    f = _pet(data, "e-1", "3002", PLAIN)
    st, eng = _engine(data, p, f)
    bdef = data.buffs["20170010"]
    base = data.buff_bases[str(bdef["buff_base_ids"][0])]
    bufmod.apply_buff(p, bdef, base, stacks=1, source_uid="x")
    p.hp = 300

    # 静态：引用解析出 (effect_id, 次数)；旧实现只返回 id，现带概率/层数
    ids = [eid for eid, _ in markmod.turn_end_effect_marks(data, p)]
    assert "1005005" in ids

    n0 = len(st.events)
    eng.step(Action("gather"), Action("gather"))
    heal = [e for e in st.events[n0:]
            if e["kind"] == "heal" and e.get("effect_id") == "1005005"]
    assert heal and heal[0]["amount"] > 0, "回合末印记治疗应生效"


def test_turn_end_effect_mark_energy(data):
    """光合印记 20170011 → 回合末执行 1019001（+1能量，E0）。"""
    p = _pet(data, "p-1", "3001", PLAIN, energy=0)
    f = _pet(data, "e-1", "3002", PLAIN)
    st, eng = _engine(data, p, f)
    bdef = data.buffs["20170011"]
    base = data.buff_bases[str(bdef["buff_base_ids"][0])]
    bufmod.apply_buff(p, bdef, base, stacks=1, source_uid="x")

    n0 = len(st.events)
    eng.step(Action("gather"), Action("gather"))
    gain = [e for e in st.events[n0:]
            if e["kind"] == "energy_gained" and e.get("effect_id") == "1019001"]
    assert gain, "光合印记回合末 +1 能量"


def test_stack_scaling_family(data):
    """以毒攻毒 7120150：敌方每有1层中毒，自己获得魔攻+30%（1053002，E0）。"""
    p = _pet(data, "p-1", "3001", "7120150")
    f = _pet(data, "e-1", "3002", PLAIN)
    st, eng = _engine(data, p, f)
    # 敌方预挂 2 层中毒
    bdef = data.buffs["20070010"]
    base = data.buff_bases[str(bdef["buff_base_ids"][0])]
    bufmod.apply_buff(f, bdef, base, stacks=2, source_uid="x")

    n0 = len(st.events)
    eng.step(Action("move", move_slot=0), Action("gather"))
    evs = st.events[n0:]
    scal = [e for e in evs if e["kind"] == "stack_scaling_applied"]
    assert scal, "应以敌方中毒层数换算"
    assert scal[0]["src_stacks"] == 2
    # 目标 buff（魔攻）应挂到自己身上
    assert any(x.buff_id == "20010020" for x in p.active_buffs), "自己获得魔攻 buff"


def test_damage_reduction_multiplicative(data):
    """减伤乘算：两个 50% 减伤 → ×0.25（协议观测 93.2% 减伤超过加算 90% 上限，E2）。"""
    from roco_arena.engine.damage import DamageContext, DamageModel
    p = _pet(data, "p-1", "3001", PLAIN)
    f = _pet(data, "e-1", "3002", PLAIN, hp=9999)
    st = BattleState(battle_id="t", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "攻", [p], 0, 4)
    st.sides["opponent"] = SideSide = SideState("opponent", "守", [f], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=3)
    eng.battle_start()
    model = eng.damage_model

    def dmg_with(reds):
        f.active_buffs = []
        for bid in reds:
            bdef = data.buffs[bid]
            base = data.buff_bases[str(bdef["buff_base_ids"][0])]
            bufmod.apply_buff(f, bdef, base, stacks=1, source_uid="x")
        ctx = DamageContext(attacker=p, defender=f, move=data.moves["7020360"],
                            slot=p.move_slots[0], field=st.field, data=data,
                            rng=eng.rng, enemy_team=[p], first_strike=True)
        return model.compute(ctx).damage

    table = data.damage_reduction.get("reductions") or {}
    by_val = {}
    for k, v in table.items():
        by_val.setdefault(round(abs(float(v.get("damage_taken_mult_bonus") or 0)), 3), []).append(k)
    assert 0.5 in by_val and 0.4 in by_val, f"需要 0.5 与 0.4 减伤样本，现有 {sorted(by_val)}"
    a, b = by_val[0.5][0], by_val[0.4][0]
    base = dmg_with([])
    one = dmg_with([a])
    two = dmg_with([a, b])
    assert abs(one / base - 0.5) < 0.05
    # 乘算：(1-0.5)×(1-0.4)=0.30；加算会是 0.10
    assert abs(two / base - 0.30) < 0.05, f"0.5+0.4 应乘算为0.30，实际 {two/base:.3f}"


def test_combo_delta_counts_duplicate_order45_bases(data):
    """游戏的本质点数8（翼）23033923：两个 2045005 base = 连击数+2。"""
    from roco_arena.engine import buff_orders as bo
    from roco_arena.engine import buffs as bm

    p = _pet(data, "p-1", "3001", PLAIN)
    bdef = data.buffs["23033923"]
    bm.apply_buff(p, bdef, data.buff_bases["2045005"], stacks=1)
    assert bo.combo_count_delta(data, p) == 2
