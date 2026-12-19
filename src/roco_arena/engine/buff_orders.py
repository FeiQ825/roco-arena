"""Buff 族驱动：按 BUFFBASE_CONF.buffbase_order（客户端 Enum.BuffType）读参数。

为什么按族：buffbase_param 的字段名（params[0..24]）没有语义，语义只在
「order 族 + 参数位」上稳定。手工维护 yaml 表会漏（旧 damage_reduction.yaml
只覆盖 17 个 buff，而 BFT_DAMNUM_CHANGE 族实际 114 行）。

已锚定族（数值由官方 desc 交叉验证）：
- 11 BFT_DAMNUM_CHANGE：params[4] = 伤害变化万分比
    -9000 → 减伤 90%（灵质化 desc"减伤90%"）
    -5000 → 减伤 50%（风墙 desc"减伤50%"）
- 1  BFT_ATTR_CHANGE：params[0]=属性码, params[2]=每层万分比（走 stat_attrs）
- 7  BFT_DAM：params[2]=每回合万分比, params[3]=递增, params[4]=系别
- 32 BFT_CHANGE_SKILL_ENERGY_COST：params 位语义见 buffbase_param_semantics.yaml
未锚定族返回空，由调用方保持原行为（不猜）。
"""

from __future__ import annotations

from typing import Any

from .data import EngineData
from .state import CombatantState

ORDER_DAMNUM_CHANGE = 11
ORDER_ATTR_CHANGE = 1
ORDER_DAM = 7
ORDER_SHEILD = 2
ORDER_IMMUNE = 3
ORDER_SKILL_BAN = 6
ORDER_SPIKES = 49
ORDER_SKILL_CHANGE = 56
ORDER_CHANGE_ENERGY_COST = 32
ORDER_ADD_EXTRA_ENERGY = 20
ORDER_RESTRAINT_MARK = 98


def _base_params(data: EngineData, buff_def: dict, order: int) -> list | None:
    """取该 buff 中 buffbase_order == order 的第一个 base 的拍平参数。"""
    for base_id in buff_def.get("buff_base_ids") or []:
        base = data.buff_bases.get(str(base_id))
        if not base or base.get("buffbase_order") != order:
            continue
        # 返回「每组首值」，索引即组号（拍平会错位：组 [2,3] 占两个位置）
        return [(bp.get("params") or [None])[0]
                for bp in base.get("buffbase_param") or []]
    return None


def damage_taken_mult(data: EngineData, defender: CombatantState,
                      attacker: CombatantState | None = None,
                      move=None) -> float:
    """BFT_DAMNUM_CHANGE（order 11）：返回受到伤害乘区（乘算，1.0 = 无变化）。

    params[4] = 万分比伤害变化（负=减伤，正=增伤）。
    条件位 params[9]==1 时：
      params[7]==1 → 攻击方能量为 0（惊吓 200157）
      params[7]==3 → 技能能耗 ≤ params[10]（逐魂鸟 200232）
    多来源乘算（协议观测 93.2% 减伤 > 加算 90% 上限，见 damage.py 注释）。
    """
    mult = 1.0
    for b in getattr(defender, "active_buffs", []):
        bdef = data.buffs.get(b.buff_id)
        if not bdef:
            continue
        params = _base_params(data, bdef, ORDER_DAMNUM_CHANGE)
        if not params or len(params) < 5:
            continue
        try:
            bp = int(params[4] or 0)
        except (TypeError, ValueError):
            continue
        if bp == 0:
            continue
        # order11 条件位：
        #   [7]=1 → 攻击方能量为 0（惊吓 200157）
        #   [7]=3 → 技能能耗 ≤ [10]（逐魂鸟 200232「能耗≤1的攻击」）
        if len(params) > 9 and int(params[9] or 0) == 1:
            _cond = int(params[7] or 0)
            if _cond == 1:
                if attacker is None or int(attacker.energy or 0) != 0:
                    continue
            elif _cond == 3:
                _thr = int(params[10] or 0) if len(params) > 10 else 0
                if move is None or int(getattr(move, "energy_cost", 0) or 0) > _thr:
                    continue
        change = -bp / 10000.0          # -9000 → +0.9 减伤
        mult *= max(0.0, 1.0 - change)
    return mult


def order98_restraint_delta(data: EngineData, defender: CombatantState,
                             move_element: str | None) -> int:
    """order 98 完全偏振：对战系别标记 → 受击侧的额外克制/抵抗档位移。

    官方结构：2098001x → base order98，`buffbase_param=[[系别码],[位移]]`，
    当前 18 个变体均为 `[2..20],[-1]`。客户端 `SkillRestraintType` 定义
    `SRT_RESTRAINTED_ONE=-1`（被抵抗一档）。

    设计口径（E3）：命中受击者携带的系别标记时，把该次攻击的系别克制计算
    增加对应档位（-1 = 抵抗档 +1；+1 = 克制档 +1），仍使用官方
    `BATTLE_GLOBAL_CONFIG` 的档位倍率常量。支持叠加，但夹在 -3..3。
    """
    if not move_element:
        return 0
    code = (getattr(data, "element_zh2code", {}) or {}).get(str(move_element))
    if code is None:
        return 0
    try:
        code = int(code)
    except (TypeError, ValueError):
        return 0
    delta = 0
    for b in getattr(defender, "active_buffs", []) or []:
        bdef = data.buffs.get(str(getattr(b, "buff_id", "")))
        if not bdef:
            continue
        params = _base_params(data, bdef, ORDER_RESTRAINT_MARK)
        if not params or len(params) < 2:
            continue
        try:
            target_code = int(params[0])
            shift = int(params[1])
        except (TypeError, ValueError):
            continue
        if target_code == code:
            delta += shift
    return max(-3, min(3, delta))


def explain_damage_change(data: EngineData, defender: CombatantState) -> list[dict]:
    """审计用：列出每个来源的 order 11 减伤量。"""
    out: list[dict] = []
    for b in getattr(defender, "active_buffs", []):
        bdef = data.buffs.get(b.buff_id)
        if not bdef:
            continue
        params = _base_params(data, bdef, ORDER_DAMNUM_CHANGE)
        if not params or len(params) < 5:
            continue
        try:
            bp = int(params[4] or 0)
        except (TypeError, ValueError):
            continue
        if bp:
            out.append({"buff_id": b.buff_id, "name": bdef.get("name"),
                        "change_bp": bp, "stacks": b.stacks})
    return out


# ---------------- BFT_STRENGTHEN_THE_SKILL（order 64，308 行）----------------
# 结构：[作用范围(7=指定技能/8=系别/2=全体/1=位置/4=特殊)], [范围值],
#       [强化类型(1=威力/2=能耗/3=附加效果)], [层], [数值], [持续/触发]
# 锚点（E0 desc）：
#   漫反射 [8,4,1,1,35,0] "每种系别中的至多1个技能，威力+35"  → op=1 平加 35
#   疾风连袭 [7,7150320,2,1,1,6] "每次使用后能耗+1"          → op=2 能耗 +1
#   能量守恒 [8,5,2,1,-1,6] "两侧技能能耗永久-1"             → op=2 能耗 -1
#   嫉妒 [4,0,3,0,1084001,6] "蓄力状态下可以使用任一技能"      → op=3 附加效果
ORDER_STRENGTHEN = 64
_STRENGTH_SCOPE_SKILL, _STRENGTH_SCOPE_ELEMENT, _STRENGTH_SCOPE_ALL = 7, 8, 2
_STRENGTH_SCOPE_POSITION = 1
_STRENGTH_OP_POWER, _STRENGTH_OP_COST = 1, 2

# order64 第 6 组「触发码」（E0 表对照）：
#   12 = 技能使用时立即执行（奉献 2064003/吸血 2064005/三鼓作气 2064085）
#    9 = 下一次攻击（重组 2064203/2064204：变化技挂起，攻击命中后执行并消耗）
#   11/6/23/27 等为其他时点/持续语义，按具体族处理（见各 schema evidence）。
ORDER64_TRIGGER_ON_USE = 12
ORDER64_TRIGGER_NEXT_ATTACK = 9


def _strength_rows(data: EngineData, actor: CombatantState) -> list[tuple[list[Any], int]]:
    """收集持有者身上 order 64 的 (组参数, 层数)。

    每组 params 原样保留：单值取标量，多值（如技能列表
    ``[7130100, 7130130]``）保留 list，不能取第一个就把第二个丢掉。
    """
    out: list[tuple[list[Any], int]] = []
    for b in getattr(actor, "active_buffs", []):
        bdef = data.buffs.get(b.buff_id)
        if not bdef:
            continue
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if not base or base.get("buffbase_order") != ORDER_STRENGTHEN:
                continue
            grp: list[Any] = []
            for bp in base.get("buffbase_param") or []:
                ps = bp.get("params") or []
                grp.append(ps[0] if len(ps) == 1 else list(ps))
            out.append((grp, max(1, b.stacks)))
    return out


def _skill_position(actor: CombatantState | None, move, slot=None) -> int | None:
    """本次技能所在 1-based 位置（1 号位=1）。优先用真实 slot，测试缺省时按技能查。"""
    if slot is not None:
        idx = getattr(slot, "slot_index", None)
        if idx is not None:
            return int(idx) + 1
    if actor is None:
        return None
    mid = getattr(move, "skill_id", None)
    for s in getattr(actor, "move_slots", []) or []:
        sm = getattr(s, "move", None)
        if sm is move or (mid is not None and getattr(sm, "skill_id", None) == mid):
            return int(getattr(s, "slot_index", 0) or 0) + 1
    return None


def _scope_matches(data: EngineData, grp: list, move,
                   actor: CombatantState | None = None, slot=None) -> bool:
    """作用范围匹配：1=位置 / 7=指定技能 id 列表 / 8=系别码 / 2=全体。"""
    if len(grp) < 2:
        return False
    scope, target = grp[0], grp[1]
    if scope == _STRENGTH_SCOPE_ALL:
        return True
    if scope == _STRENGTH_SCOPE_POSITION:
        pos = _skill_position(actor, move, slot)
        if pos is None:
            return False
        vals = target if isinstance(target, list) else [target]
        return any(isinstance(v, int) and v and pos == abs(int(v)) for v in vals)
    if scope == _STRENGTH_SCOPE_SKILL:
        ids = target if isinstance(target, list) else [target]
        return move.skill_id in {str(x) for x in ids}
    if scope in (_STRENGTH_SCOPE_ELEMENT, 4):
        # scope=4 也是系别条件（大雪球 [4],[9] 冰 / 大火球 [4],[4] 火），
        # 与 scope=8 的区别在触发时机，不在匹配维度；target 可能是列表。
        vals = target if isinstance(target, list) else [target]
        codes = []
        for v in vals:
            try:
                if v is not None:
                    codes.append(int(v))
            except (TypeError, ValueError):
                continue
        # scope8 target=1 是目前唯一非系别码的特殊筛选：不移 200099 用它抵消
        # 「有额外效果」攻击技能的全技能 +30%（2064071）；命中条件是技能带 effects。
        if scope == _STRENGTH_SCOPE_ELEMENT and 1 in codes:
            return bool(getattr(move, "effects", None))
        elem = data.element_zh2code.get(move.element or "")
        return elem is not None and int(elem) in codes
    if scope == 6:
        # 按技能能耗匹配（三鼓作气 [6],[2,3]：使用能耗 3 的技能后）
        try:
            costs = {int(x) for x in (target if isinstance(target, list) else [target])}
        except (TypeError, ValueError):
            return False
        return int(getattr(move, "energy_cost", 0) or 0) in costs
    return False


def _skill_power_rows(data: EngineData, actor: CombatantState, move,
                      slot=None):
    """order 64 op=1 匹配行 → (mode, val, stacks)。

    第 4 组 mode：1=威力平加、2=万分比、3=倍率（如阳火增辉 20000=×2）。
    """
    for grp, stacks in _strength_rows(data, actor):
        if len(grp) < 5 or grp[2] != _STRENGTH_OP_POWER:
            continue
        if not _scope_matches(data, grp, move, actor=actor, slot=slot):
            continue
        mode = int(grp[3]) if isinstance(grp[3], int) else 1
        val = grp[4]
        if isinstance(val, int):
            yield mode, val, stacks


def skill_power_add(data: EngineData, actor: CombatantState, move,
                    slot=None) -> int:
    """order 64 op=1 mode=1：技能威力平加（"威力+35" / "-60"）。"""
    return sum(val * stacks for mode, val, stacks in
               _skill_power_rows(data, actor, move, slot=slot) if mode == 1)


def skill_power_pct_bp(data: EngineData, actor: CombatantState, move,
                       slot=None) -> int:
    """order 64 op=1 mode=2：技能威力万分比加成（热成像/冷光源 +10000）。"""
    return sum(val * stacks for mode, val, stacks in
               _skill_power_rows(data, actor, move, slot=slot) if mode == 2)


def skill_power_multiplier(data: EngineData, actor: CombatantState, move,
                           slot=None) -> float:
    """order 64 op=1 mode=3：技能威力倍率（阳火增辉每层 ×2）。"""
    mult = 1.0
    for mode, val, stacks in _skill_power_rows(data, actor, move, slot=slot):
        if mode == 3 and val > 0:
            mult *= (val / 10000.0) ** max(1, int(stacks))
    return mult


def skill_cost_add(data: EngineData, actor: CombatantState, move,
                   slot=None) -> int:
    """order 64 op=2：技能能耗变化（"+1" / "-1"）。"""
    add = 0
    for grp, stacks in _strength_rows(data, actor):
        if len(grp) < 5 or grp[2] != _STRENGTH_OP_COST:
            continue
        # 第 4 组=1 为常规能耗增减；=4 是「基础能耗改写上回合双方之和」
        # 公式行（基因编辑 2064187..90 / 2064096），不能当加算重复计入。
        if grp[3] not in (1, None):
            continue
        if not _scope_matches(data, grp, move, actor=actor, slot=slot):
            continue
        val = grp[4]
        if isinstance(val, int):
            add += val * stacks
    return add


def skill_combo_bonus(data: EngineData, actor: CombatantState,
                      move, slot=None) -> tuple[int, int | None]:
    """order 64 op=3：指定技能的连击数加成，返回 (加值, 总段数上限)。

    锚点（E0 desc + E2 抓包）：
    * 7130120「己方队伍获得 1 次奉献：获得连击数+1」→ buff 20172460
      → base 2064002 `[7],[7130100,7130130],[3],[0],[0],[6]`；
    * 真实观战：pet5 带 20640020 印记，7130130（base 1 段）打出 **6 段**；
    * param[5]=6 是总段数上限（不是每层上限）。
    """
    add = 0
    cap: int | None = None
    for grp, stacks in _strength_rows(data, actor):
        if len(grp) < 6 or grp[2] != 3:
            continue
        # op=3 有两种：param[4]=0 → 连击数（2064002）；
        # param[4]=buff/effect id 列表 → 附加效果（中毒 2064003 / 吸血 2064005），
        # 不能当连击加。
        payload = grp[4] if len(grp) > 4 else 0
        if payload not in (0, None, [], ()):
            continue
        if not _scope_matches(data, grp, move, actor=actor, slot=slot):
            continue
        add += stacks
        if isinstance(grp[5], int) and grp[5] > 0:
            cap = grp[5] if cap is None else min(cap, grp[5])
    return add, cap


# 奉献计数：每次使用虫系技能 +1 层（观战抓包 20640090 的 change 层数递增）。
# 7130130「虫群」desc「本技能会受奉献影响」，真实段数上限 6（2064002 param[5]）。
DEVOTION_COUNTER = "20640090"
DEVOTION_COMBO_CAP = 6
# 2064002 的 scope 技能列表（[7],[7130100,7130130],...）
DEVOTION_COMBO_SKILLS = frozenset({"7130100", "7130130"})


def devotion_stacks(actor: CombatantState) -> int:
    for b in getattr(actor, "active_buffs", []):
        if b.buff_id == DEVOTION_COUNTER:
            return int(getattr(b, "stacks", 0) or 0)
    return 0


def skill_payloads(data: EngineData, actor: CombatantState,
                   move, slot=None) -> list[tuple[list[int], int, int, str | None]]:
    """order 64 op=3 的附加 payload：返回 [(id 列表, 目标类型, 触发码, 来源 buff)]。

    锚点（E0 表 + E2 抓包）：
    * 2064003 `[7],[7130100,7130130],[3],[0],[20070010,20070010],[12],[3]`
      → 附加 2 层中毒，目标类型 3=敌方；
    * 2064005 `[7],[7130100,7130130],[3],[1],[1011010],[12],[0]`
      → 吸血 10%（1011010 order11），目标类型 0=自己。
    * 2064203 `[2],[1],[3],[0],[1001030],[9],[3]`（重组）
      → 触发码 9 = “下一次攻击”：使用重组时挂起，攻击命中后才执行。

    与 ``skill_combo_bonus`` 互补：param[4]=0 是连击，param[4]=id 列表才是 payload。
    """
    out: list[tuple[list[int], int, int, str | None]] = []
    for b in getattr(actor, "active_buffs", []):
        bdef = data.buffs.get(b.buff_id)
        if not bdef:
            continue
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if not base or base.get("buffbase_order") != ORDER_STRENGTHEN:
                continue
            grp: list[Any] = []
            for bp in base.get("buffbase_param") or []:
                ps = bp.get("params") or []
                grp.append(ps[0] if len(ps) == 1 else list(ps))
            if len(grp) < 6 or grp[2] != 3:
                continue
            payload = grp[4] if len(grp) > 4 else 0
            if isinstance(payload, list):
                ids = [int(x) for x in payload if isinstance(x, int)]
            elif isinstance(payload, int) and payload:
                # 单元素 payload 会被归一化成标量（如 [1011010]）
                ids = [payload]
            else:
                continue
            if not ids:
                continue
            if not _scope_matches(data, grp, move, actor=actor, slot=slot):
                continue
            target_type = grp[6] if len(grp) > 6 and isinstance(grp[6], int) else 0
            trigger = grp[5] if len(grp) > 5 and isinstance(grp[5], int) else 0
            out.append((ids, target_type, trigger, str(b.buff_id)))
    return out


# ---------------- order 8：无视敌方系别抵抗 ----------------
# 锚点（E0 desc）：
#   应对！虫击 7130151「应对状态：威力2倍，无视敌方系别抵抗」→ effect 1008001
#   草虫冲击 7130350「敌方本回合更换精灵：威力+90 且无视抵抗」→ order64 payload 1008001
def ignore_resistance_for_move(data: EngineData, actor: CombatantState,
                               move, slot=None) -> bool:
    """本次技能是否带/持有 order8 无视抵抗效果（伤害计算前扫描）。"""
    for ref in getattr(move, "effects", None) or []:
        eff = data.effects.get(str(ref.get("effect_id") or ""))
        if eff and int(eff.get("effect_order") or 0) == 8:
            return True
    for ids, _target_type, _trigger, _source in skill_payloads(data, actor, move, slot=slot):
        for pid in ids:
            eff = data.effects.get(str(pid))
            if eff and int(eff.get("effect_order") or 0) == 8:
                return True
    return False


# ---------------- BFT_IMMUNE（order 3，72 行）----------------
# 结构：[免疫类型], [参数]
#   type=6：免疫指定 buff（首领免疫 desc"免疫吹飞，中毒，寄生，灼烧，冻结"
#           → [6],[20070010] 中毒 / [6],[20070020] 灼烧 / [6],[20050010] 寄生 /
#             [6],[20580010] 冻结）
#   type=4：参数 2 = 免疫负面（BUFF_TYPE「减益」；20010044「全属性+50%，
#           免疫负面效果」→ [4],[2]）
#   type=3：参数是 effect_id（可多个）；20030340「免疫寄生且不受交换生命、
#           交换技能、强制离场等效果影响」→ [3],[1047002]（order47 交换技能）
#   type=5：参数是 buffbase_order（官方 Enum.BuffType）；父行「禁止更换/挽留」
#           → [5],[48]，48=BFT_PET_TRANSE（强制换人/离场族）。目标持有该
#           免疫时，拒绝 order48 的 buff。
ORDER_IMMUNE = 3
IMMUNE_TYPE_EFFECT = 3
IMMUNE_TYPE_NEGATIVE = 4
IMMUNE_TYPE_ORDER = 5
IMMUNE_TYPE_BUFF = 6


def _buff_orders(buff_def: dict | None) -> set[int]:
    orders: set[int] = set()
    for base in (buff_def or {}).get("_bases") or []:
        if base.get("buffbase_order") is not None:
            orders.add(int(base.get("buffbase_order") or 0))
    return orders


def _immune_params(base: dict) -> tuple[int, list]:
    """order3 base → (免疫类型, 参数列表)。参数组可能是标量或列表，统一拍平。"""
    groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
    if len(groups) < 2:
        return 0, []
    try:
        kind = int((groups[0] or [0])[0] or 0)
    except (TypeError, ValueError, IndexError):
        kind = 0
    return kind, [v for v in groups[1] if isinstance(v, int)]


def _immune_bases(data: EngineData, target: CombatantState):
    for b in getattr(target, "active_buffs", []):
        bdef = data.buffs.get(b.buff_id)
        if not bdef:
            continue
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if base and base.get("buffbase_order") == ORDER_IMMUNE:
                yield base


def immune_to_buff(data: EngineData, target: CombatantState,
                   incoming_buff_id: str) -> bool:
    """目标是否免疫 incoming_buff_id（type6 buff / type4 负面 / type5 order）。"""
    incoming = data.buffs.get(str(incoming_buff_id)) or {}
    incoming_negative = str(incoming.get("polarity") or "") == "negative"
    incoming_orders = {
        int((data.buff_bases.get(str(bid)) or {}).get("buffbase_order") or 0)
        for bid in incoming.get("buff_base_ids") or []
    }
    for base in _immune_bases(data, target):
        kind, params = _immune_params(base)
        if kind == IMMUNE_TYPE_BUFF and str(incoming_buff_id) in map(str, params):
            return True
        # type4：param 2 = 免疫负面（BUFF_CONF.type=2 减益）
        if kind == IMMUNE_TYPE_NEGATIVE and incoming_negative and 2 in params:
            return True
        # type5：参数是 buffbase_order，如 48=BFT_PET_TRANSE（强制离场）
        if kind == IMMUNE_TYPE_ORDER and incoming_orders.intersection(params):
            return True
    return False


def immune_to_effect(data: EngineData, target: CombatantState | None,
                     effect_id: str) -> bool:
    """目标是否免疫指定 effect_id（BFT_IMMUNE type3，参数为 effect_id 列表）。"""
    if target is None:
        return False
    for base in _immune_bases(data, target):
        kind, params = _immune_params(base)
        if kind == IMMUNE_TYPE_EFFECT and str(effect_id) in map(str, params):
            return True
    return False


# ---------------- BFT_CHANGE_SKILL_ENERGY_COST（order 32，97 行）----------------
# 结构：[0], [类别过滤], [0], [能耗变化], [0], [范围]
# 锚点（E0 desc）：聒噪"全攻击技能能耗+2" → param[3]=2；
#   冰系友善"技能能量消耗-1" → -1；水刃 -2；定身法"能耗+4" → 4
# param[1]（类别）与 param[5]（范围/持续）语义未定，标 E3 不参与过滤。
ORDER_CHANGE_ENERGY_COST = 32


def energy_cost_add(data: EngineData, actor: CombatantState, move) -> int:
    """order 32：持有者技能能耗变化（param[3]）。"""
    add = 0
    for b in getattr(actor, "active_buffs", []):
        bdef = data.buffs.get(b.buff_id)
        if not bdef:
            continue
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if not base or base.get("buffbase_order") != ORDER_CHANGE_ENERGY_COST:
                continue
            if str(base_id) == "2032024":
                # 「所有技能能耗+1」族（安眠）：base 重复 = 层数，由 turn._energy_cost
                # 专用分支按 base 实例计数；这里跳过避免双计
                continue
            grp = [(bp.get("params") or [None])[0]
                   for bp in base.get("buffbase_param") or []]
            if len(grp) < 4 or not isinstance(grp[3], int):
                continue
            mode = grp[4] if len(grp) > 4 and isinstance(grp[4], int) else 0
            if mode == 2:
                # mode=2 是「设为固定值」，由 energy_cost_override 处理，不当加算
                continue
            # 同一 base 在 buff_base_ids 里重复 = 层数（思维之盾 20320271
            # = 2032027×5 → 全技能能耗 -5；安眠/留学生同族），不能 break 只算一层。
            add += grp[3] * max(1, b.stacks)
    return add


def energy_cost_override(data: EngineData, actor: CombatantState,
                         move) -> int | None:
    """order 32 mode=2：把技能能耗设为固定值（节流术 2032032 → 0）。

    结构：[系别过滤],[类别过滤],[0],[固定值],[mode=2],...
    锚点：7010040 节流术「本回合技能不扣除能耗」→ buff 20320320 →
          base 2032032 [0],[0],[0],[0],[2],[0],[0]。
    """
    best: int | None = None
    move_elem = data.element_zh2code.get(getattr(move, "element", None) or "")
    cat_code = {"physical": 2, "magic": 3, "status": 1, "defense": 4}.get(
        getattr(move, "category", None) or "")
    for b in getattr(actor, "active_buffs", []):
        bdef = data.buffs.get(b.buff_id)
        if not bdef:
            continue
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if not base or base.get("buffbase_order") != ORDER_CHANGE_ENERGY_COST:
                continue
            groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
            if len(groups) < 5:
                continue
            mode = int((groups[4] or [0])[0] or 0)
            if mode != 2:
                continue
            elem_filter = int((groups[0] or [0])[0] or 0)
            if elem_filter and elem_filter != move_elem:
                continue
            cats = [int(x) for x in (groups[1] or [])
                    if isinstance(x, int) and int(x)]
            if cats and cat_code not in cats:
                continue
            best = int((groups[3] or [0])[0] or 0)
    return best


# ---------------- BFT_CHANGE_CD（order 62，14 行但高频）----------------
# 结构：[技能类型], [0], [冷却回合], ...
# 锚点（E0）：防御 7000320 自带 base 2062006 [2],[3],[1],[1] → 用后冷却 1；
#   应对！破防 desc"额外使被应对技能冷却2回合" → param[2]=2
ORDER_CHANGE_CD = 62


def self_cooldown_turns(data: EngineData, move) -> int:
    """技能自带 order 62 → 该技能用后的冷却回合数（0 = 不设）。"""
    for ref in getattr(move, "effects", None) or []:
        bdef = data.buffs.get(str(ref.get("effect_id")))
        if not bdef:
            continue
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if not base or base.get("buffbase_order") != ORDER_CHANGE_CD:
                continue
            grp = [(bp.get("params") or [None])[0]
                   for bp in base.get("buffbase_param") or []]
            if len(grp) >= 3 and isinstance(grp[2], int) and grp[2] > 0:
                return grp[2]
    return 0


# ---------------- BFT_O_THIRTYTWO（order 132，技能替换）----------------
# 结构：[来源(1=敌方/2=己方)], [范围(1=未携带/2=队伍/3=任意)], [1], [0], [1], [标记]
# 锚点（E0 desc）：借用"每回合随机变成己方队伍中其他精灵的技能" → [2],[2]；
#   取念"变成敌方任意精灵的技能" → [1],[3]；复写"变成自己未携带的技能" → [2],[1]
ORDER_SKILL_REWRITE = 132


def skill_rewrite_rule(data: EngineData, actor: CombatantState) -> dict | None:
    """返回持有者的技能替换规则（无则 None）。"""
    for b in getattr(actor, "active_buffs", []):
        bdef = data.buffs.get(b.buff_id)
        if not bdef:
            continue
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if not base or base.get("buffbase_order") != ORDER_SKILL_REWRITE:
                continue
            grp = [(bp.get("params") or [None])[0]
                   for bp in base.get("buffbase_param") or []]
            if len(grp) < 2:
                continue
            return {"source": grp[0], "scope": grp[1], "buff_id": b.buff_id}
    return None


def rewrite_candidates(data: EngineData, rule: dict, actor: CombatantState,
                       team: list, enemy_team: list,
                       pools: dict | None = None) -> list[str]:
    """按规则给出候选技能 id 列表。"""
    scope = rule.get("scope")
    if scope == 2:            # 己方队伍中其他精灵的技能
        out = [sl.move.skill_id for mate in team if mate is not actor
               for sl in mate.move_slots]
        return out
    if scope == 3:            # 敌方任意精灵技能
        return [sl.move.skill_id for mate in enemy_team for sl in mate.move_slots]
    if scope == 1:            # 自己未携带的技能（需官方技能池）
        if not pools:
            return []
        carried = {sl.move.skill_id for sl in actor.move_slots}
        return [x for x in pools if x not in carried and x in data.moves]
    return []


# ---------------- BFT_INC_DAM_BY_SKILL（order 23）----------------
# 参数（E0 表结构 + desc 对位）：
#   params[0] = 系别过滤列表（空/0=任意；-1=本系）
#   params[1] = 技能类别过滤列表（1=状态 2=物攻 3=魔攻 4=防御）
#   params[4]=模式（1=万分比，2=威力平加）；params[5]=数值（可负）
#   params[6]/params[7] = 触发式 payload（buff 或 effect；重复项=层数）
#   params[8] = p6 目标/时点码（0/1=自己，2=敌方/命中后，3=攻击前）
#   params[9] = p7 目标码（0=自己，非0=敌方）
#   params[10]=1 → 仅攻击技能触发
# 锚点（E0 desc）：
#   伺机而动 [0,0,0,0,2,70,…,1]   "下一次攻击时，技能威力+70"     → 平加 70，一次性
#   攻击印记 [0,0,0,0,1,1000,…]   "技能威力+10%"                → 万分比 1000/层
#   鳞脊     [5,0,0,0,1,2000]     "水系技能伤害+20%"             → 系别过滤 5=水
#   碰瓷     [18,…,p7=1019012,p9=2] "恶系技能后敌方失去2能量"
#   灵魂灼伤 [9,…,p6=灼烧×4,p8=2]  "冰系技能使敌方获得4层灼烧"
#   与星星同行 [2..20,…,p6=1042010,p8=2,p10=1] "攻击时敌方印记→星陨"
#   月牙雪糕 [2..20,…,p6=1053025,p8=3,p10=1] "攻击前按冻结层数给星陨"
ORDER_INC_DAM_BY_SKILL = 23
_CATEGORY_CODE = {"status": 1, "physical": 2, "magic": 3, "defense": 4}


def _feature_effect_refs(data: EngineData, actor: CombatantState) -> list[dict]:
    """角色特性的静态 skill_result 引用（未实例化的被动规则来源）。"""
    fid = getattr(actor, "ability_id", None)
    if not fid:
        row = data.petbase.get(str(getattr(actor, "species_id", ""))) or {}
        fid = row.get("pet_feature")
    feat = data.features.get(str(fid)) if fid else None
    return list(getattr(feat, "effects", None) or []) if feat else []


def _order23_groups(base: dict) -> list[list]:
    return [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]


def _order23_sources(data: EngineData, actor: CombatantState):
    """产出 (buff_id, buff_def, base, stacks, active)；active=True 才能被消耗。"""
    seen: set[tuple[str, str]] = set()
    for b in getattr(actor, "active_buffs", []):
        bid = str(b.buff_id)
        bdef = data.buffs.get(bid)
        if not bdef:
            continue
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if not base or int(base.get("buffbase_order") or 0) != ORDER_INC_DAM_BY_SKILL:
                continue
            key = (bid, str(base_id))
            if key in seen:
                continue
            seen.add(key)
            yield bid, bdef, base, max(1, int(getattr(b, "stacks", 1) or 1)), True
    for ref in _feature_effect_refs(data, actor):
        bid = str(ref.get("effect_id") or "")
        bdef = data.buffs.get(bid)
        if not bdef:
            continue
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if not base or int(base.get("buffbase_order") or 0) != ORDER_INC_DAM_BY_SKILL:
                continue
            key = (bid, str(base_id))
            if key in seen:
                continue
            seen.add(key)
            yield bid, bdef, base, 1, False


def _order23_elements_match(data: EngineData, actor: CombatantState,
                            move, spec) -> bool:
    vals = [int(x) for x in (spec or []) if isinstance(x, int)]
    if not vals or 0 in vals:
        return True
    code = data.element_zh2code.get(getattr(move, "element", None) or "")
    if code is None:
        return False
    if code in vals:
        return True
    if -1 in vals:
        own = {data.element_zh2code.get(e)
               for e in (getattr(actor, "elements", None) or [])}
        return code in own
    return False


def _order23_categories_match(move, spec) -> bool:
    vals = [int(x) for x in (spec or []) if isinstance(x, int) and x]
    if not vals:
        return True
    return _CATEGORY_CODE.get(getattr(move, "category", None) or "") in vals


def _order23_payload_ids(data: EngineData, vals) -> list[str]:
    return [str(v) for v in (vals or [])
            if isinstance(v, int) and (str(v) in data.buffs or str(v) in data.effects)]


def order23_power_bonus(data: EngineData, actor: CombatantState,
                        move) -> tuple[int, float, list[str]]:
    """返回 (威力平加, 百分比乘区, 需消耗的 buff id 列表)。

    消耗只认 buff_group_reduce.reduce_type=7（BRT_TRIGGER，E0 伺机而动/
    蓄电/热身等「下一次…」）。params[10]=1 在持久威力 buff（如 20230440
    「技能威力+10」）上也出现，不能当一次性标记，否则会误删永久增益。
    """
    flat, mult, consume = 0, 1.0, []
    for bid, bdef, base, stacks, active in _order23_sources(data, actor):
        groups = _order23_groups(base)
        if len(groups) < 6:
            continue
        if not _order23_elements_match(data, actor, move, groups[0]):
            continue
        if not _order23_categories_match(move, groups[1]):
            continue
        mode = int((groups[4] or [0])[0] or 0)
        val = int((groups[5] or [0])[0] or 0)
        if val == 0:
            continue
        if mode == 2:
            flat += val * stacks
        elif mode == 1:
            mult *= 1.0 + (val * stacks) / 10000.0
        if active and any(int(r.get("reduce_type") or 0) == 7
                          for r in (bdef.get("buff_group_reduce") or [])):
            consume.append(bid)
    return flat, mult, consume


def order23_payload_rules(data: EngineData, actor: CombatantState, move,
                          feature=None, *, phase: str = "after_skill",
                          damage_dealt: int = 0) -> list[dict]:
    """返回本次技能命中时触发的 order 23 payload 规则。

    phase: pre_attack（params[8]=3，如月牙雪糕）/ after_skill。
    """
    out: list[dict] = []
    for bid, bdef, base, _stacks, _active in _order23_sources(data, actor):
        groups = _order23_groups(base)
        if len(groups) < 8:
            continue
        p6 = _order23_payload_ids(data, groups[6] if len(groups) > 6 else [])
        p7 = _order23_payload_ids(data, groups[7] if len(groups) > 7 else [])
        payloads = p6 or p7
        if not payloads:
            continue
        if not _order23_elements_match(data, actor, move, groups[0]):
            continue
        if not _order23_categories_match(move, groups[1]):
            continue
        attack_only = len(groups) > 10 and int((groups[10] or [0])[0] or 0) == 1
        if attack_only and not getattr(move, "is_attack", lambda: False)():
            continue
        p8 = int((groups[8] or [0])[0] or 0) if len(groups) > 8 else 0
        p9 = int((groups[9] or [0])[0] or 0) if len(groups) > 9 else 0
        trigger_type = int(base.get("trigger_type") or 0)
        if trigger_type == 12 and p8 == 0:
            # 「技能使用时」入口（嫁祸/生命戏法/过载）：在连击段数计算前结算，
            # 这样施加的连击/属性/生命代价能影响本次技能。
            if phase != "pre_action":
                continue
        elif p8 == 3:
            if phase != "pre_attack":
                continue
        else:
            if phase != "after_skill":
                continue
            # p8=2：命中/造成伤害后（攻击技能 0 伤害时跳过；状态技仍可触发）
            if p8 == 2 and getattr(move, "is_attack", lambda: False)() and damage_dealt <= 0:
                continue
        if p6:
            target = "enemy" if p8 in (2, 3) else "self"
        else:
            target = "enemy" if p9 != 0 else "self"
        out.append({
            "buff_id": bid,
            "base_id": str(base.get("id") or ""),
            "payloads": payloads,
            "target": target,
            "phase": phase,
            "desc": getattr(feature, "desc", "") if feature is not None else "",
        })
    return out


def order23_payload_stacks(payloads: list[str], desc: str = "") -> dict[str, int]:
    """payload 重复项=层数；描述明确写「N层」且仅一种 buff 时以 desc 兜底。"""
    counts: dict[str, int] = {}
    for pid in payloads:
        counts[pid] = counts.get(pid, 0) + 1
    if len(counts) == 1 and desc:
        import re
        nums = [int(x) for x in re.findall(r"(\d+)\s*层", desc)]
        if nums:
            pid = next(iter(counts))
            counts[pid] = max(counts[pid], max(nums))
    return counts


# ---------------- BFT_SKILL_ACTUAL_REDUSE_COST（order 53，64 行）----------------
# 参数：params[0]=能耗阈值；params[1]=比较（1=等于，2=大于）
#       params[4]=模式（1=万分比，2=平加）；params[5]=数值
# 锚点（E0 desc）：
#   勇敢     [3,2,0,0,1,4000] "携带的能耗大于3的技能，威力+40%"
#   挺起胸脯 [1,1,0,0,1,5000] "携带的能耗为1的技能，威力+50%"
ORDER_SKILL_COST_POWER = 53


def order53_power_bonus(data: EngineData, actor: CombatantState,
                        move) -> tuple[int, float]:
    """按技能能耗条件加威力，返回 (平加, 百分比乘区)。"""
    flat, mult = 0, 1.0
    cost = int(getattr(move, "energy_cost", 0) or 0)
    for b in getattr(actor, "active_buffs", []):
        bdef = data.buffs.get(b.buff_id)
        if not bdef:
            continue
        params = _base_params(data, bdef, ORDER_SKILL_COST_POWER)
        if not params or len(params) < 6:
            continue
        thr, cmp_mode, val = params[0], params[1], params[5]
        ok = (cost == thr) if cmp_mode == 1 else (cost > thr) if cmp_mode == 2 else False
        if not ok or not isinstance(val, int):
            continue
        kind = params[4]
        stacks = max(1, getattr(b, "stacks", 1) or 1)
        if kind == 2:
            flat += val * stacks
        else:
            mult *= 1.0 + (val * stacks) / 10000.0
    return flat, mult


# ---------------- BFT_KILL_BUFF（order 46，28 行）----------------
# 参数：params[3] = payload id 列表（buff 或 effect；重复 N 次 = 施加 N 次）
# 触发：自己击败敌方精灵时（"主动击败敌方精灵时"/"若使用本技能击败敌方"）
# 锚点（E0 desc）：
#   吞噬       [0,0,0,1019006,0,0]          "击败敌方，回复6能量"（effect [6]=能量+6）
#   恶魔的晚宴 [0,0,0,20011528×5,0,0]       "永久获得双攻+50%"（20011528=双攻+10% ×5）
#   疾行       [0,0,0,20010210,0,0]         "击败对手后速度提升100%"
ORDER_KILL_BUFF = 46


def order46_skill_handled(data: EngineData, buff_id: str) -> bool:
    """直接技能行的 order46 击败载体（由 _apply_kill_triggers 消费）。"""
    bdef = data.buffs.get(str(buff_id))
    if not bdef:
        return False
    return any(
        int((data.buff_bases.get(str(x)) or {}).get("buffbase_order") or 0)
        == ORDER_KILL_BUFF
        for x in (bdef.get("buff_base_ids") or [])
    )


def kill_payloads(data: EngineData, actor: CombatantState,
                  move=None) -> list[str]:
    """击败触发：返回要施加的 payload id 列表（重复项保留，按次数施加）。

    同时读取持有者 active_buffs 与本次击杀技能自带的 order46 引用
    （吞噬 7020590 / 趁火打劫 7180340 / 坍缩 7190230 的 cm=6 载体）。
    """
    out: list[str] = []
    def add_from_buff(bdef: dict | None) -> None:
        if not bdef:
            return
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if not base or base.get("buffbase_order") != ORDER_KILL_BUFF:
                continue
            groups = base.get("buffbase_param") or []
            if len(groups) <= 3:
                continue
            for pid in groups[3].get("params") or []:
                if str(pid) in data.buffs or str(pid) in data.effects:
                    out.append(str(pid))
    for b in getattr(actor, "active_buffs", []):
        add_from_buff(data.buffs.get(b.buff_id))
    for ref in getattr(move, "effects", None) or []:
        add_from_buff(data.buffs.get(str(ref.get("effect_id") or "")))
    return out


# ---------------- BFT_SIXTY_SEVEN（order 67，40 行）：应对成功触发 ----------------
# 参数：params[1] = payload 列表（重复 N 次 = 施加 N 次）
#       params[3] = 应对类型（1=攻击 2=状态 3=防御；0/缺省=任意）
# 锚点（E0 desc）：
#   受身 [0,20010102×4,1,3] "防御技能应对成功时，速度永久+40"（速度+10 ×4）
#   马步 [0,20170750,1,2]   "状态技能应对成功时，获得10点能量"
ORDER_COUNTER_SUCCESS = 67
_COUNTER_TYPE_BY_CODE = {1: "attack", 2: "status", 3: "defense"}


def order67_payloads(data: EngineData, actor: CombatantState,
                     counter_types: list[str]) -> list[tuple[str, int]]:
    """应对成功触发：返回 [(payload, 目标码)]；目标码 -1=敌方，0/1=自己。"""
    out: list[tuple[str, int]] = []
    for b in getattr(actor, "active_buffs", []):
        bdef = data.buffs.get(b.buff_id)
        if not bdef:
            continue
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if not base or base.get("buffbase_order") != ORDER_COUNTER_SUCCESS:
                continue
            groups = [p.get("params") or [] for p in base.get("buffbase_param") or []]
            code = groups[3][0] if len(groups) > 3 and groups[3] else 0
            need = _COUNTER_TYPE_BY_CODE.get(code)
            if need and need not in (counter_types or []):
                continue
            try:
                target = int((groups[2] or [0])[0] or 0) if len(groups) > 2 else 0
            except (TypeError, ValueError):
                target = 0
            for pid in (groups[1] if len(groups) > 1 else []):
                if str(pid) in data.buffs or str(pid) in data.effects:
                    out.append((str(pid), target))
    return out


# ---------------- BFT_MULTIPLE_NUM（order 45：连击数变化）----------------
# 结构：[变化值], [目标技能 id 或 0=全部], [0], [0]
# 锚点（E0 desc）：连击次数+1 [1]；乘胜追击"每次使用后本技能连击数永久+1" [1],[7020510]；
#   超导"连击次数-1" [-1]；芳香诱引"获得连击数+2" [1]（层/次口径见 desc）
ORDER_MULTIPLE_NUM = 45


def combo_count_delta(data: EngineData, actor: CombatantState, move=None) -> int:
    """order 45：连击数增减（作用于 combo_count）。"""
    delta = 0
    for b in getattr(actor, "active_buffs", []):
        bdef = data.buffs.get(b.buff_id)
        if not bdef:
            continue
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if not base or base.get("buffbase_order") != ORDER_MULTIPLE_NUM:
                continue
            grp = [(bp.get("params") or [None])[0]
                   for bp in base.get("buffbase_param") or []]
            if not grp or not isinstance(grp[0], int):
                continue
            tgt = grp[1] if len(grp) > 1 else 0
            if move is not None and tgt not in (0, None) and str(tgt) != move.skill_id:
                continue
            delta += grp[0]
    return delta


# ---------------- BFT_INC_DAM_BY_SKILL（order 23：威力增减）----------------
# 结构：[0],[0],[0],[0],[类型],[数值]
#   类型 1 = 万分比（10000 = +100%），类型 2 = 平加（+70 / -60）
# 锚点（E0 desc）：伺机而动"技能威力+70" → [2],[70]；
#   伤害增加"技能伤害威力+100%" → [1],[10000]；伤害降低"威力-60" → [2],[-60]
ORDER_INC_DAM_BY_SKILL = 23


def power_bonus(data: EngineData, actor: CombatantState) -> tuple[float, int]:
    """order 23：返回 (百分比加成, 平加值)。"""
    pct = 0.0
    flat = 0
    for b in getattr(actor, "active_buffs", []):
        bdef = data.buffs.get(b.buff_id)
        if not bdef:
            continue
        stacks = max(1, b.stacks)
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if not base or base.get("buffbase_order") != ORDER_INC_DAM_BY_SKILL:
                continue
            grp = [(bp.get("params") or [None])[0]
                   for bp in base.get("buffbase_param") or []]
            if len(grp) < 6 or not isinstance(grp[5], int):
                continue
            if grp[4] == 1:
                pct += grp[5] / 10000.0 * stacks
            elif grp[4] == 2:
                flat += grp[5] * stacks
    return pct, flat


# ---------------- 巧变 buff（order 146）----------------
# 结构：[pool_id],[kind_code],[0],[3,20],[能耗变化 -1]
# 锚点（E0）：
#   魔术帽 200272：“场上双方携带的技能获得巧变：同系别技能”
#     → order92 光环 → order64 2064114x.. → order146 21460020..190（元素池 2..19）
#   寒潮 7090440 / 同频 7021220 / 守护咒 7100320 等直接携带 order146 buff。
# kind_code：0=任意 1=攻击 2=状态 3=防御（由 qiaobian.yaml desc 对位）。
ORDER_QIAOBIAN = 146
_QIAOBIAN_ELEMENT_POOL = {
    2: 2, 3: 3, 4: 4, 5: 5, 6: 6, 7: 8, 8: 9, 9: 10,
    10: 11, 11: 12, 12: 13, 13: 14, 14: 15, 15: 16, 16: 17,
    17: 18, 18: 19, 19: 20,
}


def _qiaobian_kind_ok(move, kind_code: int) -> bool:
    if kind_code == 1:
        return bool(getattr(move, "is_attack", lambda: False)())
    if kind_code == 2:
        return getattr(move, "category", None) == "status"
    if kind_code == 3:
        return getattr(move, "category", None) == "defense"
    return True


def _qiaobian_special_pools(data: EngineData) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    for spec in (data.qiaobian or {}).values():
        pid = int(spec.get("pool_id") or 0)
        if pid and pid not in _QIAOBIAN_ELEMENT_POOL:
            out.setdefault(pid, list(spec.get("pool") or []))
    return out


def qiaobian_order146_spec(data: EngineData, actor: CombatantState,
                           move) -> dict | None:
    """从持有者 order146 buff 推导巧变池；无匹配返回 None。"""
    special = _qiaobian_special_pools(data)
    for b in getattr(actor, "active_buffs", []) or []:
        bdef = data.buffs.get(b.buff_id)
        if not bdef:
            continue
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if not base or int(base.get("buffbase_order") or 0) != ORDER_QIAOBIAN:
                continue
            groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
            if not groups:
                continue
            try:
                pool_id = int((groups[0] or [0])[0] or 0)
                kind = int((groups[1] or [0])[0] or 0) if len(groups) > 1 else 0
                delta = int((groups[4] or [-1])[0] or 0) if len(groups) > 4 else -1
            except (TypeError, ValueError, IndexError):
                continue
            if not pool_id:
                continue
            if pool_id in _QIAOBIAN_ELEMENT_POOL:
                code = _QIAOBIAN_ELEMENT_POOL[pool_id]
                element = next((z for z, c in data.element_zh2code.items() if c == code), None)
                if not element or getattr(move, "element", None) != element:
                    continue
                if not _qiaobian_kind_ok(move, kind):
                    continue
                pool = [sid for sid, mv in data.moves.items()
                        if sid != getattr(move, "skill_id", None)
                        and getattr(mv, "element", None) == element
                        and _qiaobian_kind_ok(mv, kind)]
                if pool:
                    return {"pool": sorted(pool), "clause": f"{element}系巧变",
                            "pool_id": pool_id, "kind_code": kind,
                            "energy_delta": delta, "buff_id": b.buff_id}
            else:
                if pool_id == 25:
                    # 齐鸣 280034（E0 desc）：己方虫系技能巧变：虫鸣 → 唯一官方技能 7130160；
                    # 触发条件是「虫系技能」，不要求当前技能就是虫鸣。
                    if getattr(move, "element", None) != "虫":
                        continue
                    chirp = data.moves_by_name.get("虫鸣")
                    ids = [chirp.skill_id] if chirp is not None else []
                else:
                    ids = special.get(pool_id) or []
                    if not ids or getattr(move, "skill_id", None) not in set(ids):
                        continue
                pool = [sid for sid in ids
                        if sid != getattr(move, "skill_id", None)
                        and sid in data.moves
                        and _qiaobian_kind_ok(data.moves[sid], kind)]
                if pool:
                    return {"pool": sorted(pool), "clause": f"pool{pool_id}",
                            "pool_id": pool_id, "kind_code": kind,
                            "energy_delta": delta, "buff_id": b.buff_id}
    return None


# ---------------- 在场光环族（order 92）----------------
# 结构：[buff id], [作用方 1=己方 / 2=敌方]
# 锚点（E0 desc）：冰封 2092002 [20320241],[2]「在场时，敌方全技能能耗+1」
ORDER_AURA = 92


def aura_buff_ids(data: EngineData, actor: CombatantState) -> list[tuple[str, int]]:
    """返回持有者的在场光环 [(buff_id, 作用方)]。

    来源两路：已挂载 buff + **特性静态 ref**（冰封等特性 buff 不会实例化，
    只看 active_buffs 会让光环永远不生效）。
    """
    out: list[tuple[str, int]] = []
    seen: set[str] = set()

    def scan(bdef) -> None:
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if not base or base.get("buffbase_order") != ORDER_AURA:
                continue
            grp = [(bp.get("params") or [None])[0]
                   for bp in base.get("buffbase_param") or []]
            if len(grp) >= 2 and grp[0] is not None:
                key = str(grp[0])
                if key not in seen:
                    seen.add(key)
                    out.append((key, int(grp[1] or 2)))
            break

    for b in getattr(actor, "active_buffs", []):
        bdef = data.buffs.get(b.buff_id)
        if bdef:
            scan(bdef)
    fid = getattr(actor, "ability_id", None)
    if not fid:
        row = (data.petbase or {}).get(str(getattr(actor, "species_id", ""))) or {}
        fid = row.get("pet_feature")
    feat = data.features.get(str(fid)) if fid else None
    for ref in (feat.effects if feat else []) or []:
        bdef = data.buffs.get(str(ref.get("effect_id")))
        if bdef:
            scan(bdef)
    return out


# ---------------- 离场继承族（order 10）----------------
# 结构：[0], [payload buff/effect ids], [模式 1=改为状态 / 3=施加], [0], [范围], [0]
# 锚点（E0 desc）：木桶戏法「离场后更换入场的精灵以木桶状态登场」[20990010,20230560],[1]；
#   普1「下个入场的精灵回复20%生命」[1005020],[3]；
#   茶多酚「换入者回复20%生命且免疫寄生」[1005020,20030041],[3]
ORDER_RELAY = 10


def relay_payload(data: EngineData, actor: CombatantState) -> list[str]:
    """返回离场时应转交给入场者的 buff/effect id 列表。"""
    out: list[str] = []
    for b in getattr(actor, "active_buffs", []):
        bdef = data.buffs.get(b.buff_id)
        if not bdef:
            continue
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if not base or base.get("buffbase_order") != ORDER_RELAY:
                continue
            params = base.get("buffbase_param") or []
            payload = ((params[1].get("params") if len(params) > 1 else []) or [])
            for pid in payload:
                ps = str(pid)
                if ps in data.effects:
                    eff = data.effects.get(ps) or {}
                    # order 44 交换血量/增减益：需「自己 ↔ 入场者」语义，
                    # 由 turn_switch 的 200142 瞳中倒影专门分支处理，不走
                    # 「入场者 ↔ 敌方」的通用 relay
                    if int(eff.get("effect_order") or 0) == 44:
                        continue
                # 200304 迎宾的萌化由 turn_switch._apply_welcome_gesture 专门结算
                # （任意离场都触发 + 走 resolver 的萌化上限/退化逻辑）
                if ps == "21020040":
                    continue
                if ps in data.buffs or ps in data.effects:
                    out.append(ps)
            break
    return out


# ---------------- BFT_BAN（order 4：禁止换人）----------------
# 结构：[禁止类型]；1 = 无法被更换下场
# 锚点（E0 desc）：药炉"无法更换" [1]；磐石"不能被换下" [1]；眩晕 [31]（其他类型）
ORDER_BAN = 4


def ban_locks_switch(data: EngineData, actor: CombatantState) -> bool:
    """order 4 param[0]=1：禁止换人（通用化 switch_lock 之外的数据驱动路径）。"""
    for b in getattr(actor, "active_buffs", []):
        bdef = data.buffs.get(b.buff_id)
        if not bdef:
            continue
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if not base or base.get("buffbase_order") != ORDER_BAN:
                continue
            grp = [(bp.get("params") or [None])[0]
                   for bp in base.get("buffbase_param") or []]
            if grp and grp[0] == 1:
                return True
    return False


# ---------------- 血脉索引族（order 89 模式 1）----------------
# 结构：[模式 1=按血脉], [血脉1 buff], [血脉2 buff], …, [血脉19 buff], [0]…
# 锚点（E0 desc）：稀兽花宝"根据自己的血脉，入场时获得不同效果"（19 个 buff）；
#   月光审判"若敌方血脉是首领血脉，威力+100%" → buff 在索引 19 = 首领血脉
#   （与 PET_BLOOD_CONF 19=首领血脉 完全一致）
ORDER_BLOOD_INDEX = 89
BLOOD_MODE_INDEX = 1


def blood_index_buffs(data: EngineData, actor: CombatantState) -> list[str]:
    """order 89 模式 1：按 actor.blood_id 取对应 buff（血脉编号=参数索引）。"""
    blood = getattr(actor, "blood_id", None)
    if not blood:
        return []
    try:
        blood = int(blood)
    except (TypeError, ValueError):
        return []
    out: list[str] = []
    for b in getattr(actor, "active_buffs", []):
        bdef = data.buffs.get(b.buff_id)
        if not bdef:
            continue
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if not base or base.get("buffbase_order") != ORDER_BLOOD_INDEX:
                continue
            grp = [(bp.get("params") or [None])[0]
                   for bp in base.get("buffbase_param") or []]
            if not grp or grp[0] != BLOOD_MODE_INDEX or blood >= len(grp):
                continue
            bid = grp[int(blood)]
            if bid and str(bid) in data.buffs:
                out.append(str(bid))
    return out


# ---------------- 批量落地族（自动识别 + desc 全族一致确认）----------------
# order 142：单参数 [buff ids] → 技能使用时施加给自己
#   desc 全族一致："自己获得萌化：xxx"（超级糖果/示弱/赤子之心/甜心续航/撒娇）
ORDER_SELF_PAYLOAD = 142

# order 117：[技能位次 1-4], [buff ids × 位次] → 本技能位于第 N 位时施加
#   desc 全族一致："本技能位于 N 号位时威力+X"；参数自证：buff 重复次数 = 位次
#   （机械1"威力增加 10*X，X 为技能位置" → [1]×1 / [2]×2 / [3]×3 / [4]×4）
ORDER_SLOT_POSITION = 117

# order 107：[buff ids], [条件码 1/2] → 敌方本回合更换过精灵时施加
#   desc 全族一致："若敌方本回合更换精灵，…"（当头棒喝/埋伏/嘲弄/提气/灵光/针刺射击）
ORDER_ENEMY_SWITCHED = 107

# order 27：[buff/effect ids], [0], [条件 0=未受伤 / 1=受伤] → 回合结束按条件施加
#   desc：顺势"回合结束没有受到伤害，获得2能量" [1019026],[0],[0]；
#         刺激愈合"若受到伤害，回合结束恢复10%生命" [1005010],[0],[1]
ORDER_TURN_END_COND = 27


def _payload_of(base: dict) -> list[str]:
    """取该 base 参数里所有 buff/effect 引用（按出现顺序，保留重复）。"""
    out: list[str] = []
    for bp in base.get("buffbase_param") or []:
        for v in bp.get("params") or []:
            s = str(v)
            if s in _DATA_REFS[0] or s in _DATA_REFS[1]:
                out.append(s)
    return out


_DATA_REFS: tuple[dict, dict] = ({}, {})   # 由 _init_refs 填充


def _init_refs(data: EngineData) -> None:
    global _DATA_REFS
    if _DATA_REFS[0] is not data:
        _DATA_REFS = (data.buffs, data.effects)


def _bases_of(data: EngineData, actor: CombatantState, order: int):
    """该精灵身上所有 order 族的 buff base。

    来源 = 已挂载的 active_buffs + **特性行的静态 buff 引用**。
    后者必要：cast_moment=11 的特性 buff 不会在开场挂载（引擎只挂即时型），
    只看 active_buffs 会让「莫比乌斯」这类回合末规则永远查不到。
    两者按 base id 去重，避免同一条规则被算两次。
    """
    seen: set[str] = set()
    for b in getattr(actor, "active_buffs", []):
        bdef = data.buffs.get(b.buff_id)
        if not bdef:
            continue
        for base_id in bdef.get("buff_base_ids") or []:
            key = str(base_id)
            if key in seen:
                continue
            seen.add(key)
            base = data.buff_bases.get(key)
            if base and base.get("buffbase_order") == order:
                yield base
    # 特性行静态引用（未实例化也要读，规则本身就是数据）
    fid = getattr(actor, "ability_id", None)
    if not fid:
        row = data.petbase.get(str(getattr(actor, "species_id", ""))) or {}
        fid = row.get("pet_feature") or None
    feat = data.features.get(str(fid)) if fid else None
    removed = getattr(actor, "ability_state", {}).get("removed_buffs") or set()
    for ref in (feat.effects if feat else []) or []:
        _ref_id = str(ref.get("effect_id"))
        if _ref_id in removed:
            continue
        bdef = data.buffs.get(_ref_id)
        if not bdef:
            continue
        for base_id in bdef.get("buff_base_ids") or []:
            key = str(base_id)
            if key in seen:
                continue
            seen.add(key)
            base = data.buff_bases.get(key)
            if base and base.get("buffbase_order") == order:
                yield base


def self_payloads(data: EngineData, actor: CombatantState) -> list[str]:
    """order 142：技能使用时施加给自己的 payload。"""
    _init_refs(data)
    out: list[str] = []
    for base in _bases_of(data, actor, ORDER_SELF_PAYLOAD):
        out.extend(_payload_of(base))
    return out


def slot_position_payloads(data: EngineData, actor: CombatantState,
                           slot_no: int, move=None) -> list[str]:
    """order 117：本技能位于第 slot_no 位（1-based）时的 payload。

    参数自证：buff 重复次数 = 位次（机械1"威力增加 10*X"）。
    技能行自带的 117 ref（钢铁洪流/机械1）也在这里读（不必先挂成 buff）。
    """
    _init_refs(data)
    bases = list(_bases_of(data, actor, ORDER_SLOT_POSITION))
    # 去重：技能行的 117 ref 挂上 buff 后，_bases_of 已能读到同一 base，
    # 不能再从 move.effects 重复追加（否则 21170010 被算两次：9 层变 18 层）。
    seen = {str(b.get("id")) for b in bases
            if isinstance(b, dict) and b.get("id") is not None}
    for ref in getattr(move, "effects", []) or []:
        bdef = data.buffs.get(str(ref.get("effect_id")))
        if not bdef:
            continue
        for x in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(x))
            if (base and base.get("buffbase_order") == ORDER_SLOT_POSITION
                    and str(base.get("id")) not in seen):
                bases.append(base)
                seen.add(str(base.get("id")))
    out: list[str] = []
    for base in bases:
        grp = [(bp.get("params") or [None])[0]
               for bp in base.get("buffbase_param") or []]
        if not grp or grp[0] != slot_no:
            continue
        out.extend(_payload_of(base))
    return out


def order117_power_add(data: EngineData, actor: CombatantState,
                       slot_no: int, move=None) -> tuple[int, int]:
    """order 117 位次威力：(平加, 万分比)。payload 都是 order108 属性码 1。"""
    flat = 0
    bp = 0
    for pid in slot_position_payloads(data, actor, slot_no, move):
        bdef = data.buffs.get(str(pid))
        if not bdef:
            continue
        for x in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(x))
            if not base or base.get("buffbase_order") != ORDER_PRIORITY_MOD:
                continue
            groups = [(p.get("params") or []) for p in base.get("buffbase_param") or []]
            if len(groups) < 4:
                continue
            try:
                if int((groups[0] or [0])[0] or 0) != POWER_ATTR_CODE:
                    continue
                mode = int((groups[2] or [1])[0] or 1)
                val = int((groups[3] or [0])[0] or 0)
            except (TypeError, ValueError, IndexError):
                continue
            if mode == 2:
                bp += val
            else:
                flat += val
    return flat, bp


def enemy_switched_payloads(data: EngineData, actor: CombatantState,
                            move=None) -> list[str]:
    """order 107：敌方本回合更换过精灵时的 payload（desc 全族一致）。

    规则可能写在技能行（当头棒喝 cm=6，不会挂成 buff）→ 也要读本技能 refs。
    """
    _init_refs(data)
    out: list[str] = []
    for base in _bases_of(data, actor, ORDER_ENEMY_SWITCHED):
        out.extend(_payload_of(base))
    for ref in getattr(move, "effects", []) or []:
        bdef = data.buffs.get(str(ref.get("effect_id")))
        if not bdef:
            continue
        for x in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(x))
            if base and base.get("buffbase_order") == ORDER_ENEMY_SWITCHED:
                out.extend(_payload_of(base))
    return out


def turn_end_cond_payloads(data: EngineData, actor: CombatantState,
                           took_damage: bool) -> list[str]:
    """order 27：回合结束按条件施加（param[2]：0=未受伤 / 1=受伤）。"""
    _init_refs(data)
    want = 1 if took_damage else 0
    out: list[str] = []
    for base in _bases_of(data, actor, ORDER_TURN_END_COND):
        grp = [(bp.get("params") or [None])[0]
               for bp in base.get("buffbase_param") or []]
        cond = grp[2] if len(grp) > 2 else 0
        if cond not in (0, 1) or cond != want:
            continue
        out.extend(_payload_of(base))
    return out


# ---------------- 子模式族（同一 order 下按参数值区分）----------------
# order 49 子模式 A：param[1] == 1 → 给敌方施加印记 payload
#   desc：棘刺"敌方获得1层棘刺印记" [1001005],[1],[2049001]
#         降灵"敌方获得1层降灵印记" [1019011],[1],[2049002]
#         （param[2] = 自身 buff id，用于标识印记族；param[0] = 实际 payload）
ORDER_49 = 49
_ORDER_49_MODE_MARK = 1

# order 102 子模式 A：param[0] == 1 → 给敌方施加萌化 payload
#   desc：退化"敌方获得1层萌化" [1],[0],[0],[1],[1]；
#         示弱/赤子之心/甜心护盾/撒娇 [1],[0],[20010791,20xxxx],[1],[1]
ORDER_102 = 102
_ORDER_102_MODE_MOE = 1


def order49_mark_payloads(data: EngineData, actor: CombatantState) -> list[str]:
    """order 49 param[1]=1：给敌方施加的印记 payload（param[0] 位的引用）。"""
    out: list[str] = []
    for base in _bases_of(data, actor, ORDER_49):
        grp = [(bp.get("params") or [None])[0]
               for bp in base.get("buffbase_param") or []]
        if len(grp) < 2 or grp[1] != _ORDER_49_MODE_MARK:
            continue
        v = grp[0]
        s = str(v)
        if s in data.buffs or s in data.effects:
            out.append(s)
    return out


def order102_moe_payloads(data: EngineData, actor: CombatantState) -> list[str]:
    """order 102 param[0]=1：给敌方施加的萌化族 payload（param[2] 位的引用）。"""
    out: list[str] = []
    for base in _bases_of(data, actor, ORDER_102):
        grp = [(bp.get("params") or [None])[0]
               for bp in base.get("buffbase_param") or []]
        if len(grp) < 3 or grp[0] != _ORDER_102_MODE_MOE:
            continue
        for bp in base.get("buffbase_param") or []:
            pass
        # param[2] 是列表（可能多个 buff）
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        for v in (groups[2] if len(groups) > 2 else []):
            s = str(v)
            if s in data.buffs or s in data.effects:
                out.append(s)
    return out


# ---------------- 迸发族（order 93）：[系别码],[0],[0],[技能id],[类型],[数值] ----------------
# 类型 1=威力平加 / 2=能耗 / 4=引用 buff / 5=特殊
# 锚点（E0 desc）：生物电"携带的电系技能获得迸发：能耗-2" [11],...,[2],[-2]；
#   电弧"迸发：本次技能威力+40" [0],...,[7110180],[1],[40]；
#   超导"本技能能耗-2" [7110200],[2],[-2]；引雷"威力+20" [7110210],[1],[20]
ORDER_BURST = 93
_BURST_POWER, _BURST_COST = 1, 2


def _burst_groups(data: EngineData, actor: CombatantState, move):
    for base in _bases_of(data, actor, ORDER_BURST):
        grp = [(bp.get("params") or [None])[0]
               for bp in base.get("buffbase_param") or []]
        if len(grp) < 6:
            continue
        elem, skill_id = grp[0], grp[3]
        if elem not in (0, None):
            if data.element_zh2code.get(move.element or "") != elem:
                continue
        # 7001200 是官方 dummy 技能（名「护主犬专用」/desc 空，不在任何技能池），
        # order93 的 feature 行进（专注力/全神贯注）用它占位表示不限技能。
        if (skill_id not in (0, None) and str(skill_id) != "7001200"
                and str(skill_id) != move.skill_id):
            continue
        yield grp


def _burst_rows(data: EngineData, actor: CombatantState, move):
    for grp in _burst_groups(data, actor, move):
        yield grp[4], grp[5]


def burst_power_add(data: EngineData, actor: CombatantState, move) -> int:
    """order 93 类型 1：迸发威力平加（"本次技能威力+40"）。

    迸发只在「入场后首次行动」生效（desc E0）；剩余次数由 burst_left 控制
    （order 101 连续负荷可 +1 次）。
    """
    if burst_left(actor) <= 0:
        return 0
    return sum(int(v) for k, v in _burst_rows(data, actor, move)
               if k == _BURST_POWER and isinstance(v, int))


def burst_cost_add(data: EngineData, actor: CombatantState, move) -> int:
    """order 93 类型 2：迸发能耗变化（"能耗-2"）；同样受 burst_left 门控。"""
    if burst_left(actor) <= 0:
        return 0
    return sum(int(v) for k, v in _burst_rows(data, actor, move)
               if k == _BURST_COST and isinstance(v, int))


def _burst_payload_use_count(data: EngineData, payload: int) -> int:
    """order93 类型4 的 payload：若为 order108 属性码5（使用次数），返回加值。

    双联脉冲 7110350 → 20930100(base 2093010 [7110350],[4],[21080090]) →
    21080090(base 2108009 order108 [5],[1],[1],[1]) = 本技能使用次数+1。
    """
    bdef = data.buffs.get(str(payload))
    if not bdef:
        return 0
    total = 0
    for base_id in bdef.get("buff_base_ids") or []:
        base = data.buff_bases.get(str(base_id))
        if not base or int(base.get("buffbase_order") or 0) != ORDER_PRIORITY_MOD:
            continue
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 4:
            continue
        try:
            attr = int((groups[0] or [0])[0] or 0)
            mode = int((groups[2] or [1])[0] or 1)
            val = int((groups[3] or [0])[0] or 0)
        except (TypeError, ValueError, IndexError):
            continue
        if attr == 5 and mode == 1:
            total += val
    return total


def burst_use_count_add(data: EngineData, actor: CombatantState, move) -> int:
    """order 93 类型 4：迸发使本技能使用次数额外增加（E0 双联脉冲）。"""
    if burst_left(actor) <= 0:
        return 0
    total = 0
    for kind, val in _burst_rows(data, actor, move):
        if kind == 4 and isinstance(val, int) and val:
            total += _burst_payload_use_count(data, val)
    return total


def _burst_target_code(grp: list) -> int:
    return grp[8] if len(grp) > 8 and isinstance(grp[8], int) else 0


def burst_payload_buffs(data: EngineData, actor: CombatantState,
                        move) -> list[tuple[str, int]]:
    """order 93 类型 4：迸发施加的非使用次数 buff payload。

    E0 锚点：超负荷 200278/288177「攻击技能获得迸发：敌方获得全技能能耗+1」
    → 2093014(base 2093014 kind4 payload 20320240,[target=3])。
    """
    if burst_left(actor) <= 0:
        return []
    out: list[tuple[str, int]] = []
    for grp in _burst_groups(data, actor, move):
        if grp[4] != 4 or not isinstance(grp[5], int) or not grp[5]:
            continue
        pid = str(grp[5])
        if pid not in data.buffs:
            continue
        if _burst_payload_use_count(data, grp[5]):
            continue                    # 使用次数+1 由 burst_use_count_add 处理
        target_code = _burst_target_code(grp)
        if target_code == 3 and not move.is_attack():
            continue                    # 超负荷仅攻击技能
        out.append((pid, target_code))
    return out


def burst_payload_effects(data: EngineData, actor: CombatantState,
                          move) -> list[tuple[str, int]]:
    """order 93 类型 4 的 effect payload（grp[9]）：净化/衰减类即时效果。

    E0 锚点：
      专注力 200149 → 2093012 → 1004021（清除 20010014，目标自身）
      全神贯注 280014 → 2093013 → 1004084（20010015 减 2 层）
    """
    if burst_left(actor) <= 0:
        return []
    out: list[tuple[str, int]] = []
    for grp in _burst_groups(data, actor, move):
        if grp[4] != 4 or len(grp) < 10 or not isinstance(grp[9], int) or not grp[9]:
            continue
        eid = str(grp[9])
        if eid not in data.effects:
            continue
        target_code = _burst_target_code(grp)
        if target_code == 3 and not move.is_attack():
            continue
        out.append((eid, target_code))
    return out


# ---------------- 监视 buff 触发族（order 63 静态判定）----------------
# 结构：[0],[0],[0],[监视 buff 列表],[payload 列表],[模式]
# 锚点（E0 desc）：冰钻 [20580010],[20580010]（目标有冻结→施加冻结 buff）；
#   心灵洞悉"敌方获得星陨，层数等于敌方印记层数" [印记ids],[星陨]。
# order68 是事件触发族（获得/进入时计数），由 order68_notify 处理，不能再走
# 这里的静态「目标身上已有 buff」路径，否则会把计数 buff 误加到敌方。
ORDER_WATCHED = (63,)


def _order63_direct_bases(data: EngineData, move) -> list[dict]:
    """技能反射出的 order63 buff base（带条件判定，不先挂载成状态）。"""
    out: list[dict] = []
    for ref in getattr(move, "effects", None) or []:
        bdef = data.buffs.get(str(ref.get("effect_id") or ""))
        if not bdef:
            continue
        for bid in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(bid))
            if base and int(base.get("buffbase_order") or 0) in ORDER_WATCHED:
                out.append(base)
    return out


def order63_skill_handled(data: EngineData, buff_id: str) -> bool:
    """直接技能行 order63 是否已由组合/星陨专用路径消费（用于抑制 deferred）。"""
    bdef = data.buffs.get(str(buff_id))
    if not bdef:
        return False
    for bid in bdef.get("buff_base_ids") or []:
        base = data.buff_bases.get(str(bid))
        if not base or int(base.get("buffbase_order") or 0) not in ORDER_WATCHED:
            continue
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 5:
            continue
        for pid in groups[4]:
            pdef = data.buffs.get(str(pid))
            if not pdef:
                continue
            for pbase_id in pdef.get("buff_base_ids") or []:
                pbase = data.buff_bases.get(str(pbase_id))
                if not pbase:
                    continue
                if int(pbase.get("buffbase_order") or 0) in (45, 94):
                    return True
    return False


def _order45_payload_value(data: EngineData, buff_id: str) -> int:
    """order45 payload（连击 buff）的加值；非 order45 返回 0。"""
    bdef = data.buffs.get(str(buff_id))
    if not bdef:
        return 0
    val = 0
    for bid in bdef.get("buff_base_ids") or []:
        base = data.buff_bases.get(str(bid))
        if not base or int(base.get("buffbase_order") or 0) != 45:
            continue
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if groups:
            try:
                val += int((groups[0] or [0])[0] or 0)
            except (TypeError, ValueError, IndexError):
                pass
    return val


def _order63_condition_met(data: EngineData, actor: CombatantState,
                           enemy: CombatantState, groups: list) -> int:
    """order63 条件：watch 列表命中敌方目标 buff → 返回总层数。

    若 watch 为空，按耍赖 2063023 的形态 ``group[1]=2`` 判「自己有减益」。
    未识别形态返回 0，不猜。
    """
    watch = [str(v) for v in (groups[3] if len(groups) > 3 else [])
             if str(v) in data.buffs]
    if watch:
        return sum(int(getattr(b, "stacks", 1) or 1)
                   for b in getattr(enemy, "active_buffs", []) or []
                   if b.buff_id in watch)
    try:
        mode = int((groups[1] or [0])[0] or 0) if len(groups) > 1 else 0
    except (TypeError, ValueError, IndexError):
        mode = 0
    if mode == 2:
        return 1 if any(str(getattr(b, "polarity", "")) == "negative"
                        for b in getattr(actor, "active_buffs", []) or []) else 0
    return 0


def order63_combo_bonus(data: EngineData, actor: CombatantState,
                        enemy: CombatantState, move) -> int:
    """技能自带 order63 条件满足时给本次技能加连击数（E0 desc）。

    锚点：过敏原 7120280（敌方中毒→连击+2）、耍赖 7160390（自己有减益→+1）。
    """
    total = 0
    for base in _order63_direct_bases(data, move):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 5:
            continue
        payloads = [str(v) for v in groups[4] if str(v) in data.buffs]
        bonus = sum(_order45_payload_value(data, pid) for pid in payloads)
        if bonus <= 0:
            continue
        if _order63_condition_met(data, actor, enemy, groups) > 0:
            total += bonus
    return total


def order63_skill_payloads(data: EngineData, actor: CombatantState,
                           enemy: CombatantState, move) -> list[tuple[str, int]]:
    """技能自带 order63 的状态型 payload（E0 心灵洞悉：层数=敌方印记层数）。

    组合型 payload（order45）由 order63_combo_bonus 在伤害前消费，这里跳过；
    星陨类 order94 payload 按目标 watch 总层数施加，其余 buff 默认 1 层。
    """
    out: list[tuple[str, int]] = []
    for base in _order63_direct_bases(data, move):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 5:
            continue
        payloads = [str(v) for v in groups[4] if str(v) in data.buffs]
        if not payloads:
            continue
        if any(_order45_payload_value(data, pid) > 0 for pid in payloads):
            continue
        count = _order63_condition_met(data, actor, enemy, groups)
        if count <= 0:
            continue
        for pid in payloads:
            bdef = data.buffs[pid]
            is_star = any(
                int((data.buff_bases.get(str(x)) or {}).get("buffbase_order") or 0) == 94
                for x in bdef.get("buff_base_ids") or [])
            out.append((pid, count if is_star else 1))
    return out


def order40_team_combo_handled(data: EngineData, buff_id: str) -> bool:
    """直接技能行的 order40 target=3 双方计数连击载体（月光合奏）。"""
    bdef = data.buffs.get(str(buff_id))
    if not bdef:
        return False
    for bid in bdef.get("buff_base_ids") or []:
        base = data.buff_bases.get(str(bid))
        if not base or int(base.get("buffbase_order") or 0) != ORDER_CHECK_BUFF_LAYER:
            continue
        groups = [(p.get("params") or []) for p in base.get("buffbase_param") or []]
        if len(groups) < 5:
            continue
        try:
            target = int((groups[4] or [0])[0] or 0)
        except (TypeError, ValueError, IndexError):
            continue
        if target == 3:
            return True
    return False


def order40_team_combo_bonus(data: EngineData, state, move) -> int:
    """order40 target=3：双方队伍所有精灵每有 1 层 watch buff → 本次连击 +N。

    E0 锚点：月光合奏 7160280「双方携带的所有精灵每有1层萌化，本次技能连击数+1」
    → buff 20400390 base 2040039 `[21020040],[5,1],[21080150],[1],[3],[0]`。
    """
    total = 0
    for ref in getattr(move, "effects", None) or []:
        bdef = data.buffs.get(str(ref.get("effect_id") or ""))
        if not bdef:
            continue
        for bid in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(bid))
            if not base or int(base.get("buffbase_order") or 0) != ORDER_CHECK_BUFF_LAYER:
                continue
            groups = [(p.get("params") or []) for p in base.get("buffbase_param") or []]
            if len(groups) < 5:
                continue
            try:
                target = int((groups[4] or [0])[0] or 0)
            except (TypeError, ValueError, IndexError):
                continue
            if target != 3:
                continue
            watch = [str(v) for v in groups[0] if str(v) in data.buffs]
            payloads = [str(v) for v in groups[2] if str(v) in data.buffs]
            bonus = sum(_combo_payload_value(data, [pid]) for pid in payloads)
            if not watch or bonus <= 0:
                continue
            stacks = 0
            for side in (getattr(state, "sides", {}) or {}).values():
                for pet in getattr(side, "team", []) or []:
                    stacks += sum(int(getattr(b, "stacks", 1) or 1)
                                  for b in getattr(pet, "active_buffs", []) or []
                                  if b.buff_id in watch)
            if stacks > 0:
                total += stacks * bonus
    return total


# ---------------- 条件连击变体（effect order 59 / 1059xxx）----------------
# 结构：[条件码 0=先手 / -1=后手],[变体技能 id]
# 锚点（E0 desc）：
#   疾风刺 7150090「若先于敌方攻击，改为3连击」→ 1059003 [[0],[7150091]]
#   反击拳 7140100「若后手攻击，改为3连击」     → 1059004 [[-1],[7140101]]
ORDER_CONDITIONAL_VARIANT = 59


def order59_is_handled(data: EngineData, effect_id: str) -> bool:
    """该 1059xxx 是否为已实现的先手/后手连击变体。"""
    eff = data.effects.get(str(effect_id))
    if not eff or int(eff.get("effect_order") or 0) != ORDER_CONDITIONAL_VARIANT:
        return False
    groups = [p.get("params") or [] for p in (eff.get("effect_param") or [])]
    if len(groups) < 2:
        return False
    try:
        cond = int((groups[0] or [0])[0] or 0)
        variant = str((groups[1] or [""])[0] or "")
    except (TypeError, ValueError, IndexError):
        return False
    return cond in (0, -1) and variant in data.moves


def order59_variant(data: EngineData, move, is_first: bool | None) -> str | None:
    """本次行动满足先手/后手条件时，返回应替换连击数的变体技能 id。"""
    if is_first is None:
        return None
    for ref in getattr(move, "effects", None) or []:
        eid = str(ref.get("effect_id") or "")
        if not order59_is_handled(data, eid):
            continue
        groups = [p.get("params") or []
                  for p in (data.effects[eid].get("effect_param") or [])]
        cond = int((groups[0] or [0])[0] or 0)
        if (cond == 0 and is_first) or (cond == -1 and not is_first):
            return str((groups[1] or [""])[0] or "") or None
    return None


def watched_payloads(data: EngineData, actor: CombatantState,
                     target: CombatantState) -> list[str]:
    """目标身上持有监视 buff 时，返回要施加的 payload。"""
    out: list[str] = []
    for order in ORDER_WATCHED:
        for base in _bases_of(data, actor, order):
            groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
            if len(groups) < 5:
                continue
            watch = [str(v) for v in groups[3] if str(v) in data.buffs]
            payload = [str(v) for v in groups[4]
                       if str(v) in data.buffs or str(v) in data.effects]
            if not watch or not payload:
                continue
            if not any(w.buff_id in watch for w in getattr(target, "active_buffs", [])):
                continue
            out.extend(payload)
    return out


# ---------------- order 68 技能 carrier 事件监听 ----------------
# 真实技能（非特性行）在 skill_result.cast_moment=24 携带 order68 buff：
#   冷冻 7090500 → 20680190 监视 20580010(冻结)，payload 20680200 计数（上限2）
#   恋恋不舍 7160440 → 20680240 监视减益列表，payload 20680220 计数（上限3）
#   灵扰 7170380 → 20680180 监视偷能 effect 1018xxx，payload 20642070 等
#   投毒 7120310 → 23120311 监视 20070010(中毒)，payload 23120312
# 参数位：[0],[0],[0],[watch],[payload],[mode 0/1=自己 2=敌方],[概率],[flag],[0]
# 只处理 mode 0/1（payload 给自己）的真实技能 carrier；特性同族已有专项实现。
ORDER_MOVE_TRIGGER = 68
CHARGE_WATCH_IDS = frozenset({"20880010", "20880020", "20880030"})


def order68_move_carriers(data: EngineData) -> set[str]:
    """被真实技能行（非 data.features）引用的 order68 carrier buff id 集合。"""
    cached = getattr(data, "_order68_move_carriers_cache", None)
    if cached is not None:
        return cached
    out: set[str] = set()
    features = getattr(data, "features", None) or {}
    for mid, move in (getattr(data, "moves", None) or {}).items():
        if str(mid) in features:
            continue
        for ref in getattr(move, "effects", None) or []:
            bid = str(ref.get("effect_id") or "")
            bdef = data.buffs.get(bid)
            if not bdef:
                continue
            if any(int((data.buff_bases.get(str(x)) or {}).get("buffbase_order") or 0)
                   == ORDER_MOVE_TRIGGER
                   for x in bdef.get("buff_base_ids") or []):
                out.add(bid)
    setattr(data, "_order68_move_carriers_cache", out)
    return out


def order68_watch_ids(data: EngineData) -> set[str]:
    """所有真实技能 carrier 监视的 buff/effect id 并集（快速过滤）。"""
    cached = getattr(data, "_order68_watch_ids_cache", None)
    if cached is not None:
        return cached
    out: set[str] = set()
    for bid in order68_move_carriers(data):
        bdef = data.buffs.get(bid) or {}
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if not base or int(base.get("buffbase_order") or 0) != ORDER_MOVE_TRIGGER:
                continue
            groups = [(p.get("params") or []) for p in base.get("buffbase_param") or []]
            if len(groups) > 3:
                out.update(str(v) for v in groups[3] if isinstance(v, int))
    setattr(data, "_order68_watch_ids_cache", out)
    return out


def order68_rules(data: EngineData, owner: CombatantState) -> list[dict]:
    """持有者身上可事件触发的 order68 规则。

    - 真实技能 carrier：mode 0/1 → payload 给自己（冷冻/恋恋不舍等）
    - 特性 carrier：仅 mode=2 且概率位=100 → payload 给事件目标（毒牙 200185）
      （洄游/游弋/傲慢/威慑/抓到你了/捉迷藏由各自专项逻辑处理，避免双结算）
    """
    move_carriers = order68_move_carriers(data)
    out: list[dict] = []
    for b in getattr(owner, "active_buffs", []) or []:
        bid = str(b.buff_id)
        bdef = data.buffs.get(bid) or {}
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if not base or int(base.get("buffbase_order") or 0) != ORDER_MOVE_TRIGGER:
                continue
            groups = [(p.get("params") or []) for p in base.get("buffbase_param") or []]
            if len(groups) < 5:
                continue
            watch = [str(v) for v in groups[3] if isinstance(v, int)]
            payloads = [str(v) for v in groups[4]
                        if isinstance(v, int) and str(v) in data.buffs]
            if not watch or not payloads:
                continue
            try:
                mode = int((groups[5] or [0])[0] or 0) if len(groups) > 5 else 0
                prob = int((groups[6] or [100])[0] or 100) if len(groups) > 6 else 100
            except (TypeError, ValueError, IndexError):
                mode, prob = 0, 100
            if bid in move_carriers:
                if mode not in (0, 1, 2):
                    continue
            else:
                if mode != 2 or prob != 100:
                    continue
            out.append({"watch": watch, "payloads": payloads, "mode": mode,
                        "prob": prob, "owner_buff": bid})
    return out


# 兼容旧调用名（测试/外部可能引用）
order68_move_rules = order68_rules


def _safe_active(state, sid: str) -> CombatantState | None:
    """空队伍/无 active 时安全返回 None（测试与异常局面防护）。"""
    if state is None:
        return None
    side = (getattr(state, "sides", None) or {}).get(sid)
    if side is None or not getattr(side, "team", None):
        return None
    try:
        return side.active
    except (IndexError, KeyError):
        return None


def order68_notify(data: EngineData, state, watched_id: str,
                   event_target: CombatantState | None,
                   log=None) -> int:
    """order68 事件通知：技能 carrier 在监视 buff/effect 出现时给自身 payload。"""
    if state is None or event_target is None:
        return 0
    wid = str(watched_id)
    if wid not in order68_watch_ids(data):
        return 0
    from . import buffs as _bm
    fired = 0
    for sid in state.side_ids():
        owner = _safe_active(state, sid)
        if owner is None or not owner.is_alive():
            continue
        for rule in order68_rules(data, owner):
            if wid not in rule["watch"]:
                continue
            if set(rule["watch"]) & CHARGE_WATCH_IDS:
                if event_target is not owner:
                    continue
            else:
                enemy = _safe_active(state, state.opponent_of(sid))
                if event_target is not enemy:
                    continue
            recipient = event_target if rule["mode"] == 2 else owner
            applied = []
            for pid in rule["payloads"]:
                bdef = data.buffs.get(pid)
                if not bdef:
                    continue
                base = data.buff_bases.get(
                    str((bdef.get("buff_base_ids") or [None])[0]))
                inst = _bm.apply_buff(recipient, bdef, base, stacks=1,
                                      source_uid=owner.instance_id)
                if inst is not None:
                    applied.append(pid)
                    fired += 1
            if log is not None:
                log({"kind": "order68_trigger", "side": sid,
                     "owner": owner.instance_id, "watched_id": wid,
                     "event_target": event_target.instance_id,
                     "recipient": recipient.instance_id,
                     "mode": rule["mode"],
                     "payloads": applied, "owner_buff": rule["owner_buff"],
                     "evidence": "E0 order68 事件 carrier"})
    return fired


# ---------------- 投毒 7120310：中毒目标条件威力（E0 desc）----------------
# desc：造成物伤，使敌方获得至少2次中毒后，每次使用本技能攻击中毒目标时威力+25。
# 数据链：7120310 cast_moment=24 → 23120311(order68 监视 20070010 中毒)
#   → payload 23120312（add_max=2 计数）；满 2 层 + 目标带中毒 → 本技能威力 +25。
POISON_SKILL_ID = "7120310"
POISON_COUNTER_BUFF = "23120312"
POISON_BUFF = "20070010"


def poison_skill_power_add(data: EngineData, actor: CombatantState,
                           target: CombatantState | None, move) -> int:
    """投毒 7120310：23120312 满 2 层且目标中毒 → 威力 +25。"""
    if move is None or str(getattr(move, "skill_id", "")) != POISON_SKILL_ID:
        return 0
    if target is None:
        return 0
    stacks = 0
    for b in getattr(actor, "active_buffs", []) or []:
        if str(getattr(b, "buff_id", "")) == POISON_COUNTER_BUFF:
            stacks = int(getattr(b, "stacks", 0) or 0)
            break
    if stacks < 2:
        return 0
    poisoned = any(str(getattr(b, "buff_id", "")) == POISON_BUFF
                   for b in (getattr(target, "active_buffs", []) or []))
    if not poisoned:
        poisoned = int((getattr(target, "statuses", {}) or {}).get("poison", 0) or 0) > 0
    return 25 if poisoned else 0


# ---------------- 入场欠账族（order 100）----------------
# 结构（E0 参数 + desc 逐条锚定）：
#   [系别码 or 0 or 系别码列表], [0], [0], [模式], [payload 效果], [-1], [变体], [额外], [-1]
# 锚点：
#   地脉   [8],[0],[0],[4],[1019003]  desc「入场前己方精灵每放1次地系技能，回复3能量」
#   散热   [4]...                    desc「…每放1次火系技能，回复3能量」
#   结晶水 [9]...                    desc「…每放1次冰系技能，回复3能量」
#   慢热型 [0],[0],[0],[4],[1019005],[-1],[1]  desc「…每成功应对1次，回复5能量」
#          → 变体 param[6]=1 表示按「应对次数」计数，而不是按系别技能数
#   盗魂铃 [21],[0],[0],[2],[1019005] desc「首次入场前敌方每聚能1次，回复5能量」
#          → 模式 param[3]=2 表示按「敌方聚能次数」计数（21 = 全系别占位）
#   盘根木 [3],[0],[0],[4],[1005030]  desc「…每使用1次草系技能，回复30%生命」
#   淬炼火 [4],[0],[0],[4],[20010039] desc「…每使用1次火系技能，获得攻防+10%，速度+10」
#   「初始能量为0 / 初始生命为10%」由同一特性行上的 order 17 载荷给出
#   （20170610 → effect 1063002 params=[0]）：见 entry_zero_energy。
ORDER_ENTRY_DEBT = 100
ORDER_ENTRY_PRELUDE = 17
ENTRY_ZERO_ENERGY_EFFECT = 1063002      # desc 锚定：地脉/结晶水/散热/慢热型/盗魂铃 均写「初始能量为0」

MODE_BY_TEAM_ELEMENT = 4
MODE_BY_ENEMY_GATHER = 2
VARIANT_BY_COUNTER = 1
VARIANT_BY_CHOICE_PAIR = 4      # 猫精灵的礼物：选择技明/暗各 1 次算完整 1 次


def entry_debt_rule(data: EngineData, buff_def: dict) -> dict | None:
    """order 100：返回 {elements, mode, payloads, variant}，非该族返回 None。

    payload 组必须保留完整列表：圣龙的心愿 params[4] 是
    [23000091, 23000091, 23000110, 23000110]（重复项 = 每次 +2 级），
    不能像标量参数那样只取每组首值。
    """
    params: list | None = None
    raw_payloads: list = []
    for base_id in buff_def.get("buff_base_ids") or []:
        base = data.buff_bases.get(str(base_id))
        if not base or int(base.get("buffbase_order") or 0) != ORDER_ENTRY_DEBT:
            continue
        groups = [(p.get("params") or []) for p in base.get("buffbase_param") or []]
        if len(groups) < 5:
            return None
        params = [(g[0] if g else None) for g in groups]
        raw_payloads = list(groups[4])
        break
    if not params:
        return None
    elem = params[0]
    raw_elems = elem if isinstance(elem, list) else [elem]
    elems = [int(e) for e in raw_elems if isinstance(e, int) and e > 0]
    payloads = [str(p) for p in raw_payloads
                if isinstance(p, int) and (str(p) in data.buffs or str(p) in data.effects)]
    if not payloads:
        return None
    return {
        "elements": elems,
        "mode": int(params[3] or 0),
        "payloads": payloads,
        "variant": int(params[6] or 0) if len(params) > 6 else 0,
        # params[5] = 能耗阈值（圣龙的心愿 [0,0,0,4,…,[3],…] → 能耗=3 的技能）；
        # 其他族该位是 -1（地脉等），只有正数才是能耗条件。
        "cost": int(params[5]) if len(params) > 5 and
                isinstance(params[5], int) and int(params[5]) > 0 else 0,
    }


def entry_zero_energy(data: EngineData, refs: list[dict] | None) -> bool:
    """特性行是否附「初始能量为0」（order 17 载荷 → effect 1063002）。"""
    for ref in refs or []:
        bdef = data.buffs.get(str(ref.get("effect_id")))
        if not bdef:
            continue
        params = _base_params(data, bdef, ORDER_ENTRY_PRELUDE)
        if params and str(params[0]) == str(ENTRY_ZERO_ENERGY_EFFECT):
            return True
    return False


def entry_debt_count(data: EngineData, rule: dict, side, enemy_side) -> int:
    """按规则数「入场前发生了多少次」。side=持有者一方，enemy_side=对面。"""
    if rule.get("cost"):
        return int((getattr(side, "skill_cost_uses", {}) or {}).get(rule["cost"], 0))
    # variant=4：选择技「明和暗各1次」完整使用次数（猫精灵的礼物 200307）
    if rule["variant"] == VARIANT_BY_CHOICE_PAIR:
        return int(getattr(side, "choice_complete", 0) or 0)
    if rule["variant"] == VARIANT_BY_COUNTER:
        return int(side.counters)
    if rule["mode"] == MODE_BY_ENEMY_GATHER:
        return int(enemy_side.gathers)
    if rule["mode"] == 3:
        # mode 3（过充电 7110470 / 离岸流 7050550）：元素码 21=聚能次数，
        # 其他元素码 = 己方该系技能使用次数（同 mode4 的 element_uses 口径）。
        total = 0
        code_to_zh = {v: k for k, v in (data.element_zh2code or {}).items()}
        for e in rule.get("elements") or []:
            if int(e) == 21:
                total += int(getattr(side, "gathers", 0) or 0)
            else:
                zh = code_to_zh.get(int(e))
                if zh:
                    total += int((side.element_uses or {}).get(zh, 0))
        return total
    if rule["mode"] == MODE_BY_TEAM_ELEMENT:
        code_to_zh = {v: k for k, v in (data.element_zh2code or {}).items()}
        return sum(side.element_uses.get(code_to_zh.get(c, ""), 0)
                   for c in rule["elements"])
    return 0


# ---------------- BFT_CAST_SKILL_AFTER_ATTACK（order 19，80 行）：受击后 ----------------
# 结构：params[6] = payload 列表（重复 N 次 = N 层）；params[4] = 目标模式：
#   0  = payload 给自己/己方（增益：怒火中烧双攻/嗜痛双攻/坚韧铠甲奉献）
#   -1 = payload 给攻击者（反击：灼烧/冻结/降攻/掉能量/星陨/脱离/刺肤伤害）
#   1/2/3 = 未定位（6 行，跳过并记 unresolved）
# 触发：自己受到攻击伤害后（desc「受到伤害时/每受到1次攻击伤害」E0）。
ORDER_HIT_TRIGGER = 19


def order19_payloads(data: EngineData, owner: CombatantState) -> list[tuple[int, list[str]]]:
    """返回 [(目标模式, payload id 列表)]；payload 重复项保留（=层数）。"""
    out: list[tuple[int, list[str]]] = []
    for b in getattr(owner, "active_buffs", []):
        bdef = data.buffs.get(b.buff_id)
        if not bdef:
            continue
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if not base or base.get("buffbase_order") != ORDER_HIT_TRIGGER:
                continue
            groups = [p.get("params") or [] for p in base.get("buffbase_param") or []]
            if len(groups) < 7:
                continue
            mode = groups[4][0] if groups[4] else 0
            if mode not in (0, -1):
                continue
            payloads = [str(x) for x in groups[6]
                        if str(x) in data.buffs or str(x) in data.effects]
            if payloads:
                out.append((int(mode), payloads))
    return out


# ---------------- 事件时点族（order 73）----------------
# 结构：[payload 效果/buff 列表],[次数],[时点集合]
# 锚点（desc 逐条，E0）：
#   快充   [1019044],[1],[0,1]  「离场时回复10能量」（1019044 effect_order 19 params=[10]）
#   感电   [20640560],[0],[0,1] 「每离场1次，本技能使用次数永久+1」
#   电容循环 [20640570],[0],[0,1]「每离场一次，本技能能耗-2，天气改为雷暴」
#   重启   [23300452],[1],[0,1] 「本回合和下个回合结束时，自己返场」
#   不朽   [21130010],[0],[2]  「力竭4回合后复活」
#   虚假宝箱 [2001001x…],[2],[2]「自己力竭时，敌方获得攻防+20%」
# 时点码：0=离场，2=力竭；1 恒与 0 同现、语义未定，**不单独触发**。
ORDER_EVENT_TRIGGER = 73
EVENT_EXIT = 0
EVENT_FAINT = 2


def event_trigger_payloads(data: EngineData, actor: CombatantState,
                           timing: int) -> list[str]:
    """返回该精灵在指定时点要施加的 payload（按 param[1] 次数重复，至少 1 次）。"""
    out: list[str] = []
    for base in _bases_of(data, actor, ORDER_EVENT_TRIGGER):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 3:
            continue
        timings = {int(v) for v in groups[2] if isinstance(v, int)}
        if int(timing) not in timings:
            continue
        payloads = [str(v) for v in groups[0]
                    if isinstance(v, int) and (str(v) in data.buffs or str(v) in data.effects)]
        if not payloads:
            continue
        # params[1] 不是重复次数：虚假宝箱 [8 条 payload],[2] 的 2 已编码为
        # 每种属性 2 份（+20%），若再乘 2 会变成 +40%。按 payload 原样返回；
        # params[1] 语义（触发次数上限）不明确 → 不作倍率使用。
        out.extend(payloads)
    return out


# ---------------- 增益层数附加族（order 37）----------------
# 结构：[监视 buff 列表],[模式],[数值],…（paras[8]=3 为族尾标记）
# 锚点（desc 逐条）：
#   毒尾   [20070010 中毒],0,1  「赋予中毒时会额外叠加1层中毒」
#   加个雪球 [20580010 冻结],0,2 「使敌方获得冻结时，也会使其获得2层冻结」
# 模式 0 = 额外层数（params[2]）；模式 1（10000/5000/20000）与模式 3（贮藏）语义未定，
# 监视列表为 0（营养液泡「获得增益时+2」）也无法判定"增益"范围 → 一律不施加，记 pending。
ORDER_GAIN_EXTRA = 37


def order37_carry_scale(data: EngineData, actor: CombatantState,
                        move) -> dict | None:
    """order 37 模式 3：按「携带的 0 能耗技能数」放大 payload（贮藏 7130210）。

    结构：[watch buff],[3],[0],[技能id],…；watch buff = 20173920（order 17，
    params[0] 是 10 个双攻 +10% payload = 基础 +50%）。
    desc E0「自己获得双攻+50%，每携带1个0能耗技能，额外+50%」
    → 次数 = 1 + 0能耗技能数；「次数口径」E3。
    """
    if move is None:
        return None
    for ref in getattr(move, "effects", []) or []:
        bdef = data.buffs.get(str(ref.get("effect_id")))
        if not bdef:
            continue
        for x in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(x))
            if not base or base.get("buffbase_order") != ORDER_GAIN_EXTRA:
                continue
            groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
            if len(groups) < 3:
                continue
            try:
                mode = int((groups[1] or [0])[0] or 0)
            except (TypeError, ValueError, IndexError):
                continue
            if mode != 3:
                continue
            payloads: list[str] = []
            for wid in groups[0]:
                if not isinstance(wid, int):
                    continue
                wb = data.buffs.get(str(wid))
                if not wb:
                    continue
                for wx in wb.get("buff_base_ids") or []:
                    wbase = data.buff_bases.get(str(wx))
                    if not wbase or wbase.get("buffbase_order") != 17:
                        continue
                    wgrp = [(bp.get("params") or [])
                            for bp in wbase.get("buffbase_param") or []]
                    if not wgrp:
                        continue
                    payloads += [str(v) for v in wgrp[0]
                                 if isinstance(v, int) and str(v) in data.buffs]
            if not payloads:
                continue
            zero_cost = sum(1 for s in (actor.move_slots or [])
                            if int(s.move.energy_cost or 0) == 0)
            return {"payloads": payloads, "times": 1 + zero_cost}
    return None


def gain_extra_layers(data: EngineData, source: CombatantState,
                      buff_id: str, buff_def: dict | None = None) -> int:
    """施加方持有「赋予 X 时额外 +N 层」规则时返回 N（order 37 mode 0）。

    两种监视口径：
    - watch 列表非空：只对该 buff 生效（毒尾/加个雪球）
    - watch 列表为空：**任何增益**（营养液泡「获得增益时+2」/ 萌芽印记「获得的增益层数+1」），
      以 BUFF_CONF.polarity=positive / groupsigns 含 26 / type_id=1 判定"增益"；
      规则 buff 自身不触发。规则 buff 的层数放大 N（萌芽印记可叠层）。
    """
    total = 0
    seen: set[str] = set()

    def scan(base, rule_buff_id: str, stacks: int) -> None:
        nonlocal total
        key = str(base.get("id"))
        if key in seen:
            return
        seen.add(key)
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 3:
            return
        try:
            mode = int((groups[1] or [0])[0] or 0)
            extra = int((groups[2] or [0])[0] or 0)
        except (TypeError, ValueError, IndexError):
            return
        if mode != 0 or extra <= 0:
            return
        watched = [str(v) for v in groups[0] if isinstance(v, int) and str(v) in data.buffs]
        if watched:
            if str(buff_id) not in watched:
                return
        else:
            if not buff_def or str(buff_def.get("id")) == rule_buff_id:
                return
            polarity = str(buff_def.get("polarity") or "")
            signs = buff_def.get("buff_groupsigns") or []
            # polarity 缺失时才回退 type_id=1（历史数据兼容）；
            # type_id=1 混有中性/印记行，不能当正式口径。
            if not (polarity == "positive" or 26 in signs
                    or (not polarity and str(buff_def.get("type_id")) == "1")):
                return
        total += extra * max(1, int(stacks))

    for b in getattr(source, "active_buffs", []):
        bdef = data.buffs.get(b.buff_id)
        if not bdef:
            continue
        for x in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(x))
            if base and base.get("buffbase_order") == ORDER_GAIN_EXTRA:
                scan(base, str(b.buff_id), int(getattr(b, "stacks", 1) or 1))
    # 特性静态行（未实例化，按 1 层）
    fid = getattr(source, "ability_id", None)
    if fid:
        feat = data.features.get(str(fid))
        for ref in (feat.effects if feat else []) or []:
            fdef = data.buffs.get(str(ref.get("effect_id")))
            if not fdef:
                continue
            for x in fdef.get("buff_base_ids") or []:
                base = data.buff_bases.get(str(x))
                if base and base.get("buffbase_order") == ORDER_GAIN_EXTRA:
                    scan(base, str(fdef.get("id")), 1)
    return total


# ---------------- 回合末效果放大器（order 75）----------------
# 结构：[倍率码],[限定 buff 列表]
#   1   = 回合末效果额外触发 1 次（双向光速 [1],[0]）
#   -99 = 回合末效果不触发（陨落 [-99],[0]）
#   列表非空 = 只作用于该 buff（复方汤剂 [1],[20070010/11/12] = 只放大中毒）
ORDER_TURN_END_AMP = 75


def turn_end_amplifier(data: EngineData, combatants: list[CombatantState]) -> dict:
    """返回 {extra, suppress, only}；双方任一在场者持有即生效（desc「双方」）。"""
    extra = 0
    suppress = False
    only: set[str] = set()
    for cur in combatants:
        if cur is None:
            continue
        # 同一持有者可能有多行（复方汤剂按中毒 3 个变体各一行）——
        # 同源去重：取该持有者的最大倍率，而不是把变体数加起来
        own_max = 0
        for base in _bases_of(data, cur, ORDER_TURN_END_AMP):
            groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
            if not groups:
                continue
            try:
                code = int((groups[0] or [0])[0] or 0)
            except (TypeError, ValueError, IndexError):
                continue
            if code == -99:
                suppress = True
                continue
            if code <= 0:
                continue
            own_max = max(own_max, code)
            if len(groups) > 1:
                for v in groups[1]:
                    if isinstance(v, int) and str(v) in data.buffs:
                        only.add(str(v))
        extra += own_max
    return {"extra": extra, "suppress": suppress, "only": only}


# ---------------- 迅捷授予族（order 77）----------------
# 结构：[系别码 or 0],[0],[0],[槽位码],[条件码],[阈值],[类型 3],[payload 列表],[目标码],[flag]
# 锚点（desc 逐条，E0）：
#   翼轴   slot=1, payload [1051001,21150010]  「1号位技能获得迅捷和传动1」
#   快锤   cond=1,thr=2, payload 1051002       「携带的能耗小于3的技能，获得迅捷」
#   贪心算法 slot=1, payload 21150010          「1号位技能获得传动1，且使用后…」
#   暴食   系别码 10(龙), payload 1051001       「携带的龙系技能获得迅捷」
# payload 以 1051xxx 开头的才是「迅捷」；21150010 是传动（order 115），不在本函数处理。
ORDER_SWIFT_GRANT = 77


def order77_grants_swift(data: EngineData, actor: CombatantState, move,
                         slot_no: int | None = None) -> bool:
    """order 77：持有者把「迅捷」授予满足条件的技能。"""
    if move is None:
        return False
    for base in _bases_of(data, actor, ORDER_SWIFT_GRANT):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 8:
            continue
        payloads = [str(v) for v in groups[7] if isinstance(v, int)]
        if not any(p.startswith("1051") for p in payloads):
            continue
        # 系别过滤（0 = 不限）
        try:
            elem_code = int((groups[0] or [0])[0] or 0)
        except (TypeError, ValueError, IndexError):
            elem_code = 0
        if elem_code:
            code = (data.element_zh2code or {}).get(move.element or "")
            if code != elem_code:
                continue
        try:
            slot_mode = int((groups[3] or [0])[0] or 0)
            slot_val = int((groups[4] or [0])[0] or 0)
            thr = int((groups[5] or [0])[0] or 0)
        except (TypeError, ValueError, IndexError):
            slot_mode, slot_val, thr = 0, 0, 0
        # 槽位过滤：slot_mode=1 且 slot_val=-N → 限定第 N 位（1-based）
        if slot_mode == 1 and slot_val < 0:
            if slot_no is None or int(slot_no) + 1 != -slot_val:
                continue
        # 能耗过滤：slot_val>0 且 thr>0 → 能耗 ≤ thr（快锤 thr=2 即 "<3"）
        if slot_val > 0 and thr > 0 and int(move.energy_cost or 0) > thr:
            continue
        return True
    return False


# ---------------- 传动（order 115 / order 77 payload 21150010）----------------
# 官方 desc_id=1033（DESC_NOTE_CONF，E0）：
#   「回合开始时，带有'传动X'的技能会向下移动X个位置，该效果可叠加。」
# 数值表 data/game/official/gearshift.yaml 由 desc 抽取，turn._apply_gearshift 执行。
GEARSHIFT_BUFF_ID = "21150010"


def order77_after_use(data: EngineData, actor: CombatantState, move,
                      slot_no: int | None = None) -> list[str]:
    """order 77 第二行（params[8]=9 目标码 / params[9]=2）：使用后对敌方施加的 payload。

    锚点：贪心算法 200171 第二行 [1],[-1],[1],[3],[20070020×6],[9],[2]
          → 「且使用后使敌方获得6层灼烧」；重复次数即层数（E0 desc + 结构与
          野火 order150 的 7×20070020 同型）。
    """
    out: list[str] = []
    if move is None:
        return out
    for base in _bases_of(data, actor, ORDER_SWIFT_GRANT):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 10:
            continue
        try:
            tgt = int((groups[8] or [0])[0] or 0)
            mode = int((groups[9] or [0])[0] or 0)
            slot_mode = int((groups[3] or [0])[0] or 0)
            slot_val = int((groups[4] or [0])[0] or 0)
        except (TypeError, ValueError, IndexError):
            continue
        if tgt != 9 or mode != 2:
            continue
        if slot_mode == 1 and slot_val < 0:
            if slot_no is None or int(slot_no) + 1 != -slot_val:
                continue
        for v in groups[7]:
            if isinstance(v, int) and str(v) in data.buffs:
                out.append(str(v))
    return out


# ---------------- 能量条件族（order 52）----------------
# 结构：[模式],[计数],[payload],[?],[?],[flag]
# 锚点：莫比乌斯 200297 [0],[1],[1019052]「回合结束时，若自己的能量为0，则回复10能量」
#       囤积 200091 [1],[3],[20010054]「每有1能量，获得双防+10%」→ 模式 1 = 按能量缩放
#       星地善良 200166 [0],[1],[20480130],-1,1,1「回合末若场上能量=0，自己立即替换」→ order 48 未解
# 本轮只落地模式 0 + payload 是 EFFECT 的「能量为 0 → 结算」分支；
# 能量缩放的属性同步需要 stages 重算，暂不实现（不猜）。
ORDER_ENERGY_COND = 52
ENERGY_COND_ZERO = 0
ENERGY_COND_SCALED = 1


def energy_zero_effects(data: EngineData, cur: CombatantState) -> list[str]:
    """order 52 模式 0：能量为 0 时要结算的 payload（仅 EFFECT 型）。"""
    out: list[str] = []
    for base in _bases_of(data, cur, ORDER_ENERGY_COND):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 3:
            continue
        try:
            mode = int((groups[0] or [0])[0] or 0)
        except (TypeError, ValueError, IndexError):
            continue
        if mode != ENERGY_COND_ZERO:
            continue
        for v in groups[2]:
            if isinstance(v, int) and str(v) in data.effects:
                out.append(str(v))
    return out


# order 52 模式 1：按当前能量缩放（desc E0「每有1能量，获得双防+10%」）
# payload 语义各异，按 payload id 分派（与 damage_reduction.yaml 同风格，desc 锚定）：
#   20010054 → 双防 stage 每点能量 +10%（囤积 200091）
#   20011583 → 本次技能威力每点能量 +10（甜蜜陷阱 7030570）
ENERGY_SCALE_DUAL_DEF = "20010054"
ENERGY_SCALE_POWER = "20011583"


def energy_scale_rule(data: EngineData, cur: CombatantState) -> dict | None:
    """order 52 模式 1：返回 {payloads, per_energy_bp, per_energy_power}。"""
    for base in _bases_of(data, cur, ORDER_ENERGY_COND):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 3:
            continue
        try:
            mode = int((groups[0] or [0])[0] or 0)
        except (TypeError, ValueError, IndexError):
            continue
        if mode != ENERGY_COND_SCALED:
            continue
        payloads = [str(v) for v in groups[2]
                    if isinstance(v, int) and str(v) in data.buffs]
        if not payloads:
            continue
        return {"payloads": payloads,
                "per_energy_bp": 1000 if ENERGY_SCALE_DUAL_DEF in payloads else 0,
                "per_energy_power": 10 if ENERGY_SCALE_POWER in payloads else 0}
    return None


def energy_scale_move_power(data: EngineData, actor: CombatantState,
                            move=None) -> int:
    """模式 1 的「本次技能威力 +N×能量」（甜蜜陷阱），含技能自带行。"""
    bases = list(_bases_of(data, actor, ORDER_ENERGY_COND))
    for ref in getattr(move, "effects", []) or []:
        bdef = data.buffs.get(str(ref.get("effect_id")))
        if not bdef:
            continue
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if base and base.get("buffbase_order") == ORDER_ENERGY_COND:
                bases.append(base)
    energy = int(getattr(actor, "energy", 0) or 0)
    for base in bases:
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 3:
            continue
        try:
            mode = int((groups[0] or [0])[0] or 0)
        except (TypeError, ValueError, IndexError):
            continue
        if mode != ENERGY_COND_SCALED:
            continue
        payloads = [str(v) for v in groups[2] if isinstance(v, int)]
        if ENERGY_SCALE_POWER in payloads:
            return energy * 10      # desc E0：每有1能量，本次技能威力+10
    return 0


def order52_replace_holder(data: EngineData, bench: list[CombatantState],
                           active_energy: int) -> CombatantState | None:
    """星地善良 200166：场上己方能量=0 时，持有该特性的场下精灵立即替换上场。"""
    if active_energy != 0:
        return None
    for c in bench:
        if not c.is_alive():
            continue
        for base in _bases_of(data, c, ORDER_ENERGY_COND):
            groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
            if len(groups) < 3:
                continue
            try:
                mode = int((groups[0] or [0])[0] or 0)
            except (TypeError, ValueError, IndexError):
                continue
            if mode != ENERGY_COND_ZERO:
                continue
            payloads = [str(v) for v in groups[2] if isinstance(v, int)]
            if any(p in data.buffs or p in data.effects for p in payloads):
                return c
    return None


# ---------------- 先手威力族（order 21）----------------
# 结构：[0],[条件类别码],[0],[万分比],…
# 锚点：顺风 200124「若先于敌方攻击，本次技能威力+50%」→ params[3]=5000；
#       扇风（技能）同族同数值。条件类别码 [2,3] 视为攻击类（物/魔），本实现不额外过滤。
ORDER_FIRST_STRIKE = 21


def first_strike_bonus_bp(data: EngineData, actor: CombatantState,
                          move=None) -> int:
    """先手时本次技能威力加成（万分比）。多来源取最大值，不相加。

    来源两类：
    ① 身上/特性静态 buff（顺风 200124 → 20210050）
    ② **本技能自带的 ref**（扇风 7150060 → 20210051，cast_moment=7 不会被挂载，
       但 desc 明确"若先于敌方攻击，本次技能威力+50%"，必须在伤害层读取）
    """
    best = 0
    bases = list(_bases_of(data, actor, ORDER_FIRST_STRIKE))
    for ref in getattr(move, "effects", []) or []:
        bdef = data.buffs.get(str(ref.get("effect_id")))
        if not bdef:
            continue
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if base and base.get("buffbase_order") == ORDER_FIRST_STRIKE:
                bases.append(base)
    for base in bases:
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 4:
            continue
        # params[1] 非空 = 真·先手威力行（顺风/扇风 [2,3]）；
        # 空 = 授予印记行（风起 [0],[0],[0],[2000] = 风起印记每层 20%），不在此处理
        cond = [v for v in groups[1] if isinstance(v, int)]
        if not cond:
            continue
        try:
            bp = int((groups[3] or [0])[0] or 0)
        except (TypeError, ValueError, IndexError):
            continue
        best = max(best, bp)
    return best


# ---------------- 致命伤害保命族（order 38）----------------
# 结构：[次数位],[0/1],[payload 列表],[0/1],[payload2],[0/1]
# 锚点：不死鸟 200151「受到致命伤害时保留1血，敌方获得15层灼烧」（desc E0）
#       化茧 200195「受到致命伤害时获得1层萌化，免疫此次伤害（最多2次）」
# 次数在参数位无法自证 → 由 data/game/official/fatal_save.yaml 按 desc 锚定。
ORDER_FATAL_SAVE = 38


# ---------------- 先手连击族（order 43）----------------
# 结构：[0],[0],[0],[payload],…,[类别码列表],[?]
# 锚点：咔咔冲刺 200125「若先于敌方行动，行动后获得连击数+1」
#       payload 20450052 → base order 45 params[0]=1（连击数 +1，E0）
ORDER_COMBO_ON_FIRST = 43


def order43_first_strike_payloads(data: EngineData, actor: CombatantState) -> list[str]:
    """先手行动后要施加的连击 payload（order 45 连击 buff）。"""
    out: list[str] = []
    for base in _bases_of(data, actor, ORDER_COMBO_ON_FIRST):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 4:
            continue
        for v in groups[3]:
            if isinstance(v, int) and (str(v) in data.buffs or str(v) in data.effects):
                out.append(str(v))
    return out


# ---------------- 能量不足抵押生命族（order 24）----------------
# 结构：[0],[0],[0],[万分比],…
# 锚点：石头大餐 200100「能量不足时，消耗5%生命，代替1能量」→ params[3]=500（5%/点）；
#       骗局/虚假破产（技能）同族同数值，desc 一致（E0）
ORDER_HP_FOR_ENERGY = 24


def hp_for_energy_bp(data: EngineData, actor: CombatantState) -> int:
    """每 1 点不足能量要支付的最大生命万分比；无该族返回 0。"""
    best = 0
    for base in _bases_of(data, actor, ORDER_HP_FOR_ENERGY):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 4:
            continue
        try:
            bp = int((groups[3] or [0])[0] or 0)
        except (TypeError, ValueError, IndexError):
            continue
        best = max(best, bp)
    return best


# ---------------- 能量上限突破族（order 114）----------------
# 结构：[1],[0]
# 锚点：多人宿舍 200215「自己的能量可以超过能量上限」（desc E0）
#       盗魂铃 200322 同族：「回复5能量（可突破上限）」
ORDER_ENERGY_UNCAPPED = 114


def energy_uncapped(data: EngineData, actor: CombatantState) -> bool:
    """该精灵获得能量时是否不受上限限制。"""
    for _ in _bases_of(data, actor, ORDER_ENERGY_UNCAPPED):
        return True
    return False


# ---------------- 力竭少扣魔力族（order 104）----------------
# 结构：[1]
# 锚点：诈死 200081「自己力竭时，少损失1点魔力」（desc E0）
ORDER_ROLE_HP_SAVE = 104


def role_hp_save(data: EngineData, actor: CombatantState) -> int:
    """力竭时魔力格数修正：正 = 少扣（诈死 +1），负 = 多扣（御驾亲征 -3 → 共扣 4）。

    官方 buff 2104001 参数 [-1] / 2104002 [1]；**同一 buff 里 base 重复 N 次 = N 格**
    （御驾亲征 21040012 = 2104001×3，desc「力竭时扣除4魔力」= 默认 1 + 额外 3）。
    _bases_of 会按 base id 去重，所以这里改走 active_buffs / 特性 ref 的原始 base 列表。
    """
    total = 0

    def scan(bdef) -> None:
        nonlocal total
        for x in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(x))
            if not base or base.get("buffbase_order") != ORDER_ROLE_HP_SAVE:
                continue
            groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
            if not groups:
                continue
            try:
                total += int((groups[0] or [0])[0] or 0)
            except (TypeError, ValueError, IndexError):
                continue

    # 按 buff id 去重（特性行可能重复引用同一个 buff；开场即时型还会再挂一份），
    # 但 buff 内部的 base 重复要保留（御驾亲征 = base×3）
    seen: set[str] = set()
    for b in getattr(actor, "active_buffs", []):
        bdef = data.buffs.get(b.buff_id)
        if bdef and str(b.buff_id) not in seen:
            seen.add(str(b.buff_id))
            scan(bdef)
    fid = getattr(actor, "ability_id", None)
    if not fid:
        row = (data.petbase or {}).get(str(getattr(actor, "species_id", ""))) or {}
        fid = row.get("pet_feature")
    feat = data.features.get(str(fid)) if fid else None
    for ref in (feat.effects if feat else []) or []:
        rid = str(ref.get("effect_id"))
        bdef = data.buffs.get(rid)
        if bdef and rid not in seen:
            seen.add(rid)
            scan(bdef)
    return total


# ---------------- 回能附带回血族（order 87）----------------
# 结构：[万分比],[1]
# 锚点：腐植循环 200083「每回复1能量，同时回复5%生命」→ params[0]=500
ORDER_HEAL_ON_ENERGY = 87


def heal_bp_per_energy(data: EngineData, actor: CombatantState) -> int:
    best = 0
    for base in _bases_of(data, actor, ORDER_HEAL_ON_ENERGY):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if not groups:
            continue
        try:
            best = max(best, int((groups[0] or [0])[0] or 0))
        except (TypeError, ValueError, IndexError):
            continue
    return best


# ---------------- 敌方状态受伤→自己回血族（order 154）----------------
# 结构：[监视 buff],[1]
# 锚点：仁心 200152「敌方受到灼烧伤害时，自己回复等量生命」（[20070020]）
#       耐活王 200240「敌方受到中毒伤害时…」（[20070010/11/12] 三行）
ORDER_HEAL_ON_ENEMY_STATUS = 154


def heal_on_enemy_status_buffs(data: EngineData, actor: CombatantState) -> set[str]:
    out: set[str] = set()
    for base in _bases_of(data, actor, ORDER_HEAL_ON_ENEMY_STATUS):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if not groups:
            continue
        for v in groups[0]:
            if isinstance(v, int) and str(v) in data.buffs:
                out.add(str(v))
    return out


# ---------------- 能耗增减反转族（order 79）----------------
# 锚点：
# - 对流 200113「自己的能耗增加变为能耗降低；能耗降低变为增加」（desc E0，
#   持有者 buff base order79）。
# - 岩脉崩毁 7080340「本技能能耗固定为4」（desc E0，技能 effect 1079002：
#   effect_order=79、type=3、params=[[3],[0]]）。
ORDER_COST_INVERT = 79


def order79_invert(data: EngineData, actor: CombatantState) -> bool:
    for _ in _bases_of(data, actor, ORDER_COST_INVERT):
        return True
    return False


def order79_fixed_effect(data: EngineData, effect_id: str) -> bool:
    """该 effect 是否为 order79 type3 ``[[3],[0]]`` 的固定能耗规则。"""
    eff = data.effects.get(str(effect_id))
    if not eff or int(eff.get("effect_order") or 0) != ORDER_COST_INVERT:
        return False
    if int(eff.get("type") or 0) != 3:
        return False
    groups = [p.get("params") or [] for p in (eff.get("effect_param") or [])]
    if len(groups) < 2:
        return False
    try:
        mode = int((groups[0] or [0])[0] or 0)
        flag = int((groups[1] or [0])[0] or 0)
    except (TypeError, ValueError, IndexError):
        return False
    return mode == 3 and flag == 0


def order79_fixed_cost(data: EngineData, move) -> int | None:
    """order 79 skill effect mode=[3],[0]：本技能能耗固定为基础值。

    E0 锚点：岩脉崩毁 7080340 desc「本技能能耗固定为4」，基础能耗即 4；
    effect 1079002 的 ``[[3],[0]]`` 表示该技能忽略所有能耗增减修正。
    """
    for ref in getattr(move, "effects", None) or []:
        if order79_fixed_effect(data, str(ref.get("effect_id") or "")):
            return int(getattr(move, "energy_cost", 0) or 0)
    return None


# ---------------- 能耗变化效果翻倍族（order 141）----------------
# 结构：[类别码],[倍率],[?]
# 锚点：倾轧 200112「携带的技能受能耗变化效果的影响翻倍」→ params[1]=2
ORDER_COST_MULT = 141


def order141_cost_mult(data: EngineData, actor: CombatantState) -> int:
    """能耗修正项的倍率（默认 1）。"""
    mult = 1
    for base in _bases_of(data, actor, ORDER_COST_MULT):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 2:
            continue
        try:
            mult = max(mult, int((groups[1] or [1])[0] or 1))
        except (TypeError, ValueError, IndexError):
            continue
    return mult


# ---------------- 技能栏位限制族（order 6）----------------
# 结构：[模式],[1],[自身base],[禁止参数列表]
# mode=1 禁止位次（1-based）：
#   正位宝剑 200208 [1],[1],[2006004],[2,3,4] → 仅 1 号位
#   宝剑王牌 280017 [1],[1],[2006005],[2,4]   → 仅 1、3 号位
# 其它 mode（眩晕/封禁聚能等）不在此误读为「允许位次」。
ORDER_SLOT_RESTRICT = 6


def order6_action_bans(data: EngineData, actor: CombatantState) -> set[int]:
    """order6 mode=3：禁止行动码（E0 样本）。

    2006001 深度睡眠 [2] / 2006003 眩晕 [1,2] → 无法行动；
    2006006 封禁聚能 [1] → 禁止聚能。1=gather, 2=move。
    """
    out: set[int] = set()
    for base in _bases_of(data, actor, ORDER_SLOT_RESTRICT):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 4:
            continue
        try:
            mode = int((groups[0] or [0])[0] or 0)
        except (TypeError, ValueError, IndexError):
            continue
        if mode != 3:
            continue
        out.update(int(v) for v in groups[3] if isinstance(v, int) and v > 0)
    return out


def slot_restriction(data: EngineData, actor: CombatantState) -> set[int] | None:
    """返回允许的槽位索引集合（0-based）；无限制返回 None。"""
    allowed: set[int] | None = None
    total = len(getattr(actor, "move_slots", []) or [])
    for base in _bases_of(data, actor, ORDER_SLOT_RESTRICT):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 4:
            continue
        try:
            mode = int((groups[0] or [0])[0] or 0)
        except (TypeError, ValueError, IndexError):
            mode = 0
        if mode != 1:
            continue
        banned = {int(v) - 1 for v in groups[3] if isinstance(v, int) and v > 0}
        slots = {i for i in range(total) if i not in banned}
        allowed = slots if allowed is None else (allowed & slots)
    return allowed


# ---------------- 灼烧衰减改写族（order 111）----------------
# 结构：[监视 buff],[模式],[转换目标 buff]
# 锚点：煤渣草 200203 [20070020],[-1],[0]「所有灼烧的衰减变为增长」
#       焰色反应 200273 [20070020],[1],[20070010]「衰减的灼烧变为相同层数的中毒」
ORDER_BURN_DECAY = 111
BURN_GROW = -1
BURN_TO_POISON = 1


def burn_decay_rule(data: EngineData, actor: CombatantState) -> dict | None:
    """返回 {mode, convert_to} 或 None。mode=-1 增长 / 1 转其他 buff。"""
    for base in _bases_of(data, actor, ORDER_BURN_DECAY):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 3:
            continue
        try:
            mode = int((groups[1] or [0])[0] or 0)
        except (TypeError, ValueError, IndexError):
            continue
        convert = None
        try:
            convert = int((groups[2] or [0])[0] or 0)
        except (TypeError, ValueError, IndexError):
            convert = None
        return {"mode": mode, "convert_to": str(convert) if convert else None}
    return None


# ---------------- 总能耗条件族（order 72）----------------
# 结构：[阈值],[0],[payload],[0],[flag]
# 锚点：保守派 200094「总技能能耗小于4时，自己获得双防+80%」→ params[0]=4，
#       payload 20010052（order 1 物防/魔防，官方已按 80% 展开成多条 base）
ORDER_TOTAL_COST_LE = 72


def order72_total_cost_rule(data: EngineData, actor: CombatantState) -> dict | None:
    """返回 {threshold, payloads}；判定由调用方按当前技能栏计算。"""
    for base in _bases_of(data, actor, ORDER_TOTAL_COST_LE):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 3:
            continue
        try:
            threshold = int((groups[0] or [0])[0] or 0)
        except (TypeError, ValueError, IndexError):
            continue
        payloads = [str(v) for v in groups[2]
                    if isinstance(v, int) and (str(v) in data.buffs or str(v) in data.effects)]
        if payloads:
            return {"threshold": threshold, "payloads": payloads}
    return None


# ---------------- 克制后技能替换（order 56 裁决/滋养/点燃/净化）----------------
# 结构：[系别码],[计数],[1],[1],[1],[愿力冲击 skill_id]
# 锚点（E0 desc）：280025「造成克制伤害后，获得攻防速+20%，回复2能量，
# 首个技能替换为光系愿力冲击」→ 2056051 [7],[3],[1],[1],[1],[7700005]
ORDER_WISH_REPLACE = 56


def order56_skill(data: EngineData, actor: CombatantState,
                  type_mult: float | None) -> str | None:
    """造成克制伤害（倍率 ≥2）后，返回首个技能要替换成的 skill_id。"""
    if type_mult is None or type_mult < 2:
        return None
    for base in _bases_of(data, actor, ORDER_WISH_REPLACE):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 6:
            continue
        try:
            sid = str((groups[5] or [""])[0])
        except (TypeError, ValueError, IndexError):
            continue
        if sid in data.moves:
            return sid
    return None


# order56 第二种模式：随机技能替换（噩梦纠缠 2056012）
#   结构：[目标范围 2],[来源 7=同系别同类型随机],[替换数量 4],[触发 1=立即/2=回合末]
#   锚点：7010060 噩梦纠缠 desc「将其携带的技能替换为同系别同类型的随机技能」，
#   1038018 → buff 20560120 → base 2056012 [2],[7],[4],[1]（E0）。
#   同族对照 2056035 诡计多端 [2],[2],[4],[2]（来源 2=敌方技能，回合末）。
ORDER_SKILL_RANDOM = 56
SKILL_RANDOM_SAME_ELEMENT = 7


def order56_randomize_skills(data: EngineData, holder: CombatantState,
                             base: dict, rng=None) -> list[dict]:
    """按 order56「同系别同类型随机」替换持有者技能。

    返回替换记录（供事件日志）；非该模式返回 []。
    随机池 = 官方 PVP_RANDOM_SKILL_LIST_CONF（data.pvp_random_skills），
    再按原技能的 element + category 过滤。
    """
    groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
    if len(groups) < 4:
        return []
    try:
        source = int((groups[1] or [0])[0] or 0)
        count = int((groups[2] or [0])[0] or 0)
    except (TypeError, ValueError, IndexError):
        return []
    if source != SKILL_RANDOM_SAME_ELEMENT:
        return []
    pool = [sid for sid in (data.pvp_random_skills or []) if sid in data.moves]
    if not pool:
        return []
    slots = list(getattr(holder, "move_slots", []) or [])
    if count > 0:
        slots = slots[:count]
    used: set[str] = set()
    out: list[dict] = []
    for slot in slots:
        old = slot.move
        cands = [sid for sid in pool
                 if data.moves[sid].element == old.element
                 and data.moves[sid].category == old.category
                 and sid != old.skill_id and sid not in used]
        if not cands:
            continue
        sid = rng.choice(cands) if rng is not None else cands[0]
        used.add(sid)
        slot.move = data.moves[sid]
        holder.cooldowns[slot.slot_index] = 0
        out.append({"slot": slot.slot_index, "from": old.skill_id,
                    "to": sid, "element": old.element,
                    "category": old.category})
    return out


# ---------------- 生命阈值 buff（order 153 盛宴）----------------
# 结构：[模式 1],[资源码, 阈值 bp],[1],[payload]
# 锚点（E0 desc）：280030「生命低于50%时，获得吸血100%」
#   → 2153003 [1],[3,5000],[1],[20540012]（20540012 = 吸血 100%）
ORDER_HP_THRESHOLD = 153


def order153_rules(data: EngineData, actor: CombatantState) -> list[dict]:
    out: list[dict] = []
    for base in _bases_of(data, actor, ORDER_HP_THRESHOLD):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 4:
            continue
        threshold = 5000
        if len(groups[1]) >= 2:
            try:
                threshold = int(groups[1][-1] or 5000)
            except (TypeError, ValueError):
                threshold = 5000
        payloads = [str(v) for v in groups[3]
                    if isinstance(v, int) and (str(v) in data.buffs or str(v) in data.effects)]
        if payloads:
            out.append({"hp_bp": threshold, "payloads": payloads})
    return out


# ---------------- 随机补技能（order 155 夺目）----------------
# 结构：[0]（本地无更多参数）
# 锚点（E0 desc）：280009「额外获得三个未携带的随机技能，且非光系技能威力+25%」
#   威力部分由同特性 order 23 行（2023091，非光系 +2500）实现；
#   补技能池取官方 PetSkillIndex（该精灵可学技能池），数量 3 来自 desc（E3：池口径）
ORDER_RANDOM_EXTRA_SKILLS = 155
EXTRA_SKILL_COUNT = 3


def order155_active(data: EngineData, actor: CombatantState) -> bool:
    for _ in _bases_of(data, actor, ORDER_RANDOM_EXTRA_SKILLS):
        return True
    return False


# ---------------- 资源转化族（order 151）----------------
# 结构：[阈值],[payload],[模式A],[模式B],[模式C]
# 锚点（E0 desc）：
#   草木苏醒时 280031 [1],[20011589],[1],[1],[1]「每回复1能量，物攻魔攻+20%，攻击后重置」
#   贪得无厌 280032 [500],[20011590],[1],[2],[2]「每过量回复5%生命转化为10%物攻」
#   月相 280038 [1000],[20070010],[2],[2],[2]「每过量回复10%生命敌方获得1层中毒」
# 解析口径：模式A==1 且阈值==1 → 每 1 能量；模式A==2 → 每阈值(万分比)过量生命；
# 模式A==1 且阈值==99 → 累计回复（维管束重构，玩家池不可达，记 pending）。E2 结构推导。
ORDER_RESOURCE_CONVERT = 151


def order151_rules(data: EngineData, actor: CombatantState) -> list[dict]:
    out: list[dict] = []
    for base in _bases_of(data, actor, ORDER_RESOURCE_CONVERT):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 5:
            continue
        try:
            threshold = int((groups[0] or [0])[0] or 0)
            mode_b = int((groups[3] or [0])[0] or 0)
            mode_c = int((groups[4] or [0])[0] or 0)
        except (TypeError, ValueError, IndexError):
            continue
        payloads = [str(v) for v in groups[1]
                    if isinstance(v, int) and str(v) in data.buffs]
        if not payloads:
            continue
        # 判据用第 3/4 组对位（第 2 组是与阈值轴的另一个维度，单独用会把
        # 「每过量5%生命」的贪得无厌误判成按能量计价）：
        #   1/1 = 每点能量（草木苏醒时）；2/2 = 每阈值过量生命（贪得/月相）；
        #   1/2 混合 = 累计回复类（维管束重构，玩家池不可达）→ 不施加
        if mode_b == 1 and mode_c == 1:
            out.append({"kind": "energy", "threshold_bp": 0,
                        "payloads": payloads, "reset_on_attack": True})
        elif mode_b == 2 and mode_c == 2:
            out.append({"kind": "overheal", "threshold_bp": max(1, threshold),
                        "payloads": payloads, "reset_on_attack": False})
        elif mode_b == 2 and mode_c == 1 and threshold == 99:
            # 累计回复类（维管束重构 7030650）：每累计实际回复 1% 最大生命 +1 层 payload，
            # payload 21510050(max40) 满 40 层 → order40 20401210 [5,40] 触发。
            out.append({"kind": "total_heal", "threshold_bp": 100,
                        "payloads": payloads, "reset_on_attack": False})
    return out


# ---------------- 混血条件威力族（order 76）----------------
# 结构：[条件码 5=混血],[0],[1],[万分比],[0],[0]
# 锚点（E0 desc）：
#   色散 7060270（技能行）「对混血精灵造成伤害+50%」→ 5000
#   绒粉星光 200192（特性行）「敌方血脉是非本系的系别血脉 → 威力+100%」→ 10000
# 混血判定（E2，desc 直接定义）：血脉系别不属于该精灵自身系别集合。
ORDER_MIXED_BLOOD = 76


# ---------------- 萌化层数规则（特性 200182 / 200288，E0 desc）----------------
# 200182 无忧无虑「可获得的萌化层数不受限制」
# 200288 拉拉队长「若自己在萌化状态下再获得萌化会解除萌化」
CUTE_BUFF_IDS = {"20010791", "21020040"}
CUTE_UNCAPPED_FEATURE = "200182"
CUTE_DISPEL_FEATURE = "200288"


def _feature_of(data: EngineData, c: CombatantState) -> str | None:
    aid = getattr(c, "ability_id", None)
    if aid:
        return str(aid)
    row = (data.petbase or {}).get(str(getattr(c, "species_id", ""))) or {}
    fid = row.get("pet_feature")
    return str(fid) if fid else None


def cute_max_stacks(data: EngineData, target: CombatantState) -> int:
    """萌化默认只能 1 层；无忧无虑解除上限（E2：默认上限由 desc 反推）。"""
    return 99 if _feature_of(data, target) == CUTE_UNCAPPED_FEATURE else 1


def cute_dispels_on_regain(data: EngineData, target: CombatantState) -> bool:
    return _feature_of(data, target) == CUTE_DISPEL_FEATURE


def is_mixed_blood(data: EngineData, target: CombatantState) -> bool:
    bid = getattr(target, "blood_id", None)
    if not bid:
        return False
    line = (data.blood_lines or {}).get(str(bid)) or {}
    blood_name = line.get("blood_name")
    if not blood_name:
        return False
    return blood_name not in (getattr(target, "elements", []) or [])


def order76_bonus_bp(data: EngineData, actor: CombatantState,
                     target: CombatantState, move=None) -> int:
    """混血条件满足时的威力万分比（技能自带行 + 特性被动行）。"""
    if not is_mixed_blood(data, target):
        return 0
    bases = list(_bases_of(data, actor, ORDER_MIXED_BLOOD))
    for ref in getattr(move, "effects", []) or []:
        bdef = data.buffs.get(str(ref.get("effect_id")))
        if not bdef:
            continue
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if base and base.get("buffbase_order") == ORDER_MIXED_BLOOD:
                bases.append(base)
    best = 0
    for base in bases:
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 4:
            continue
        try:
            bp = int((groups[3] or [0])[0] or 0)
        except (TypeError, ValueError, IndexError):
            continue
        best = max(best, bp)
    return best


# ---------------- 印记不替换（order 143 吟游之弦）----------------
# 结构：每行 [印记A],[0],[0],[0],[印记B],[0],[3] —— A/B 是同一个印记的两种编码
# 锚点：吟游之弦 200225「赋予的印记不会替换其他印记，而是同时生效」（E0 desc+参数对位）
# 默认规则（E2，由参数对位推出）：施加 A 时移除 B，施加 B 时移除 A。
ORDER_MARK_KEEP_BOTH = 143


def order143_pairs(data: EngineData, owner: CombatantState) -> dict[str, str]:
    pairs: dict[str, str] = {}
    for base in _bases_of(data, owner, ORDER_MARK_KEEP_BOTH):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 5:
            continue
        left = [str(v) for v in groups[0] if isinstance(v, int) and str(v) in data.buffs]
        right = [str(v) for v in groups[4] if isinstance(v, int) and str(v) in data.buffs]
        if len(left) == 1 and len(right) == 1:
            pairs[left[0]] = right[0]
            pairs[right[0]] = left[0]
    return pairs


def mark_pairs_all(data: EngineData) -> dict[str, str]:
    """全量印记对（从特性 200225 的静态行读取，不依赖持有者）。"""
    pairs: dict[str, str] = {}
    feat = data.features.get("200225")
    for ref in (feat.effects if feat else []) or []:
        bdef = data.buffs.get(str(ref.get("effect_id")))
        if not bdef:
            continue
        for x in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(x))
            if not base or base.get("buffbase_order") != ORDER_MARK_KEEP_BOTH:
                continue
            groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
            if len(groups) < 5:
                continue
            left = [str(v) for v in groups[0] if isinstance(v, int) and str(v) in data.buffs]
            right = [str(v) for v in groups[4] if isinstance(v, int) and str(v) in data.buffs]
            if len(left) == 1 and len(right) == 1:
                pairs[left[0]] = right[0]
                pairs[right[0]] = left[0]
    return pairs


def keeps_all_marks(data: EngineData, owner: CombatantState) -> bool:
    """持有者是否有吟游之弦（特性 id 200225）。"""
    if owner is None:
        return False
    fid = getattr(owner, "ability_id", None)
    if not fid:
        row = (data.petbase or {}).get(str(getattr(owner, "species_id", ""))) or {}
        fid = row.get("pet_feature")
    return str(fid or "") == "200225"


# ---------------- 回合末驱散印记+随机奉献（order 86 扫拖一体）----------------
# 结构：[0],[0],[0],[payload buff],[随机池 effect],[范围码 5],[0]
# 锚点（E0 desc）：200255「回合结束时驱散敌方 1 层印记，且驱散后己方队伍获得
# 1 次随机奉献」；随机池 1016005 = [1],[20172450..20172490]（5 选 1）
ORDER_TURN_END_DISPEL = 86


def order86_rule(data: EngineData, owner: CombatantState) -> dict | None:
    for base in _bases_of(data, owner, ORDER_TURN_END_DISPEL):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 5:
            continue
        buff_payloads = [str(v) for v in groups[3]
                         if isinstance(v, int) and str(v) in data.buffs]
        pools = [str(v) for v in groups[4]
                 if isinstance(v, int) and str(v) in data.effects]
        if not pools:
            continue
        return {"buff_payloads": buff_payloads, "pools": pools}
    return None


# ---------------- 入场技能替换（order 161 翻垃圾桶）----------------
# 结构：[-N] = 替换出来的技能能耗 -N
# 锚点（E0 desc）：200320「入场时自己未携带的技能位置会变为敌方最近使用过的技能，且能耗-2」
ORDER_FILL_EMPTY_SLOTS = 161


def order161_energy_delta(data: EngineData, owner: CombatantState) -> int:
    for base in _bases_of(data, owner, ORDER_FILL_EMPTY_SLOTS):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if groups and groups[0]:
            try:
                return int(groups[0][0] or 0)
            except (TypeError, ValueError, IndexError):
                continue
    return 0


# ---------------- 先手/属性调整族（order 108）----------------
# 结构：[属性码],[模式],[1],[值]
# 锚点：修长 [4],[2],[1],[1]「先手+1」/ 麻痹 [4],[2],[1],[-1]「敌方先手-1」
#       → 属性码 4 = 先手度（官方 attr 码，desc 与数值同向）
#       友谊满溢 应对变体 2108029 [1],[2],[2],[10000]「应对状态时本次技能威力+100%」
#       → 属性码 1 = 威力，值为**万分比**（10000 = +100%），与本族先手度的"平加"不同
# 玩家池内只出现属性码 1 / 4（已全量枚举 495 技能 + 183 特性可达 buff）。
ORDER_PRIORITY_MOD = 108
PRIORITY_ATTR_CODE = 4
POWER_ATTR_CODE = 1


def _order108_entries(data: EngineData, actor: CombatantState):
    """(属性码, 模式, 数值, 层数) 逐条产出。

    模式（groups[2]，第三组首值）：1 = 平加（先手±1 / 连击+1 / 威力+10），
    2 = 万分比（友谊满溢 +10000 = +100%）。麻痹基础+应对变体各一层 → 先手 -2。
    先取 active_buffs（带层数），再补特性行静态引用（未实例化的被动），按 base 去重。
    """
    seen: set[str] = set()

    def parse(base, stacks):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 4:
            return None
        try:
            attr = int((groups[0] or [0])[0] or 0)
            mode = int((groups[2] or [1])[0] or 1)
            val = int((groups[3] or [0])[0] or 0)
        except (TypeError, ValueError, IndexError):
            return None
        return attr, mode, val, stacks

    for b in getattr(actor, "active_buffs", []):
        bdef = data.buffs.get(b.buff_id)
        if not bdef:
            continue
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if not base or base.get("buffbase_order") != ORDER_PRIORITY_MOD:
                continue
            seen.add(str(base_id))
            row = parse(base, max(1, int(getattr(b, "stacks", 1) or 1)))
            if row:
                yield row
    for base in _bases_of(data, actor, ORDER_PRIORITY_MOD):
        if str(base.get("id")) in seen:
            continue
        row = parse(base, 1)
        if row:
            yield row


def order108_priority_mod(data: EngineData, actor: CombatantState) -> int:
    """身上挂着的先手度修正（正=+1 / 负=-1，叠层累加）。"""
    return sum(val * n for attr, mode, val, n in _order108_entries(data, actor)
               if attr == PRIORITY_ATTR_CODE)


def order108_power_add(data: EngineData, actor: CombatantState) -> tuple[int, int]:
    """属性码 1 的威力修正：(平加, 万分比)。模式 1 = 平加 / 模式 2 = 万分比。"""
    flat = 0
    bp = 0
    for attr, mode, val, n in _order108_entries(data, actor):
        if attr != POWER_ATTR_CODE:
            continue
        if mode == 2:
            bp += val * n
        else:
            flat += val * n
    return flat, bp


def order108_combo_add(data: EngineData, actor: CombatantState) -> int:
    """属性码 3 的连击数修正（嫁祸 21080150 / 自由飘 21080151 等）。

    mode=1 为平加；层数 × 数值。BRT_SKILL（reduce_type=12）由回合层在
    本次行动后消耗 1 层，避免跨回合无限累计。
    """
    total = 0
    for attr, mode, val, n in _order108_entries(data, actor):
        if attr != COMBO_ATTR_CODE or mode != 1:
            continue
        total += val * n
    return total


# ---------------- 天气条件增益族（order 39）----------------
# 结构：[条件码],[payload],[0],[1],[2]
# 锚点：得寸进尺 200213「天气为雨天，或处于其他水系环境中时，获得双攻+100%」
#       params[0]=5（水）、payload 20230920（order 1 物攻/魔攻，官方已按 100% 展开）
#       「水系环境」在客户端数据里没有独立字段 → 本实现只认雨天，环境部分记 pending。
ORDER_WEATHER_BUFF = 39


def order39_weather_rule(data: EngineData, actor: CombatantState) -> dict | None:
    for base in _bases_of(data, actor, ORDER_WEATHER_BUFF):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 2:
            continue
        payloads = [str(v) for v in groups[1]
                    if isinstance(v, int) and str(v) in data.buffs]
        if not payloads:
            continue
        try:
            elem = int((groups[0] or [0])[0] or 0)
        except (TypeError, ValueError, IndexError):
            elem = 0
        return {"element_code": elem, "payloads": payloads}
    return None


def order39_parse_base(data: EngineData, base: dict) -> dict | None:
    """order 39 单个 base → {element_code, payloads, effect_payloads}。

    与 order39_weather_rule 的差异：payload 同时收 buff 与 effect
    （救生员 2039006 的 payload 是 effect 1043014，而不是 buff）。
    """
    groups = [(bp.get("params") or []) for bp in (base or {}).get("buffbase_param") or []]
    if len(groups) < 2:
        return None
    try:
        elem = int((groups[0] or [0])[0] or 0)
    except (TypeError, ValueError, IndexError):
        elem = 0
    buff_payloads = [str(v) for v in groups[1]
                     if isinstance(v, int) and str(v) in data.buffs]
    effect_payloads = [str(v) for v in groups[1]
                       if isinstance(v, int) and str(v) in data.effects]
    if not buff_payloads and not effect_payloads:
        return None
    return {"element_code": elem, "payloads": buff_payloads,
            "effect_payloads": effect_payloads}


def order39_condition_holds(data: EngineData, element_code: int, field) -> bool:
    """order 39 条件码是否成立。

    - 5 = 雨天（weather=rain）或水系环境（水）；
    - 16 = 霞光梦境（weather=aurora_dream，E0 desc：200339 幸福铃音
      「天气为霞光梦境时」——order39 参数位用 16，不是 WEATHER_CONF.id 18）；
    - 其余按同名系别环境（如 3 = 草系环境，秋收 200317）。
    """
    weather = getattr(field, "weather", None)
    envs = set(getattr(field, "environments", None) or set())
    code = int(element_code or 0)
    if code == 5 and weather == "rain":
        return True
    if code == 16:
        return weather == "aurora_dream"
    elem_zh = next((z for z, c in (data.element_zh2code or {}).items()
                    if int(c) == code), None)
    return elem_zh is not None and elem_zh in envs


def order39_base_of_buff(data: EngineData, bdef: dict) -> dict | None:
    """buff 定义 → 其 order 39 base（没有则 None）。"""
    for base_id in (bdef or {}).get("buff_base_ids") or []:
        base = (data.buff_bases or {}).get(str(base_id))
        if base and int(base.get("buffbase_order") or 0) == ORDER_WEATHER_BUFF:
            return base
    return None


# ---------------- 场下回合末触发族（order 71）----------------
# 结构：[payload 列表], [目标码]
# 目标码（E0 desc 交叉）：
#   0 = 自己（场下持有者）：自发电 200168「在场下时回合结束时攻击提升10%」→
#       base 2071002 [20010010, 20010020],[0]（物攻/魔攻 +10%）
#   4 = 场上的己方精灵：救生员 200373「回合结束时，若场上的己方精灵处于水系环境
#       且生命低于 50%，自己立即替换该精灵」→ base 2071004 [20390060],[4]
#       → 20390060 的 base 2039006 是 order 39（水系条件码 5）→ payload effect
#       1043014（order 43，阈值 5000=50%）→ buff 20480171（order 48，[6] 替换）。
# 黑魔法生命吸收 2071003 [1005010, 20010706],[0] 同为 0（自己）。
ORDER_BENCH_TURN_END = 71
ORDER71_TARGET_SELF = 0
ORDER71_TARGET_ACTIVE = 4


def order71_rule(base: dict) -> dict | None:
    """order 71 base → {payloads, target}；形状不符返回 None。"""
    groups = [(bp.get("params") or []) for bp in (base or {}).get("buffbase_param") or []]
    if not groups:
        return None
    payloads = [str(v) for v in groups[0] if isinstance(v, int)]
    try:
        target = int((groups[1] or [0])[0] or 0) if len(groups) > 1 else 0
    except (TypeError, ValueError, IndexError):
        target = 0
    return {"payloads": payloads, "target": target}


# order 48（BFT_PET_TRANSE）param[0] 模式（E0 表对照）：
#   3 = 脱离（正常离场）；1 = 紧急脱离；5 = 返场；6 = 立即替换（救生员/星地善良）
# 返场 = DESC_NOTE_CONF 1024（E0）「精灵离场，并立即入场。本回合入场的精灵免疫此效果。」
ORDER_PET_TRANSE = 48
TRANSE_RETURN = 5
TRANSE_REPLACE = 6


def _order48_mode_of_buff(data: EngineData, buff_id: str) -> set[int]:
    bdef = data.buffs.get(str(buff_id)) or {}
    out: set[int] = set()
    for base_id in bdef.get("buff_base_ids") or []:
        base = (data.buff_bases or {}).get(str(base_id))
        if not base or int(base.get("buffbase_order") or 0) != ORDER_PET_TRANSE:
            continue
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if groups and groups[0]:
            try:
                out.add(int(groups[0][0] or 0))
            except (TypeError, ValueError):
                continue
    return out


def is_return_buff(data: EngineData, buff_id: str) -> bool:
    """该 buff 是否 order48 mode=5 的返场标记（远程访问 7110370 等 cm=9 引用）。"""
    return TRANSE_RETURN in _order48_mode_of_buff(data, buff_id)


def is_cute_order_buff(data: EngineData, buff_id: str) -> bool:
    """该 buff 是否 order102（萌化）族（退化 7020770 的 21020040 等 cm=9 引用）。"""
    bdef = data.buffs.get(str(buff_id)) or {}
    for base_id in bdef.get("buff_base_ids") or []:
        base = data.buff_bases.get(str(base_id)) or {}
        if int(base.get("buffbase_order") or 0) == ORDER_102:
            return True
    return False


def order48_buff_ids(data: EngineData, actor: CombatantState, mode: int) -> list[str]:
    """持有者身上 order48 param[0]=mode 的 buff id 列表（按携带顺序）。"""
    out: list[str] = []
    for b in getattr(actor, "active_buffs", []) or []:
        if mode in _order48_mode_of_buff(data, b.buff_id):
            out.append(str(b.buff_id))
    return out


def order48_return(data: EngineData, actor: CombatantState) -> bool:
    """actor 身上是否有 order 48 param[0]=5 的返场标记。"""
    return bool(order48_buff_ids(data, actor, TRANSE_RETURN))


def order48_self_replace(data: EngineData, actor: CombatantState) -> bool:
    """actor 身上是否有 order 48（BFT_PET_TRANSE）param[0]=6 的替换标记。"""
    return bool(order48_buff_ids(data, actor, TRANSE_REPLACE))


def consume_order48(data: EngineData, actor: CombatantState, mode: int) -> int:
    """消耗 order48 mode 标记（移除对应 buff），返回移除数量。"""
    from . import buffs as _bm48
    ids = order48_buff_ids(data, actor, mode)
    for bid in ids:
        _bm48.remove_buff(actor, bid)
    return len(ids)


# ---------------- 首次行动加成族（order 15）----------------
# 结构：[系别码列表],[0],[0],[0],[0],[1],[1],[0]
# 锚点：噼啪！200162「入场后首次行动，所选技能使用次数+1」（desc E0；无能量部分）
ORDER_FIRST_ACTION = 15


def order15_first_action(data: EngineData, actor: CombatantState) -> bool:
    """仅「首次/本回合」型（第 7 组=1）返回 True；持续型由 order15_rule 处理。"""
    rule = order15_rule(data, actor)
    return bool(rule and rule["first_only"])


# ---------------- 回复/能量改写族（order 34）----------------
# 结构：[模式],[数值],[flag]
# 锚点：盗魂铃 200322 [0],[-4],[0]「在场时自己回复的能量-4」
#       伪造账单 7180350 [1],[-30000],[1]「若敌方本回合回复生命，改为失去2倍（含溢出）」
#   → 模式 0 = 回能减少；模式 1 = 治疗反转：净变化 = +100% + (-300%) = -200%，即失去 2 倍
ORDER_RECOVERY_REWRITE = 34
MODE_ENERGY_PENALTY = 0
MODE_HEAL_REVERSE = 1


def order34_rule(base: dict) -> dict | None:
    """从 BUFFBASE 行直接解析 order 34（apply_buff 时也能用，不依赖 EngineData）。"""
    if not base or int(base.get("buffbase_order") or 0) != ORDER_RECOVERY_REWRITE:
        return None
    groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
    if len(groups) < 2:
        return None
    try:
        mode = int((groups[0] or [0])[0] or 0)
        value = int((groups[1] or [0])[0] or 0)
    except (TypeError, ValueError, IndexError):
        return None
    return {"mode": mode, "value": value}


def order34_heal_reverse_bp(data: EngineData, actor: CombatantState) -> int:
    """身上挂着「治疗反转」时的数值（负数，如 -30000）；无则 0。"""
    for base in _bases_of(data, actor, ORDER_RECOVERY_REWRITE):
        rule = order34_rule(base)
        if rule and rule["mode"] == MODE_HEAL_REVERSE:
            return rule["value"]
    return 0


def order34_energy_penalty(data: EngineData, actor: CombatantState) -> int:
    """回能减少量（正数）；无则 0。"""
    for base in _bases_of(data, actor, ORDER_RECOVERY_REWRITE):
        rule = order34_rule(base)
        if rule and rule["mode"] == MODE_ENERGY_PENALTY:
            return abs(rule["value"])
    return 0


# ---------------- 吸血族（order 54）----------------
# 结构：[0],[0],[模式],[0],[数值]
# 锚点（desc E0）：
#   渴求   200139 → buff 20540030 → base 2054003 [0],[0],[2,3],[0],[5000]  「获得50%吸血」
#   贪婪   7180160 → buff 20540010 → base 2054001 [0],[0],[0],[0],[1000]   「获得100%吸血」
# 两条 desc 与数值联立：base 2054001 以 1/1000 计（1000 = 100%），其余 base 以 1/10000 计
# （2054003 的 5000 = 50%）。只在 2054001 上做 ×10，不做全局单位猜测。
ORDER_DRAIN = 54
DRAIN_FULL_BP_BASES = {"2054001"}      # 该 base 的数值单位是 1/1000


def order54_drain_bp(data: EngineData, actor: CombatantState) -> int:
    """吸血比例（万分比）；无该族返回 0。"""
    best = 0
    for base in _bases_of(data, actor, ORDER_DRAIN):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 5:
            continue
        try:
            value = int((groups[4] or [0])[0] or 0)
        except (TypeError, ValueError, IndexError):
            continue
        bp = value * 10 if str(base.get("id")) in DRAIN_FULL_BP_BASES else value
        best = max(best, bp)
    return best




# ---------------- 同项比对加成族（order 148）----------------
# 结构：[比对项列表 1=系别 2=类型 3=能耗],[payload],[flag]
# 锚点：合拍 200275「本回合与敌方使用的技能在系别/类型/能耗上每有1项相同，
#       回合结束时获得物攻和物防永久+10%」→ payload 20010059
ORDER_MATCH_BONUS = 148


def order148_rule(data: EngineData, actor: CombatantState) -> dict | None:
    for base in _bases_of(data, actor, ORDER_MATCH_BONUS):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 2:
            continue
        aspects = [int(v) for v in groups[0] if isinstance(v, int) and v > 0]
        payloads = [str(v) for v in groups[1]
                    if isinstance(v, int) and str(v) in data.buffs]
        if payloads:
            return {"aspects": aspects or [1, 2, 3], "payloads": payloads}
    return None


def order148_matches(rule: dict, mine: dict, foe: dict) -> int:
    """按比对项计数：1=系别 2=类型 3=能耗。"""
    n = 0
    for a in rule["aspects"]:
        if a == 1 and mine.get("element") and mine.get("element") == foe.get("element"):
            n += 1
        elif a == 2 and mine.get("category") and mine.get("category") == foe.get("category"):
            n += 1
        elif a == 3 and mine.get("cost") is not None and mine.get("cost") == foe.get("cost"):
            n += 1
    return n


# ---------------- 资源转移族（order 109）----------------
# 结构：[payload 效果],[资源类型列表 1=能量 2=生命],[模式],[…],[…]
# 锚点：系统发育 200085 [1081001],[1,2],[1],[1],[1]
#       「获得能量或生命时，会将等量的能量或生命随机分配给场下的精灵」
#       戏耍 200289 [1004114],[2],[-1],[2],[2]
#       「自己无法回复生命，而是将回复生命变为敌方扣除等量生命」
# 即时性在客户端数据里没有字段可证 → 引擎按**回合末结算**（E3，写入 evidence）
ORDER_RESOURCE_MOVE = 109
RES_ENERGY = 1
RES_HP = 2


def order109_rule(data: EngineData, actor: CombatantState) -> dict | None:
    for base in _bases_of(data, actor, ORDER_RESOURCE_MOVE):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 3:
            continue
        res = {int(v) for v in groups[1] if isinstance(v, int) and v > 0}
        try:
            mode = int((groups[2] or [0])[0] or 0)
        except (TypeError, ValueError, IndexError):
            mode = 0
        if res:
            return {"resources": res, "mode": mode}
    return None


# ---------------- 上回合系别条件威力族（order 160）----------------
# 结构：[条件系别码],[0],[0],[威力万分比?],[payload]
# 锚点：冷光源 200316 [15],[0],[0],[3,100],[20642010]
#       「若上回合双方有精灵使用翼系技能，本回合自己携带的冰系技能威力+100%」
#       params[0]=15 = 翼系码（desc 明写翼系）
ORDER_LAST_TURN_ELEMENT = 160
WING_CODE = 15


def order160_active(data: EngineData, actor: CombatantState,
                    last_turn_elements: set[str]) -> bool:
    for base in _bases_of(data, actor, ORDER_LAST_TURN_ELEMENT):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if not groups:
            continue
        try:
            code = int((groups[0] or [0])[0] or 0)
        except (TypeError, ValueError, IndexError):
            code = 0
        zh = {v: k for k, v in (data.element_zh2code or {}).items()}.get(code)
        if zh is None:
            continue
        if zh in last_turn_elements:
            return True
    return False


def order160_payloads(data: EngineData, actor: CombatantState,
                      last_turn_elements: set[str]) -> list[str]:
    """order 160 条件成立时本回合授予自己的 payload buff（热成像/冷光源）。"""
    out: list[str] = []
    for base in _bases_of(data, actor, ORDER_LAST_TURN_ELEMENT):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 5:
            continue
        try:
            code = int((groups[0] or [0])[0] or 0)
        except (TypeError, ValueError, IndexError):
            code = 0
        zh = {v: k for k, v in (data.element_zh2code or {}).items()}.get(code)
        if zh is None or zh not in last_turn_elements:
            continue
        for v in groups[4]:
            if isinstance(v, int) and str(v) in data.buffs:
                out.append(str(v))
    return list(dict.fromkeys(out))


# ---------------- 致死预判族（order 130）----------------
# 结构：[payload 列表]
# 锚点：预警 200222「若敌方技能足够击败自己，回合开始时自己获得速度+50」
#       哨兵 200262 同上 + 行动后脱离（payload 里 20350311 是 order35 的脱离 buff）
# payload 中 1081003 是 effect（标记/条件），只施加其中的 buff。
ORDER_LETHAL_WATCH = 130


def order130_payloads(data: EngineData, actor: CombatantState) -> list[str]:
    out: list[str] = []
    for base in _bases_of(data, actor, ORDER_LETHAL_WATCH):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if not groups:
            continue
        for v in groups[0]:
            if isinstance(v, int) and str(v) in data.buffs:
                out.append(str(v))
    return out


# ---------------- 迸发延长族（order 101）----------------
# 结构：[延长次数],[0],[0]
# 锚点：连续负荷 200219「自己技能的迸发效果延长1回合」→ params[0]=1
ORDER_BURST_EXTEND = 101


def order101_extend(data: EngineData, actor: CombatantState) -> int:
    total = 0
    for base in _bases_of(data, actor, ORDER_BURST_EXTEND):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if not groups:
            continue
        try:
            total += max(0, int((groups[0] or [0])[0] or 0))
        except (TypeError, ValueError, IndexError):
            continue
    return total


def burst_left(actor: CombatantState) -> int:
    """剩余可用迸发次数；未初始化视为 1（兼容技能即时赋予的迸发）。"""
    return int(actor.ability_state.get("burst_left", 1) or 0)


# ---------------- 守护技减伤（Skill_Type=3）----------------
# 守护技 desc 统一写法「减伤X%，应对攻击：…」，减伤值在 order 11 params[4]（负数万分比）。
# 语义为「本回合」减伤 → 由 turn 在行动时登记、回合末移除（buff 本身无时长字段）。
# 守护技「本回合」类 buff 的族：减伤(order11) 与 保命(order38)
DEFENSE_TEMP_ORDERS = (ORDER_DAMNUM_CHANGE, ORDER_FATAL_SAVE)


def damage_reduction_base(buff_id: str, data: EngineData) -> bool:
    """该 buff 是否属于守护技的「本回合」临时效果（减伤 / 保命）。"""
    bdef = data.buffs.get(str(buff_id))
    if not bdef:
        return False
    for x in bdef.get("buff_base_ids") or []:
        base = data.buff_bases.get(str(x))
        if base and int(base.get("buffbase_order") or 0) in DEFENSE_TEMP_ORDERS:
            return True
    return False


def buff_fatal_save_limit(data: EngineData, actor: CombatantState) -> int | None:
    """身上是否挂着 order38 的「保命」buff（如血气 20380110），返回可用次数。"""
    for b in getattr(actor, "active_buffs", []) or []:
        bdef = data.buffs.get(b.buff_id)
        if not bdef:
            continue
        for x in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(x))
            if not base or int(base.get("buffbase_order") or 0) != ORDER_FATAL_SAVE:
                continue
            groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
            limit = 1
            if len(groups) > 1:
                try:
                    limit = max(1, int((groups[1] or [1])[0] or 1))
                except (TypeError, ValueError, IndexError):
                    limit = 1
            return limit
    return None


def consume_buff_fatal_save(data: EngineData, actor: CombatantState) -> None:
    """用掉一次：order38 保命 buff 扣 1 层（化茧 2 层可触发 2 次）。"""
    from . import buffs as _bm

    for b in list(getattr(actor, "active_buffs", []) or []):
        bdef = data.buffs.get(b.buff_id)
        if not bdef:
            continue
        if any((data.buff_bases.get(str(x)) or {}).get("buffbase_order") == ORDER_FATAL_SAVE
               for x in bdef.get("buff_base_ids") or []):
            stacks = int(getattr(b, "stacks", 1) or 1) - 1
            if stacks <= 0:
                _bm.remove_buff(actor, b.buff_id)
            else:
                b.stacks = stacks
            return


def damage_reduction_heals(data: EngineData, defender: CombatantState) -> bool:
    """order 11 params[5]=1：减免的伤害转为回复（无畏之心应对！变体 2011014，desc E0）。"""
    for b in getattr(defender, "active_buffs", []) or []:
        bdef = data.buffs.get(b.buff_id)
        if not bdef:
            continue
        for x in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(x))
            if not base or int(base.get("buffbase_order") or 0) != ORDER_DAMNUM_CHANGE:
                continue
            groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
            if len(groups) > 5:
                try:
                    if int((groups[5] or [0])[0] or 0) == 1:
                        return True
                except (TypeError, ValueError, IndexError):
                    continue
    return False


# ---------------- 槽位级技能修正（order 108 code1/2 + order 120 授予）----------------
# order 108 是"技能属性修正"族，属性码：1=威力 2=能耗 4=先手度（先手挂精灵，见上）
# order 120 是"把 payload 授予某个技能位"的包装：轴承支撑/减压阀 → 21200010/21200020
# 槽位 buff 存于 MoveSlot.slot_buffs（只作用于该技能位，跨回合保留）
SLOT_ATTR_POWER = 1
SLOT_ATTR_COST = 2
ORDER_SLOT_GRANT = 120


def slot_attr_sum(buff_ids) -> dict[int, int]:
    """从 buff id 列表解析 order108 的属性修正（不依赖 EngineData，纯查表由调用方给）。"""
    return {}


def slot_mods(data: EngineData, slot) -> tuple[int, int]:
    """返回 (威力平加, 能耗变化)，来自该槽位挂的 order108 buff。"""
    power = 0
    cost = 0
    if slot is None:
        return 0, 0
    for bid, stacks in (getattr(slot, "slot_buffs", {}) or {}).items():
        bdef = data.buffs.get(str(bid))
        if not bdef:
            continue
        for x in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(x))
            if not base or int(base.get("buffbase_order") or 0) != ORDER_PRIORITY_MOD:
                continue
            groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
            if len(groups) < 4:
                continue
            try:
                code = int((groups[0] or [0])[0] or 0)
                val = int((groups[3] or [0])[0] or 0)
            except (TypeError, ValueError, IndexError):
                continue
            n = int(stacks or 1)
            if code == SLOT_ATTR_POWER:
                power += val * n
            elif code == SLOT_ATTR_COST:
                cost += val * n
    return power, cost


def order120_payloads(data: EngineData, buff_id: str) -> list[str]:
    """order 120：该 buff 要授予技能位的 payload 列表。"""
    bdef = data.buffs.get(str(buff_id))
    if not bdef:
        return []
    out: list[str] = []
    for x in bdef.get("buff_base_ids") or []:
        base = data.buff_bases.get(str(x))
        if not base or int(base.get("buffbase_order") or 0) != ORDER_SLOT_GRANT:
            continue
        for p in base.get("buffbase_param") or []:
            for v in p.get("params") or []:
                if isinstance(v, int) and str(v) in data.buffs:
                    out.append(str(v))
    return out


# ---------------- 按层数加连击族（order 91）----------------
# 结构：[0],[监视 buff 列表],[每 N 层],[payload],[目标码 1=自己 2/4=敌方]
# 锚点（E0 desc）：
#   侵蚀 200204 [20070010],[1],[21080150],[4]「敌方每有1层中毒，自己连击数+1」
#   自由飘 200183 [萌化×7],[1],[21080151×3],[1]「自己每层萌化，连击数+3」
#   多维击打 7190260 [20940010/11],[4],[21080050],[2]「敌方每层星陨，本次连击+1」
# payload 都是 order108 属性码 3（连击数），出现次数即加点数。
ORDER_COMBO_PER_STACK = 91
COMBO_ATTR_CODE = 3


def _combo_payload_value(data: EngineData, payloads: list[str]) -> int:
    """payload 里 order108 属性码 3 的合计点数。"""
    total = 0
    for pid in payloads:
        bdef = data.buffs.get(str(pid))
        if not bdef:
            continue
        for x in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(x))
            if not base or base.get("buffbase_order") != ORDER_PRIORITY_MOD:
                continue
            groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
            if len(groups) < 4:
                continue
            try:
                if int((groups[0] or [0])[0] or 0) != COMBO_ATTR_CODE:
                    continue
                total += int((groups[3] or [0])[0] or 0)
            except (TypeError, ValueError, IndexError):
                continue
    return total


def order91_combo_bonus(data: EngineData, actor: CombatantState,
                        enemy: CombatantState, move=None) -> int:
    """按监视 buff 层数给本次行动加连击数（含技能自带行，如多维击打）。"""
    bases = list(_bases_of(data, actor, ORDER_COMBO_PER_STACK))
    for ref in getattr(move, "effects", []) or []:
        bdef = data.buffs.get(str(ref.get("effect_id")))
        if not bdef:
            continue
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if base and base.get("buffbase_order") == ORDER_COMBO_PER_STACK:
                bases.append(base)
    total = 0
    for base in bases:
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 5:
            continue
        watch = [str(v) for v in groups[1] if isinstance(v, int)]
        payloads = [str(v) for v in groups[3] if isinstance(v, int)]
        if not watch or not payloads:
            continue
        try:
            scope = int((groups[4] or [0])[0] or 0)
        except (TypeError, ValueError, IndexError):
            scope = 0
        target = actor if scope == 1 else enemy
        stacks = sum(int(b.stacks) for b in getattr(target, "active_buffs", [])
                     if b.buff_id in watch)
        if not stacks:
            continue
        # params[2]=每 N 层：玩家池三例 desc 都是"每1层"，按 desc 执行（E0 文本优先）
        total += stacks * _combo_payload_value(data, payloads)
    return total


# ---------------- 位次变化触发族（order 106）----------------
# 结构：[payload 列表],[模式 1=本技能 / 2=该技能]
# 锚点：齿轮扭矩 7070020 [21080281×3],[1]「每回合位置发生变化时，本技能威力永久+15」
#       （21080281 = order108 code1 威力+5，×3 = +15）
#       机械变式 200197 [21080040],[2]「位置变化时该技能能耗永久-1」
ORDER_POSITION_CHANGE = 106


def order106_payloads(data: EngineData, move) -> list[str]:
    """该技能是否带「位次变化」规则；返回要授予槽位的 payload 列表。"""
    out: list[str] = []
    for ref in getattr(move, "effects", []) or []:
        bdef = data.buffs.get(str(ref.get("effect_id")))
        if not bdef:
            continue
        for x in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(x))
            if not base or int(base.get("buffbase_order") or 0) != ORDER_POSITION_CHANGE:
                continue
            for p in base.get("buffbase_param") or []:
                for v in p.get("params") or []:
                    if isinstance(v, int) and str(v) in data.buffs:
                        out.append(str(v))
    return out


# ---------------- 跨精灵技能传递（order 87，过山车 7070290 / 1087001）----------------
# 结构：无参数；官方 desc（E0）「使己方队伍中的所有精灵携带的技能跨精灵向下移动
# 1 个位置」。按队伍顺序把每只精灵的技能槽拍平为 24 位，向下 1 位、末尾回卷
# （方向/环绕沿用传动 order115 的 E3 口径）。
ORDER_CROSS_PET_GEARSHIFT = 87


def cross_pet_gearshift(data: EngineData, team: list, log=None) -> int:
    """order 87：全队携带技能跨精灵向下移动 1 位（同 _swap_skill_identity 字段）。"""
    flat = [(c, s) for c in team
            for s in (getattr(c, "move_slots", []) or [])
            if getattr(s, "move", None) is not None]
    n = len(flat)
    if n < 2:
        return 0
    fields = ("move", "use_count", "entry_count", "counter_successes",
              "ko_count", "original_move", "energy_rule_delta",
              "energy_rule_reset_at")
    snap = [{f: getattr(s, f) for f in fields} for _, s in flat]
    for i, (_, s) in enumerate(flat):
        src = snap[(i - 1) % n]
        for f in fields:
            setattr(s, f, src[f])
    # order 106：位置变化触发 payload（与传动实现同一口径）
    for c, s in flat:
        payloads = order106_payloads(data, s.move)
        feat: list[str] = []
        for base in _bases_of(data, c, ORDER_POSITION_CHANGE):
            for p in base.get("buffbase_param") or []:
                for v in p.get("params") or []:
                    if isinstance(v, int) and str(v) in data.buffs:
                        feat.append(str(v))
        for pid in payloads + feat:
            s.slot_buffs[pid] = int(s.slot_buffs.get(pid, 0)) + 1
    if log:
        log({"kind": "cross_pet_gearshift",
             "order": [(c.instance_id, s.slot_index, s.move.skill_id)
                       for c, s in flat],
             "evidence": "E0 7070290 desc 跨精灵向下移动1位；方向/环绕同 order115 E3"})
    return n


# ---------------- 复制增益族（order 84）----------------
# 结构：[4],[-1],[0],[0],[1],[0],[0]
# 锚点：衡量 200221「入场时复制敌方的增益；在场时若敌方获得增益自己也会获得」（desc E0）
# params 位语义未逐位解出 → 行为按 desc 实现：只复制 polarity=positive 的 buff
ORDER_COPY_BUFFS = 84


def order84_active(data: EngineData, actor: CombatantState) -> bool:
    for _ in _bases_of(data, actor, ORDER_COPY_BUFFS):
        return True
    return False


# ---------------- 按血量条件族（order 43 / ET_BUFF_BY_HP）----------------
# 结构（E0）：[阈值万分比],[高于阈值载荷],[高于目标码],[低于阈值载荷],[低于目标码]
# 载荷元素：buff id → 施加 1 层（出现次数即层数）；effect id → 递归执行（可继续按阈值分支）。
# 目标码是官方占位技能 2999xxx 的 desc：299901 对自己赋予 BUFF / 299902 对对手赋予 BUFF /
# 299903 对自己赋予 EFFECT / 299904 对对手赋予 EFFECT；1 = 施法者自身（result_target_type=1，E2）。
# 锚点：极限撕裂 1043003「生命高于 50% → 使用后自己获得双攻 -50%」
#         = [5000],[物攻降×5, 魔攻降×5],[299901],[0],[0]
#       撕咬 1043002「生命低于 50% → 本次技能连击数 +2」= [5000],[0],[299903],[1032002],[299903]
#       困兽 1043009「生命低于 50% → 本次攻击吸血 50%」= [5000],[0],[299901],[20540023],[299901]
#       嫁祸 1043005 → 1043006 → 1043007「每失去 25% 生命连击 +2」= 逐档链式阈值行
# 旧版把 299901/299903 当"比较码"：只有单侧锚点时恰好成立，双侧行会取错分支
# （困兽低血不触发、高血反而触发），且低于阈值一侧直接挂 buff 的形态（1043007）被丢弃。
ORDER_BY_HP = 43
TARGET_SELF_BUFF = 299901
TARGET_ENEMY_BUFF = 299902
TARGET_SELF_EFFECT = 299903
TARGET_ENEMY_EFFECT = 299904
_ENEMY_TARGET_CODES = (TARGET_ENEMY_BUFF, TARGET_ENEMY_EFFECT)


def _hp_branch(data: EngineData, payload: list, scope) -> dict:
    buffs, effects = [], []
    for v in payload:
        s = str(v)
        if s in data.buffs:
            buffs.append(s)
        elif s in data.effects:
            effects.append(s)
    return {"buffs": buffs, "effects": effects,
            "target": "enemy" if scope in _ENEMY_TARGET_CODES else "self"}


def order43_parse(data: EngineData, groups: list) -> dict | None:
    """order 43 参数组 → {threshold, above, below}；形状不符返回 None。"""
    if len(groups) < 3 or not isinstance(groups[1], list):
        return None
    try:
        threshold = int((groups[0] or [0])[0] or 0)
    except (TypeError, ValueError, IndexError):
        return None
    below_payload = groups[3] if len(groups) > 3 and isinstance(groups[3], list) else []
    above_scope = groups[2][0] if len(groups) > 2 and groups[2] else TARGET_SELF_BUFF
    below_scope = groups[4][0] if len(groups) > 4 and groups[4] else TARGET_SELF_EFFECT
    return {"threshold": threshold,
            "above": _hp_branch(data, groups[1], above_scope),
            "below": _hp_branch(data, below_payload, below_scope)}


def order43_branch(actor: CombatantState, rule: dict) -> tuple[str, dict]:
    """按当前生命取分支：高于阈值 → ("above", 载荷)，否则 ("below", 载荷)。

    官方文案只写"高于/低于"，等于阈值时归 below。
    """
    hp_bp = actor.hp * 10000 // max(1, actor.max_hp)
    name = "above" if hp_bp > rule["threshold"] else "below"
    return name, rule[name]


def order43_hp_rule(data: EngineData, move, *, moments=None) -> dict | None:
    """技能是否带「按血量条件」规则（取首个 order 43 引用）。

    `moments` 给定时只取这些 cast_moment 的引用：turn 侧只处理解释器在 moment=11
    不执行的 cm=7 行（撕咬连击 / 困兽吸血要在伤害计算前就位），cm=11 行交给
    effect_orders 的同一解析，避免同一行施加两次。
    """
    if move is None:
        return None
    for ref in getattr(move, "effects", []) or []:
        if moments is not None and ref.get("cast_moment") not in moments:
            continue
        eff = data.effects.get(str(ref.get("effect_id")))
        if not eff or int(eff.get("effect_order") or 0) != ORDER_BY_HP:
            continue
        groups = [(p.get("params") or []) for p in (eff.get("effect_param") or [])]
        rule = order43_parse(data, groups)
        if rule:
            return rule
    return None


# ---------------- buff 转化族（order 42 / ET_BUFF_CONVERT）----------------
# 结构：[范围码],[来源列表 or 模式],[payload],[上限],[0]
# 已解子模式（毒雾 7120130「将敌方所有增益转化为相同层数中毒」）：
#   [2],[1],[20070010],[99],[0] → 范围=敌方、模式 1=所有正向增益、payload=中毒
# 印记转化：焚毁/焚尽/焚烧烙印由 effect_orders 通用分支处理；食腐 1042018
# 按 desc 直接逐层回复自己（见 effect_orders 的 1042018 分支）。
ORDER_BUFF_CONVERT = 42
CONVERT_MODE_POSITIVE = 1


def order42_convert_rule(data: EngineData, move) -> dict | None:
    """技能带 order42 且属「所有增益→单一 buff」子模式时返回规则。"""
    for ref in getattr(move, "effects", []) or []:
        eff = data.effects.get(str(ref.get("effect_id")))
        if not eff or int(eff.get("effect_order") or 0) != ORDER_BUFF_CONVERT:
            continue
        groups = [(p.get("params") or []) for p in (eff.get("effect_param") or [])]
        if len(groups) < 3:
            continue
        try:
            scope = int((groups[0] or [0])[0] or 0)
            mode = int((groups[1] or [0])[0] or 0)
            cap = int((groups[3] or [99])[0] or 99) if len(groups) > 3 else 99
        except (TypeError, ValueError, IndexError):
            continue
        payload = [str(v) for v in groups[2]
                   if isinstance(v, int) and str(v) in data.buffs]
        if mode != CONVERT_MODE_POSITIVE or not payload:
            continue
        return {"scope": scope, "payloads": payload, "cap": cap}
    return None


# ---------------- order 40 守护者：其他己方每层萌化 → 全技能能耗 ----------------
# 200109 守护者：己方其他精灵每有 1 层萌化，自己入场时全技能能耗 -1。
# 数据：20400130 [watch:21020010..21020080],[5,1],[20320380],[0],[2],[0]
# threshold=1 表示按层数（每 1 层），payload 20320380 是 order32 能耗 -1。
ORDER_CHECK_BUFF_LAYER = 40
GUARDIAN_WATCH = {"21020010", "21020020", "21020030", "21020040",
                  "21020050", "21020060", "21020080"}


def order40_guardian_stacks(data: EngineData, owner: CombatantState,
                            allies: list[CombatantState]) -> list[tuple[str, int]]:
    """返回 [(payload_buff_id, stacks)]；没有萌化/不是守护者行 → []。"""
    out: list[tuple[str, int]] = []
    for b in getattr(owner, "active_buffs", []) or []:
        bdef = data.buffs.get(b.buff_id)
        if not bdef:
            continue
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if not base or int(base.get("buffbase_order") or 0) != ORDER_CHECK_BUFF_LAYER:
                continue
            groups = [(p.get("params") or []) for p in base.get("buffbase_param") or []]
            if len(groups) < 3:
                continue
            watch = {str(v) for v in groups[0] if isinstance(v, int)}
            if not (watch & GUARDIAN_WATCH):
                continue
            threshold = 1
            if len(groups[1]) >= 2 and int(groups[1][0] or 0) == 5:
                threshold = int(groups[1][1] or 1)
            total = 0
            for ally in allies:
                if ally is owner:
                    continue
                for ab in getattr(ally, "active_buffs", []) or []:
                    if ab.buff_id in watch:
                        total += int(ab.stacks or 0)
            if total <= 0:
                continue
            stacks = total if threshold == 1 else (1 if total >= threshold else 0)
            if stacks <= 0:
                continue
            payloads = [str(v) for v in groups[2]
                        if isinstance(v, int) and str(v) in data.buffs]
            for pid in payloads:
                out.append((pid, stacks))
    return out


# ---------------- 场上不同种类计数 → 属性层数（order 158）----------------
# 结构（E0 参数 + desc 锚定）：[统计源],[模式],[0],[1],[payload],[每单位层],[属性码],[施加/移除]
#   200309 守护之心 2158001 [0,1,0,1,20010056,1,[7,8],0]
#          desc「双方场上每有1种不同的增益，自己获得物防+20%」
#   200310 和弦共振 2158003 [26,0,0,1,20011588,1,[5,6],0]
#          desc「双方场上每有1种不同的印记，自己获得魔攻+50%」
#   [0]=0 增益 / 26 印记；[1]=1 按不同种类数；[1]=2 为指定 buff 列表（护犊/换牙
#   已按 desc 单独实现，这里不重复）；[7]=1 是对偶「移除」规则（effect 1004125/1004138）。
ORDER_COUNT_SCALE = 158
COUNT_SOURCE_GAIN = 0
COUNT_SOURCE_MARK = 26


def count_scale_rules(data: EngineData, owner: CombatantState) -> list[dict]:
    """解析持有者身上的 order158 施加规则（只返回 mode=1 的计数型）。"""
    out: list[dict] = []
    for b in getattr(owner, "active_buffs", []) or []:
        bdef = data.buffs.get(b.buff_id)
        if not bdef:
            continue
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if not base or int(base.get("buffbase_order") or 0) != ORDER_COUNT_SCALE:
                continue
            groups = [(p.get("params") or []) for p in base.get("buffbase_param") or []]
            if len(groups) < 8:
                continue
            if int((groups[7] or [0])[0] or 0) == 1:
                continue                      # 对偶移除规则
            # [3]=1 是「按场上不同种类计数」；[1] 是统计源细分位，不是模式
            mode = int((groups[3] or [0])[0] or 0)
            if mode != 1:
                continue                      # 指定列表模式由 feature 级 desc 实现
            source = int((groups[0] or [0])[0] or 0)
            per = int((groups[5] or [1])[0] or 1)
            payloads = [str(v) for v in groups[4]
                        if isinstance(v, int) and str(v) in data.buffs]
            if payloads:
                out.append({"source": source, "per": per,
                            "payloads": payloads, "base_id": str(base_id)})
    return out


def field_kind_count(data: EngineData, combatants: list[CombatantState],
                     source: int) -> int:
    """双方场上不同种类数：source=0 增益 / 26 印记（官方 BUFF_TYPE 轴）。"""
    ids: set[str] = set()
    for c in combatants:
        for b in getattr(c, "active_buffs", []) or []:
            bd = data.buffs.get(b.buff_id) or {}
            polarity = str(bd.get("polarity") or "")
            if source == COUNT_SOURCE_MARK:
                ok = polarity == "mark" or (not polarity and str(bd.get("type_id")) == "4")
            else:
                ok = polarity == "positive" or (not polarity and str(bd.get("type_id")) == "1")
            if ok:
                ids.add(str(b.buff_id))
    return len(ids)


# ---------------- 等级变化 / 等级阈值（order 167 / 168）----------------
# order 167：payload 为等级变化量（23000100=+1、23000091=+1、23032730=-10）。
#   order 17 的 buff 把 payload 展开成这些 buff（200327 的 39 个 23000100 = 初始+39）。
# order 168：[阈值],[模式],[payload],[0],[2],[N]
#   阈值>1：当前等级低于阈值时保持 payload（200327/200328/280041 的 <80 受伤+40/30%）；
#   阈值==1 且 [1]=3：每提升 1 级获得 payload（280041「每提升1级物攻+5%」）。
ORDER_LEVEL_CHANGE = 167
ORDER_LEVEL_THRESHOLD = 168


def level_change_of(data: EngineData, buff_def: dict) -> int | None:
    params = _base_params(data, buff_def, ORDER_LEVEL_CHANGE)
    if not params or not params[0]:
        return None
    try:
        return int(params[0])
    except (TypeError, ValueError):
        return None


def apply_level_buffs(data: EngineData, owner: CombatantState,
                      log=None) -> int:
    """把 active_buffs 里 order167 尚未折算的层数应用到 level。

    返回本次等级净变化。正增长累计到 ability_state['level_gain_total']，
    供 order168 的「每提升 1 级」规则读取。
    """
    applied = owner.ability_state.setdefault("level_buff_applied", {})
    total = 0
    for b in getattr(owner, "active_buffs", []) or []:
        bdef = data.buffs.get(b.buff_id)
        if not bdef:
            continue
        step = level_change_of(data, bdef)
        if not step:
            continue
        have = int(applied.get(b.buff_id, 0) or 0)
        stacks = int(getattr(b, "stacks", 1) or 1)
        if stacks <= have:
            continue
        delta = step * (stacks - have)
        owner.level = max(1, int(owner.level) + delta)
        applied[b.buff_id] = stacks
        if delta > 0:
            owner.ability_state["level_gain_total"] = (
                int(owner.ability_state.get("level_gain_total", 0)) + delta)
        total += delta
        if log:
            log({"kind": "level_change", "instance_id": owner.instance_id,
                 "buff_id": b.buff_id, "delta": delta, "level": owner.level,
                 "evidence": "E0 order167 payload + desc"})
    return total


def level_threshold_rules(data: EngineData, owner: CombatantState) -> list[dict]:
    """解析 order168：返回 [{threshold, payloads, per_gain}]。"""
    out: list[dict] = []
    for b in getattr(owner, "active_buffs", []) or []:
        bdef = data.buffs.get(b.buff_id)
        if not bdef:
            continue
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if not base or int(base.get("buffbase_order") or 0) != ORDER_LEVEL_THRESHOLD:
                continue
            groups = [(p.get("params") or []) for p in base.get("buffbase_param") or []]
            if len(groups) < 3:
                continue
            try:
                threshold = int((groups[0] or [0])[0] or 0)
            except (TypeError, ValueError):
                continue
            raw = groups[2] if isinstance(groups[2], list) else []
            payloads = [str(v) for v in raw
                        if isinstance(v, int) and str(v) in data.buffs]
            if not payloads:
                continue
            mode = int((groups[1] or [0])[0] or 0) if groups[1] else 0
            out.append({"threshold": threshold, "mode": mode,
                        "payloads": payloads, "base_id": str(base_id),
                        "per_gain": threshold <= 1 and mode == 3})
    return out


# ---------------- 未使用过的槽位技能 → 能耗下降（order 119）----------------
# 结构（E0 参数）：[槽位号 1-based], [payload buff 列表]
#   四轴机床 200229：2119002 [4], [21080041×3]
#   payload 21080041 → order108 [属性码2=能耗, mode1, 1, -1]，3 份 = 能耗 -3。
#   条件：该精灵本场尚未使用过这个槽位的技能（desc「若释放的4号位技能为
#   该精灵未使用过的技能」）。
ORDER_SLOT_UNUSED_COST = 119


def order119_cost_down(data: EngineData, owner: CombatantState, slot) -> int:
    if slot is None or int(getattr(slot, "use_count", 0) or 0) > 0:
        return 0
    want_slot = int(getattr(slot, "slot_index", -1)) + 1
    if want_slot <= 0:
        return 0
    refs: list[int] = []
    fid = getattr(owner, "ability_id", None)
    feat = data.features.get(str(fid)) if fid else None
    for ref in (feat.effects if feat else None) or []:
        refs.append(int(ref.get("effect_id") or 0))
    refs.extend(int(b.buff_id) for b in (getattr(owner, "active_buffs", []) or [])
                if str(b.buff_id).isdigit())
    seen: set[str] = set()
    total = 0
    for eid in refs:
        key = str(eid)
        if key in seen:
            continue
        seen.add(key)
        bdef = data.buffs.get(key)
        if not bdef:
            continue
        for base_id in bdef.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if not base or int(base.get("buffbase_order") or 0) != ORDER_SLOT_UNUSED_COST:
                continue
            groups = [(p.get("params") or []) for p in base.get("buffbase_param") or []]
            if len(groups) < 2:
                continue
            try:
                slot_no = int((groups[0] or [0])[0] or 0)
            except (TypeError, ValueError):
                continue
            if slot_no != want_slot:
                continue
            for v in groups[1] or []:
                payload = data.buffs.get(str(v))
                if not payload:
                    continue
                for pb_id in payload.get("buff_base_ids") or []:
                    pbase = data.buff_bases.get(str(pb_id)) or {}
                    if int(pbase.get("buffbase_order") or 0) != ORDER_PRIORITY_MOD:
                        continue
                    pg = [(p.get("params") or []) for p in pbase.get("buffbase_param") or []]
                    if len(pg) < 4 or not pg[0] or int(pg[0][0] or 0) != 2:
                        continue
                    try:
                        total += int((pg[2] or [1])[0] or 1) * int((pg[3] or [1])[0] or 1)
                    except (TypeError, ValueError):
                        continue
    return total


# ---------------- 按指定 buff 层数计数的通用 order 40 ----------------
# 结构（E0 参数）：[watch 列表],[5,每 N 层],[payload 列表],[模式],[目标码],[0]
#   宇宙之眼 200323：20401120 [星陨印记×2],[5,1],[20011609 物防+10%],[1],[4 敌方]
#     desc「敌方每有1层星陨印记，自己获得物防+10%」
#   守护者/护犊/地系友善/抗性皮肤等同族条目由各自 feature 级或 on_enter 逻辑处理；
#   这里只做「目标=敌方」的动态计数刷新（不触碰 target 2/5/6 的既有实现）。
ORDER_WATCH_ENEMY = 4


GUARDIAN_PAYLOAD = "20320380"


def order40_watch_rules(data: EngineData, owner: CombatantState) -> list[dict]:
    out: list[dict] = []
    for base in _bases_of(data, owner, ORDER_CHECK_BUFF_LAYER):
        groups = [(p.get("params") or []) for p in base.get("buffbase_param") or []]
        if len(groups) < 5:
            continue
        try:
            target = int((groups[4] or [0])[0] or 0)
        except (TypeError, ValueError):
            continue
        if target not in (ORDER_WATCH_ENEMY, 2):
            continue
        per_group = groups[1] if isinstance(groups[1], list) else []
        if len(per_group) < 2:
            continue
        try:
            per = int(per_group[1] or 0)
        except (TypeError, ValueError):
            continue
        if per <= 0:
            continue
        watch = [str(v) for v in groups[0] if isinstance(v, int) and v]
        # payload 只取第 3 组；_payload_of 会把 watch 列表也扫进来，
        # 曾导致 200243 的 35 个覆盖 buff 被当成 payload 清空。
        payloads = [str(v) for v in groups[2]
                    if isinstance(v, int)
                    and (str(v) in data.buffs or str(v) in data.effects)]
        if not (watch and payloads):
            continue
        # 计数来源：target=4 是敌方场上；target=2 绝大多数是自身/己方计数
        # （未来可期 20010300、冷冻 20680200、离岸流 23105510 等），海象冰屋
        # 的 20580010 走「自己赋予的冻结」累计，守护者只在入场结算一次。
        scope = "enemy"
        if target == 2:
            if "20580010" in watch:
                scope = "freeze_given"
            elif set(watch) & GUARDIAN_WATCH and GUARDIAN_PAYLOAD in payloads:
                scope = "guardian"
            else:
                scope = "self"
        try:
            mode = int((groups[5] or [0])[0] or 0) if len(groups) > 5 else 0
        except (TypeError, ValueError, IndexError):
            mode = 0
        out.append({"watch": watch, "per": per, "target": target,
                    "scope": scope, "payloads": payloads,
                    "mode": mode, "base_id": str(base.get("id"))})
    return out


# order40 天气条件监听（target=1）：watch 里的天气标记 buff 实际存在时，
# 正规则 +1 施加 payload；天气消失时由本模块移除。锚点（E0 desc）：
#   流沙统治者 200298 [20320490],[5,1] → 20641430 速度+50
#   滴眼液     200144 [20230030],[5,1] → 20641440 水系吸血100%
#   冰雪魂魄   200311 [20171230],[5,1] → 20231260 冰系威力+100%
ORDER40_WEATHER_WATCH = {
    "20230030": "rain",
    "20320490": "sandstorm",
    "20171230": "snowstorm",
    # 20173420(雷鸣) 由 200303 专属分支处理，避免与 order64 目标码 2 重复施加
}


def order40_weather_rules(data: EngineData, owner: CombatantState) -> list[dict]:
    out: list[dict] = []
    for base in _bases_of(data, owner, ORDER_CHECK_BUFF_LAYER):
        groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
        if len(groups) < 5:
            continue
        try:
            target = int((groups[4] or [0])[0] or 0)
            sign = int((groups[1] or [0])[1] or 1) if len(groups[1] or []) > 1 else 1
        except (TypeError, ValueError, IndexError):
            continue
        if target != 1 or sign <= 0:
            continue
        watch = [str(v) for v in groups[0] if isinstance(v, int)]
        weather = next((ORDER40_WEATHER_WATCH[x] for x in watch
                        if x in ORDER40_WEATHER_WATCH), None)
        if not weather:
            continue
        payloads = [str(v) for v in groups[2]
                    if isinstance(v, int) and str(v) in data.buffs]
        # 只接管简单自增益：payload 全是 buff，且不包含另一个 order40 规则容器
        if not payloads or len(payloads) != len(groups[2]):
            continue
        has_rule_container = False
        for pid in payloads:
            for bid in (data.buffs.get(pid) or {}).get("buff_base_ids") or []:
                b = data.buff_bases.get(str(bid)) or {}
                if int(b.get("buffbase_order") or 0) == ORDER_CHECK_BUFF_LAYER:
                    has_rule_container = True
        if has_rule_container:
            continue
        out.append({"weather": weather, "payloads": payloads,
                    "base_id": str(base.get("id") or ""),
                    "watch": watch})
    return out


def watched_stacks(target: CombatantState | None, watch: list[str]) -> int:
    total = 0
    for b in getattr(target, "active_buffs", []) or []:
        if b.buff_id in watch:
            total += int(getattr(b, "stacks", 1) or 1)
    return total


# ---------------- 目标 buff 层数 → 技能威力（order 63）----------------
# 结构（E0 参数）：[0],[0],[0],[watch buff 列表],[2],[0],[0],[1],[0],[2],[每层万分比]
#   坠星 280011：2063013 [20940010 星陨印记],[2],…,[2000]
#   desc「敌方每有1层星陨印记，自己的技能威力+20%」→ 层数 × 2000bp。
ORDER_TARGET_BUFF_POWER = 63


def target_buff_power_bp(data: EngineData, actor: CombatantState,
                         target: CombatantState, move=None) -> int:
    bp = 0
    for base in _bases_of(data, actor, ORDER_TARGET_BUFF_POWER):
        groups = [(p.get("params") or []) for p in base.get("buffbase_param") or []]
        if len(groups) < 11:
            continue
        watch = [str(v) for v in groups[3] if isinstance(v, int) and v]
        if target is None:
            continue
        try:
            per = int((groups[10] or [0])[0] or 0)
        except (TypeError, ValueError):
            per = 0
        if per <= 0:
            continue
        if watch:
            stacks = sum(int(getattr(b, "stacks", 1) or 1)
                         for b in getattr(target, "active_buffs", []) or []
                         if b.buff_id in watch)
        else:
            # 变形活画 200243：2063008 第 3 组为空，组 4=2 / 组 7=1 / 组 9=2
            # 表示「敌方全部正向增益层数」；空 watch 的其它形态不猜。
            shape_ok = (len(groups) > 9
                        and int((groups[4] or [0])[0] or 0) == 2
                        and int((groups[7] or [0])[0] or 0) == 1
                        and int((groups[9] or [0])[0] or 0) == 2)
            if not shape_ok:
                continue
            stacks = sum(int(getattr(b, "stacks", 1) or 1)
                         for b in getattr(target, "active_buffs", []) or []
                         if str((data.buffs.get(str(b.buff_id)) or {})
                                .get("polarity") or "") == "positive")
        bp += stacks * per
    return bp


# ---------------- 技能额外释放族（order 15）----------------
# 结构（E0 参数 + BUFF_CONF desc 对照）：
#   [系别码列表],[0],[0],[0],[0],[额外次数],[是否仅首次/本回合],[蓄力完成时],[0]
#   20150060 双刃「技能可以释放2次」       [0],…,[1],[0]  → 持续：每次释放 +1
#   20150070 噼啪「下次技能可以额外释放1次」 [系别列表],…,[1],[1] → 仅一次
#   20150080 积蓄「每层蓄力…额外释放1次」   [系别列表],…,[1],[0],[1] → 蓄力释放时
#   20150010 轻盈「能量上限为0，每次选择的技能会被释放2次」 与双刃同构
ORDER_EXTRA_RELEASE = 15


def order15_rule(data: EngineData, actor: CombatantState) -> dict | None:
    """返回 {elements, extra, first_only, charge_only}；无规则返回 None。"""
    for base in _bases_of(data, actor, ORDER_EXTRA_RELEASE):
        groups = [(p.get("params") or []) for p in base.get("buffbase_param") or []]
        if len(groups) < 7:
            continue
        try:
            elems = [int(v) for v in groups[0] if isinstance(v, int) and v > 0]
            extra = int((groups[5] or [1])[0] or 1)
            first_only = int((groups[6] or [0])[0] or 0)
            charge_only = (int((groups[7] or [0])[0] or 0)
                           if len(groups) > 7 else 0)
        except (TypeError, ValueError, IndexError):
            continue
        if extra <= 0:
            continue
        return {"elements": elems, "extra": extra,
                "first_only": bool(first_only),
                "charge_only": bool(charge_only),
                "base_id": str(base.get("id"))}
    return None


# ---------------- 按携带技能系别数展开（effect order 64）----------------
# effect 轴 order64（type=3）：[系别码],[0],[0],[0],[payload 列表],[299901]
#   200111 溶解扩散 [12 毒],[20350350]  「每携带1个毒系技能，水系技能使敌方中毒1层」
#   280022 溶解腐蚀 [12 毒],[20350351×2]「每携带1个毒系技能，水系技能使敌方中毒2层」
#   200120 冻土     [9 冰],[20230571]  「每携带1个冰系技能，地系技能威力+10%」
# 语义：入场时按「携带该系技能数 × payload 重复次数」施加规则 buff。
ORDER_CARRIER_COUNT = 64


def carrier_count_rules(data: EngineData, owner: CombatantState) -> list[dict]:
    fid = getattr(owner, "ability_id", None)
    if not fid:
        row = (data.petbase or {}).get(str(getattr(owner, "species_id", ""))) or {}
        fid = row.get("pet_feature")
    feat = data.features.get(str(fid)) if fid else None
    out: list[dict] = []
    for ref in (feat.effects if feat else []) or []:
        row = data.effects.get(str(ref.get("effect_id")))
        if not row or int(row.get("effect_order") or 0) != ORDER_CARRIER_COUNT:
            continue
        groups = [(p.get("params") or []) for p in row.get("effect_param") or []]
        if len(groups) < 5:
            continue
        try:
            code = int((groups[0] or [0])[0] or 0)
        except (TypeError, ValueError):
            continue
        if not (1 <= code <= 20):
            continue
        payloads = [str(v) for v in groups[4]
                    if isinstance(v, int) and str(v) in data.buffs]
        if payloads:
            out.append({"element_code": code, "payloads": payloads})
    return out


def carrier_skill_count(data: EngineData, owner: CombatantState,
                        element_code: int) -> int:
    zh = next((z for z, c in (data.element_zh2code or {}).items()
               if int(c) == int(element_code)), None)
    if not zh:
        return 0
    return sum(1 for ms in (getattr(owner, "move_slots", []) or [])
               if getattr(ms.move, "element", None) == zh)


# ---------------- effect 轴 order 34：入场欠账（系别/类别/聚能/应对）----------------
# 结构（E0 参数 + desc）：[系别码 或 0],[0],[类别码 0/2/3],[倍数],[payload 列表],
#   [299901 己方],[−1],[变体 1=应对 / 3=敌方聚能或换人]
#   200110/200153/280005/280037：系别技能次数 → 能耗/威力
#   200172 定向精炼 [0,0,3,…]：己方防御技能次数 → 机械/地系威力
#   200181 拨浪鼓   [0,0,2,…]：己方状态技能次数 → 毒/萌系威力
#   200178 身经百练 [0,0,0,…,1]：己方应对次数
#   200160/280036   [21,0,0,…,3]：敌方聚能+换人次数
KIND_CODE = {1: "attack", 2: "status", 3: "defense"}


def entry34_rules(data: EngineData, owner: CombatantState) -> list[dict]:
    fid = getattr(owner, "ability_id", None)
    if not fid:
        row = (data.petbase or {}).get(str(getattr(owner, "species_id", ""))) or {}
        fid = row.get("pet_feature")
    feat = data.features.get(str(fid)) if fid else None
    out: list[dict] = []
    for ref in (feat.effects if feat else []) or []:
        row = data.effects.get(str(ref.get("effect_id")))
        if (not row or int(row.get("effect_order") or 0) != 34
                or int(row.get("type") or 0) != 3):
            continue
        groups = [(p.get("params") or []) for p in row.get("effect_param") or []]
        if len(groups) < 6:
            continue
        try:
            elem = int((groups[0] or [0])[0] or 0)
            kind_code = int((groups[2] or [0])[0] or 0)
            per = int((groups[3] or [1])[0] or 1)
            variant = int((groups[7] or [0])[0] or 0) if len(groups) > 7 else 0
        except (TypeError, ValueError):
            continue
        payloads = [str(v) for v in groups[4]
                    if isinstance(v, int) and str(v) in data.buffs]
        if not payloads:
            continue
        out.append({"element_code": elem,
                    "kind": KIND_CODE.get(kind_code, ""),
                    "per": max(1, per), "variant": variant,
                    "payloads": payloads})
    return out


def entry34_count(data: EngineData, rule: dict, side, enemy_side) -> int:
    if rule["variant"] == 1:
        return int(getattr(side, "counters", 0) or 0)
    if rule["variant"] == 3:
        return int(getattr(enemy_side, "gathers", 0) or 0) + \
            int(getattr(enemy_side, "switches", 0) or 0)
    if rule["kind"]:
        return int((getattr(side, "kind_uses", {}) or {}).get(rule["kind"], 0))
    if rule["element_code"] > 0:
        zh = next((z for z, c in (data.element_zh2code or {}).items()
                   if int(c) == int(rule["element_code"])), None)
        if not zh:
            return 0
        return int((getattr(side, "element_uses", {}) or {}).get(zh, 0))
    return 0
