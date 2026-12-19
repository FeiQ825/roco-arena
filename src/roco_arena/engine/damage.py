"""Damage calculation + special damage_rule handlers (plugin registry)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable

from .data import EngineData, MoveDef
from .state import CombatantState, FieldState
from . import buffs as bufmod

# PETBASE.<元素>_enhance（E0 字段 + 客户端 Enum.AttributeType.AT_*_ENHANCE 39-57）。
# 实测（2026-11-28 真机 PVP）：恶魔叮 翼系技/异系技 伤害比 1.248 ≈ wing_enhance 2500
# （+25%）；扣掉该强化后残差 0.998 → 没有额外的全局本系倍率。
ELEMENT_ENHANCE_FIELD = {
    "普通": "common_enhance", "草": "grass_enhance", "火": "fire_enhance",
    "水": "water_enhance", "光": "light_enhance", "地": "stone_enhance",
    "冰": "ice_enhance", "龙": "dragon_enhance", "电": "electric_enhance",
    "毒": "toxic_enhance", "虫": "insect_enhance", "武": "fight_enhance",
    "翼": "wing_enhance", "萌": "moe_enhance", "幽": "ghost_enhance",
    "恶": "demon_enhance", "机械": "mechanic_enhance", "幻": "phantom_enhance",
}


@dataclass
class DamageContext:
    attacker: CombatantState
    defender: CombatantState
    move: MoveDef
    slot: Any                    # MoveSlot（运行时状态）
    field: FieldState
    data: EngineData
    rng: Any
    is_counter_exec: bool = False      # 本次为应对变体执行（rule 15 愿力 ×2.5）
    countered_power: float = 0.0       # 被应对技能的威力（rule 22 威力复制）
    category_override: str | None = None  # 动态类别覆盖（愿力冲击双攻取高）
    enemy_team: list | None = None     # 对方队伍（rule 40 力竭计数）
    first_strike: bool = False         # 本次攻击是否先手（风起印记条件）
    state: Any = None                  # BattleState（order 160 需要上回合系别记录）
    actual_cost: int | None = None     # 本次实际能耗（rule 36 逆袭/涌泉 按能耗差）
    uses_before: int | None = None     # 本次行动前的已用次数（rule 4/13「使用后」）
    dry_run: bool = False              # 估算路径：禁止任何状态副作用
    freeze_double: bool = False        # 输出：应对成功冻结翻倍（turn 统一结算）
    ignore_resistance: bool = False    # order 8：本次攻击无视敌方系别抵抗


@dataclass
class DamageResult:
    damage: int
    hits: int
    power: float
    type_mult: float
    weather_mult: float
    stab_mult: float
    unsupported_rule: int | None = None
    pre_reduction: int = 0        # 减伤乘区之前的伤害（"减免变治疗"用）


def _weight_bins_kg(data: EngineData) -> list[float]:
    """官方体重档位：BATTLE_GLOBAL_CONFIG `cr_weight`（单位克，E0）。

    官方值 [0,4000,14000,30000,60000,120000,999999] → 档位边界 4/14/30/60/120 kg。
    旧实现把该表硬编码成 [4,14,30,60,120]，且用技能中文名分支——已改为读表 + skill_id。
    """
    gc = getattr(data, "global_config", None) or {}
    row = gc.get("cr_weight") or {}
    vals = [int(x) for x in (row.get("numList") or []) if isinstance(x, (int, float))]
    if len(vals) >= 3:
        return [v / 1000.0 for v in vals[1:-1]]
    return [4.0, 14.0, 30.0, 60.0, 120.0]


def _weight_diff_tiers(ctx: DamageContext) -> float:
    """rule 35：体重档位。params[1:7] 为档位威力（6 档）。

    - 7160150 砂糖弹球「双方体重差越大，威力越高」→ 档位按 |体重差|
    - 7020990 吨位压制「敌方体重越低，威力越高」→ 档位按敌方体重
    档位边界来自官方 cr_weight（E0）；方向来自技能 desc（E0）。
    """
    params = ctx.move.power_params
    if len(params) >= 7 and params[0] == 0:
        thresholds = _weight_bins_kg(ctx.data)
        tiers = params[1:7]
        if not tiers:
            return 0.0
        if ctx.move.skill_id == "7160150":
            value = abs((ctx.attacker.weight_kg or 0.0) - (ctx.defender.weight_kg or 0.0))
        else:
            # 吨位压制「越低越高」与以重制重「越高越高」都按敌方体重查同一张档位表：
            # 档位表本身方向已由官方 params 给出（降序/升序），不需要按技能分支
            value = ctx.defender.weight_kg or 0.0
        for i, th in enumerate(thresholds):
            if value < th:
                return float(tiers[i])
        return float(tiers[-1])
    if len(params) >= 2:
        return float(params[1])
    return 0.0


def _enemy_total_energy_cost(ctx: DamageContext) -> float:
    """rule 41：威力 = 敌方技能总能耗 × params[2]。"""
    params = ctx.move.power_params
    mult = float(params[2]) if len(params) >= 3 else 1.0
    total = sum(m.move.energy_cost for m in ctx.defender.move_slots)
    return float(total * mult)


def _per_use_growth(ctx: DamageContext) -> float:
    """rule 13：每次使用后威力永久 +params[2]。"""
    params = ctx.move.power_params
    base = float(params[0]) if params else 0.0
    per_use = float(params[2]) if len(params) >= 3 else 0.0
    uses = ctx.uses_before if ctx.uses_before is not None else ctx.slot.use_count
    return base + per_use * uses


def _per_counter_success(ctx: DamageContext) -> float:
    """rule 9：每应对成功1次，威力永久 +params[1]。"""
    params = ctx.move.power_params
    base = float(params[0]) if params else 0.0
    per = float(params[1]) if len(params) >= 2 else 0.0
    # 能量刃本身不是应对技：计的是**精灵**累计应对成功次数（desc E0）
    return base + per * int(getattr(ctx.attacker, "counter_successes", 0) or 0)


# rule 10 的「谁失去生命」按 desc 分：燃尽 7040460 判**敌方**，其余判自己
RULE10_ENEMY_SUBJECT = {"7040460"}


def _per_lost_hp(ctx: DamageContext) -> float:
    """rule 10：每失去 params[2]% 生命（bp=params[1]），威力 +params[3]。

    主体按 desc：燃尽「**敌方**每失去5%生命 -5」→ defender；
    垂死反击/血契/彗星「自己每失去…」→ attacker。
    """
    params = ctx.move.power_params
    base = float(params[0]) if params else 0.0
    lost_bp = float(params[1]) if len(params) >= 2 else 500.0
    per_step = float(params[2]) if len(params) >= 3 else 0.0
    subject = ctx.defender if ctx.move.skill_id in RULE10_ENEMY_SUBJECT else ctx.attacker
    lost = subject.max_hp - subject.hp
    steps = math.floor(lost / max(1.0, subject.max_hp * lost_bp / 10000.0))
    return base + per_step * steps


def _per_entry(ctx: DamageContext) -> float:
    """rule 32：每次入场威力永久 +params[2]。"""
    params = ctx.move.power_params
    base = float(params[0]) if params else 0.0
    per = float(params[2]) if len(params) >= 3 else 0.0
    return base + per * ctx.slot.entry_count


def _per_stack_scaling(ctx: DamageContext) -> float:
    """rule 19：按资源层数缩放。[基础威力, ?, ?, 资源码, 0, 每层加成]。

    资源码→引擎状态（desc 逐族对照，E3）：28=敌方中毒层数；20580010=敌方冻结层数；
    20011583=自己当前能量；26=敌方印记（引擎未追踪标记层，计 0 并在事件中可见）。
    官方 desc 验证：甜蜜陷阱+10/能量、瘴上加毒+20/中毒、鸩毒+10（应对变体行自带+40）、
    碎冰冰+20/冻结、天体吸积+20/印记。
    """
    params = ctx.move.power_params
    base = float(params[0]) if params else 0.0
    per = float(params[5]) if len(params) >= 6 else 0.0
    res = params[3] if len(params) >= 4 else None
    if res == 28:
        stacks = ctx.defender.statuses.get("poison", 0)
    elif res == 20580010:
        stacks = ctx.defender.statuses.get("freeze", 0)
    elif res == 20011583:
        stacks = ctx.attacker.energy
    elif res == 26:
        # 「敌方每层印记」：官方 type=4 印记 buff 层数合计（BUFF_TYPE「印记」）
        stacks = sum(int(b.stacks) for b in ctx.defender.active_buffs
                     if bufmod.is_mark_buff(ctx.data.buffs.get(b.buff_id)))
    else:
        stacks = 0
    return base + per * stacks


# rule 36 实为三种语义（按 desc/参数形态拆分，E0）：
#   魔能爆 7020550/7880058：消耗全部能量，档位 bp/1000（标定 E4）
#   逆袭 7021150「本技能能耗每+1，威力+50」：不消耗能量
#   涌泉 7050390 / 叠浪 7050480「能耗每-1，威力+10」：不消耗能量
RULE36_CONSUME = {"7020550", "7880058"}
RULE36_COST_UP = {"7021150"}
RULE36_COST_DOWN = {"7050390", "7050480"}


def _rule36_dispatch(ctx: DamageContext) -> float:
    """rule 36：三族分派（魔能爆消耗 / 逆袭能耗+ / 涌泉·叠浪能耗-）。"""
    params = ctx.move.power_params
    base = float(params[0]) if params else 0.0
    sid = ctx.move.skill_id
    tiers = params[1:] if len(params) > 1 else []
    big_tiers = bool(tiers) and max(float(x) for x in tiers) >= 100000
    if sid in RULE36_CONSUME or big_tiers:
        consumed = int(ctx.attacker.energy)
        if consumed > 0 and not ctx.dry_run:
            ctx.attacker.lose_energy(consumed)
        if not tiers or consumed <= 0:
            return 0.0
        return float(tiers[min(consumed, len(tiers)) - 1]) / 1000.0
    cost = int(ctx.actual_cost if ctx.actual_cost is not None
               else (ctx.move.energy_cost or 0))
    base_cost = int(ctx.move.energy_cost or 0)
    if sid in RULE36_COST_UP:
        return base + 50.0 * max(0, cost - base_cost)
    if sid in RULE36_COST_DOWN:
        return base + 10.0 * max(0, base_cost - cost)
    return base


def _hp_threshold_bonus(ctx: DamageContext) -> float:
    """rule 37：生命 > param[4]% 时威力 +param[6]（筛管奔流：>80% → +75）。

    针刺射击（params 仅 [80]）走基础威力；其"敌方换人回复7能量"为
    换人联动效果，待换人事件钩子实现（描述锚定 E0）。
    """
    params = ctx.move.power_params
    base = float(params[0]) if params else 0.0
    if len(params) >= 7 and params[4]:
        hp_pct = ctx.attacker.hp / max(1.0, ctx.attacker.max_hp) * 100
        if hp_pct > float(params[4]):
            return base + float(params[6])
    return base


def _per_other_use_growth(ctx: DamageContext) -> float:
    """rule 5：每使用过其他技能 N 次，威力永久 +param[4]（光能聚集 +80/过曝 +30）。

    param[1]=-1 → 统计所有其他技能；否则统计同系别其他技能（E3 解释）。
    """
    params = ctx.move.power_params
    base = float(params[0]) if params else 0.0
    per = float(params[4]) if len(params) >= 5 else 0.0
    mode = params[1] if len(params) >= 2 else None
    count = 0
    for s in ctx.attacker.move_slots:
        if s is ctx.slot:
            continue
        if mode == -1 or (ctx.move.element and s.move.element == ctx.move.element):
            count += s.use_count
    return base + per * count


def _energy_drained_bonus(ctx: DamageContext) -> float:
    """rule 15 触底强击子族：使用后能量耗尽 → 威力 +param[3]。"""
    params = ctx.move.power_params
    base = float(params[0])
    return base + float(params[3]) if ctx.attacker.energy == 0 and len(params) >= 4 else base


def _wish_dynamic_category(ctx: DamageContext) -> float:
    """rule 15 愿力冲击子族：双攻取高定类别；应对状态威力 ×2.5（+150%）。"""
    atk = max(ctx.attacker.atk_stat(), ctx.attacker.spatk_stat())
    ctx.category_override = "physical" if ctx.attacker.atk_stat() >= ctx.attacker.spatk_stat() else "magic"
    del atk
    base = float(ctx.move.power_params[0])
    return base * 2.5 if ctx.is_counter_exec else base


def _rule15_dispatch(ctx: DamageContext) -> float:
    params = ctx.move.power_params
    return _energy_drained_bonus(ctx) if len(params) >= 4 else _wish_dynamic_category(ctx)


def _condition_power(ctx: DamageContext) -> float:
    """rule 29：[基础, 阵营, 资源码, ?, 加成, ?, 应对标记]。

    自己有减益(+40/+60)；敌方有冻结(+60，应对：冻结翻倍)。
    """
    params = ctx.move.power_params
    base = float(params[0])
    side = params[1]; resource = params[2]
    bonus = float(params[4]) if len(params) >= 5 else 0.0
    met = False
    if side == 0 and resource == 2:
        met = (any(v < 0 for v in ctx.attacker.stages.values())
               or any(ctx.attacker.statuses.values()))
    elif side == 1 and resource == 20580010:
        stacks = ctx.defender.statuses.get("freeze", 0)
        met = stacks > 0
        if met and ctx.is_counter_exec and int(params[6] if len(params) >= 7 else 0) == 1:
            # 不在伤害函数里改状态（估算/多段会重复翻倍）：只置输出标记，turn 结算一次
            ctx.freeze_double = True
    return base + bonus if met else base


def _compare_tiers(ctx: DamageContext) -> float:
    """rule 38：[基础威力, 属性码, 档位表...]。比值分带取档（带边界 E3 假设）。

    属性码（ATTRIBUTE icon 列）：4=物防、6=速度。升序档=比值越高威力越高（闪击），
    降序档=越慢越高（地3 170→70）——同一比值带逻辑两者皆洽。
    """
    params = ctx.move.power_params
    base = float(params[0])
    attr = params[1]
    tiers = params[2:]
    my = (ctx.attacker.def_stat() if attr == 4 else ctx.attacker.effective_speed()) or 1
    en = (ctx.defender.def_stat() if attr == 4 else ctx.defender.effective_speed()) or 1
    r = my / max(1.0, en)
    edges = [0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0, 2.25, 2.5]
    idx = sum(1 for edge in edges if r > edge)
    idx = min(idx, len(tiers) - 1)
    return float(tiers[idx]) if tiers else base


def _energy_threshold_nuke(ctx: DamageContext) -> float:
    """rule 18：能量条件倍数。倍数 = 1 + param[4]/100（穿膛 400→5×、背袭 1900→20×）。

    穿膛 param[2]=2 → 能量≤2；背袭 param[2]=0 → 能量=0。
    """
    params = ctx.move.power_params
    base = float(params[0])
    threshold = float(params[2]) if len(params) >= 3 else 0.0
    mult_bp = float(params[4]) if len(params) >= 5 else 0.0
    # desc（E0）：「若**敌方**能量 ≤2 / =0」——判的是受击方能量
    if ctx.defender.energy <= threshold:
        return base * (1.0 + mult_bp / 100.0)
    return base


def _rule27_enemy_energy(ctx: DamageContext) -> float:
    """rule 27：敌方每有 1 能量，威力 -params[1]/100（坟场搏击 E0 desc）。

    dam_para [180, -1800] + desc「每有1能量 -10%」→ -1800/100/180 = -10%/能量，
    即 power = base + params[1]/100 × 敌方能量（10 能量时归零）。
    """
    params = ctx.move.power_params
    base = float(params[0]) if params else 0.0
    per_energy = float(params[1]) / 100.0 if len(params) >= 2 else 0.0
    power = base + per_energy * max(0, int(ctx.defender.energy))
    return max(0.0, power)


def _ko_growth(ctx: DamageContext) -> float:
    """rule 11：每次击败敌方威力永久 +param[1]。"""
    params = ctx.move.power_params
    base = float(params[0]) if params else 0.0
    per = float(params[1]) if len(params) >= 2 else 0.0
    return base + per * ctx.slot.ko_count


def _slot_neighbor_power(ctx: DamageContext) -> float:
    """rule 24：钢钻 威力=两侧技能威力和÷3（param[2]=33→÷99？按 desc 三分之一）；
    六自由度 base + |两侧威力差| × param[2]/100（25→1/4）。传动机制槽位另待。"""
    params = ctx.move.power_params
    base = float(params[0]) if params else 0.0
    slots = {s.slot_index: s for s in ctx.attacker.move_slots}
    idx = ctx.slot.slot_index
    L = slots.get(idx - 1)
    R = slots.get(idx + 1)
    lp = float(L.move.power_params[0]) if L and L.move.power_params else 0.0
    rp = float(R.move.power_params[0]) if R and R.move.power_params else 0.0
    if base == 0 and len(params) >= 3:      # 钢钻：param[0]=0 → 和/3
        return (lp + rp) / 3.0
    return base + abs(lp - rp) * params[2] / 100.0


def _last_turn_status_bonus(ctx: DamageContext) -> float:
    """rule 14：上回合使用状态技 → 威力 +param[3]（见招拆招 +55）。"""
    params = ctx.move.power_params
    base = float(params[0]) if params else 0.0
    bonus = float(params[3]) if len(params) >= 4 else 0.0
    mem = ctx.attacker.last_turn_category
    return base + bonus if mem == "status" else base


def _last_turn_counter_bonus(ctx: DamageContext) -> float:
    """rule 16：上回合应对成功 → 威力 +param[2]（气势一击 +180）。"""
    params = ctx.move.power_params
    base = float(params[0]) if params else 0.0
    bonus = float(params[2]) if len(params) >= 3 else 0.0
    return base + bonus if ctx.attacker.last_turn_counter else base


def _per_use_growth2(ctx: DamageContext) -> float:
    """rule 4：每次使用后威力永久 +param[1]（吹火 +20）——rule 13 同构。"""
    params = ctx.move.power_params
    base = float(params[0]) if params else 0.0
    per = float(params[1]) if len(params) >= 2 else 0.0
    uses = ctx.uses_before if ctx.uses_before is not None else ctx.slot.use_count
    return base + per * uses


def _double_per_other_fire(ctx: DamageContext) -> float:
    """rule 12：每使用 1 次其他火系技能，威力永久翻倍（param[1]=4 火系码）。"""
    params = ctx.move.power_params
    base = float(params[0]) if params else 0.0
    elem = {4: "火"}.get(params[1] if len(params) >= 2 else None)
    uses = sum(s.use_count for s in ctx.attacker.move_slots
               if s is not ctx.slot and s.move.element == elem)
    return base * (2 ** uses)


def _last_turn_no_attack_growth(ctx: DamageContext) -> float:
    """rule 39：「上回合未使用攻击技 → 本技能威力永久 +param[3]」（绵里藏针 E0）。

    desc 是"每次条件成立永久 +N"，不是"连续未攻击回合数 × N"：
    累计次数存在 slot.cond_growth_stacks（turn 在行动后 +1），本次条件成立再加 1。
    """
    params = ctx.move.power_params
    base = float(params[0]) if params else 0.0
    bonus = float(params[3]) if len(params) >= 4 else 0.0
    stacks = int(getattr(ctx.slot, "cond_growth_stacks", 0) or 0)
    cond = int(getattr(ctx.attacker, "turns_without_attack", 0) or 0) >= 1
    return base + bonus * (stacks + (1 if cond else 0))


def _countered_power_copy(ctx: DamageContext) -> float:
    """rule 22 应对！听桥：威力与被应对技能相等（引擎提供 countered_power）。"""
    return ctx.countered_power if ctx.countered_power > 0 else float(
        ctx.move.power_params[0] if ctx.move.power_params else 0.0)


def _per_fainted_enemy(ctx: DamageContext) -> float:
    """rule 40：敌方每有 1 只力竭精灵，威力 +param[3]（牵连 +30）。"""
    params = ctx.move.power_params
    base = float(params[0]) if params else 0.0
    per = float(params[3]) if len(params) >= 4 else 0.0
    fainted = sum(1 for c in (ctx.enemy_team or []) if c.fainted)
    return base + per * fainted


DAMAGE_RULE_HANDLERS: dict[int, Callable[[DamageContext], float]] = {
    35: _weight_diff_tiers,
    41: _enemy_total_energy_cost,
    13: _per_use_growth,
    9: _per_counter_success,
    10: _per_lost_hp,
    32: _per_entry,
    19: _per_stack_scaling,
    36: _rule36_dispatch,
    37: _hp_threshold_bonus,
    5: _per_other_use_growth,
    15: _rule15_dispatch,
    29: _condition_power,
    38: _compare_tiers,
    18: _energy_threshold_nuke,
    11: _ko_growth,
    24: _slot_neighbor_power,
    14: _last_turn_status_bonus,
    16: _last_turn_counter_bonus,
    4: _per_use_growth2,
    12: _double_per_other_fire,
    39: _last_turn_no_attack_growth,
    22: _countered_power_copy,
    40: _per_fainted_enemy,
    27: _rule27_enemy_energy,
}


def _feature_id(data: EngineData, combatant: CombatantState) -> str | None:
    """伤害公式里读取的特性 id。

    `feature_override` 只由伤害模拟器设置（换特性试算）；正常战斗为空，
    仍按 PETBASE.pet_feature 取。
    """
    override = getattr(combatant, "feature_override", None)
    if override:
        return str(override)
    row = data.petbase.get(str(getattr(combatant, "species_id", "")))
    if not row:
        return None
    fid = row.get("pet_feature")
    return str(fid) if fid else None


def _star_stacks(data: EngineData, combatant: CombatantState) -> int:
    mark = (data.star_fall or {}).get("mark_buff_id", "20940010")
    for b in getattr(combatant, "active_buffs", []):
        if b.buff_id == mark:
            return b.stacks
    return 0


class DamageModel:
    """community_ratio_v1：结构来自参考实现，系数可配置；暴击/命中默认关闭。"""

    def __init__(self, data: EngineData, rules: dict[str, Any]):
        self.data = data
        self.rules = rules

    def compute(self, ctx: DamageContext) -> DamageResult:
        move = ctx.move
        if not move.is_attack():
            return DamageResult(0, 1, 0.0, 1.0, 1.0, 1.0)

        power = self._effective_power(ctx)
        # 槽位级威力（order 108 code1 / order 120：轴承支撑/减压阀/齿轮扭矩）
        from . import buff_orders as _bo_slot
        _slot_p, _ = _bo_slot.slot_mods(self.data, getattr(ctx, "slot", None))
        if _slot_p:
            power += _slot_p
        # 技能强化族（order 64 op=1）：mode1 平加 / mode2 万分比 / mode3 倍率
        from . import buff_orders as _bo
        _slot_pos = getattr(ctx, "slot", None)
        power += _bo.skill_power_add(self.data, ctx.attacker, move, slot=_slot_pos)
        _o64_bp = _bo.skill_power_pct_bp(self.data, ctx.attacker, move, slot=_slot_pos)
        if _o64_bp:
            power = power * (1.0 + _o64_bp / 10000.0)
        _o64_mult = _bo.skill_power_multiplier(self.data, ctx.attacker, move,
                                               slot=_slot_pos)
        if _o64_mult != 1.0:
            power = power * _o64_mult
        # 投毒 7120310：敌方已≥2次中毒且目标带中毒 → 本技能威力 +25（E0 desc）
        power += _bo.poison_skill_power_add(self.data, ctx.attacker,
                                            ctx.defender, move)
        # 迸发族（order 93 类型1）：本次技能威力平加（电弧"威力+40"，E0 desc）
        power += _bo.burst_power_add(self.data, ctx.attacker, move)
        # order 52 模式1：甜蜜陷阱「自己每有1能量，本次技能威力+10」（E0 desc）
        power += _bo.energy_scale_move_power(self.data, ctx.attacker, move)
        # order 23 的威力层统一由下方 order23_power_bonus 处理（带系别/类别过滤
        # 与 reduce_type=7 消耗）。旧 power_bonus 不滤条件且会重复叠算，已移除调用。
        # order 117 位次威力（钢铁洪流「1号位威力+90」/机械1「10*X」）
        _slot117 = getattr(ctx, "slot", None)
        if _slot117 is not None:
            _s117_flat, _s117_bp = _bo.order117_power_add(
                self.data, ctx.attacker, int(_slot117.slot_index) + 1, move)
            if _s117_flat:
                power = power + _s117_flat
            if _s117_bp:
                power = power * (1.0 + _s117_bp / 10000.0)
        # order 108 属性码 1：威力修正（模式1 平加 / 模式2 万分比）
        # 钢铁洪流/机械1 的 21080010 = +10 平加；友谊满溢 2108029 = +100%（万分比）
        _o108_flat, _o108_pct = _bo.order108_power_add(self.data, ctx.attacker)
        if _o108_flat:
            power = power + _o108_flat
        if _o108_pct:
            power = power * (1.0 + _o108_pct / 10000.0)
        # order 23 BFT_INC_DAM_BY_SKILL：平加/万分比 + 系别过滤（伺机而动/攻击印记/鳞脊，E0）
        flat23, mult23, consume23 = _bo.order23_power_bonus(self.data, ctx.attacker, move)
        # order 63 BFT_TARGET_HAS_BUFF：按目标身上 buff 层数加威力（坠星 280011）
        _bp63 = _bo.target_buff_power_bp(self.data, ctx.attacker, ctx.defender, move)
        if _bp63:
            power = power * (1.0 + _bp63 / 10000.0)
        # order 53 BFT_SKILL_ACTUAL_REDUSE_COST：按能耗条件加威力（勇敢/挺起胸脯，E0）
        flat53, mult53 = _bo.order53_power_bonus(self.data, ctx.attacker, move)
        if flat23 or flat53 or mult23 != 1.0 or mult53 != 1.0:
            power = (power + flat23 + flat53) * mult23 * mult53
        if consume23:
            # 一次性威力 buff（params[10]=1）：由 turn.py 在命中后消耗
            ctx.attacker.ability_state.setdefault("consume_power_buffs", []).extend(consume23)
        category = ctx.category_override or move.category
        if power <= 0:
            return DamageResult(0, 1, 0.0, 1.0, 1.0, 1.0,
                                unsupported_rule=move.damage_rule if move.damage_rule is not None
                                and move.damage_rule not in DAMAGE_RULE_HANDLERS else None)

        if category == "physical":
            atk = ctx.attacker.atk_stat()
            dfn = max(1.0, ctx.defender.def_stat())
        else:
            atk = ctx.attacker.spatk_stat()
            dfn = max(1.0, ctx.defender.spdef_stat())

        # 威力层（官方 desc E0）：印记 per-stack 加成——百分比加算后统一乘，平加直接加
        mark_layer = getattr(self.data, "mark_layer", None) or {}
        pct = 0.0
        flat = 0.0
        for b in getattr(ctx.attacker, "active_buffs", []):
            mk = mark_layer.get(b.buff_id)
            if not mk:
                continue
            k = mk.get("kind")
            st = b.stacks
            if k == "power_pct":
                pct += float(mk.get("per_stack_bp") or 0) / 10000.0 * st
            elif k == "power_flat":
                flat += float(mk.get("per_stack") or 0) * st
            elif k == "power_pct_first" and ctx.first_strike:
                pct += float(mk.get("per_stack_bp") or 0) / 10000.0 * st
            elif k == "power_pct_element" and mk.get("element") == move.element:
                pct += float(mk.get("per_stack_bp") or 0) / 10000.0 * st
        # order 160 的冷光源/热成像由 turn._refresh_order160_buffs 在回合开始
        # 按上回合系别施加 20642010/20642000，再由上面的 order64 mode2 结算。
        # order 21 先手威力（顺风/扇风 desc「若先于敌方攻击，本次技能威力+50%」E0）
        if ctx.first_strike:
            from . import buff_orders as _bo21
            fs_bp = _bo21.first_strike_bonus_bp(self.data, ctx.attacker, move)
            if fs_bp:
                pct += fs_bp / 10000.0
        if pct:
            power = power * (1.0 + pct)
        if flat:
            power = power + flat

        # 本系加成 = PETBASE.<元素>_enhance（E0 字段；客户端 AT_*_ENHANCE 属性族）：
        # 技能系别命中精灵的强化字段 → 威力 +值/10000（当前版本统一 2500 = +25%）。
        # 2026-11-28 实测：恶魔叮 翼 vs 幽 比值 1.248，扣强化后残差 0.998（无全局 stab）。
        _field = ELEMENT_ENHANCE_FIELD.get(move.element or "")
        if _field:
            _row = self.data.petbase.get(str(getattr(ctx.attacker, "species_id", ""))) or {}
            _ge = int(_row.get(_field) or 0)
            if _ge:
                power = power * (1.0 + _ge / 10000.0)

        # order 76 混血条件威力（色散 +50% / 绒粉星光 +100%，E0 desc）
        _mb_bp = _bo.order76_bonus_bp(self.data, ctx.attacker, ctx.defender, move)
        if _mb_bp:
            power = power * (1.0 + _mb_bp / 10000.0)

        # 冰钻 200117（E0 desc）：「敌方携带技能总能耗每有1点，自己攻击时威力+10%」
        # 数据链：200117 → order92 光环 → 敌方 20720020(order72) → 20340060；
        # 按 desc 直接在威力层实现（buff 链是服务端触发载体）
        _fm = (getattr(self.data, "feature_modifiers", None) or {}).get("modifiers", {})
        _aid = getattr(ctx.attacker, "ability_id", None)
        if not _aid:
            _arow = self.data.petbase.get(str(getattr(ctx.attacker, "species_id", ""))) or {}
            _aid = _arow.get("pet_feature")
        _mod = _fm.get(str(_aid)) if _aid else None
        _ptc = (_mod or {}).get("power_per_enemy_total_cost")
        if _ptc:
            _total = sum(int(s.move.energy_cost or 0)
                         for s in (getattr(ctx.defender, "move_slots", []) or []))
            if _total:
                power = power * (1.0 + _total * int(_ptc.get("bp_per_cost") or 0) / 10000.0)

        # 星陨印记被动（官方 desc E0）：观星/坠星 每层星陨威力+20%；宇宙之眼 每层物防+10%
        sf = getattr(self.data, "star_fall", None) or {}
        fp_table = sf.get("feature_passives") or {}
        star_def = _star_stacks(self.data, ctx.defender)
        star_att = _star_stacks(self.data, ctx.attacker)
        if star_def:
            fp_att = fp_table.get(_feature_id(self.data, ctx.attacker) or "", {})
            if fp_att.get("power_per_star_all"):
                power = power * (1.0 + fp_att["power_per_star_all"] * star_def)
            elif fp_att.get("power_per_star_ground") and move.element == "地":
                power = power * (1.0 + fp_att["power_per_star_ground"] * star_def)
            if fp_att.get("power_per_star_same") and move.element in ctx.attacker.elements:
                power = power * (1.0 + fp_att["power_per_star_same"] * star_def)
        if star_att:
            fp_def = fp_table.get(_feature_id(self.data, ctx.defender) or "", {})
            if fp_def.get("def_per_enemy_star"):
                dfn = dfn * (1.0 + fp_def["def_per_enemy_star"] * star_att)

        from . import buff_orders as _bo_restraint
        _restraint_delta = _bo_restraint.order98_restraint_delta(
            self.data, ctx.defender, move.element)
        type_mult = self.data.type_chart.multiplier(
            move.element, ctx.defender.elements,
            ignore_resistance=bool(getattr(ctx, "ignore_resistance", False)),
            restraint_delta=_restraint_delta)
        weather_mult = self._weather_power_mult(move)
        # 本系加成只由 PETBASE.*_enhance 承担（E2 实测 1.248）；配置里的 stab/stab_value
        # 若被设成非 1.0 会与强化叠乘（1.25×1.25），因此这里只取显式 stab 且限制 ≤1.0 以外
        # 的情况交给 element_enhance，不允许二次乘算
        stab = 1.0

        raw_damage = (atk / dfn) * self._level_coeff(ctx) * power
        dmg = raw_damage * type_mult * weather_mult * stab
        # 官方 damage_percent_limit=1000（BATTLE_GLOBAL_CONFIG，E0 字段）：
        # 设计口径（E3）按「最终进攻乘区相对裸伤害的百分比上限」解释：
        # 1000 = 1000% = 10× raw_damage。放在减伤乘区之前，不改变减伤 Buff 语义。
        dmg = self._apply_damage_percent_limit(raw_damage, dmg)

        # 减伤乘区：**按 Buff 族驱动**（BFT_DAMNUM_CHANGE order=11 的 params[4]）。
        # 族覆盖 114 行，远多于旧手工表 17 条；乘算（协议观测 93.2% > 加算 90% 上限）。
        from . import buff_orders as bford
        red_mult = bford.damage_taken_mult(self.data, ctx.defender,
                                           ctx.attacker, move)
        # 兼容旧表（damage_reduction.yaml 里未进 order 11 的额外来源）
        red_table = (getattr(self.data, "damage_reduction", None) or {}).get("reductions", {}) or {}
        for b in getattr(ctx.defender, "active_buffs", []):
            r = red_table.get(b.buff_id)
            if r and not bford._base_params(self.data, self.data.buffs.get(b.buff_id) or {},
                                            bford.ORDER_DAMNUM_CHANGE):
                red_mult *= max(0.0, 1.0 - abs(float(r.get("damage_taken_mult_bonus") or 0)))
        pre_reduction = int(dmg)
        if red_mult != 1.0:
            dmg = dmg * red_mult     # <1 减伤 / >1 增伤（正数 params[4]）

        rnd = self.rules.get("damage", {}).get("random_range")
        if rnd and self.rules.get("damage", {}).get("random_enabled"):
            lo, hi = rnd
            dmg *= ctx.rng.uniform(lo, hi)

        final = max(self._dam_floor(), int(dmg))
        # 官方 skill_damage_max（BATTLE_GLOBAL_CONFIG，E0）；常规 PVP 不触发
        _cap = ((getattr(self.data, "global_config", None) or {})
                .get("skill_damage_max") or {}).get("num")
        if _cap:
            final = min(final, int(_cap))
        return DamageResult(
            damage=final,
            hits=1,
            power=power,
            type_mult=type_mult,
            weather_mult=weather_mult,
            stab_mult=stab,
            pre_reduction=max(0, pre_reduction),
        )

    def _level_coeff(self, ctx: DamageContext) -> float:
        """官方等级系数（E0 ATTR_GLOBAL_CONFIG）：(等级×level_mag/100 + level_add) / dam_param。

        默认 60 级 → (60×0.45+10)/41 = 37/41，与 25 回合协议对账完全一致。
        物理/魔法分别有 phy_/spe_ 前缀，缺省回落到 41/45/10。
        """
        ac = getattr(self.data, "attr_constants", None) or {}
        pref = "phy" if (ctx.category_override or ctx.move.category) == "physical" else "spe"
        mag = ac.get(f"{pref}_dam_level_mag") or ac.get("dam_level_mag") or 45
        add = ac.get(f"{pref}_dam_level_add") or ac.get("dam_level_add") or 10
        par = ac.get(f"{pref}_dam_param") or ac.get("dam_param") or 41
        level = float(getattr(ctx.attacker, "level", 60) or 60)
        return (level * mag / 100.0 + add) / par

    def _apply_damage_percent_limit(self, raw_damage: float, dmg: float) -> float:
        """应用 BATTLE_GLOBAL_CONFIG.damage_percent_limit（E3 设计口径）。

        `num=1000` 读作 1000%（10 倍）裸伤害上限；未配置/非正数时不限制。
        只约束进攻乘区（克制/天气/本系等）叠加后的伤害，状态/百分比扣血效果
        不走本函数，避免与抓包中 25% 最大生命等效果伤害冲突。
        """
        cfg = (getattr(self.data, "global_config", None) or {}).get(
            "damage_percent_limit") or {}
        try:
            limit = int(cfg.get("num") or 0)
        except (TypeError, ValueError):
            return dmg
        if limit <= 0 or raw_damage <= 0:
            return dmg
        return min(dmg, raw_damage * limit / 100.0)

    def _dam_floor(self) -> int:
        """官方最低伤害（E0：dam_floor / phy_dam_floor = 2）。"""
        ac = getattr(self.data, "attr_constants", None) or {}
        return int(ac.get("dam_floor") or ac.get("phy_dam_floor") or 2)

    def _effective_power(self, ctx: DamageContext) -> float:
        move = ctx.move
        if move.damage_rule is None:
            return float(move.power_params[0]) if move.power_params else 0.0
        handler = DAMAGE_RULE_HANDLERS.get(move.damage_rule)
        if handler is None:
            # 未实现的特殊公式：不猜——返回 0 并由 compute 标记 unsupported_rule，
            # 事件流可见，等对应规则族解码后接入
            return 0.0
        return float(handler(ctx))

    def _weather_power_mult(self, move: MoveDef) -> float:
        w = self.data.weather(self._data_weather_id())
        if not w:
            return 1.0
        att_en = self.data.type_chart.zh2en.get(move.element)
        for mod in w.get("modifiers") or []:
            if mod.get("scope") == "move_power" and mod.get("element") == att_en:
                return float(mod.get("value", 1.0))
        return 1.0

    def _data_weather_id(self) -> str | None:
        # field.weather 由引擎注入到 rules 之外的上下文；这里通过 closure 拿不到，
        # 由 engine 在构造 ctx 前把 weather id 写入 rules 的运行时副本。
        return self.rules.get("_runtime_weather")
