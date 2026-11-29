"""damage_rule 插件测试：19 按层缩放 / 36 消耗全能量 / 37 生命阈值 / 5 其他技能成长。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from roco_arena.engine import (CombatantState, EngineData, FieldState, MoveSlot,
                              StatBlock)
from roco_arena.engine.damage import DamageContext, DamageModel


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _ctx(data, move_id, atk_hp_frac=1.0, atk_energy=0, atk_slots=None,
         def_poison=0, def_freeze=0):
    attacker = CombatantState(
        instance_id="a", species_id="a", name="攻", level=60, elements=[],
        base_stats=StatBlock(hp=400, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=int(400 * atk_hp_frac), max_hp=400, energy=atk_energy, max_energy=10,
        move_slots=atk_slots or [MoveSlot(data.moves[move_id], 0)],
    )
    defender = CombatantState(
        instance_id="d", species_id="d", name="守", level=60, elements=[],
        base_stats=StatBlock(hp=400, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=400, max_hp=400, energy=0, max_energy=10,
        move_slots=[MoveSlot(next(iter(data.moves.values())), 0)],
    )
    if def_poison:
        defender.statuses["poison"] = def_poison
    if def_freeze:
        defender.statuses["freeze"] = def_freeze
    slot = attacker.move_slots[0]
    model = DamageModel(data, {"damage": {"stab": 1.0}})
    ctx = DamageContext(attacker=attacker, defender=defender, move=slot.move,
                        slot=slot, field=FieldState(), data=data, rng=None)
    return model, ctx, attacker, defender


def test_rule19_poison_stack_scaling(data):
    """瘴上加毒：敌方每 1 层中毒威力 +20（官方 desc E0）。"""
    model, ctx, _, _ = _ctx(data, "7000379", def_poison=3)
    power = DAMAGE_RULE_POWER(model, ctx)
    assert power == 80 + 20 * 3, "80 基础 + 20×3 层"


def DAMAGE_RULE_POWER(model, ctx):
    return model._effective_power(ctx)


def test_rule19_energy_scaling(data):
    """甜蜜陷阱：自己每有 1 能量威力 +10（官方 desc E0）。"""
    model, ctx, attacker, _ = _ctx(data, "7030570", atk_energy=5)
    assert model._effective_power(ctx) == 60 + 10 * 5


def test_rule19_untracked_marks_count_zero(data):
    """天体吸积资源=印记（引擎未追踪）→ 只吃基础威力，不猜层数。"""
    model, ctx, _, _ = _ctx(data, "7190440")
    assert model._effective_power(ctx) == 20


def test_rule36_consume_all_energy(data):
    """魔能爆：消耗所有能量，档位威力 = param[消耗]（÷1000，E4 无标定样本）。"""
    model, ctx, attacker, _ = _ctx(data, "7020550", atk_energy=5)
    power = model._effective_power(ctx)
    assert attacker.energy == 0, "施放后能量清空"
    assert power == 1350000 / 1000, "5 能量档位 1350000bp → 1350（E4 标度）"


def test_rule36_zero_energy_fallback(data):
    """0 能量无消耗档位 → 零伤（不猜最小档）。"""
    model, ctx, attacker, _ = _ctx(data, "7020550", atk_energy=0)
    power = model._effective_power(ctx)
    assert power == 0.0


def test_rule37_hp_threshold_bonus(data):
    """筛管奔流：生命 >80% 威力 +75（官方 desc E0）。"""
    model, ctx, _, _ = _ctx(data, "7030480", atk_hp_frac=0.9)
    assert model._effective_power(ctx) == 80 + 75
    model2, ctx2, _, _ = _ctx(data, "7030480", atk_hp_frac=0.5)
    assert model2._effective_power(ctx2) == 80


def test_rule5_other_use_growth(data):
    """光能聚集：每使用过其他草系技能威力 +60（官方 desc E0，计数口径 E3）。"""
    move = data.moves["7030210"]          # 光能聚集（草，+60/次）
    other_grass = data.moves["7030100"]   # 疯狂生长（草）
    other_fire = data.moves["7040430"]    # 炎打（火）
    attacker = CombatantState(
        instance_id="a", species_id="a", name="攻", level=60, elements=[],
        base_stats=StatBlock(hp=400, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=400, max_hp=400, energy=20, max_energy=10,
        move_slots=[MoveSlot(move, 0), MoveSlot(other_grass, 1), MoveSlot(other_fire, 2)],
    )
    attacker.move_slots[1].use_count = 2
    attacker.move_slots[2].use_count = 5
    ctx = DamageContext(attacker=attacker, defender=attacker, move=move,
                        slot=attacker.move_slots[0], field=FieldState(),
                        data=data, rng=None)
    model = DamageModel(data, {"damage": {"stab": 1.0}})
    assert model._effective_power(ctx) == 100 + 60 * 2, "只计同系（草）其他技能"
    # 超级！光能聚集 +80/次
    mega = data.moves["7000377"]
    ctx2 = DamageContext(attacker=attacker, defender=attacker, move=mega,
                         slot=MoveSlot(mega, 3), field=FieldState(),
                         data=data, rng=None)
    attacker.move_slots.append(ctx2.slot)
    assert model._effective_power(ctx2) == 100 + 80 * 2


def test_rule38_speed_tiers(data):
    """闪击：速度比敌方越高，档位威力越高（比值带 E3，档位表 E0）。"""
    fast = CombatantState(
        instance_id="a", species_id="a", name="快", level=60, elements=[],
        base_stats=StatBlock(hp=400, atk=100, defense=100, spatk=100, spdef=100, speed=150),
        hp=400, max_hp=400, energy=10, max_energy=10,
        move_slots=[MoveSlot(data.moves["7150250"], 0)],
    )
    slow = CombatantState(
        instance_id="d", species_id="d", name="慢", level=60, elements=[],
        base_stats=StatBlock(hp=400, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=400, max_hp=400, energy=0, max_energy=10,
        move_slots=[MoveSlot(data.moves["7040430"], 0)],
    )
    model = DamageModel(data, {"damage": {"stab": 1.0}})
    ctx_fast = DamageContext(attacker=fast, defender=slow, move=data.moves["7150250"],
                             slot=fast.move_slots[0], field=FieldState(),
                             data=data, rng=None)
    # 速度比 3.0 → 最高档 140
    assert model._effective_power(ctx_fast) == 140
    ctx_rev = DamageContext(attacker=slow, defender=fast, move=data.moves["7150250"],
                            slot=slow.move_slots[0], field=FieldState(),
                            data=data, rng=None)
    # 速度比 1/3 → 比值带第二档（E3 边界假设：0.25<r≤0.5 → 20）
    assert model._effective_power(ctx_rev) == 20


# ---------------- rule 35 体重档位：官方 cr_weight ----------------

def test_weight_bins_from_official_config(data):
    """档位边界来自 BATTLE_GLOBAL_CONFIG cr_weight（克→kg），不再硬编码。"""
    from roco_arena.engine.damage import _weight_bins_kg
    assert _weight_bins_kg(data) == [4.0, 14.0, 30.0, 60.0, 120.0]


def test_sugar_ball_uses_weight_diff_bins(data):
    """砂糖弹球 7160150：双方体重差 → 档位威力 [20,40,60,80,100,120]。"""
    from roco_arena.engine.damage import _weight_diff_tiers
    _, ctx, attacker, defender = _ctx(data, "7160150")
    attacker.weight_kg, defender.weight_kg = 10.0, 5.0           # 差 5 → <14 → 40
    assert _weight_diff_tiers(ctx) == 40.0
    attacker.weight_kg, defender.weight_kg = 200.0, 5.0          # 差 195 → 120
    assert _weight_diff_tiers(ctx) == 120.0


def test_tonnage_press_uses_defender_weight_bins(data):
    """吨位压制 7020990：敌方体重越低威力越高 → <4kg 取 160，<60kg 取 100。"""
    from roco_arena.engine.damage import _weight_diff_tiers
    _, ctx, _, defender = _ctx(data, "7020990")
    defender.weight_kg = 3.0
    assert _weight_diff_tiers(ctx) == 160.0
    defender.weight_kg = 50.0
    assert _weight_diff_tiers(ctx) == 100.0


def test_unimplemented_damage_flags_warn(data):
    """crit/accuracy 开关打开但未实现 → 显式告警，不静默。"""
    from dataclasses import replace
    from roco_arena.engine import BattleEngine, BattleState, SideState
    rules = dict(data.battle_rules or {})
    rules["damage"] = {**(rules.get("damage") or {}), "crit_enabled": True}
    d2 = replace(data, battle_rules=rules)
    st = BattleState(battle_id="t", mode_id="pvp_ranked")
    p = CombatantState(instance_id="p", species_id="p", name="p", level=60, elements=[],
                       base_stats=StatBlock(hp=100, atk=10, defense=10, spatk=10, spdef=10, speed=10), hp=100, max_hp=100,
                       move_slots=[MoveSlot(data.moves["7020360"], 0)])
    st.sides["player"] = SideState("player", "p", [p], 0, 4)
    st.sides["opponent"] = SideState("opponent", "o", [p.clone()], 0, 4)
    eng = BattleEngine(st, d2, seed=1)
    ev = [e for e in st.events if e["kind"] == "config_unimplemented"]
    assert ev and ev[0]["flag"] == "crit_enabled"
