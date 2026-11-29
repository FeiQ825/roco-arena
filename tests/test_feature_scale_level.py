"""order158/119/83/167/168：场上计数、四轴机床、飓风、等级族。"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock, Action)
from roco_arena.engine import buffs as bm
from roco_arena.engine.panel import panel_from_petbase


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, pid, iid, moves=("7020360",), elements=None):
    row = data.petbase[pid]
    panel = panel_from_petbase(row, 60)
    return CombatantState(
        instance_id=iid, species_id=pid, name=row.get("name") or pid, level=60,
        elements=list(elements or []),
        ability_id=str(row.get("pet_feature") or "") or None,
        base_stats=StatBlock(hp=panel["hp"], atk=panel["attack"],
                             defense=panel["defense"],
                             spatk=panel["special_attack"],
                             spdef=panel["special_defense"],
                             speed=panel["speed"]),
        hp=panel["hp"], max_hp=panel["hp"], energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def _battle(data, team_a, team_b, seed=1):
    st = BattleState(battle_id="tfx", mode_id="1001")
    st.sides["player"] = SideState("player", "A", team_a, 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", team_b, 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=seed)
    eng.battle_start()
    return st, eng


# ---------------- order 158 ----------------

def test_guardian_heart_counts_distinct_gains(data):
    """守护之心 200309：双方场上每有 1 种不同增益 → 物防 +20% 层数。"""
    a = _mk(data, "3710", "a")          # pet_feature=200309
    b = _mk(data, "3002", "b")
    assert a.ability_id == "200309"
    bm.apply_buff(b, data.buffs["20010010"], data.buff_bases["2001001"],
                  stacks=1, source_uid=b.instance_id)
    st, eng = _battle(data, [a], [b])
    eng._refresh_field_scale()
    inst = bm.get_buff(a, "20010056")
    assert inst is not None and inst.stacks == 1
    # 第二种不同增益 → 2 层；同种 buff 叠层不算新种类
    bm.apply_buff(b, data.buffs["20010020"], data.buff_bases["2001002"],
                  stacks=3, source_uid=b.instance_id)
    bm.apply_buff(b, data.buffs["20010010"], data.buff_bases["2001001"],
                  stacks=2, source_uid=b.instance_id)
    eng._refresh_field_scale()
    assert bm.get_buff(a, "20010056").stacks == 2
    # 增益全部清除 → 特性 buff 移除
    b.active_buffs = [x for x in b.active_buffs
                      if x.buff_id not in ("20010010", "20010020")]
    eng._refresh_field_scale()
    assert bm.get_buff(a, "20010056") is None


def test_chord_resonance_counts_marks(data):
    """和弦共振 200310：双方场上每有 1 种不同印记 → 魔攻 +50% 层数。"""
    a = _mk(data, "3718", "a")          # pet_feature=200310
    b = _mk(data, "3002", "b")
    assert a.ability_id == "200310"
    bm.apply_buff(b, data.buffs["20070011"], data.buff_bases["2007001"],
                  stacks=1, source_uid=b.instance_id)
    st, eng = _battle(data, [a], [b])
    eng._refresh_field_scale()
    inst = bm.get_buff(a, "20011588")
    assert inst is not None and inst.stacks == 1
    # 普通增益不算印记
    bm.apply_buff(b, data.buffs["20010010"], data.buff_bases["2001001"],
                  stacks=1, source_uid=b.instance_id)
    eng._refresh_field_scale()
    assert bm.get_buff(a, "20011588").stacks == 1


# ---------------- order 119 ----------------

def test_four_axis_machine_cuts_slot4_cost_once(data):
    """四轴机床 200229：4 号位技能本场未使用过 → 能耗 -3。"""
    moves = ("7020360", "7020360", "7020360", "7000364")  # 双生打击 cost3
    a = _mk(data, "3408", "a", moves=moves)                # pet_feature=200229
    b = _mk(data, "3002", "b")
    assert a.ability_id == "200229"
    slot = a.move_slots[3]
    st, eng = _battle(data, [a], [b])
    assert eng._energy_cost(a, slot.move, slot) == 0        # 3 - 3
    slot.use_count = 1
    assert eng._energy_cost(a, slot.move, slot) == 3        # 用过后不再减免


# ---------------- order 83 ----------------

def test_hurricane_grants_swift_with_wing_ally(data):
    """飓风 200211：其他翼系己方精灵携带相同技能 → 该技能先手 +1。"""
    a = _mk(data, "3395", "a", elements=["翼"])            # pet_feature=200211
    mate = _mk(data, "3396", "m", elements=["翼"])
    b = _mk(data, "3002", "b")
    assert a.ability_id == "200211"
    st, eng = _battle(data, [a, mate], [b])
    pri = eng._priority("player", Action("move", move_slot=0), a, b)
    assert pri == 1.0
    # 队友换成非翼系 → 无迅捷
    mate.elements = ["水"]
    assert eng._priority("player", Action("move", move_slot=0), a, b) == 0.0
    # 翼系队友但不同技能 → 无迅捷
    mate.elements = ["翼"]
    mate.move_slots[0] = MoveSlot(data.moves["7020640"], 0)
    assert eng._priority("player", Action("move", move_slot=0), a, b) == 0.0


# ---------------- order 167 / 168 ----------------

def test_wish_level_up_from_cost3_team_uses(data):
    """圣龙的心愿 200328：己方每使用 1 次能耗 3 技能，自己入场前等级 +2。"""
    a = _mk(data, "3168", "a", moves=("7000364",))         # pet_feature=200328
    bench = _mk(data, "3002", "bench")
    b = _mk(data, "3002", "b")
    assert a.ability_id == "200328"
    st, eng = _battle(data, [a, bench], [b])
    assert a.level == 60
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert st.sides["player"].skill_cost_uses.get(3) == 1
    eng.step(Action("switch", switch_slot=1), Action("gather"))
    eng.step(Action("switch", switch_slot=0), Action("gather"))
    assert a.level == 62
    # 低于 80 级 → 受伤 +30% 的 order11 buff
    eng._refresh_level_features()
    assert bm.get_buff(a, "23000070") is not None


def test_dragon_desire_level_cycle(data):
    """恶龙的奢望 200327：首次 +39，之后每回合末 -10，低于 80 级受伤 +40%。"""
    a = _mk(data, "3797", "a")                              # pet_feature=200327
    b = _mk(data, "3002", "b")
    assert a.ability_id == "200327"
    st, eng = _battle(data, [a], [b])
    assert a.level == 60 + 39                              # 入场展开 order17 payload
    eng._turn_end()                                        # 回合末 -10
    assert a.level == 60 + 39 - 10
    assert bm.get_buff(a, "23000080") is None               # 89 级
    eng._turn_end()
    assert a.level == 60 + 39 - 20                          # 79 < 80
    assert bm.get_buff(a, "23000080") is not None
    eng._turn_end()                                        # 69
    assert a.level == 69


def test_dragon_guard_attack_per_level(data):
    """圣龙的守护 280041：每提升 1 级物攻 +5%；低于 80 级受伤 +30%。"""
    a = _mk(data, "5068", "a")                              # pet_feature=280041
    b = _mk(data, "3002", "b")
    assert a.ability_id == "280041"
    st, eng = _battle(data, [a], [b])
    a.ability_state["level_gain_total"] = 2
    eng._refresh_level_features()
    inst = bm.get_buff(a, "23000030")
    assert inst is not None and inst.stacks == 2
    assert bm.get_buff(a, "23000071") is not None           # 60 < 80
    # 等级回到 80 以上 → 受伤 debuff 移除
    a.level = 85
    eng._refresh_level_features()
    assert bm.get_buff(a, "23000071") is None


def test_cosmic_eye_defense_per_enemy_star_mark(data):
    """宇宙之眼 200323（order40 目标=敌方）：敌方每层星陨印记 → 物防 +10%。"""
    a = _mk(data, "3236", "a")          # pet_feature=200323
    b = _mk(data, "3002", "b")
    assert a.ability_id == "200323"
    bm.apply_buff(b, data.buffs["20940010"], data.buff_bases["2094001"],
                  stacks=3, source_uid=b.instance_id)
    st, eng = _battle(data, [a], [b])
    eng._refresh_field_scale()
    inst = bm.get_buff(a, "20011609")
    assert inst is not None and inst.stacks == 3
    bm.get_buff(b, "20940010").stacks = 1
    eng._refresh_field_scale()
    assert bm.get_buff(a, "20011609").stacks == 1
    bm.remove_buff(b, "20940010")
    eng._refresh_field_scale()
    assert bm.get_buff(a, "20011609") is None


def test_choice_pair_gift_counts_complete_choice(data):
    """猫精灵的礼物 200307（order100 mode1 variant4）：明/暗各1次 → 入场物攻+40%。"""
    a = _mk(data, "3360", "a")                       # 蝴蝶陶陶，pet_feature=200307
    mate = _mk(data, "3002", "mate", moves=("7000364",))  # 双生打击（选择技）
    b = _mk(data, "3002", "b")
    assert a.ability_id == "200307"
    st, eng = _battle(data, [a, mate], [b])
    eng.step(Action("switch", switch_slot=1), Action("gather"))
    eng.step(Action("move", move_slot=0, choice=0), Action("gather"))
    assert st.sides["player"].choice_branches.get("7000364") == 0b01
    eng.step(Action("move", move_slot=0, choice=1), Action("gather"))
    assert st.sides["player"].choice_complete == 1
    eng.step(Action("switch", switch_slot=0), Action("gather"))
    inst = bm.get_buff(a, "20010898")
    assert inst is not None and inst.stacks == 1


def test_prince_promise_once_per_turn(data):
    """王子的诺言 200294：每回合各 1 次，获益→能耗-1，获损→能耗+1。"""
    from roco_arena.engine.effects import EffectContext, EffectResolver
    a = _mk(data, "3591", "a")          # 十字蝌蚪，pet_feature=200294
    b = _mk(data, "3002", "b")
    assert a.ability_id == "200294"
    st, eng = _battle(data, [a], [b])
    resolver = EffectResolver()
    ctx = EffectContext(user=a, target=a, move=data.moves["7020360"], slot=None,
                        field=st.field, data=data, rng=eng.rng,
                        log=lambda e: st.events.append(e), state=st,
                        user_side="player")
    resolver._apply_official_buff(ctx, data.buffs["20010010"],
                                  {"effect_id": "20010010", "target": 1})
    assert bm.get_buff(a, "20320540") is not None
    # 同一回合第二种增益 → 不再触发
    resolver._apply_official_buff(ctx, data.buffs["20010020"],
                                  {"effect_id": "20010020", "target": 1})
    assert bm.get_buff(a, "20320540").stacks == 1
    # 下一回合再获得增益 → 第 2 层
    st.turn += 1
    resolver._apply_official_buff(ctx, data.buffs["20010010"],
                                  {"effect_id": "20010010", "target": 1})
    assert bm.get_buff(a, "20320540").stacks == 2
    # 获得减益 → 能耗 +1，同回合只 1 次
    resolver._apply_official_buff(ctx, data.buffs["20010030"],
                                  {"effect_id": "20010030", "target": 1})
    resolver._apply_official_buff(ctx, data.buffs["20010040"],
                                  {"effect_id": "20010040", "target": 1})
    assert bm.get_buff(a, "20320550").stacks == 1


def test_savings_reserve_gather_turn_end_buff(data):
    """储备金 200330：聚能 1 次 → 回合末物攻 +50%（20176330×5 → 20680251×5）。"""
    a = _mk(data, "3802", "a")          # 沉金兽，pet_feature=200330
    b = _mk(data, "3002", "b")
    assert a.ability_id == "200330"
    st, eng = _battle(data, [a], [b])
    eng.step(Action("gather"), Action("gather"))
    # 回合末 DSL 展开后一次性载体被消费（buff_group_reduce 13 [1,99]）
    assert bm.get_buff(a, "20176330") is None
    inst = bm.get_buff(a, "20680251")
    assert inst is not None and inst.stacks == 5
    # 再聚能 1 次：新载体 5 层 → 再 +50%
    eng.step(Action("gather"), Action("gather"))
    assert bm.get_buff(a, "20680251").stacks == 10


def test_fallen_star_power_per_enemy_mark(data):
    """坠星 280011（order63）：敌方每层星陨印记 → 技能威力 +20%。"""
    from roco_arena.engine import buff_orders as bo
    a = _mk(data, "5009", "a")          # 祭礼巨像，pet_feature=280011
    b = _mk(data, "3002", "b")
    assert a.ability_id == "280011"
    bm.apply_buff(b, data.buffs["20940010"], data.buff_bases["2094001"],
                  stacks=3, source_uid=b.instance_id)
    st, eng = _battle(data, [a], [b])
    assert bo.target_buff_power_bp(data, a, b) == 6000   # 3×20%


def test_caught_you_enter_freeze_and_cost(data):
    """抓到你了 280012：入场敌方 2 层冻结；自己使敌方获得冻结 → 能耗 +1。"""
    from roco_arena.engine.effects import EffectContext, EffectResolver
    a = _mk(data, "5013", "a")          # 雪影冰灵，pet_feature=280012
    b = _mk(data, "3002", "b")
    assert a.ability_id == "280012"
    st, eng = _battle(data, [a], [b])
    inst = bm.get_buff(b, "20580010")
    assert inst is not None and inst.stacks == 2
    # 持有者再使敌方获得冻结 → 目标获得能耗 +1
    resolver = EffectResolver()
    ctx = EffectContext(user=a, target=b, move=data.moves["7020360"], slot=None,
                        field=st.field, data=data, rng=eng.rng,
                        log=lambda e: st.events.append(e), state=st,
                        user_side="player")
    resolver._apply_official_buff(ctx, data.buffs["20580010"],
                                  {"effect_id": "20580010"})
    assert bm.get_buff(b, "20320240") is not None


def test_gliding_grants_dual_defense(data):
    """游弋 280018：入场获得双防 +100%（order68 + charge.yaml）。"""
    a = _mk(data, "5022", "a")          # 伊兰龙，pet_feature=280018
    b = _mk(data, "3002", "b")
    assert a.ability_id == "280018"
    st, eng = _battle(data, [a], [b])
    assert bm.get_buff(a, "20010053") is not None


def test_wave_water_skill_cuts_all_costs(data):
    """浪潮 280001（order35 tt=12 静态行）：使用水系技能后全技能能耗 -2。"""
    a = _mk(data, "5010", "a", moves=("7050170", "7020360"))  # 圣水守护，水弹枪 cost2
    b = _mk(data, "3002", "b")
    assert a.ability_id == "280001"
    st, eng = _battle(data, [a], [b])
    assert eng._energy_cost(a, a.move_slots[0].move, a.move_slots[0]) == 2
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert bm.get_buff(a, "20320570") is not None
    assert eng._energy_cost(a, a.move_slots[0].move, a.move_slots[0]) == 0


def test_three_drums_cost3_skill_grants_buff(data):
    """三鼓作气 280020（order64 scope6）：使用能耗 3 技能后双攻双防 +20%。"""
    a = _mk(data, "5024", "a", moves=("7000364",))   # 奇梦咪，双生打击 cost3
    b = _mk(data, "3002", "b")
    assert a.ability_id == "280020"
    st, eng = _battle(data, [a], [b])
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert bm.get_buff(a, "20011527") is not None


def test_king_dignity_cost1_power_bonus(data):
    """国王的威严 280004（order53）：能耗 1 的技能威力 +50%。"""
    from roco_arena.engine import buff_orders as bo
    a = _mk(data, "5006", "a", moves=("7020360",))   # 鸭吉吉国王
    b = _mk(data, "3002", "b")
    assert a.ability_id == "280004"
    st, eng = _battle(data, [a], [b])
    cost1 = next(m for m in data.moves.values()
                 if int(m.energy_cost or 0) == 1 and m.is_attack())
    flat53, mult53 = bo.order53_power_bonus(data, a, cost1)
    assert mult53 > 1.0 or flat53 > 0


def test_chess_counter_transforms_to_queen(data):
    """腾挪 200236（order67）：攻击技能应对成功 → 回满生命能量并变棋绮后。"""
    from roco_arena.engine import buff_orders as bo
    a = _mk(data, "3555", "a", moves=("7000369",))   # 棋棋，秘法潮汐 attack 应对
    b = _mk(data, "3002", "b")
    assert a.ability_id == "200236"
    st, eng = _battle(data, [a], [b])
    a.hp, a.energy = 1, 0
    move = a.move_slots[0].move
    payloads = bo.order67_payloads(data, a, ["attack"])
    assert payloads, "order67 应解析出 payload"
    eng._apply_counter_triggers("player", move, True)
    assert a.species_id == "3557"                    # 棋绮后
    assert a.hp == a.max_hp and a.energy == a.max_energy


def test_dual_blade_releases_twice(data):
    """双刃 200134（order15 第7组=0）：技能释放 2 次，只扣一次能量。"""
    a = _mk(data, "3133", "a", moves=("7000364",))   # 小螂
    b = _mk(data, "3002", "b")
    b.max_hp = b.hp = 99999
    assert a.ability_id == "200134"
    st, eng = _battle(data, [a], [b])
    e0 = a.energy
    eng.step(Action("move", move_slot=0), Action("gather"))
    dmg = [e for e in st.events
           if e["kind"] == "damage_dealt" and e.get("side") == "player"]
    assert len(dmg) == 2
    assert a.energy == e0 - 3
    assert a.move_slots[0].use_count == 2


def test_all_focus_decays_after_action(data):
    """全神贯注 280014：入场物攻+100%（10 层），每次行动后 -20%（2 层）。"""
    a = _mk(data, "5018", "a")          # 风暴战犬
    b = _mk(data, "3002", "b")
    b.max_hp = b.hp = 99999
    assert a.ability_id == "280014"
    st, eng = _battle(data, [a], [b])
    assert bm.get_buff(a, "20010015").stacks == 10
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert bm.get_buff(a, "20010015").stacks == 8


def test_mourner_scales_with_fainted_count(data):
    """悼亡 280024：双方队伍每有 1 只力竭 → 双攻 +30%（3 层 20011542）。"""
    a = _mk(data, "5016", "a")          # 恶魔狼王
    b = _mk(data, "3002", "b")
    assert a.ability_id == "280024"
    b.fainted = True
    b.hp = 0
    st, eng = _battle(data, [a], [b])
    eng._refresh_faint_count()
    assert bm.get_buff(a, "20011542").stacks == 3
    # 第二只力竭 → 6 层
    from roco_arena.engine import CombatantState
    b2 = _mk(data, "3002", "b2")
    b2.fainted = True
    b2.hp = 0
    st.sides["opponent"].team.append(b2)
    eng._refresh_faint_count()
    assert bm.get_buff(a, "20011542").stacks == 6


def test_dissolve_poison_carriers(data):
    """溶解腐蚀 280022：每携带 1 个毒系技能 → 2 层 20350351。"""
    poison = next(m for m in data.moves.values()
                  if m.element == "毒" and m.energy_cost is not None)
    a = _mk(data, "5012", "a", moves=(poison.skill_id, "7020360"))
    b = _mk(data, "3002", "b")
    assert a.ability_id == "280022"
    st, eng = _battle(data, [a], [b])
    inst = bm.get_buff(a, "20350351")
    assert inst is not None and inst.stacks == 2


def test_mercy_counts_only_own_team(data):
    """悲悯 200140（order22，299901=己方）：己方每只力竭 → 双攻 +30%。"""
    a = _mk(data, "3011", "a")          # 恶魔狼
    mate = _mk(data, "3002", "mate")
    b = _mk(data, "3002", "b")
    mate.fainted = True
    mate.hp = 0
    st, eng = _battle(data, [a, mate], [b])
    b.fainted = True
    b.hp = 0                            # 敌方力竭不计入「己方队伍」
    eng._refresh_faint_count()
    assert bm.get_buff(a, "20011541").stacks == 3


def test_walrus_igloo_speed_per_freeze_given(data):
    """海象冰屋 200119（order40 target2）：每赋予 1 层冻结 → 速度 +20%。"""
    from roco_arena.engine.effects import EffectContext, EffectResolver
    a = _mk(data, "3260", "a")          # 古拉海象
    b = _mk(data, "3002", "b")
    assert a.ability_id == "200119"
    st, eng = _battle(data, [a], [b])
    resolver = EffectResolver()
    ctx = EffectContext(user=a, target=b, move=data.moves["7020360"], slot=None,
                        field=st.field, data=data, rng=eng.rng,
                        log=lambda e: st.events.append(e), state=st,
                        user_side="player")
    resolver._apply_official_buff(ctx, data.buffs["20580010"],
                                  {"effect_id": "20580010"})
    resolver._apply_official_buff(ctx, data.buffs["20580010"],
                                  {"effect_id": "20580010"})
    assert a.ability_state.get("freeze_given") == 2
    eng._refresh_field_scale()
    # 2 层冻结 × 每次 2 层速度 buff = 4 层（每层 +10% → +40%）
    assert bm.get_buff(a, "20010100").stacks == 4


def test_combat_skill_counter_grants_power(data):
    """斗技 200148（order67）：应对成功后全技能威力 +30。"""
    a = _mk(data, "3086", "a")          # 可立鸡
    b = _mk(data, "3002", "b")
    assert a.ability_id == "200148"
    st, eng = _battle(data, [a], [b])
    eng._apply_counter_triggers("player", a.move_slots[0].move, True)
    assert bm.get_buff(a, "20230445") is not None


def test_dissolve_spread_counts_poison_skills(data):
    """溶解扩散 200111：每携带 1 个毒系技能 → 1 层 20350350。"""
    poison = next(m for m in data.moves.values()
                  if m.element == "毒" and m.energy_cost is not None)
    a = _mk(data, "3330", "a", moves=(poison.skill_id, "7020360"))
    b = _mk(data, "3002", "b")
    assert a.ability_id == "200111"
    st, eng = _battle(data, [a], [b])
    inst = bm.get_buff(a, "20350350")
    assert inst is not None and inst.stacks == 1


def test_permafrost_counts_ice_skills(data):
    """冻土 200120：每携带 1 个冰系技能 → 1 层 20230571（地系威力+10%）。"""
    ice = next(m for m in data.moves.values()
               if m.element == "冰" and m.energy_cost is not None)
    a = _mk(data, "3262", "a", moves=(ice.skill_id, "7020360"))
    b = _mk(data, "3002", "b")
    assert a.ability_id == "200120"
    st, eng = _battle(data, [a], [b])
    inst = bm.get_buff(a, "20230571")
    assert inst is not None and inst.stacks == 1


def test_fear_blocks_zero_energy_attacker(data):
    """惊吓 200157（order11 条件位）：攻击方能量为 0 → 伤害免疫。"""
    from roco_arena.engine import buff_orders as bo
    a = _mk(data, "3060", "a")          # 小灵面
    b = _mk(data, "3002", "b")
    assert a.ability_id == "200157"
    st, eng = _battle(data, [a], [b])
    b.energy = 0
    assert bo.damage_taken_mult(data, a, b) == 0.0
    b.energy = 5
    assert bo.damage_taken_mult(data, a, b) == 1.0


def test_refinement_counts_team_defense_skills(data):
    """定向精炼 200172（effect order34 类别=防御）：每 1 次防御技能 → 1 层。"""
    a = _mk(data, "3206", "a")          # pet_feature=200172
    mate = _mk(data, "3002", "mate")
    b = _mk(data, "3002", "b")
    assert a.ability_id == "200172"
    st, eng = _battle(data, [a, mate], [b])
    st.sides["player"].kind_uses["defense"] = 2
    eng.features.on_enter("player")
    inst = bm.get_buff(a, "20230570")
    assert inst is not None and inst.stacks == 2


def test_drum_counts_team_status_skills(data):
    """拨浪鼓 200181（effect order34 类别=状态）：每 1 次状态技能 → 1 层。"""
    a = _mk(data, "3225", "a")          # pet_feature=200181
    mate = _mk(data, "3002", "mate")
    b = _mk(data, "3002", "b")
    assert a.ability_id == "200181"
    st, eng = _battle(data, [a, mate], [b])
    st.sides["player"].kind_uses["status"] = 1
    eng.features.on_enter("player")
    inst = bm.get_buff(a, "20230790")
    assert inst is not None and inst.stacks == 1


def test_depth_focus_full_stacks_first_turn(data):
    """专注力 200149：入场首回合物攻 +100%（10×10%），回合末移除。"""
    a = _mk(data, "3070", "a")          # 护主犬
    b = _mk(data, "3002", "b")
    assert a.ability_id == "200149"
    st, eng = _battle(data, [a], [b])
    assert bm.get_buff(a, "20010014").stacks == 10
    eng._turn_end()
    assert bm.get_buff(a, "20010014") is None


def test_ethereal_fighter_truncates_conflicting_bases(data):
    """200271 空灵斗士：20010019 原始 21 条 base 与 desc +20% 冲突，按 desc 截断。"""
    a = _mk(data, "3423", "a")          # 空灵兽
    b = _mk(data, "3002", "b")
    assert a.ability_id == "200271"
    st, eng = _battle(data, [a], [b])
    eng._turn_end()                     # 空灵斗士：回合末获得 20% 攻击
    inst = bm.get_buff(a, "20010019")
    assert inst is not None and inst.stacks == 1
    from roco_arena.engine.effects import stat_attrs_of
    attrs = stat_attrs_of(data, data.buffs["20010019"])
    by_code = {x["attr_code"]: x["repeat"] for x in attrs}
    assert by_code.get("29") == 2 and by_code.get("30") == 2
    # 面板 stage：物攻 +0.2、魔攻 +0.2（不是 1.1/1.0）
    assert abs(float(a.stages.get("atk", 0)) - 0.2) < 1e-6
    assert abs(float(a.stages.get("spatk", 0)) - 0.2) < 1e-6


def test_choice_master_uses_other_branch(data):
    """有求必应 200306：选择技额外使用另一种分支，并使该技能冷却 1 回合。"""
    a = _mk(data, "3230", "a", moves=("7000365",))   # 加灵
    b = _mk(data, "3002", "b")
    assert a.ability_id == "200306"
    st, eng = _battle(data, [a], [b])
    eng.step(Action("move", move_slot=0, choice=0), Action("gather"))
    assert bm.get_buff(a, "20450050") is not None       # A：连击数+2
    assert bm.get_buff(a, "20010010") is not None       # B：攻击+60%
    assert a.cooldowns.get(0) == 1   # 设置 2，回合末 -1 → 下回合不可用
    assert any(e["kind"] == "order_choice_extra" for e in st.events)


def test_guard_counter_transforms_after_two(data):
    """保卫 200237：防御技能应对 2 次后才变棋绮后。"""
    a = _mk(data, "3558", "a")          # 棋齐垒
    b = _mk(data, "3002", "b")
    assert a.ability_id == "200237"
    st, eng = _battle(data, [a], [b])
    guard = next(m for m in data.moves.values() if "defense" in (m.counter_types or []))
    a.hp, a.energy = 1, 0
    eng._apply_counter_triggers("player", guard, True)
    assert a.species_id == "3558"       # 第 1 次不变身
    eng._apply_counter_triggers("player", guard, True)
    assert a.species_id == "3557"       # 第 2 次变棋绮后
    assert a.hp == a.max_hp and a.energy == a.max_energy


def test_soul_bird_blocks_only_low_cost_attacks(data):
    """逐魂鸟 200232（order11 条件 [7]=3）：只有能耗≤1的攻击技能被免疫。"""
    from roco_arena.engine import buff_orders as bo
    a = _mk(data, "3534", "a")          # 斑斑
    b = _mk(data, "3002", "b")
    assert a.ability_id == "200232"
    st, eng = _battle(data, [a], [b])
    low = next(m for m in data.moves.values()
               if int(m.energy_cost or 0) <= 1 and m.is_attack())
    high = next(m for m in data.moves.values()
                if int(m.energy_cost or 0) >= 3 and m.is_attack())
    assert bo.damage_taken_mult(data, a, b, low) == 0.0
    assert bo.damage_taken_mult(data, a, b, high) == 1.0


def test_warden_scion_on_defense_counter(data):
    """守望者 200295（order67 目标码 -1）：防御应对成功 → 敌方获得萌化。"""
    a = _mk(data, "3697", "a")          # 稻草人
    b = _mk(data, "3002", "b")
    assert a.ability_id == "200295"
    st, eng = _battle(data, [a], [b])
    b.max_hp = b.hp = 99999
    guard = next(m for m in data.moves.values()
                 if "defense" in (m.counter_types or []))
    eng._apply_counter_triggers("player", guard, True)
    assert bm.get_buff(b, "21020040") is not None
    assert bm.get_buff(a, "21020040") is None


def test_star_walker_converts_marks_to_star(data):
    """与星星同行 200217：攻击命中后敌方全部印记 → 同层数星陨印记。"""
    a = _mk(data, "3466", "a")          # 星云旅者
    b = _mk(data, "3002", "b")
    b.max_hp = b.hp = 99999
    bm.apply_buff(b, data.buffs["20070011"], data.buff_bases["2007001"],
                  stacks=3, source_uid=b.instance_id)
    assert a.ability_id == "200217"
    st, eng = _battle(data, [a], [b])
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert bm.get_buff(b, "20070011") is None
    assert bm.get_buff(b, "20940010").stacks == 3


def test_electronic_music_thunder_conduct(data):
    """电子音乐 200303：雷鸣天气 + 电系技能 → 敌方获得引电。"""
    electric = next(m for m in data.moves.values()
                    if m.element == "电" and m.is_attack()
                    and int(m.energy_cost or 0) <= 3)
    a = _mk(data, "3351", "a", moves=(electric.skill_id,))   # 霹雳宝宝
    b = _mk(data, "3002", "b")
    b.max_hp = b.hp = 99999
    assert a.ability_id == "200303"
    st, eng = _battle(data, [a], [b])
    st.field.weather = "thunder"
    st.field.weather_turns = 5
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert bm.get_buff(b, "20011586") is not None


def test_gene_edit_cost_is_last_turn_sum(data):
    """基因编辑 200318：基础能耗 = 上回合双方使用技能能耗之和。"""
    a = _mk(data, "3767", "a", moves=("7000364",))   # 章脑丸
    b = _mk(data, "3002", "b")
    assert a.ability_id == "200318"
    st, eng = _battle(data, [a], [b])
    eng._turn_meta["player"] = {"cost": 3}
    eng._turn_meta["opponent"] = {"cost": 1}
    eng._turn_end()
    assert a.ability_state.get("gene_edit_cost") == 4
    slot = a.move_slots[0]
    assert eng._energy_cost(a, slot.move, slot) == 4
