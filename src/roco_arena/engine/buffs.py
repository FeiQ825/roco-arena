"""Buff lifecycle: 挂载、叠加、衰减、触发、移除。

官方结构链：SKILL_CONF.skill_result[].effect_id → BUFF_CONF[id] → BUFF_CONF.buff_base_ids[]
→ BUFFBASE_CONF[id].buffbase_param[]

BuffInstance 是运行时对象，CombatantState.active_buffs 持有。
官方 buff_id 用于协议对账和显示；引擎内部用 buff_id 字符串。
"""

from __future__ import annotations

from dataclasses import dataclass, field as dfield, replace
from typing import Any


@dataclass
class BuffInstance:
    buff_id: str                  # 官方 BUFF_CONF.id（如 "20070010"）
    name_zh: str                  # 官方名
    polarity: str                 # positive / negative / mixed
    stacks: int = 1
    max_stacks: int = 99
    source_uid: str | None = None
    remaining_turns: int | None = None  # None = 永续
    # 当回合刚挂载：本回合末不计时，下一回合末才开始递减（BRT_ROUND 口径）
    fresh: bool = True
    params: list[int] = dfield(default_factory=list)  # buffbase_param 解码后的数值
    immune_elements: list[str] = dfield(default_factory=list)
    metadata: dict[str, Any] = dfield(default_factory=dict)

    def clone(self) -> "BuffInstance":
        return replace(self, params=list(self.params),
                       immune_elements=list(self.immune_elements),
                       metadata=dict(self.metadata), fresh=self.fresh)

    def tick_decay(self) -> None:
        """灼烧类：每回合层数减半。"""
        if self.stacks > 1:
            new = self.stacks // 2
            self.stacks = max(1, new)
        else:
            self.stacks = 0


def is_mark_buff(buff_def: dict[str, Any] | None) -> bool:
    """是否为印记：官方 BUFF_CONF.type=4（BUFF_TYPE「印记」）为主。

    type_id=4 是历史口径，保留为兼容回退；两者同时存在时以 polarity 为准。
    """
    if not buff_def:
        return False
    return (str(buff_def.get("polarity") or "") == "mark"
            or str(buff_def.get("type_id") or "") == "4")


def _round_duration(buff_def: dict[str, Any]) -> int | None:
    """官方 BUFF_CONF.buff_group_reduce reduce_type=2（BRT_ROUND）的持续回合。

    Enum.BuffReduceType: 2=BRT_ROUND；param[0] 为回合数，999 表示无限。
    锚点：20040014 禁足 [3,99] ↔ 石锁 desc「3回合禁足」；
    20642091 [1,999] ↔ 维管束重构每回合重新获得的 +3 能量载体。
    """
    for reduce in buff_def.get("buff_group_reduce") or []:
        if int(reduce.get("reduce_type") or 0) != 2:
            continue
        params = reduce.get("reduce_param") or []
        try:
            turns = int(params[0] or 0)
        except (TypeError, ValueError, IndexError):
            continue
        if 0 < turns < 999:
            return turns
    return None


def apply_buff(target, buff_def: dict[str, Any], buff_base: dict[str, Any] | None,
               stacks: int = 1, source_uid: str | None = None) -> BuffInstance | None:
    """从官方 BUFF_CONF/BUFFBASE 数据创建 BuffInstance 并挂到目标。

    Returns None if target is immune or the buff cannot be applied.
    """
    bid = str(buff_def.get("id", ""))
    name = buff_def.get("name", "")
    max_stacks = max(1, int(buff_def.get("add_max", 99)))
    # 首次施加也必须遵守 add_max：旧实现只在叠加分支 clamp，
    # 一次施加多层时能越过上限（add_max=1 的蓄力/控制 buff）。
    stacks = max(1, min(int(stacks), max_stacks))
    mark_classes = target.ability_state.get("mark_classes") or {}
    is_mark = is_mark_buff(buff_def) or bid in mark_classes
    # 模式 is_mark_close：关闭印记（BATTLE_CONF 无字段时默认 false）
    if is_mark and target.ability_state.get("marks_closed"):
        return None

    # 极性：官方 BUFF_TYPE（BUFF_CONF.type）在导入时落到 polarity 字段。
    # 旧数据没有 polarity 时才回退 type_id；绝不能只用 type_id（3/4/5 不是极性）。
    polarity = str(buff_def.get("polarity") or "")
    if not polarity:
        polarity = {"1": "positive", "2": "negative", "3": "neutral",
                    "4": "mark"}.get(str(buff_def.get("type_id") or ""), "neutral")

    # 免疫检查：buff_group_reduce
    for reduce in buff_def.get("buff_group_reduce") or []:
        rt = reduce.get("reduce_type")
        rp = reduce.get("reduce_param") or []
        # reduce_type 13 = 免疫某个系别/属性
        if rt == 13 and rp and len(rp) >= 1 and rp[0] == 999:
            # 999 = 全局免疫标记（如毒系免中毒）
            pass  # 具体系别判断需要 target elements，由调用方处理

    # 印记上限：正/负各 max_positive/max_negative；同类的旧印记被新印记替换。
    # 同一个印记再次施加走下方「叠加层数」分支（星陨印记「2层」等），不能
    # 先被自己替换掉而丢掉层数。
    if is_mark:
        cls = mark_classes.get(bid)
        if cls:
            cap = int(target.ability_state.get(f"max_{cls}_marks", 99))
            same = [b for b in target.active_buffs
                    if mark_classes.get(b.buff_id) == cls and b.buff_id != bid]
            if len(same) >= cap:
                old = same[0]
                target.active_buffs.remove(old)
                target.ability_state.setdefault("mark_events", []).append(
                    {"replaced": old.buff_id, "new": bid, "class": cls})

    # 重新施加时解除「已被移除的静态 buff」标记
    _removed = target.ability_state.get("removed_buffs")
    if _removed:
        _removed.discard(bid)

    # 检查已有同类 buff
    for existing in target.active_buffs:
        if existing.buff_id == bid:
            # 刷新/叠加：层数相加，同时刷新来源与剩余回合（旧实现不刷新，
            # 换人/新施加后仍按旧来源结算吸血与到期）
            existing.stacks = min(existing.stacks + stacks, max_stacks)
            if source_uid:
                existing.source_uid = source_uid
            duration = _round_duration(buff_def)
            if duration is not None:
                existing.remaining_turns = duration
                existing.fresh = True
            elif existing.remaining_turns is not None:
                existing.remaining_turns = max(existing.remaining_turns, 1)
            return existing

    # 解码 buffbase_param：**遍历该 buff 的全部 base**（473/3770 个 buff 有多个 base，
    # 最多 21 个；旧实现只拼第一个 base，其余参数全部丢失）。
    # EngineData.load 会把解析后的 base 行挂到 buff["_bases"]，这里无需 data。
    params: list[int] = []
    rows = buff_def.get("_bases") or ([buff_base] if buff_base else [])
    for _row in rows:
        for bp in (_row or {}).get("buffbase_param") or []:
            params.extend(bp.get("params") or [])

    # order 34：回复/能量改写（伪造账单治疗反转 / 盗魂铃回能-4）
    from .buff_orders import order34_rule, MODE_HEAL_REVERSE, MODE_ENERGY_PENALTY
    _r34 = order34_rule(buff_base)
    if _r34:
        if _r34["mode"] == MODE_HEAL_REVERSE:
            target.ability_state["heal_reverse_bp"] = _r34["value"]
        elif _r34["mode"] == MODE_ENERGY_PENALTY:
            target.ability_state["energy_penalty"] = abs(_r34["value"])

    inst = BuffInstance(
        buff_id=bid, name_zh=name, polarity=polarity,
        stacks=stacks, max_stacks=max_stacks,
        source_uid=source_uid, remaining_turns=_round_duration(buff_def),
        params=params,
    )
    target.active_buffs.append(inst)
    return inst


def remove_buff(target, buff_id: str) -> BuffInstance | None:
    """移除指定 buff_id 的 BuffInstance。"""
    for i, b in enumerate(target.active_buffs):
        if b.buff_id == buff_id:
            inst = target.active_buffs.pop(i)
            # 记录移除：特性静态引用（如未来可期的 20400010/20350080）被
            # 官方效果驱散后，不能由静态回退重新合成。
            try:
                target.ability_state.setdefault("removed_buffs", set()).add(
                    str(buff_id))
            except AttributeError:
                pass
            return inst
    return None


def get_buff(target, buff_id: str) -> BuffInstance | None:
    for b in target.active_buffs:
        if b.buff_id == buff_id:
            return b
    return None


def tick_buffs(target, data, log_fn, heal_source=None) -> None:
    """回合末处理所有活跃 Buff：触发效果 → 衰减 → 移除到期。

    heal_source(instance_id, amount) -> int：寄生类回血回调（由引擎提供，
    按官方描述"恢复敌方等量生命值"，受方扣多少来源回多少）。

    **镜像状态不在这里结算**：statuses.yaml 里声明的官方 buff（中毒/灼烧/寄生）
    由 turn._status_tick 统一结算（它还负责 order 111/154）。若两边都扣血就是双倍
    （孢子 3 层曾出现 12%/回合）。本函数只保留生命周期（到期/衰减）与非镜像变体。
    """
    mirrored: set[str] = set()
    for entry in (getattr(data, "statuses", {}) or {}).values():
        raw = str(((entry or {}).get("official") or {}).get("buff_id") or "")
        for part in raw.replace("/", " ").split():
            digits = "".join(ch for ch in part if ch.isdigit())
            if digits:
                mirrored.add(digits)
    expired = []
    for b in target.active_buffs:
        # 灼烧类衰减（buff_group_reduce reduce_type=6）
        # 简化：层数减半由 statuses.yaml 的 decay 控制，这里只做持续型伤害

        # 回合数递减：当回合刚挂载的 buff 从下一回合末开始计时。
        if b.remaining_turns is not None:
            if b.fresh:
                b.fresh = False
            else:
                b.remaining_turns -= 1
                if b.remaining_turns <= 0:
                    expired.append(b)
                    continue

        # 伤害类 buff（中毒/灼烧/寄生）
        # 官方伤害类 buff 直接用 buffbase_param 的万分比数值
        # 中毒: params[2]=300 → 3%；灼烧: params[2]=200 → 2%；寄生: params[1]=200 → 2%
        frac = None
        if b.buff_id.startswith("2007"):  # 中毒/灼烧
            frac = (b.params[2] if len(b.params) > 2 else 0) / 10000.0
        elif b.buff_id.startswith("2005"):  # 寄生
            frac = (b.params[1] if len(b.params) > 1 else 0) / 10000.0
        if frac and frac > 0 and b.buff_id not in mirrored:
            # 寄生免疫必须在扣血**之前**判定（茶多酚等离场 hook 写入 immune_parasite）
            if b.buff_id.startswith("2005") and \
                    getattr(target, "ability_state", {}).get("immune_parasite"):
                continue
            # 2007 中毒/灼烧、2005 寄生都按层数结算（孢子「3层寄生」= 每回合 6%）
            steps = b.stacks if (b.buff_id.startswith("2007")
                                 or b.buff_id.startswith("2005")) else 1
            dmg = max(1, int(target.max_hp * frac * steps))
            actual = target.take_damage(dmg)     # 走官方出口：置 fainted / 触发后续钩子
            log_fn({"kind": "buff_tick", "target": target.instance_id,
                    "buff_id": b.buff_id, "name": b.name_zh,
                    "damage": actual, "hp_after": target.hp,
                    "stacks_before": b.stacks})
            if actual <= 0:
                continue
            # 寄生（2005）：来源回复等量生命（官方描述 E0）
            if b.buff_id.startswith("2005") and heal_source and b.source_uid:
                healed = heal_source(b.source_uid, actual)
                if healed:
                    log_fn({"kind": "leech_heal", "target": b.source_uid,
                            "amount": healed, "buff_id": b.buff_id})
            # 灼烧（20070020）层数减半
            if b.buff_id == "20070020":
                b.tick_decay()

    for b in expired:
        target.active_buffs.remove(b)
        log_fn({"kind": "buff_expired", "target": target.instance_id, "buff_id": b.buff_id})


def has_buff(target, buff_id: str) -> bool:
    return get_buff(target, buff_id) is not None
