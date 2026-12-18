"""Effect resolver: 官方数据解释器。

官方数据链：SKILL_CONF.skill_result[].effect_id → EFFECT_CONF 或 BUFF_CONF
- EFFECT_CONF: 即时效果（is_special 语义码决定行为）
- BUFF_CONF:   持续状态（挂 BuffInstance，回合末按 buffbase_param 结算）
- 插件原语:    我们自己注册的处理器（自定义技能用）

所有效果通过 `ctx` 的受控 API 修改状态，不直接改字段。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable

from . import buffs as bufmod
from .data import EngineData, MoveDef
from .state import CombatantState, FieldState


@dataclass
class EffectContext:
    user: CombatantState
    target: CombatantState
    move: MoveDef
    slot: Any
    field: FieldState
    data: EngineData
    rng: Any
    log: Callable[[dict], None]
    damage_dealt: int = 0
    state: Any = None                  # BattleState（多目标路由需要）
    user_side: str | None = None       # 使用者所在 side_id
    # 攻击上下文（追加伤害类 effect 用）：本次结算的 DamageResult / DamageModel
    damage_result: Any = None
    damage_model: Any = None
    # order23 触发式 payload 的显式目标（target/source 与施法者不同的情况）：
    # 例如碰瓷「敌方失去2能量」：ctx.user 仍是施法者，payload_target 指向敌方。
    payload_target: CombatantState | None = None
    # order33 ET_USEALL（疾风连袭/荟萃）：需要 engine 计算候选技能与额外释放
    engine: Any = None
    force_casts: list[dict[str, Any]] = field(default_factory=list)


PLUGIN_HANDLERS: dict[str, Callable[[EffectContext, dict], None]] = {}

# effect_id 级扩展处理器（注册表在 effect_registry，避免 effects 依赖具体特例）
from .effect_registry import EFFECT_HANDLERS, register_effect_handler  # noqa: E402

# 王子的诺言 200294 内部标记/产物 buff：不能反过来触发自身
_PRINCE_INTERNAL = {"20011592", "20011593", "20320540", "20320550"}


def register_plugin(kind: str):
    def deco(fn):
        PLUGIN_HANDLERS[kind] = fn
        return fn
    return deco


# --- 插件原语（自定义技能 / 未解码效果的兜底） ---

@register_plugin("apply_status")
def _apply_status(ctx: EffectContext, params: dict) -> None:
    status = params.get("status")
    if not status:
        return
    stacks = int(params.get("stacks", 1))
    target = ctx.target if params.get("target", "opponent") == "opponent" else ctx.user
    target.apply_status(status, stacks)
    ctx.log({"kind": "status_applied", "target": target.instance_id,
             "status": status, "stacks": target.statuses.get(status, 0)})


@register_plugin("heal_hp")
def _heal_hp(ctx: EffectContext, params: dict) -> None:
    fraction = params.get("fraction_max_hp")
    amount = params.get("amount")
    if fraction is not None:
        amount = int(ctx.user.max_hp * float(fraction))
    healed = ctx.user.heal(int(amount or 0))
    ctx.log({"kind": "heal", "target": ctx.user.instance_id, "amount": healed})


@register_plugin("heal_energy")
def _heal_energy(ctx: EffectContext, params: dict) -> None:
    amount = int(params.get("amount", 0))
    gained = ctx.user.gain_energy(amount)
    ctx.log({"kind": "energy_gained", "target": ctx.user.instance_id, "amount": gained})


@register_plugin("stat_change")
def _stat_change(ctx: EffectContext, params: dict) -> None:
    stat = params.get("stat")
    delta = float(params.get("delta", 0))
    if not stat or not delta:
        return
    target = ctx.user if params.get("target", "self") == "self" else ctx.target
    target.add_stage(stat, delta)
    ctx.log({"kind": "stat_changed", "target": target.instance_id, "stat": stat, "delta": delta})


def _apply_weather_state(field, data, weather_id: str, duration: int,
                         source: str | None = None) -> None:
    """设置天气并同步场地规则（霞光梦境 → 速度慢的先行动）。"""
    wdef = (getattr(data, "weathers", None) or {}).get(weather_id) or {}
    field.weather = weather_id
    field.weather_turns = duration
    field.weather_source = source
    rule = "normal"
    for mod in wdef.get("modifiers") or []:
        if mod.get("scope") == "order_rule" and mod.get("op") == "set":
            rule = str(mod.get("value") or "normal")
    field.order_rule = rule


@register_plugin("set_weather")
def _set_weather(ctx: EffectContext, params: dict) -> None:
    weather = params.get("weather")
    duration = int(params.get("duration", 8))
    if not weather:
        return
    _apply_weather_state(ctx.field, ctx.data, weather, duration, ctx.move.skill_id)
    ctx.log({"kind": "weather_set", "weather": weather, "remaining_turns": duration})


@register_plugin("drain")
def _drain(ctx: EffectContext, params: dict) -> None:
    ratio = float(params.get("ratio", 0))
    if ratio <= 0 or ctx.damage_dealt <= 0:
        return
    healed = ctx.user.heal(int(ctx.damage_dealt * ratio))
    ctx.log({"kind": "heal", "target": ctx.user.instance_id, "amount": healed, "source": "drain"})


# --- 官方数据解释器 ---

def _status_of_buff(data: EngineData, buff_id: str) -> str | None:
    """官方状态 buff id → 引擎 status 键（委托 EngineData.status_of_buff）。"""
    return data.status_of_buff(buff_id)


def _element_matches(data: EngineData, elements, en: str) -> bool:
    """英文系别码（ice/toxic/...）是否命中精灵系别（elements 存中文）。"""
    if not en:
        return False
    if en in (elements or []):
        return True
    zh = next((z for z, code in (data.type_chart.zh2en or {}).items()
               if code == en), None)
    return bool(zh and zh in (elements or []))


# 官方数据冲突表：buff_base_ids 重复次数与 desc/同族规律不符时按 desc 截断。
#   20010019「物攻和魔攻+20%」（每属性 10%×2 → 物攻 2 + 魔攻 2 = 4 条）：
#   原始 BUFF_CONF 却有 21 条（物攻 11 + 魔攻 10 → 约 210%）；
#   同族 20011531「双攻+100%」= 20 条（物攻 10+魔攻 10），20011539「双攻+40%」
#   = 8 条（4+4），确认「每属性 N×10% = 2N 条」。据此 20010019 应为 2+2。
#   证据：desc + 同族展开规律；没有抓包样本，保留原始表于 data/raw 供复核。
BUFF_LAYER_TRUNCATE = {"20010019": {"2001001": 2, "2001002": 2}}


def stat_attrs_of(data: EngineData, buff_def: dict) -> list[dict]:
    """等级 buff 家族识别：只认 BFT_ATTR_CHANGE（buffbase_order == 1）。

    官方枚举（Enum.BuffType / PB_ProtoEnum.BuffType）：
      1 = BFT_ATTR_CHANGE，3 = BFT_IMMUNE，5 = BFT_ABSORB，7 = BFT_DAM …
    同一 buff 可挂多个 base（如「禁止更换」= order4 + 多个 order3），
    只有 order1 的 params 是 [属性码, 方向?, 每级万分比]；其他族的 params[0]
    是免疫类型/伤害类型/概率等，按属性码解释会污染六维（曾把中毒的
    [2],[2],[300] 读成物攻 +3%）。因此这里必须按 order 过滤。

    **重复的 base id 记层数**（张弛有度 20011539 = 4×(物攻+10%,魔攻+10%) → +40%）：
    每份 base 行都是独立的一级加成，params[2] 是每级万分比。
    """
    out: list[dict] = []
    counts: dict[str, int] = {}
    for bid in buff_def.get("buff_base_ids") or []:
        bid_s = str(bid)
        base = data.buff_bases.get(bid_s)
        if not base:
            continue
        if int(base.get("buffbase_order") or 0) != 1:   # BFT_ATTR_CHANGE
            continue
        counts[bid_s] = counts.get(bid_s, 0) + 1
    truncate = BUFF_LAYER_TRUNCATE.get(str(buff_def.get("id")) or "")
    if truncate:
        for bid_s, cap in truncate.items():
            if bid_s in counts:
                counts[bid_s] = min(counts[bid_s], int(cap))
    for bid_s, repeat in counts.items():
        base = data.buff_bases.get(bid_s)
        params = base.get("buffbase_param") or []
        if not params:
            continue
        p0 = (params[0].get("params") or [None])[0]
        info = data.stat_attrs.get(str(p0))
        if not info:
            continue
        per_level = 0
        if len(params) > 2:
            per_level = int(((params[2].get("params")) or [0])[0] or 0)
        # 官方 order1 小数值（<100）= 平加点：速度+50 / 双攻+30 等；
        # 百分比如 1000=10% / 2000=20%。用 desc 对位，不把 10 读成 0.1%。
        is_flat = 0 < abs(per_level) < 100
        out.append({**info, "attr_code": str(p0),
                    "per_level_bp": 0 if is_flat else per_level,
                    "flat_value": per_level if is_flat else None,
                    "repeat": repeat})
    return out


_STAT_DESC_TERMS = {
    "atk": ("物攻", "双攻"),
    "spatk": ("魔攻", "双攻"),
    "defense": ("物防", "双防", "防御"),
    "spdef": ("魔防", "双防"),
    "speed": ("速度",),
}
_STAT_DESC_RE = re.compile(
    r"(?P<phrase>(?:物攻|魔攻|双攻|物防|魔防|双防|防御|速度)"
    r"(?:和(?:物攻|魔攻|双攻|物防|魔防|双防|防御|速度))?)"
    r"\s*(?:(?P<verb>增加|降低|提升|减少))?\s*"
    r"(?P<sign>[+-]?)\s*(?P<num>\d+)(?P<pct>%)?"
)


def _infer_stat_buff_stacks(data: EngineData, buff_def: dict,
                            desc: str) -> int | None:
    """官方当前版 skill_result 缺 buff_group_level 时，用 E0 desc 回推层数。

    锚点：分光 7060280「魔攻+20%」→ 20010020（10%/层）=2；
    矿物置换 +120%=12；画龙点睛 双攻+80%/速度+30=8/3。
    """
    attrs = stat_attrs_of(data, buff_def)
    # 重复/多行 order1 本身已编码总层数（如 20010898 4×(物攻+10%)=+40%），
    # 此时不能再按 desc 把 stacks 放大；只对单行属性 buff 回推。
    if (len(attrs) != 1 or int(attrs[0].get("repeat") or 1) != 1
            or not desc):
        return None
    text = re.sub(r"<[^>]+>", "", str(desc))
    matches: list[tuple[str, bool, int, bool]] = []
    for m in _STAT_DESC_RE.finditer(text):
        phrase = m.group("phrase") or ""
        verb = m.group("verb") or ""
        neg = (m.group("sign") == "-") or verb in ("降低", "减少")
        matches.append((phrase, neg, int(m.group("num") or 0),
                        bool(m.group("pct"))))
    levels: list[int] = []
    for attr in attrs:
        keys = _STAT_DESC_TERMS.get(str(attr.get("stat") or ""), ())
        want_neg = int(attr.get("sign") or 1) < 0
        per = int(attr.get("per_level_bp") or 0)
        flat = attr.get("flat_value")
        for phrase, neg, num, pct in matches:
            if not any(k in phrase for k in keys) or neg != want_neg:
                continue
            if pct:
                bp = num * 100
                if per > 0 and bp and bp % per == 0:
                    lv = bp // per
                    if lv >= 1:
                        levels.append(lv)
                        break
            elif flat:
                lv = round(num / abs(float(flat)))
                if lv >= 1:
                    levels.append(lv)
                    break
    return max(levels) if levels else None


def apply_stat_attrs(target: CombatantState, attrs: list[dict], *,
                     stacks: int = 1, sign: int = 1) -> None:
    """按 stat_attrs_of 结果施加属性（平加点 / 百分比，sign=-1 撤销）。"""
    for attr in attrs:
        repeat = int(attr.get("repeat") or 1)
        sgn = int(attr.get("sign", 1)) * int(sign)
        flat = attr.get("flat_value")
        if flat:
            target.add_flat(attr["stat"], int(stacks) * repeat * int(flat) * sgn)
            continue
        pct = (int(stacks) * repeat * int(attr.get("per_level_bp") or 0)
               / 10000.0 * sgn)
        if pct:
            target.add_stage(attr["stat"], pct)

class EffectResolver:
    """官方数据解释器：按 skill_result[] → effect_id → EFFECT_CONF/BUFF_CONF 链执行。"""

    def resolve(self, ctx: EffectContext, effect_refs: list[dict[str, Any]],
                moment: int | None = 11) -> None:
        """按 cast_moment 分派执行（E0/E2 结构：引用行自带触发时点）。

        cast_moment 语义（全表锚定）：
        - 6  条件监听（"造成克制伤害后…"/"每有1层X…"）→ 不直接执行，标 pending
        - 7  使用特定系别技能后 → 由特性运行时（tt=12）处理，此处跳过
        - 9  特殊（首领战眩晕/返场/脱离）→ 标 pending
        - 10 回合末 → moment=10 时执行
        - 11 技能使用时（主体，2671 条）
        - 12 登场时 → 由 on_enter 以 moment=12 执行
        - 23 每连击段（"每次连击赋予1层"）→ moment=23 时执行
        - 24 选择分支（3019）→ 未建选择系统，标 pending
        - 25 蓄力时（蓄力 buff 挂载）
        - 26 常驻监听 → 特性运行时处理
        """
        for ref in effect_refs:
            eid = ref.get("effect_id")
            if eid is None:
                continue
            # BFT_IMMUNE type3：目标持有免疫源（参数=effect_id）→ 整个效果跳过。
            # 例：20030340「免疫寄生且不受交换生命/交换技能/强制离场影响」
            # → base [3],[1047002]（order47 交换技能）。
            from . import buff_orders as _bo_imm
            if _bo_imm.immune_to_effect(ctx.data, ctx.target, str(eid)):
                ctx.log({"kind": "buff_immune_effect", "effect_id": str(eid),
                         "target": getattr(ctx.target, "instance_id", None),
                         "evidence": "E0 BFT_IMMUNE type3"})
                continue
            # effect_id 级扩展处理器优先（数据驱动；handler 返回 True 表示已消费）
            _handler = EFFECT_HANDLERS.get(str(eid))
            if _handler is not None and _handler(ctx, ref):
                continue
            cm = ref.get("cast_moment")
            # moment=None → 不过滤（特性行：被动技能的 cast_moment=11 表示"特性激活时"，
            # 由特性运行时按 hook 决定时机；主动技能行走严格分派）
            # 主动技能里 cm=12 也是"施放即结算"：官方 79 条（防御+140%/风起印记/
            # 蓄势待发/回血回能…），desc 明确是使用技能的直接结果，不是登场触发。
            _cm = int(cm) if cm is not None else None
            _hit = _cm == moment or (moment == 11 and _cm == 12)
            # cast_moment=6 的大部分是条件监听；但以下直接结果在命中时无条件结算：
            # - 1004xxx op1 驱散（飞羽 1004054「驱散敌方1种增益」）
            # - 1051xxx 迅捷标记（翼击/龙卷风/风墙/飞羽/惊鸿一瞥）
            # - order94 星陨类直接印记（超维投射/星轨裂变/超新星馈赠）
            # - target_code=9 的 order142 自施加载体（示弱/赤子之心）
            if (not _hit and moment == 11 and _cm == 6):
                _eff6 = ctx.data.effects.get(str(eid))
                _buf6 = ctx.data.buffs.get(str(eid))
                if _eff6 and int(_eff6.get("effect_order") or 0) == 4 \
                        and int(_eff6.get("type") or 0) == 2:
                    _hit = True
                elif str(eid) == "1042018":
                    # 食腐：把敌方印记转为自身回复（E0 desc），在命中时结算。
                    _hit = True
                elif str(eid).startswith("1051"):
                    _hit = True
                elif _buf6:
                    _ord6 = {
                        int((ctx.data.buff_bases.get(str(x)) or {}
                             ).get("buffbase_order") or 0)
                        for x in (_buf6.get("buff_base_ids") or [])
                    }
                    _tt6 = int(getattr(ctx.move, "target_code", 0) or 0)
                    # order142 自施加载体：target_code=9 或引用显式 target=1（自己）。
                    # 甜心续航 7160200 的 21420050（target=1，desc「自己…回复40%」）
                    # 必须在本回合落地后才能经 2142005→20640920→1005040 回血。
                    _rt6 = int(ref.get("target") or 0)
                    if 94 in _ord6 or (142 in _ord6
                                       and (_tt6 == 9 or _rt6 == 1)):
                        _hit = True
            # cast_moment=9 特殊时点：两类已锚定 buff 在技能结算时直接施加：
            # - order48 mode=5「返场」（远程访问 7110370，DESC_NOTE 1024 E0）
            # - order102「萌化」（退化 7020770 → 21020040，E0 desc 敌方获得1层萌化）
            if not _hit and moment == 11 and _cm == 9:
                _b9 = str(eid)
                if (_bo_imm.is_return_buff(ctx.data, _b9)
                        or _bo_imm.is_cute_order_buff(ctx.data, _b9)):
                    _hit = True
            if moment is not None and cm is not None and not _hit:
                # order 19（受击触发）/ 38（保命监听）都是**状态型 buff**：条件与 payload
                # 都写在 buff 参数里，引用时就必须挂上，不能因 cast_moment=7（"使用后"）被跳过。
                # 典型：应对！火焰护盾 → 20190050（敌方 6 层灼烧）、应对！血气 → 20380110。
                _b_state = ctx.data.buffs.get(str(eid))
                # cm=24 是「携带技能状态载体」：已在 on_enter/_mount_skill_state_carriers
                # 挂给持有者自己，使用技能时不能再把同一 buff 当状态挂给目标
                # （否则排气 20190470 / 感电 20730110 会敌我双挂）。
                if (int(cm or 0) != 24 and _b_state and any(
                        (ctx.data.buff_bases.get(str(x)) or {}).get("buffbase_order") in (19, 38, 73)
                        for x in _b_state.get("buff_base_ids") or [])):
                    self._apply_official_buff(ctx, _b_state, ref)
                    continue
                if moment == 11 and int(cm) in (6, 9, 24):
                    # 应对！变体：整条技能只会在"应对成功"时被执行，cm=6 的条件已成立
                    # （友谊满溢 7021231 → 21080290 属性码1 +100% 威力）。直接执行。
                    if int(cm) == 6 and getattr(ctx.move, "is_counter_variant", False):
                        _b_var = ctx.data.buffs.get(str(eid))
                        if _b_var:
                            self._apply_official_buff(ctx, _b_var, ref)
                            continue
                    # order79 固定能耗已在 turn._energy_cost 静态消费（岩脉崩毁），
                    # 不应当作未建的特殊时点 effect_deferred。
                    if (int(cm) == 24
                            and _bo_imm.order79_fixed_effect(ctx.data, str(eid))):
                        continue
                    # 技能行 order63 已由 order63_combo_bonus / order63_skill_payloads
                    # 在伤害前或命中后直接消费（过敏原/耍赖/心灵洞悉）。
                    if (int(cm) == 6
                            and _bo_imm.order63_skill_handled(ctx.data, str(eid))):
                        continue
                    # 技能行 order46 击败载体由 _apply_kill_triggers 消费。
                    if (int(cm) == 6
                            and _bo_imm.order46_skill_handled(ctx.data, str(eid))):
                        continue
                    # 技能行 order40 target=3 双方计数连击由 _total_segments 直接读。
                    if (int(cm) == 6
                            and _bo_imm.order40_team_combo_handled(ctx.data, str(eid))):
                        continue
                    # 充分燃烧 1053028 的灼烧翻倍由 1001006 统一执行，避免重复翻倍。
                    if int(cm) == 6 and str(eid) == "1053028":
                        continue
                    # order32 1032xxx 连击数标记由 _combo_segments 静态读取；
                    # order59 1059xxx 先手/后手变体由 _total_segments 消费。
                    _eff6b = ctx.data.effects.get(str(eid)) or {}
                    if int(cm) == 6 and (
                            (str(eid).startswith("1032")
                             and int(_eff6b.get("effect_order") or 0) == 32)
                            or _bo_imm.order59_is_handled(ctx.data, str(eid))):
                        continue
                    ctx.log({"kind": "effect_deferred", "effect_id": str(eid),
                             "cast_moment": int(cm),
                             "note": "条件/选择/特殊时点，当前框架未建"})
                continue
            eid_str = str(eid)

            # 单条 effect 异常不应中断整条技能链（插件路径已如此；官方路径补齐）
            try:
                # 路径 1: effect_id → BUFF_CONF（持续状态）
                buff_def = ctx.data.buffs.get(eid_str)
                if buff_def:
                    self._apply_official_buff(ctx, buff_def, ref)
                    continue

                # 路径 2: effect_id → EFFECT_CONF（即时效果）
                eff_def = ctx.data.effects.get(eid_str)
                if eff_def:
                    self._apply_official_effect(ctx, eff_def, ref)
                    if getattr(ctx, "state", None) is not None:
                        from . import buff_orders as _bo68n
                        _et = (ctx.user if int(eff_def.get("type") or 0) == 1
                               else ctx.target)
                        _bo68n.order68_notify(ctx.data, ctx.state, eid_str,
                                              _et, log=ctx.log)
                    continue

                # 未解码
                ctx.log({"kind": "unknown_effect", "effect_id": eid_str,
                         "cast_moment": cm})
            except Exception as exc:      # noqa: BLE001 —— 数据驱动，失败要可见但不致命
                ctx.log({"kind": "effect_failed", "effect_id": eid_str,
                         "error": f"{type(exc).__name__}: {exc}"})

    def _targets(self, ctx: EffectContext, rt) -> list[CombatantState]:
        """官方 result_target_type → 目标列表（多目标）。

        解码依据：
        - rt=1 施法者自身（E2，1188/1189 验证）
        - rt=2 跟随技能 target_type（E2）
        - rt=3 己方全体（E3，官方描述"对所有友军/群体强化"）
        - rt=5 场下/其他己方（E3，守护者/富养化"为场下每个精灵"）
        - rt=8 1VN 战后备（E3，单行"赋予1VN后场精灵buff"，按场下处理）
        - **当前版 schema 已移除 result_target_type**（3637 条引用 0 条携带）——
          缺省一律跟随技能 target_type（9=自身技→自身，否则敌方），与
          "缺 rt 且 tt=9: 2486 / 缺 rt 且 tt=敌向: 1062" 的官方分布吻合。
        """
        state = getattr(ctx, "state", None)
        follow = 9 if getattr(ctx.move, "target_code", None) == 9 else None
        if rt == 1:
            return [ctx.user]
        if rt in (None, 2, 4):
            if follow == 9:
                return [ctx.user]
            return [ctx.target]
        if rt in (3, 5, 8):
            if state is None or ctx.user_side is None:
                ctx.log({"kind": "multi_target_degraded", "result_target_type": rt,
                         "note": "缺 state/user_side，退化为单目标"})
                return [ctx.user]
            side = state.sides[ctx.user_side]
            alive = [side.team[i] for i in side.alive_indices()]
            if rt == 3:
                return alive  # 己方全体（在场+场下）
            bench = [c for c in alive if c is not side.active]
            return bench if bench else [side.active]
        return [ctx.target]


    def _apply_stat_stage(self, ctx: EffectContext, target: CombatantState,
                          inst, before_stacks: int, attr: dict) -> None:
        """官方等级换算（E0）：强度 = 层数 × param[2]/10000，方向由属性码加成/削弱定。"""
        per_bp = attr.get("per_level_bp") or 0
        if per_bp <= 0 and not attr.get("flat_value"):
            return
        delta_levels = inst.stacks - before_stacks
        if delta_levels == 0:
            return
        if attr.get("flat_value"):
            delta_flat = (delta_levels * int(attr.get("repeat") or 1)
                          * int(attr["flat_value"]) * int(attr.get("sign", 1)))
            target.add_flat(attr["stat"], delta_flat)
            ctx.log({"kind": "flat_stat_changed", "target": target.instance_id,
                     "stat": attr["stat"], "delta": delta_flat,
                     "attr_code": attr["attr_code"], "attr_zh": attr.get("zh"),
                     "levels": delta_levels, "evidence": "E0"})
            return
        pct = (delta_levels * int(attr.get("repeat") or 1) * per_bp
               / 10000.0 * attr.get("sign", 1))
        target.add_stage(attr["stat"], pct)
        ctx.log({"kind": "stat_changed", "target": target.instance_id,
                 "stat": attr["stat"], "delta": round(pct, 6),
                 "attr_code": attr["attr_code"], "attr_zh": attr.get("zh"),
                 "levels": delta_levels, "per_level_bp": per_bp,
                 "evidence": "E0"})

    def _apply_official_buff(self, ctx: EffectContext, buff_def: dict, ref: dict) -> None:
        """effect_id 指向 BUFF_CONF → 施加持续状态（多目标 + 官方等级换算）。"""
        bid = str(buff_def["id"])
        name = buff_def.get("name", "")
        # 引用键名兼容：skills.json/features.json 归一化为 level/success_rate_bp，
        # 官方原字段为 buff_group_level/success_rate（同义，万分比）。
        # 当前版部分 skill_result 已移除 buff_group_level；此时用 E0 desc 回推层数。
        _lv = ref.get("buff_group_level") or ref.get("level")
        if _lv is None and ref.get("cast_moment") is not None:
            # 只对技能/特性行的直接引用回推；order37 等内部 payload 以重复 buff
            # 列表编码次数（且 ref 无 cast_moment），不能再按 desc 放大 stacks。
            _lv = _infer_stat_buff_stacks(
                ctx.data, buff_def,
                getattr(getattr(ctx, "move", None), "desc", "") or "")
        stacks = max(1, int(_lv or 1))
        # 超新星馈赠 7190310（E0 desc）：每使用 1 次，赋予层数永久 +1；
        # 直接引用在技能命中时施加，slot.use_count 已在行动入口 +1。
        if bid in ("20940010", "20940011"):
            _mid = str(getattr(getattr(ctx, "move", None), "skill_id", "") or "")
            if _mid in ("7001150", "7190310", "7880045"):
                _slot = getattr(ctx, "slot", None)
                if _slot is not None:
                    stacks += max(0, int(getattr(_slot, "use_count", 1) or 1) - 1)
        success_rate = ref.get("success_rate", ref.get("success_rate_bp", 10000))
        if success_rate < 10000 and ctx.rng is not None:
            if ctx.rng.random() * 10000 >= success_rate:
                ctx.log({"kind": "buff_resisted", "buff_id": bid, "name": name})
                return

        # 查 BUFFBASE 获取参数
        base_ids = buff_def.get("buff_base_ids") or []
        buff_base = None
        for bid_base in base_ids:
            base = ctx.data.buff_bases.get(str(bid_base))
            if base:
                buff_base = base
                break

        rt = ref.get("result_target_type", ref.get("target"))
        targets = self._targets(ctx, rt)
        # 部分 target_code=1 的技能（嘲弄/快速移动等）在描述里明写「自己获得…」，
        # 但 skill_result 无 result_target_type，不能一律按敌方目标施加 order1 属性 buff。
        if (rt is None and ref.get("cast_moment") is not None
                and int(getattr(ctx.move, "target_code", 1) or 0) == 1):
            _attrs = [a for a in stat_attrs_of(ctx.data, buff_def)
                      if int(a.get("per_level_bp") or 0)
                      or a.get("flat_value")]
            _signs = {int(a.get("sign", 1)) for a in _attrs}
            _desc = str(getattr(ctx.move, "desc", "") or "")
            if _signs == {1}:
                if not (("敌方" in _desc or "对手" in _desc)
                        and not ("自己" in _desc or "自身" in _desc)):
                    targets = [ctx.user]
            elif _signs == {-1}:
                if (("自己" in _desc or "自身" in _desc)
                        and not ("敌方" in _desc or "对手" in _desc)):
                    targets = [ctx.user]
            elif (("自己" in _desc or "自身" in _desc)
                    and not ("敌方" in _desc or "对手" in _desc)):
                # 非属性 Buff（脱离/蓄力计数/萌化/技能状态等）同样按描述挂自己。
                targets = [ctx.user]
        # 官方 skill_result 无 result_target_type：焚身 7040650 desc 明示
        # 「自己下回合获得眩晕」→ 20060040 必须挂施法者而非攻击目标。
        _mdesc = getattr(getattr(ctx, "move", None), "desc", "") or ""
        if bid == "20060040" and "自己下回合获得眩晕" in _mdesc:
            targets = [ctx.user]
        # order 17 目标选择器 100（灯笼果 7030660「己方场下能量最少的精灵回复5能量」）：
        # 载体挂施法者自身，具体目标在 DSL 结算时按选择器选（不是技能 target_type）。
        for _x in buff_def.get("buff_base_ids") or []:
            _b = ctx.data.buff_bases.get(str(_x)) or {}
            if int(_b.get("buffbase_order") or 0) != 17:
                continue
            _g = [(p.get("params") or []) for p in _b.get("buffbase_param") or []]
            if len(_g) > 2 and _g[2] and _g[2][0] == 100:
                targets = [ctx.user]
                break
        # order 73（事件时点监听）挂在**自己**身上：desc 都是"本技能/自己离场时"，
        # 而技能默认目标可能是敌方（感电 7110380 是攻击技，会挂到对面）
        if any((ctx.data.buff_bases.get(str(x)) or {}).get("buffbase_order") == 73
               for x in (buff_def.get("buff_base_ids") or [])):
            targets = [ctx.user]
        # order 85 技能系别标记（天光 20400420）：buff 是施法者的技能状态，
        # 即使技能 target_type 是敌方，也挂自己（否则改的是对面的技能槽）。
        _has_o85 = any(
            (ctx.data.effects.get(str(p)) or {}).get("effect_order") == 85
            for x in (buff_def.get("buff_base_ids") or [])
            for bp in ((ctx.data.buff_bases.get(str(x)) or {}).get("buffbase_param") or [])
            for p in (bp.get("params") or [])
        )
        if _has_o85:
            targets = [ctx.user]
        # 免疫族（BFT_IMMUNE order 3 type=6）：目标持有免疫源则拒绝
        from . import buff_orders as _bo
        _immune = [t for t in targets if _bo.immune_to_buff(ctx.data, t, bid)]
        if _immune:
            for t in _immune:
                ctx.log({"kind": "buff_immune", "target": t.instance_id,
                         "buff_id": bid, "name": name,
                         "evidence": "E0 desc 免疫"})
            targets = [t for t in targets if t not in _immune]
            if not targets:
                return
        # 状态系别免疫（官方 desc E0）：
        #   中毒「毒系精灵免疫此效果」、灼烧「火系…」、寄生「草系…」、冻结「冰系…」
        # 数据在 statuses.yaml.immunity_elements；施加路径统一在这里拦截，
        # 避免技能/特性/payload 各自漏判。
        status_key = _status_of_buff(ctx.data, bid)
        if status_key:
            spec = ctx.data.status(status_key) or {}
            immune_elements = spec.get("immunity_elements") or []
            if immune_elements:
                blocked = [t for t in targets
                           if any(_element_matches(ctx.data, t.elements, en)
                                  for en in immune_elements)]
                for t in blocked:
                    ctx.log({"kind": "buff_immune_element",
                             "target": t.instance_id, "buff_id": bid,
                             "name": name, "status": status_key,
                             "elements": list(immune_elements),
                             "evidence": "E0 BUFF_CONF desc 系别免疫"})
                targets = [t for t in targets if t not in blocked]
                if not targets:
                    return
        # 萌化层数规则（E0 desc）：拉拉队长「萌化状态下再获得萌化会解除萌化」；
        # 无忧无虑「层数不受限制」；默认上限 1 层（由 desc「不受限制」反推，E2）。
        if bid in _bo.CUTE_BUFF_IDS:
            for t in list(targets):
                if (_bo.cute_dispels_on_regain(ctx.data, t)
                        and any(x.buff_id in _bo.CUTE_BUFF_IDS
                                for x in t.active_buffs)):
                    from . import buffs as _bm_cute
                    for cid in _bo.CUTE_BUFF_IDS:
                        while _bm_cute.get_buff(t, cid) is not None:
                            _bm_cute.remove_buff(t, cid)
                    ctx.log({"kind": "cute_dispelled", "target": t.instance_id,
                             "buff_id": bid, "evidence": "E0 拉拉队长 200288"})
                    targets.remove(t)
            if not targets:
                return
        # order 37：施加方持有「赋予 X 时额外 +N 层」（毒尾/加个雪球，desc E0）
        extra = _bo.gain_extra_layers(ctx.data, ctx.user, bid, buff_def)
        if extra:
            stacks += extra
            ctx.log({"kind": "buff_extra_layers", "source": ctx.user.instance_id,
                     "buff_id": bid, "extra": extra, "stacks": stacks,
                     "evidence": "E0 order 37"})
        # 槽位级：order 120 = 授予技能位；order 108 code1/2 = 技能位威力/能耗修正
        _slot = getattr(ctx, "slot", None)
        if _slot is not None:
            from . import buff_orders as _bo_slot
            # order 64（技能强化）里也可能带 order120 槽位授予的 payload：
            # 减压阀 20640970 params[4]=[21200020, 21200020] → 本技能威力 +20
            for x in buff_def.get("buff_base_ids") or []:
                base64 = ctx.data.buff_bases.get(str(x))
                if not base64 or int(base64.get("buffbase_order") or 0) != 64:
                    continue
                g64 = [(bp.get("params") or []) for bp in base64.get("buffbase_param") or []]
                if len(g64) < 5:
                    continue
                for pv in g64[4]:
                    sub = _bo_slot.order120_payloads(ctx.data, str(pv))
                    for g in sub:
                        _slot.slot_buffs[g] = int(_slot.slot_buffs.get(g, 0)) + 1
                    if sub:
                        ctx.log({"kind": "slot_grant", "target": _slot.slot_index,
                                 "payloads": sub, "via": "order64",
                                 "evidence": "E0 order 64 → order 120"})
            _grant = _bo_slot.order120_payloads(ctx.data, bid)
            if _grant:
                # 技能行里的**直接引用** = 「两侧技能」：只给相邻技能位（desc E0）。
                # 「本技能」的加成交给 order 64 的 payload（见上），两者不重复计入自己。
                _side_hits = []
                for s in getattr(ctx.user, "move_slots", []) or []:
                    if abs(s.slot_index - _slot.slot_index) == 1:
                        for g in _grant:
                            s.slot_buffs[g] = int(s.slot_buffs.get(g, 0)) + 1
                        _side_hits.append(s.slot_index)
                ctx.log({"kind": "slot_grant", "target": _slot.slot_index,
                         "payloads": _grant, "adjacent": _side_hits,
                         "evidence": "E0 order 120 + desc 两侧技能"})
            else:
                for x in buff_def.get("buff_base_ids") or []:
                    base = ctx.data.buff_bases.get(str(x))
                    if not base or int(base.get("buffbase_order") or 0) != 108:
                        continue
                    groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
                    if len(groups) < 4:
                        continue
                    try:
                        code = int((groups[0] or [0])[0] or 0)
                    except (TypeError, ValueError, IndexError):
                        continue
                    if code in (1, 2):
                        _slot.slot_buffs[bid] = int(_slot.slot_buffs.get(bid, 0)) + 1
                        ctx.log({"kind": "slot_mod_applied", "slot": _slot.slot_index,
                                 "buff_id": bid, "code": code,
                                 "evidence": "E0 order 108 槽位"})
                        break

        attrs = stat_attrs_of(ctx.data, buff_def)
        lock_table = (ctx.data.switch_lock or {}).get("lock_switch") or {}

        for target in targets:
            # 换人封锁族（禁足/禁止更换，E0）：
            # - 免疫仅 20040014 禁足有 E0 依据（desc "无法获得新的禁足状态"），
            #   其余封锁行 desc 无免疫语义，照挂不拒
            # - 重复挂载刷新时长而非叠层（封锁无层数语义；desc "3回合禁足"重新计算）
            lock = lock_table.get(bid)
            if lock:
                if lock.get("immune_to_self") and any(
                        b.buff_id in lock_table for b in target.active_buffs):
                    ctx.log({"kind": "buff_resisted", "buff_id": bid, "name": name,
                             "target": target.instance_id,
                             "reason": "switch_lock_immune"})
                    continue
                bufmod.remove_buff(target, bid)
            # order 143 吟游之弦：默认「同一个印记的两种编码互相替换」；
            # 持有吟游之弦（赋予方）→ 不替换，两者同时生效（E0 desc + 参数对位）
            _pairs = _bo.mark_pairs_all(ctx.data)
            _paired = _pairs.get(bid)
            if _paired and not _bo.keeps_all_marks(ctx.data, ctx.user):
                _old = bufmod.get_buff(target, _paired)
                if _old is not None:
                    # 同一种印记的两种编码：默认合并为一个 buff（层数相加），
                    # 吟游之弦则保留两个编码各自生效（E2：desc「替换/同时生效」对位）
                    stacks += int(_old.stacks or 0)
                    bufmod.remove_buff(target, _paired)
                    ctx.log({"kind": "mark_replaced", "target": target.instance_id,
                             "new": bid, "removed": _paired,
                             "merged_stacks": int(stacks),
                             "evidence": "order 143 默认合并（E2）"})
            before = next((b.stacks for b in target.active_buffs
                           if b.buff_id == bid), 0)
            _use_stacks = stacks
            if bid in _bo.CUTE_BUFF_IDS:
                # 萌化默认 1 层上限（无忧无虑解除）；不能把已有层数一起截断
                _cap = _bo.cute_max_stacks(ctx.data, target)
                _target_stacks = min(before + int(stacks), _cap)
                _use_stacks = max(0, _target_stacks - before)
                if _use_stacks <= 0:
                    ctx.log({"kind": "cute_capped", "target": target.instance_id,
                             "buff_id": bid, "cap": _cap,
                             "evidence": "E0 无忧无虑 200182（默认上限 E2）"})
                    continue
            inst = bufmod.apply_buff(target, buff_def, buff_base,
                                     stacks=_use_stacks, source_uid=ctx.user.instance_id)
            if inst:
                if lock and lock.get("duration_turns"):
                    inst.remaining_turns = int(lock["duration_turns"])
                ctx.log({"kind": "buff_applied", "target": target.instance_id,
                         "buff_id": bid, "name": name, "stacks": inst.stacks,
                         "polarity": inst.polarity,
                         "result_target_type": rt,
                         "remaining_turns": inst.remaining_turns})
                # 萌化 21020040 desc「退化到上一阶，种族资质相应降低」（E0）
                if bid == "21020040":
                    self._apply_degenerate(ctx, target)
                # buff base 内嵌的即时 effect（天光 20400420 → 1085xxx order85）。
                # 6 个 base 是互斥候选，order85 分支按当前天气过滤。
                if target is ctx.user:
                    for _base in (buff_def.get("_bases") or []):
                        for _bp in (_base.get("buffbase_param") or []):
                            for _eid in (_bp.get("params") or []):
                                _eff = (getattr(ctx.data, "effects", None) or {}).get(str(_eid))
                                if _eff and int(_eff.get("effect_order") or 0) == 85:
                                    self._apply_official_effect(
                                        ctx, _eff, {"effect_id": str(_eid)})
                for attr in attrs:
                    self._apply_stat_stage(ctx, target, inst, before, attr)
                # 官方状态 buff → 引擎 statuses 同步（两套表示必须一致，
                # 否则「敌方获得 6 层灼烧」只会挂个 buff，回合末不结算）
                # order 84 衡量：敌方获得正向增益时，持有者也获得（在场镜像）
                if (getattr(inst, "polarity", None) == "positive"
                        and getattr(ctx, "state", None) is not None
                        and getattr(ctx, "user_side", None)):
                    from . import buff_orders as _bo84
                    foe_side = ctx.state.opponent_of(ctx.user_side)
                    holder = ctx.state.sides[foe_side].active
                    if holder is not None and holder is not target and _bo84.order84_active(ctx.data, holder):
                        from . import buffs as _bm84
                        _bm84.apply_buff(holder, buff_def, buff_base,
                                         stacks=max(1, int(inst.stacks or 1)),
                                         source_uid=target.instance_id)
                        ctx.log({"kind": "copy_buff_mirror",
                                 "target": holder.instance_id, "buff_id": bid,
                                 "evidence": "E0 order 84"})
                _status = _status_of_buff(ctx.data, bid)
                if _status:
                    # buff 是主表示：statuses 只镜像「本次增量」，不能把总层数再加一遍
                    # （曾经 1→2→3→6 膨胀）
                    _delta = int(inst.stacks or 0) - int(before or 0)
                    if _delta > 0:
                        target.apply_status(_status, _delta)
                    elif _delta < 0:
                        target.statuses[_status] = max(
                            0, int(target.statuses.get(_status, 0)) + _delta)
                    ctx.log({"kind": "status_synced", "target": target.instance_id,
                             "status": _status, "delta": _delta,
                             "stacks": inst.stacks, "buff_id": bid,
                             "evidence": "E0 statuses.yaml"})
                # 海象冰屋 200119：记录「自己赋予的冻结层数」（回合末刷新速度）
                if bid == "20580010" and target is not ctx.user:
                    _given = int(inst.stacks or 0) - int(before or 0)
                    if _given > 0:
                        ctx.user.ability_state["freeze_given"] = (
                            int(ctx.user.ability_state.get("freeze_given", 0))
                            + _given)
                # 眩晕 buff 20060040：与状态计时同步（下回合锁定，回合末递减）
                if bid == "20060040":
                    target.statuses["stun"] = max(
                        int(target.statuses.get("stun", 0) or 0), 2)
                    ctx.log({"kind": "stun_synced", "target": target.instance_id,
                             "stacks": target.statuses["stun"],
                             "evidence": "E0 20060040 无法行动"})
                # 捉迷藏 200116 / 抓到你了 280012（E0 desc）：使敌方获得冻结时，
                # 目标额外获得全技能能耗 +1（20320240）
                _fid68 = str(getattr(ctx.user, "ability_id", None) or "")
                if not _fid68:
                    _row68 = (ctx.data.petbase or {}).get(
                        str(getattr(ctx.user, "species_id", ""))) or {}
                    _fid68 = str(_row68.get("pet_feature") or "")
                if (_fid68 in ("200116", "280012")
                        and bid == "20580010" and target is not ctx.user):
                    _pdef68 = ctx.data.buffs.get("20320240")
                    if _pdef68 is not None:
                        _pbase68 = ctx.data.buff_bases.get(str(
                            (_pdef68.get("buff_base_ids") or [None])[0]))
                        bufmod.apply_buff(target, _pdef68, _pbase68, stacks=1,
                                          source_uid=ctx.user.instance_id)
                        ctx.log({"kind": "order68_freeze_cost_up",
                                 "target": target.instance_id,
                                 "buff_id": "20320240",
                                 "evidence": "E0 280012 desc 冻结→能耗+1"})
                # 王子的诺言 200294（E0 desc）：每回合各 1 次——
                # 获得增益 → 全技能能耗 -1（20320540）；获得减益 → 能耗 +1（20320550）。
                if getattr(ctx, "state", None) is not None:
                    _fid294 = str(getattr(target, "ability_id", None) or "")
                    if not _fid294:
                        _row294 = (ctx.data.petbase or {}).get(
                            str(getattr(target, "species_id", ""))) or {}
                        _fid294 = str(_row294.get("pet_feature") or "")
                    _pol294 = getattr(inst, "polarity", None)
                    _kind294 = ("gain" if _pol294 == "positive"
                                else "loss" if _pol294 == "negative" else None)
                    if (_fid294 == "200294" and _kind294
                            and bid not in _PRINCE_INTERNAL):
                        _turn294 = int(getattr(ctx.state, "turn", 0) or 0)
                        _key294 = f"prince_{_kind294}_turn"
                        if int(target.ability_state.get(_key294, -1)) != _turn294:
                            target.ability_state[_key294] = _turn294
                            _pid294 = ("20320540" if _kind294 == "gain"
                                       else "20320550")
                            _pdef294 = ctx.data.buffs.get(_pid294)
                            if _pdef294:
                                _pbase294 = ctx.data.buff_bases.get(str(
                                    (_pdef294.get("buff_base_ids") or [None])[0]))
                                bufmod.apply_buff(target, _pdef294, _pbase294,
                                                  stacks=1,
                                                  source_uid=target.instance_id)
                            ctx.log({"kind": "prince_promise",
                                     "target": target.instance_id,
                                     "trigger": _kind294, "buff_id": bid,
                                     "payload": _pid294,
                                     "evidence": "E0 200294 desc 每回合各1次"})
                # order68 技能 carrier：监视冻结/中毒/减益等 buff 出现
                from . import buff_orders as _bo68n
                _bo68n.order68_notify(ctx.data, getattr(ctx, "state", None),
                                      bid, target, log=ctx.log)
            else:
                ctx.log({"kind": "buff_failed", "buff_id": bid, "name": name,
                         "target": target.instance_id})

    def _apply_degenerate(self, ctx: EffectContext, target) -> None:
        """萌化 21020040：退化到上一阶（PETBASE.degenerate_pet_id，E0 desc）。"""
        from . import forms
        forms.degenerate(target, ctx.data, ctx.log)

    def _apply_form_change(self, ctx: EffectContext, target, new_pb: str) -> None:
        """通用形态切换：按目标 PETBASE 重算面板，HP 比例保留。"""
        from . import forms
        forms.apply_petbase(target, ctx.data, new_pb, "form_changed", ctx.log)

    def _apply_official_effect(self, ctx: EffectContext, eff_def: dict, ref: dict) -> None:
        """effect_id 指向 EFFECT_CONF → 即时效果。

        族划分以 **effect id 前缀**为准（官方 id 段就是族标识；同 (type,param0)
        在不同 id 段下语义不同，早期按 type 划分会串族）。已验证族：
        - 1004xxx 驱散：op=3 → 移除 param[1] 列出的 buff，层数区间 [lo, hi]
          （食腐"驱散敌方印记"E0）；type 1=自己 / 2=敌方（type=3 为无引用孤儿行）
        - 1019xxx 能量：param[0] 变动量（正=获得/负=失去，抓挠"回复1能量"E0）
        - 1005xxx 治疗：param[1] 万分比（聚盐"回复8%生命"→800，E0）
        - 1023xxx 队伍系别：param[0]=系别码，队伍中存在该系别 → 施加 param[4] buff
          （翼系友善"若队伍中存在翼系精灵，速度提升20%"E0）
        - 1053xxx 源 buff 层数 → 目标 buff：结构已解，scaling 语义待更多样本（E3 挂起）
        """
        eid = str(eff_def["id"])
        etype = eff_def.get("type")
        order = int(eff_def.get("effect_order") or 0)
        groups = [p.get("params") or [] for p in (eff_def.get("effect_param") or [])]

        def g(i: int, j: int = 0, default=None):
            try:
                return groups[i][j]
            except (IndexError, TypeError):
                return default

        params_flat = [grp[0] for grp in groups if grp]
        p0 = params_flat[0] if params_flat else None

        # ---- order 10 溢出能量转生命（养分回收 200004，E0 desc = 10%）----
        if order == 10 and etype == 1:
            healed = ctx.user.heal(int(ctx.user.max_hp * 0.10))
            ctx.log({"kind": "energy_overflow_heal", "target": ctx.user.instance_id,
                     "amount": healed, "effect_id": eid,
                     "evidence": "E0 200004 desc 溢出能量→恢复10%生命"})
            return

        # ---- 驱散族（结构判定：p0=3 且 param[1] 为 buff id 列表）----
        # 1004xxx 与 1880xxx（特性刷新前清旧 buff，如偏振 1880011 清 28910275）。
        # 1038xxx 是「血脉强化」容器：同形状 [3],[buff ids] 但语义是施加，
        # 必须交给 effect_prefixes 的 1038 族（闪焰爆发 1038009 → 20230351）。
        if (p0 == 3 and len(groups) >= 3 and isinstance(groups[1], list)
                and not eid.startswith("1038")
                and any(str(x) in ctx.data.buffs for x in groups[1])):
            ids = [str(x) for x in groups[1]]
            # 3 组版：[3],[ids],[上限]；5 组版：[3],[ids],[下限],[上限],[0]
            # 99 = "不限制"标记（[99],[99] 表示驱散全部层，见翅刃/食腐族）
            if len(groups) >= 4:
                a, b_ = int(g(2, 0, 99) or 99), int(g(3, 0, 99) or 99)
            else:
                a, b_ = 99, int(g(2, 0, 99) or 99)
            lo = 0 if a >= 99 else a
            hi = 999 if b_ >= 99 else b_
            target = ctx.user if etype == 1 else ctx.target
            dispelled = 0
            for bid in ids:
                b = bufmod.get_buff(target, bid)
                if not b or b.stacks < lo:
                    continue
                n = b.stacks if hi >= 99 else min(b.stacks, hi)
                if n <= 0:
                    continue
                b.stacks -= n
                dispelled += n
                if b.stacks <= 0:
                    bufmod.remove_buff(target, bid)
                ctx.log({"kind": "buff_dispelled", "target": target.instance_id,
                         "buff_id": bid, "stacks": n, "effect_id": eid,
                         "evidence": "E0 desc 驱散"})
            if dispelled == 0:
                ctx.log({"kind": "dispel_noop", "target": target.instance_id,
                         "effect_id": eid, "buff_ids": ids[:6]})
            return

        # ---- 队伍计数族（p0=0, param[1]=计数类型, param[3]=buff 列表）----
        # 悲悯"己方队伍中每有1只力竭的精灵，自己获得双攻+30%"（E0）
        # count_type: 2=力竭精灵数；scope: 299901=己方 / 0=双方
        if p0 == 0 and len(groups) >= 4 and isinstance(groups[3], list) and groups[3]:
            count_type = int(g(1, 0, 0) or 0)
            buff_ids = [str(x) for x in groups[3]]
            scope = int(g(4, 0, 299901) or 299901)
            state = getattr(ctx, "state", None)
            if state is not None and ctx.user_side is not None and count_type == 2:
                sides = [state.sides[ctx.user_side]]
                if scope == 0:
                    sides.append(state.sides[state.opponent_of(ctx.user_side)])
                n = sum(1 for side in sides for m in side.team if m.fainted)
                if n > 0:
                    for bid in dict.fromkeys(buff_ids):
                        bdef = ctx.data.buffs.get(bid)
                        if not bdef:
                            continue
                        base = ctx.data.buff_bases.get(
                            str((bdef.get("buff_base_ids") or [None])[0]))
                        stacks = n * buff_ids.count(bid)
                        inst = bufmod.apply_buff(ctx.user, bdef, base, stacks=stacks,
                                                 source_uid=ctx.user.instance_id)
                        if inst:
                            ctx.log({"kind": "buff_applied",
                                     "target": ctx.user.instance_id, "buff_id": bid,
                                     "name": bdef.get("name"), "stacks": inst.stacks,
                                     "fainted_count": n, "effect_id": eid,
                                     "evidence": "E0 desc 队伍每有1只力竭"})
                    return
                ctx.log({"kind": "team_count_zero", "effect_id": eid,
                         "count_type": count_type})
                return

        # ---- 1029xxx 天气重置（1029001 desc「重置战场天气」）----
        # 该 effect_order 是 29，不在 1028 前缀里；旧检查放在 1028 分支内
        # 永远不会命中。
        from .effect_orders import EffectView
        from .effect_prefixes import apply_prefix_effects
        if apply_prefix_effects(self, ctx, EffectView(
                eid=eid, order=order, etype=etype, groups=groups,
                p0=p0, params_flat=params_flat), eff_def, ref):
            return

        from .effect_orders import apply_order_effects
        if apply_order_effects(self, ctx, EffectView(
                eid=eid, order=order, etype=etype, groups=groups,
                p0=p0, params_flat=params_flat), ref):
            return

        ctx.log({"kind": "effect_unresolved", "effect_id": eid,
                 "type": etype, "param0": p0, "prefix": eid[:4],
                 "params": params_flat[:8], "partial": True})

    # 兼容旧接口（插件原语直接调用）
    def resolve_plugins(self, ctx: EffectContext, effects: list[dict[str, Any]]) -> None:
        for ref in effects:
            kind = ref.get("kind")
            if kind in PLUGIN_HANDLERS:
                try:
                    PLUGIN_HANDLERS[kind](ctx, ref.get("params") or {})
                except Exception as exc:
                    ctx.log({"kind": "effect_failed", "effect": kind, "error": str(exc)})
            else:
                ctx.log({"kind": "effect_unresolved", "ref_kind": kind})

    # 统一入口：官方 skill_result + 我们的 plugin_effects
    def resolve_all(self, ctx: EffectContext, move: MoveDef) -> None:
        # 官方效果引用
        official_refs = move.effects if move.effects else []
        if official_refs:
            self.resolve(ctx, official_refs)
        # 我们的插件效果
        plugin_refs = move.plugin_effects if move.plugin_effects else []
        if plugin_refs:
            self.resolve_plugins(ctx, plugin_refs)
