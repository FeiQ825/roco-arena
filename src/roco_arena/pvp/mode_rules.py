"""PVP_CONF.rule_list 模式阵容限制（E0 数据，2026-12-18 新增 4 个 3v3 模式带来）。

`battle_modes.json` 每行保留 `raw.rule_list`（`PVP_CONF` 原行）：

    {"rule": 1, "para": [petbase_id, ...]}    可携带精灵池（阵容只能从该池选）
    {"rule": 3, "para": [bloodline_id, ...]}  血脉限制（每只精灵血脉须在列表内；
                                              PET_BLOOD_CONF：19 首领 / 23 污染 / 24 奇异）

未知 rule 忽略（不猜）。锚点（`rule_tips` 官方文案，E0）：
  7001  极速对决「每只精灵必须为首领血脉」→ rule3 [19] + rule1 181 池
  8001  极速对决「至少携带一只魔力猫，水灵，火神」→ rule1 13 池
  10001 奇异对决「每只精灵必须为奇异血脉或者污染血脉」→ rule3 [23, 24]
  9001  命运对决「使用 3 只随机精灵」→ 无 rule_list（不限制）
"""

from __future__ import annotations

from typing import Any


def parse(mode: dict[str, Any] | None) -> dict[str, Any]:
    """mode（battle_modes.json 行）→ {"pool": set|None, "bloodlines": set|None}。"""
    raw = (mode or {}).get("raw") or {}
    pool: set[str] | None = None
    bloodlines: set[int] | None = None
    for r in raw.get("rule_list") or []:
        para = [int(x) for x in (r.get("para") or []) if isinstance(x, (int, float))]
        if not para:
            continue
        if r.get("rule") == 1:
            pool = {str(x) for x in para}
        elif r.get("rule") == 3:
            bloodlines = set(para)
    return {"pool": pool, "bloodlines": bloodlines}


def resolve_petbase(member: dict, mapping: dict) -> str:
    """队伍成员 → 官方 PETBASE id（与 services._combatant_from_member 同口径）。"""
    sid = str(member.get("species_id") or "")
    mapped = (mapping or {}).get(sid) or {}
    return str(mapped.get("petbase_id") or member.get("petbase_id") or sid)


def blood_of(member: dict) -> int:
    v = member.get("blood_id") or member.get("bloodline_id")
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def validate(mode: dict[str, Any] | None, members: list[dict],
             mapping: dict) -> str | None:
    """返回第一条违规描述；None = 通过。"""
    rules = parse(mode)
    pool, bloodlines = rules["pool"], rules["bloodlines"]
    if not pool and not bloodlines:
        return None
    name = (mode or {}).get("name_zh") or (mode or {}).get("pvp_mode_id")
    for m in members:
        pb = resolve_petbase(m, mapping)
        label = m.get("name") or pb
        if pool is not None and pb not in pool:
            return f"{name}: 精灵 {label}（{pb}）不在该模式可携带池内"
        if bloodlines is not None and blood_of(m) not in bloodlines:
            return (f"{name}: 精灵 {label}（{pb}）血脉 {blood_of(m) or '未设置'} "
                    f"不满足模式要求 {sorted(bloodlines)}")
    return None


def find_mode(data, key: str | None) -> dict[str, Any] | None:
    """按 pvp_mode_id / name_zh 查找 mode（找不到返回 None，不抛错）。"""
    if not key:
        return None
    for m in getattr(data, "battle_modes", None) or []:
        if str(m.get("pvp_mode_id")) == str(key) or m.get("name_zh") == key:
            return m
    return None
