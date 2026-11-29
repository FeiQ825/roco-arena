"""玩家魔法（PLAYER_MAGIC_CONF）目标/选择规则。

官方链（E0）：
  BAG_ITEM_CONF.type=7（player_skill_id）→ PLAYER_MAGIC_CONF → SKILL_CONF 7010xxx
  玩家可选 = BAG_ITEM_CONF.is_release=true 且非剧情召唤：
    光合治愈 7010010 / 愿力强化 7010020 / 进化之力 7010070

目标限制来自 SKILL_CONF.desc：
    - 进化之力 7010070：首领血脉（PBT_BOSS=19），且目标必须在
      effect 1041001 的可进化形态表里（否则用了也不进化）。
    - 光合治愈/愿力强化：任意
未发布/剧情魔法（闪焰/节流/遁逃/噩梦/唤名/召唤亚瑟）只保留数据，
legal_actions 不再提供。

本模块只做规则查询，不执行效果；执行在 EffectResolver。
"""

from __future__ import annotations

from .data import EngineData


def option_for(data: EngineData, magic_skill_id: str | int | None) -> dict | None:
    """skill_id → PLAYER_MAGIC_CONF 行（含 selectable/target_rule）。"""
    if magic_skill_id is None:
        return None
    want = str(magic_skill_id)
    for row in (data.player_magics or {}).values():
        if str((row or {}).get("skill_id")) == want:
            return row
    return None


def selectable_options(data: EngineData) -> list[dict]:
    """玩家可选魔法（官方 is_release 的 PVP 共鸣魔法）。"""
    rows = [r for r in (data.player_magics or {}).values() if r.get("selectable")]
    return sorted(rows, key=lambda r: int(r.get("id") or 0))


def is_selectable(data: EngineData, magic_skill_id: str | int | None) -> bool:
    """是否为玩家可装备的魔法；未发布/剧情/NPC 变体一律 False。"""
    row = option_for(data, magic_skill_id)
    return bool(row and row.get("selectable"))


def uses_of(data: EngineData, magic_skill_id: str | int | None) -> int:
    row = option_for(data, magic_skill_id) or {}
    return max(1, int(row.get("uses") or 1))


def cooldown_of(data: EngineData, magic_skill_id: str | int | None) -> int:
    row = option_for(data, magic_skill_id) or {}
    return max(0, int(row.get("cooldown") or 0))


def can_evolve(data: EngineData, species_id: str | int | None) -> bool:
    """该形态是否在 1041001 的 (当前形态 → 进化目标) 源列表里。"""
    if species_id is None:
        return False
    eff = (data.effects or {}).get("1041001") or {}
    groups = [(p.get("params") or []) for p in eff.get("effect_param") or []]
    src = {str(x) for x in (groups[0] if groups else []) if isinstance(x, int)}
    return str(species_id) in src


def target_ok(data: EngineData, magic_skill_id: str | int | None,
              target) -> bool:
    """目标是否满足该魔法的官方目标限制。"""
    if target is None:
        return False
    return rule_ok(data, magic_skill_id,
                   blood_id=getattr(target, "blood_id", 0),
                   elements=getattr(target, "elements", []) or [],
                   species_id=getattr(target, "species_id", None))


def rule_ok(data: EngineData, magic_skill_id: str | int | None, *,
            blood_id: int | None, elements: list[str] | None,
            species_id: str | int | None = None) -> bool:
    """按血脉/系别/可进化性判断目标限制（供自动队生成等场景）。"""
    row = option_for(data, magic_skill_id)
    if row is None:
        return True
    rule = row.get("target_rule") or {}
    if rule.get("requires_evolution") and not can_evolve(data, species_id):
        return False
    if rule.get("any"):
        return True
    bloodlines = {int(x) for x in rule.get("bloodlines") or [] if str(x).isdigit()}
    if bloodlines and int(blood_id or 0) in bloodlines:
        return True
    wanted = set(rule.get("elements") or [])
    if wanted and wanted.intersection(elements or []):
        return True
    return False


def requirement_text(data: EngineData, magic_skill_id: str | int | None) -> str:
    """给 API/UI 展示的目标要求（中文）。"""
    row = option_for(data, magic_skill_id)
    rule = (row or {}).get("target_rule") or {}
    if rule.get("any") or not rule:
        return "任意精灵"
    parts = []
    if rule.get("bloodlines"):
        names = {3: "火血脉", 4: "水血脉", 19: "首领血脉", 23: "污染血脉"}
        parts.extend(names.get(int(x), f"血脉{x}") for x in rule["bloodlines"])
    if rule.get("elements"):
        parts.extend(f"{x}系" for x in rule["elements"])
    if rule.get("requires_evolution"):
        parts.append("可进化形态")
    return " / ".join(parts) or "任意精灵"
