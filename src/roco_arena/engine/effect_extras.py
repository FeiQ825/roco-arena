"""effect_id 级扩展：追加系别伤害。

唯一已注册：1001030（order1，重组 7190460/7190461）。

数据链（E0）：
    SKILL 7190460 → buff 20642030（BUFFBASE 2064203，order64 op3）
      payload [1001030]，触发码 9（下一次攻击）
    EFFECT_CONF 1001030（order1）：params[6]=万分比（10000=100%）、
      params[7]=SkillDamType（20=幻），payload 重复 N 次 = N×100%
      （应对！重组 2064204 重复 3 次 = 300%）。

行为：以本次攻击结算后的实际威力为基数 × 万分比，用 DamageModel 重算一次
该系别伤害（正常吃克制/本系/减伤），扣血并记 `extra_element_damage`。
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from .damage import DamageContext, DamageModel
from .effect_registry import register_effect_handler

# 追加伤害 effect（E0 EFFECT_CONF 1001030）
EXTRA_ELEMENT_DAMAGE_EFFECT = "1001030"

# effect_param 下标（E0 结构）：[6]=万分比、[7]=SkillDamType 系别码
_PARAM_BP = 6
_PARAM_ELEMENT_CODE = 7


def _groups(effect: dict[str, Any]) -> list[list[Any]]:
    return [p.get("params") or [] for p in (effect.get("effect_param") or [])]


@register_effect_handler(EXTRA_ELEMENT_DAMAGE_EFFECT)
def handle_extra_element_damage(ctx: Any, ref: dict[str, Any]) -> bool:
    """追加一次「N% × 系别」伤害；返回 True（已消费）。"""
    effect = ctx.data.effects.get(str(ref.get("effect_id"))) or {}
    groups = _groups(effect)
    try:
        bp = int((groups[_PARAM_BP] or [10000])[0]) if len(groups) > _PARAM_BP else 10000
        code = int((groups[_PARAM_ELEMENT_CODE] or [0])[0]) \
            if len(groups) > _PARAM_ELEMENT_CODE else 0
    except (TypeError, ValueError, IndexError):
        ctx.log({"kind": "extra_element_damage_skipped",
                 "reason": "bad_params", "effect_id": ref.get("effect_id")})
        return True

    elem = next((zh for zh, c in ctx.data.element_zh2code.items()
                 if int(c) == code), None)
    target = ctx.target
    if not elem or target is None or not target.is_alive():
        ctx.log({"kind": "extra_element_damage_skipped",
                 "reason": "no_element_or_target",
                 "effect_id": ref.get("effect_id"), "element_code": code})
        return True

    base_move = ctx.move
    last = ctx.damage_result
    base_power = float(last.power if last is not None and last.power
                       else base_move.base_power())
    power = max(1, int(round(base_power * bp / 10000.0)))
    extra_move = replace(
        base_move, element=elem,
        power_params=[power] + list(base_move.power_params[1:]),
        damage_rule=None, effects=[], plugin_effects=[],
        counter_types=[], counter_variant=None, is_counter_variant=False,
    )
    model = ctx.damage_model or DamageModel(ctx.data, {"damage": {"stab": 1.0}})
    enemy_team: list[Any] = []
    for side in (getattr(ctx.state, "sides", None) or {}).values():
        if target in getattr(side, "team", []):
            enemy_team = list(side.team)
            break
    dctx = DamageContext(
        attacker=ctx.user, defender=target, move=extra_move,
        slot=getattr(ctx, "slot", None), field=ctx.field,
        data=ctx.data, rng=ctx.rng, first_strike=False,
        enemy_team=enemy_team, state=ctx.state,
    )
    result = model.compute(dctx)
    dealt = target.take_damage(result.damage)
    ctx.log({"kind": "extra_element_damage",
             "target": target.instance_id,
             "effect_id": ref.get("effect_id"),
             "element": elem, "power": power, "bp": bp,
             "damage": dealt, "type_mult": result.type_mult,
             "skill": base_move.skill_id,
             "evidence": "E0 重组 desc 额外造成100%幻系伤害"})
    return True
