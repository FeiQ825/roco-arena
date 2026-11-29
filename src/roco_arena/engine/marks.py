"""通用印记层：type_id=4 印记 buff 的层数语义（官方 desc + 参数结构 E0）。

marks.yaml 驱动；引擎在四个查询点读取：
- 回合末（turn_end_damage 数值型 / turn_end_effect 由 tt=7 机制结算）
- 能耗计算（cost_mod）
- 威力计算（power_pct / power_flat；power_pct_first 待先手上下文接线）
- 换入（switch_in_hp_pct / switch_in_energy，对方印记作用于我方换入精灵）
"""

from __future__ import annotations

from .data import EngineData
from .state import CombatantState


def held_mark_mods(data: EngineData, pet: CombatantState, kind: str) -> float:
    """持有印记中 kind 类型的每层数值总和（cost_mod/ 数值型用）。"""
    table = getattr(data, "mark_layer", None) or {}
    total = 0.0
    for b in getattr(pet, "active_buffs", []):
        m = table.get(b.buff_id)
        if m and m.get("kind") == kind:
            total += float(m.get("per_stack") or 0.0)
    return total


def held_mark_stacks(data: EngineData, pet: CombatantState, kind: str) -> int:
    table = getattr(data, "mark_layer", None) or {}
    n = 0
    for b in getattr(pet, "active_buffs", []):
        m = table.get(b.buff_id)
        if m and m.get("kind") == kind:
            n += b.stacks
    return n


def switch_in_marks(data: EngineData, incoming: CombatantState,
                    opponent: CombatantState, log) -> None:
    """对方持有的换入型印记 → 我方换入精灵承受（掉血/失去能量）。"""
    table = getattr(data, "mark_layer", None) or {}
    for b in getattr(opponent, "active_buffs", []):
        m = table.get(b.buff_id)
        if not m:
            continue
        kind = m.get("kind")
        if kind == "switch_in_hp_pct":
            amount = int(incoming.max_hp * float(m.get("pct") or 0)) * b.stacks
            if amount > 0:
                actual = incoming.take_damage(amount)
                log({"kind": "mark_switch_in_damage", "target": incoming.instance_id,
                     "mark": b.buff_id, "name": m.get("name_zh"),
                     "amount": actual, "evidence": "E0 描述"})
        elif kind == "switch_in_energy":
            lost = incoming.lose_energy(int(m.get("amount") or 0) * b.stacks)
            if lost:
                log({"kind": "mark_switch_in_energy_loss", "target": incoming.instance_id,
                     "mark": b.buff_id, "amount": lost, "evidence": "E0 描述"})


def turn_end_damage_marks(data: EngineData, pet: CombatantState, log) -> None:
    """数值型回合末印记（中毒印记族）：每层 per_stack_bp 万分比扣最大生命。"""
    table = getattr(data, "mark_layer", None) or {}
    for b in getattr(pet, "active_buffs", []):
        m = table.get(b.buff_id)
        if not m or m.get("kind") != "turn_end_damage":
            continue
        bp = float(m.get("per_stack_bp") or 0)
        if bp <= 0 or b.stacks <= 0:
            continue
        dmg = max(1, int(pet.max_hp * bp / 10000.0 * b.stacks))
        actual = pet.take_damage(dmg)
        log({"kind": "mark_tick", "target": pet.instance_id,
             "mark": b.buff_id, "name": m.get("name_zh"),
             "amount": actual, "stacks": b.stacks, "evidence": "E0 描述"})


def turn_end_effect_marks(data: EngineData, pet: CombatantState,
                          rng=None) -> list[tuple[str, int]]:
    """引用型回合末印记：返回 [(effect_id, 次数)]。

    官方结构（BUFFBASE.buffbase_param）：[effect_id], [概率万分比], [层数]。
    - 概率 <10000：有 rng 时按概率掷；无 rng（审计）按必中并视为已记录
    - 层数：≥1 时按层数重复执行（旧实现忽略两者，样本恰好 10000/1 才没出事）
    """
    table = getattr(data, "mark_layer", None) or {}
    out: list[tuple[str, int]] = []
    for b in getattr(pet, "active_buffs", []):
        m = table.get(b.buff_id)
        if not m or m.get("kind") != "turn_end_effect":
            continue
        bdef = data.buffs.get(b.buff_id) or {}
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id)) or {}
            params = [(p.get("params") or []) for p in base.get("buffbase_param") or []]
            eid = (params[0][0] if len(params) > 0 and params[0] else None)
            if eid is None or str(eid) not in data.effects:
                continue
            prob = int((params[1][0] if len(params) > 1 and params[1] else 10000) or 10000)
            times = max(1, int((params[2][0] if len(params) > 2 and params[2] else 1) or 1))
            if prob < 10000 and rng is not None and rng.random() * 10000 >= prob:
                continue
            out.append((str(eid), times))
            break
    return out


marks_mods = held_mark_mods
