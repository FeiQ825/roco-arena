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
  3001  激流对决「使用水系精灵进行对战！」→ 全队须带水系（PVP_CONF.des，E0）
  4001  虫虫对决「使用虫系精灵进行对战！」→ 全队须带虫系（PVP_CONF.des，E0）
"""

from __future__ import annotations

from typing import Any


# 模式系别限制（PVP_CONF.des，官方文本 E0；3001/4001 无 rule_list，靠描述约束）
MODE_ELEMENTS: dict[str, set[str]] = {
    "3001": {"水"},   # 激流对决：使用水系精灵进行对战
    "4001": {"虫"},   # 虫虫对决：使用虫系精灵进行对战
}


def parse(mode: dict[str, Any] | None) -> dict[str, Any]:
    """mode（battle_modes.json 行）→ {"pool", "bloodlines", "elements"}。"""
    raw = (mode or {}).get("raw") or {}
    mode_id = str((mode or {}).get("pvp_mode_id") or raw.get("id") or "")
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
    elements = set(MODE_ELEMENTS.get(mode_id) or []) or None
    return {"pool": pool, "bloodlines": bloodlines, "elements": elements}


def pet_skill_bans(mode: dict[str, Any] | None, data) -> dict[str, set[str]]:
    """排位赛 pet×skill 禁用（PVP_RANK_SKILL_BAN_CONF）。

    启用条件：模式行 `raw.pvp_rank_is_open_limit_pet_skill == 1`（当前仅 5001 排位）。
    表按 `skill_ban_group_id=1` 分组，`is_open=1` 的行生效；
    返回 {petbase_id: set(skill_id)}。
    """
    raw = (mode or {}).get("raw") or {}
    if int(raw.get("pvp_rank_is_open_limit_pet_skill") or 0) != 1:
        return {}
    groups = getattr(data, "pvp_skill_bans", {}) or {}
    group = groups.get("1") if isinstance(groups, dict) else None
    if not isinstance(group, dict):
        return {}
    out: dict[str, set[str]] = {}
    for pb, ids in group.items():
        if isinstance(ids, (list, tuple, set)):
            out[str(pb)] = {str(x) for x in ids}
    return out


# 命运对决（2001 命运对决 / 9001 随机 3 只）的随机精灵池：
# 官方 PVP_RANDOM_PET_LIBRARY_CONF（176 个基础形态，E0 数据）。
RANDOM_PET_MODES = {"2001", "9001"}


def random_pet_pool(mode: dict[str, Any] | None, data) -> set[str] | None:
    """命运对决模式的随机精灵候选池；其它模式返回 None。"""
    mode_id = str((mode or {}).get("pvp_mode_id") or ((mode or {}).get("raw") or {}).get("id") or "")
    if mode_id not in RANDOM_PET_MODES:
        return None
    pets = getattr(data, "pvp_random_pets", {}) or {}
    pool = {str(k) for k in pets}
    return pool or None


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
             mapping: dict, pet_elements: dict | None = None,
             data=None) -> str | None:
    """返回第一条违规描述；None = 通过。"""
    rules = parse(mode)
    pool, bloodlines = rules["pool"], rules["bloodlines"]
    elements = rules.get("elements")
    random_pets = random_pet_pool(mode, data) if data is not None else None
    if not pool and not bloodlines and not elements and not random_pets:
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
        if elements:
            have = set((pet_elements or {}).get(pb) or [])
            if not (have & elements):
                return (f"{name}: 精灵 {label}（{pb}）系别 {sorted(have) or '未知'} "
                        f"不满足模式要求 {sorted(elements)}")
        if random_pets is not None and pb not in random_pets:
            return (f"{name}: 精灵 {label}（{pb}）不在随机精灵池内"
                    f"（PVP_RANDOM_PET_LIBRARY_CONF）")
    return None


def find_mode(data, key: str | None) -> dict[str, Any] | None:
    """按 pvp_mode_id / name_zh 查找 mode（找不到返回 None，不抛错）。"""
    if not key:
        return None
    for m in getattr(data, "battle_modes", None) or []:
        if str(m.get("pvp_mode_id")) == str(key) or m.get("name_zh") == key:
            return m
    return None
