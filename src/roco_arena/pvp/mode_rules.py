"""PVP_CONF.rule_list 模式阵容限制（E0 数据，2026-12-18 新增 4 个 3v3 模式带来）。

`battle_modes.json` 每行保留 `raw.rule_list` 与 `raw.rule_num`（`PVP_CONF` 原行）：

    {"rule": 1, "para": [petbase_id, ...]}    条件精灵池
    {"rule": 3, "para": [bloodline_id, ...]}  血脉限制
                                              PET_BLOOD_CONF：19 首领 / 23 污染 / 24 奇异）

官方客户端 `UMG_Pet_TeamReplace_C.lua` 口径（2026-12-18 反编译源码）：
  - `rule_num` 是「至少有多少只队员同时满足全部 rule_list 限制」；
  - `GetMatchRuleNumInPetGidList` 统计匹配成员数，达到 `rule_num` 后
    `ignorePvpTeamRuleList=true`，其余队员不再受 rule_list 限制；
  - `CheckPetDataMatchAllPvpRuleTypes` 对同一只精灵按「所有规则类型」求交。
因此 8001 `rule_num=1` 是「至少 1 只来自 13 只御三家池」，不是「全队都只能
从这 13 只里选」。7001 / 10001 的 `rule_num=3` 才等价于全队每只都满足。

未知 rule 忽略（不猜）。锚点（`rule_tips` 官方文案，E0 + 客户端校验 E0/E2）：
  7001  极速对决「每只精灵必须为首领血脉」→ rule3 [19] + rule1 181 池
  8001  极速对决「至少携带一只魔力猫，水灵，火神」→ rule1 13 池 + rule_num=1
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
    """mode（battle_modes.json 行）→ 阵容规则解析结果。

    返回键：
      pool / bloodlines: rule_list 中的固定约束；
      required: 至少多少只队员须同时满足 pool + bloodlines（rule_num）；
      elements: 靠 PVP_CONF.des 约束的全队系别（3001/4001）。
    """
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
    has_rule_list = pool is not None or bloodlines is not None
    try:
        required = int(raw.get("rule_num") or 0) if has_rule_list else 0
    except (TypeError, ValueError):
        required = 0
    required = max(0, required)
    elements = set(MODE_ELEMENTS.get(mode_id) or []) or None
    return {"pool": pool, "bloodlines": bloodlines, "elements": elements,
            "required": required}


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


class AmbiguousModeError(ValueError):
    """模式中文名对应多个 PVP_CONF 行（如极速对决 6001/7001/8001）。"""

    def __init__(self, key: str, ids: list[str]):
        self.key = key
        self.ids = ids
        super().__init__(
            f"ambiguous battle mode name: {key} -> {', '.join(ids)}; use pvp_mode_id")

# 排位 5001 `pvp_rank_is_open_limit_fantastic=1`：官方客户端
# `BattleUtils.IsBanFantasticSkillInRankPvp` / `PetUtils.IsAnyPetInfoEquippedFantasticSkill`
# 只检查 PBT_NIGHTMARE(23) / PBT_FANTASTIC(24) 血脉精灵；若其装备技能中带
# `PetNewSkillSrc.PNSS_PET_BLOOD`（血脉技能），匹配入口直接拒绝
# （`Error_Code_2631` / BATTLE_GLOBAL_CONFIG.pvp_rank_character19）。
FANTASTIC_BLOODLINES = {23, 24}


def rank_blocks_fantastic_skill(mode: dict[str, Any] | None) -> bool:
    raw = (mode or {}).get("raw") or {}
    try:
        return int(raw.get("pvp_rank_is_open_limit_fantastic") or 0) == 1
    except (TypeError, ValueError):
        return False


def fantastic_skill_ids(blood_id: int | str | None, petbase_id: str,
                        move_ids: list[str], data) -> set[str]:
    """23/24 血脉精灵的装备技能中，属于其血脉技能集合的 skill_id。"""
    try:
        blood = int(blood_id or 0)
    except (TypeError, ValueError):
        return set()
    if blood not in FANTASTIC_BLOODLINES:
        return set()
    blood_map = (getattr(data, "pet_blood_skills", {}) or {}).get(str(petbase_id)) or {}
    blood_skills = {str(v) for v in blood_map.values() if v}
    return {str(x) for x in move_ids if str(x) in blood_skills}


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
    """校验一队的模式限制；返回第一条违规描述，None = 通过。

    rule_list 是「至少 required 只满足全部约束」，必须按单队校验：把双方
    合并后计数会让一队缺御三家、另一队多带一只时互相抵消。
    """
    rules = parse(mode)
    pool, bloodlines = rules["pool"], rules["bloodlines"]
    elements = rules.get("elements")
    random_pets = random_pet_pool(mode, data) if data is not None else None
    if not pool and not bloodlines and not elements and not random_pets:
        return None
    name = (mode or {}).get("name_zh") or (mode or {}).get("pvp_mode_id")
    # 全队硬约束：系别模式（3001/4001）与随机精灵池（2001/9001）。
    for m in members:
        pb = resolve_petbase(m, mapping)
        label = m.get("name") or pb
        if elements:
            have = set((pet_elements or {}).get(pb) or [])
            if not (have & elements):
                return (f"{name}: 精灵 {label}（{pb}）系别 {sorted(have) or '未知'} "
                        f"不满足模式要求 {sorted(elements)}")
        if random_pets is not None and pb not in random_pets:
            return (f"{name}: 精灵 {label}（{pb}）不在随机精灵池内"
                    f"（PVP_RANDOM_PET_LIBRARY_CONF）")

    required = int(rules.get("required") or 0)
    if required <= 0 or (pool is None and bloodlines is None):
        return None
    matched = 0
    first_bad: str | None = None
    for m in members:
        pb = resolve_petbase(m, mapping)
        label = m.get("name") or pb
        bad: str | None = None
        if pool is not None and pb not in pool:
            bad = f"精灵 {label}（{pb}）不在该模式可携带池内"
        elif bloodlines is not None and blood_of(m) not in bloodlines:
            bad = (f"精灵 {label}（{pb}）血脉 {blood_of(m) or '未设置'} "
                   f"不满足模式要求 {sorted(bloodlines)}")
        if bad is None:
            matched += 1
        elif first_bad is None:
            first_bad = bad
    if matched >= required:
        return None
    need = min(required, len(members)) if members else required
    if need >= len(members) and first_bad:
        # 7001/10001 全队逐只约束：保留具体违规点（池/血脉）。
        return f"{name}: {first_bad}"
    detail = f"；示例不匹配：{first_bad}" if first_bad else ""
    return (f"{name}: 至少需要 {required} 只同时满足模式阵容规则的精灵，"
            f"当前仅 {matched} 只{detail}")


def find_mode(data, key: str | None) -> dict[str, Any] | None:
    """按 pvp_mode_id 优先、其次唯一 name_zh 查找模式。

    中文名存在重复（闪耀大赛 1001/5001、命运对决 2001/9001、极速对决 6001/7001/8001），
    重名时抛出 AmbiguousModeError，避免静默选中第一条而换错规则。
    """
    if not key:
        return None
    key = str(key)
    for m in getattr(data, "battle_modes", None) or []:
        if str(m.get("pvp_mode_id")) == key:
            return m
    by_name = [m for m in (getattr(data, "battle_modes", None) or [])
               if m.get("name_zh") == key]
    if len(by_name) > 1:
        raise AmbiguousModeError(key, [str(m.get("pvp_mode_id")) for m in by_name])
    if by_name:
        return by_name[0]
    return None
