"""通用 Buff 族执行器：读 buff_family_schemas.yaml，按声明执行。

设计原则（避免作坊式硬编码）：
- 族语义 = schema（参数位布局 + 操作列表），加新族只改 yaml
- 引擎只提供原子操作表 OPS；结构不符时记 schema_mismatch，不静默不错读
- 三种模式：instant（即时执行）/ after_skill（技能后）/ passive（查询式）

用法：
    dsl = BuffDsl(data)
    dsl.run_instant(owner, enemy, ctx_log)          # order 17 等
    dsl.run_after_skill(owner, enemy, move, log)    # order 35
    dsl.query(owner, "damage_taken_mult")           # order 11 等查询

字段取值统一走 `_val(grp, spec)`：spec 为 int 取组首值，为 "i.j" 取第 i 组第 j 值。
"""

from __future__ import annotations

from typing import Any, Callable

from .data import EngineData
from .state import CombatantState

# 模式常量
MODE_AUTO = "auto"          # 自动生成的族：按 schema 的 trigger + apply_payload 执行
MODE_INSTANT = "instant"
MODE_AFTER_SKILL = "after_skill"
MODE_PASSIVE = "passive"

# 技能类别码（order 35 skill_kind 位）
_KIND_MAGIC = 3          # "魔法攻击类技能"（毒毒爪 desc）
# 目标码（order 35 target 位）
_TARGET_SELF = {0, 1}    # 自己（0：迅捷/助燃/裁决；1：TargetChooseType TCT_MYSELF）
_TARGET_ALL_ENEMIES = 3  # "给所有对手"（毒毒粉 desc）


def _val(params: list[list], spec) -> Any:
    """按 schema 取值：int → 组首值；"i.j" → 第 i 组第 j 项。"""
    try:
        if isinstance(spec, str) and "." in spec:
            i, j = (int(x) for x in spec.split("."))
            return params[i][j]
        return params[int(spec)][0]
    except (IndexError, TypeError, ValueError):
        return None


class BuffDsl:
    """声明式 Buff 族执行器。"""

    def __init__(self, data: EngineData, rng=None):
        self.data = data
        self.rng = rng
        self.schemas: dict[str, dict] = (getattr(data, "buff_family_schemas", None)
                                         or {})
        # 反向索引：buff_id → [(order, base_row)]
        self._by_buff: dict[str, list[tuple[int, dict]]] = {}
        for bid, bdef in data.buffs.items():
            rows: list[tuple[int, dict]] = []
            for base_id in bdef.get("buff_base_ids") or []:
                base = data.buff_bases.get(str(base_id))
                if base:
                    rows.append((int(base.get("buffbase_order") or 0), base))
            if rows:
                self._by_buff[bid] = rows

    # ---------- 公共入口 ----------

    def family_of(self, buff_id: str) -> dict | None:
        for order, _ in self._by_buff.get(buff_id) or []:
            sch = self.schemas.get(str(order))
            if sch:
                return {**sch, "order": order}
        return None

    def run_instant(self, owner: CombatantState, enemy: CombatantState,
                    log: Callable[[dict], None],
                    effect_exec: Callable[..., None] | None = None,
                    state=None, side_id: str | None = None) -> int:
        """即时族（order 17 等）：持有者身上每个匹配 buff 执行一次。

        state/side_id 供目标选择器（order17 第 3 组=100：己方场下能量最少的精灵）
        读取队伍；缺省时该选择器无目标（记 dsl_selector_no_target）。
        """
        done = 0
        for buff in list(getattr(owner, "active_buffs", [])):
            # 冥暗诅咒 7170370：20173820（trigger_type=60）表示「下回合末」，
            # 持续 2 回合：挂载当回合 remaining_turns=2 时不触发，下一回合末
            # 递减到 1 后执行 ref 20173830（+3 能量），再下一回合到期移除。
            if (buff.buff_id == "20173820"
                    and getattr(buff, "remaining_turns", None) is not None
                    and int(buff.remaining_turns) > 1):
                continue
            for order, base in self._by_buff.get(buff.buff_id) or []:
                sch = self.schemas.get(str(order))
                if not sch or sch.get("mode") != MODE_INSTANT:
                    continue
                if not self._arity_ok(sch, base, buff.buff_id, log):
                    continue
                for op in sch.get("ops") or []:
                    if op.get("op") == "apply_ref":
                        done += self._op_apply_ref(op, base, buff, owner, enemy,
                                                   log, effect_exec,
                                                   state=state, side_id=side_id)
        return done

    def _sources(self, owner: CombatantState) -> list:
        """规则来源 = 已挂载 buff + 特性行静态引用（未挂载载体，stacks=1）。

        特性行 cast_moment/trigger_type 非 None 的 buff 不会被 on_enter 挂载
        （如 280001 浪潮 order35 tt=12），但规则本身是数据，必须参与 DSL 结算。
        """
        from .buffs import BuffInstance
        buffs = list(getattr(owner, "active_buffs", []))
        seen = {getattr(b, "buff_id", None) for b in buffs}
        removed = getattr(owner, "ability_state", {}).get("removed_buffs") or set()
        fid = getattr(owner, "ability_id", None)
        if not fid:
            row = self.data.petbase.get(str(getattr(owner, "species_id", ""))) or {}
            fid = row.get("pet_feature")
        feat = self.data.features.get(str(fid)) if fid else None
        for ref in (feat.effects if feat else []) or []:
            bid = str(ref.get("effect_id"))
            if bid in seen or bid in removed or bid not in self.data.buffs:
                continue
            seen.add(bid)
            bdef = self.data.buffs[bid]
            buffs.append(BuffInstance(
                buff_id=bid, name_zh=bdef.get("name") or bid,
                polarity=str(bdef.get("polarity") or "neutral"),
                stacks=1, max_stacks=int(bdef.get("add_max") or 99),
                source_uid=owner.instance_id, params=[]))
        return buffs

    def run_after_skill(self, owner: CombatantState, enemy: CombatantState,
                        move, log: Callable[[dict], None],
                        effect_exec: Callable[[str], None] | None = None,
                        type_mult: float | None = None) -> int:
        """技能后族（order 35）：系别/技能类别匹配则施加 payload。"""
        done = 0
        for buff in self._sources(owner):
            for order, base in self._by_buff.get(buff.buff_id) or []:
                sch = self.schemas.get(str(order))
                if not sch or sch.get("mode") != MODE_AFTER_SKILL:
                    continue
                if not self._arity_ok(sch, base, buff.buff_id, log):
                    continue
                for op in sch.get("ops") or []:
                    if op.get("op") == "after_skill_payload":
                        done += self._op_after_skill(op, base, buff, owner, enemy,
                                                     move, log, type_mult, effect_exec)
        return done

    def run_auto(self, owner: CombatantState, enemy: CombatantState, hook: str,
                 log: Callable[[dict], None], move=None, slot_no: int | None = None,
                 enemy_switched: bool = False, damaged: bool = False,
                 effect_exec: Callable[[str], None] | None = None) -> int:
        """自动生成族（mode=auto）：按 schema.trigger 匹配 hook 后执行 apply_payload。

        这是「工业化」的核心：族只要在 yaml 里声明 trigger + payload_params，
        不需要为每族写 Python。条件位支持：系别过滤 / 技能位次 / 敌方换人 / 受伤与否。
        """
        done = 0
        for buff in self._sources(owner):
            for order, base in self._by_buff.get(buff.buff_id) or []:
                sch = self.schemas.get(str(order))
                if not sch or sch.get("mode") != MODE_AUTO:
                    continue
                if sch.get("trigger") != hook:
                    continue
                if not self._arity_ok(sch, base, buff.buff_id, log):
                    continue
                for op in sch.get("ops") or []:
                    if op.get("op") != "apply_payload":
                        continue
                    done += self._op_apply_payload(
                        op, base, buff, owner, enemy, move, slot_no,
                        enemy_switched, damaged, log, effect_exec)
        return done

    def _op_apply_payload(self, op: dict, base: dict, buff, owner, enemy, move,
                          slot_no, enemy_switched, damaged, log,
                          effect_exec) -> int:
        grp = [(p.get("params") or []) for p in (base.get("buffbase_param") or [])]
        payload_idx = [int(i) for i in (op.get("payload_params") or [])]
        elem_i = op.get("element_param")
        count_i = op.get("count_param")

        # 条件 1：系别过滤（element_code 位与技能系别一致）
        if elem_i is not None:
            want = _val(grp, elem_i)
            code = self.data.element_zh2code.get(move.element or "") if move else None
            if want != code:
                return 0
        # 条件 2：技能位次（op.slot_param 指向的位 == 当前槽位 1-based）
        slot_i = op.get("slot_param")
        if slot_i is not None and slot_no is not None:
            if _val(grp, slot_i) != slot_no:
                return 0
        # 条件 3：敌方换人 / 受伤
        if op.get("require_enemy_switched") and not enemy_switched:
            return 0
        if op.get("require_damaged") is not None and bool(op["require_damaged"]) != damaged:
            return 0

        stacks = 1
        if count_i is not None:
            v = _val(grp, count_i)
            if isinstance(v, int) and 0 < v <= 99:
                stacks = v

        applied = 0
        for idx in payload_idx:
            for v in (grp[idx] if idx < len(grp) else []):
                pid = str(v)
                bdef = self.data.buffs.get(pid)
                if bdef:
                    from . import buffs as bufmod
                    base_row = self.data.buff_bases.get(
                        str((bdef.get("buff_base_ids") or [None])[0]))
                    bufmod.apply_buff(owner, bdef, base_row, stacks=stacks,
                                      source_uid=owner.instance_id)
                    log({"kind": "auto_payload_applied", "order": base.get("buffbase_order"),
                         "buff_id": buff.buff_id, "payload": pid,
                         "name": bdef.get("name"), "stacks": stacks})
                    applied += 1
                elif pid in self.data.effects:
                    if effect_exec:
                        effect_exec(pid)
                    log({"kind": "auto_payload_effect", "order": base.get("buffbase_order"),
                         "buff_id": buff.buff_id, "effect_id": pid})
                    applied += 1
        return applied

    def query(self, owner: CombatantState, op_name: str,
              move=None) -> list[dict]:
        """查询式族（order 11/64/1/40）：返回各来源的解析结果。"""
        out: list[dict] = []
        for buff in getattr(owner, "active_buffs", []):
            for order, base in self._by_buff.get(buff.buff_id) or []:
                sch = self.schemas.get(str(order))
                if not sch or sch.get("mode") != MODE_PASSIVE:
                    continue
                for op in sch.get("ops") or []:
                    if op.get("op") != op_name:
                        continue
                    params = base.get("buffbase_param") or []
                    grp = [(p.get("params") or []) for p in params]
                    out.append({
                        "order": order, "base_id": base.get("id"),
                        "buff_id": buff.buff_id, "stacks": buff.stacks,
                        "params": grp, "op": op, "move": move,
                    })
        return out

    # ---------- 原子操作 ----------

    def _op_apply_ref(self, op: dict, base: dict, buff, owner, enemy,
                      log, effect_exec, state=None, side_id: str | None = None) -> int:
        grp = [(p.get("params") or []) for p in (base.get("buffbase_param") or [])]
        payloads = [int(v) for v in (grp[0] if grp else []) if isinstance(v, int)]
        value_bp = _val(grp, op.get("value_bp", 1))
        # order 17 第 3 组是目标/模式码（desc 交叉，E0）：
        #   0 = 自己；1 = 自己（储备金 20176330×5 → 物攻 +50%，按载体层数）；
        #   2 = 敌方（毒蘑菇 200158 / 吸积盘 200189 / 蚀刻 200187 / 幸福铃音 200339）；
        #   100 = 己方场下能量最少的精灵（灯笼果 7030660，E0 desc）
        target_code = _val(grp, 2) or 0
        if target_code == 100:
            target = None
            if state is not None and side_id is not None:
                side = state.sides[side_id]
                bench = [c for c in side.team
                         if c is not side.active and c.is_alive()]
                if bench:
                    target = min(bench, key=lambda c: int(c.energy or 0))
            if target is None:
                log({"kind": "dsl_selector_no_target", "buff_id": buff.buff_id,
                     "selector": 100,
                     "evidence": "E0 灯笼果 desc 己方场下能量最少的精灵"})
                return 0
        else:
            target = enemy if target_code == 2 else owner
        mult = (max(1, int(getattr(buff, "stacks", 1) or 1))
                if op.get("scale_by_stacks") else 1)
        if not payloads:
            return 0
        # 概率位（10000 = 100%）：有 rng 就真掷，没 rng（纯审计）按必中并记录
        if isinstance(value_bp, int) and 0 < value_bp < 10000:
            if self.rng is None:
                log({"kind": "dsl_probability_no_rng", "buff_id": buff.buff_id,
                     "value_bp": value_bp, "note": "无 rng，按必中处理"})
            elif self.rng.random() * 10000 >= value_bp:
                log({"kind": "dsl_probability_miss", "buff_id": buff.buff_id,
                     "value_bp": value_bp})
                return 0
        from . import buffs as bufmod
        applied = 0
        for ref in payloads:
            ref_s = str(ref)
            bdef = self.data.buffs.get(ref_s)
            if bdef:
                # 重复出现的 payload id = 层数（自发电 -10%×3 / 星陨×2 / 寄生×3）
                base_row = self.data.buff_bases.get(
                    str((bdef.get("buff_base_ids") or [None])[0]))
                bufmod.apply_buff(target, bdef, base_row,
                                  stacks=int(mult), source_uid=owner.instance_id)
                log({"kind": "dsl_ref_applied", "order": base.get("buffbase_order"),
                     "buff_id": buff.buff_id, "ref": ref_s,
                     "ref_name": bdef.get("name"), "stacks": int(mult),
                     "target": target.instance_id})
                applied += 1
                continue
            if ref_s in self.data.effects:
                # order17 的 effect payload 由 FeatureRuntime.on_turn_end 统一执行；
                # DSL 只负责同一族的 buff payload，否则每回合双结算（光合治愈 15%→30%）。
                # 例外：目标选择器 100（灯笼果 7030660，载体 trigger_type=None，
                # FeatureRuntime 不会处理）→ 由这里按选择器目标执行 effect。
                if int(base.get("buffbase_order") or 0) == 17:
                    if target_code == 100 and effect_exec:
                        effect_exec(ref_s, target)
                        log({"kind": "dsl_ref_effect", "order": 17,
                             "buff_id": buff.buff_id, "effect_id": ref_s,
                             "target": target.instance_id,
                             "evidence": "E0 灯笼果 desc 场下能量最少+5"})
                        applied += 1
                    continue
                if effect_exec:
                    effect_exec(ref_s)
                log({"kind": "dsl_ref_effect", "order": base.get("buffbase_order"),
                     "buff_id": buff.buff_id, "effect_id": ref_s})
                applied += 1
                continue
            log({"kind": "dsl_ref_missing", "buff_id": buff.buff_id, "ref": ref_s})
        if applied:
            # order17 载体是一次性计数器：buff_group_reduce 13 且 param[0]!=999
            # 表示结算后消耗（储备金 20176330 [1,99]）；999 = 常驻（GM被动等）
            carrier = self.data.buffs.get(str(buff.buff_id)) or {}
            for red in carrier.get("buff_group_reduce") or []:
                rp = red.get("reduce_param") or []
                if (red.get("reduce_type") == 13 and rp and rp[0] != 999
                        and int(base.get("buffbase_order") or 0) == 17):
                    bufmod.remove_buff(owner, str(buff.buff_id))
                    log({"kind": "dsl_holder_consumed",
                         "buff_id": buff.buff_id,
                         "evidence": "E0 buff_group_reduce 13 一次性载体"})
                    break
        return applied

    def _op_after_skill(self, op: dict, base: dict, buff, owner, enemy,
                        move, log, type_mult: float | None = None,
                        effect_exec: Callable[[str], None] | None = None) -> int:
        grp = [(p.get("params") or []) for p in (base.get("buffbase_param") or [])]
        elem_code = _val(grp, op.get("element", 0))
        kind_code = _val(grp, op.get("skill_kind", 1))
        _pi = int(op.get("payload", 4))
        payload = grp[_pi] if 0 <= _pi < len(grp) else None
        target_code = _val(grp, op.get("target", 5))
        # params[3]==1 = 「造成克制伤害后」才触发（裁决/滋养/点燃/净化 五行 E0）
        require_effective = len(grp) > 3 and _val(grp, 3) == 1
        if require_effective and not (type_mult is not None and type_mult >= 2):
            return 0

        # 系别过滤：0 = 任意
        if isinstance(elem_code, int) and elem_code:
            code = self.data.element_zh2code.get(move.element or "")
            if code != elem_code:
                return 0
        # 技能类别过滤：0 = 任意；3 = 魔法攻击类（毒毒爪 desc）
        if isinstance(kind_code, int) and kind_code == _KIND_MAGIC:
            if move.category != "magic":
                return 0
        if payload is None:
            return 0
        # payload 位可能是列表（裁决 [1019002, 20011601] = 回2能量 + 攻防速+20%）
        payloads = payload if isinstance(payload, list) else [payload]
        # target 位：0 = 自己（迅捷/助燃/裁决），3 = 全体对手（毒毒粉/幽火）
        target = owner if target_code in _TARGET_SELF else enemy
        applied = 0
        from . import buffs as bufmod
        for pv in payloads:
            payload_s = str(pv)
            bdef = self.data.buffs.get(payload_s)
            if bdef:
                base_row = self.data.buff_bases.get(
                    str((bdef.get("buff_base_ids") or [None])[0]))
                bufmod.apply_buff(target, bdef, base_row, stacks=1,
                                  source_uid=owner.instance_id)
                applied += 1
                log({"kind": "dsl_after_skill", "order": base.get("buffbase_order"),
                     "buff_id": buff.buff_id, "payload": payload_s,
                     "payload_name": bdef.get("name"), "target": target.instance_id,
                     "element": move.element, "category": move.category})
            elif payload_s in self.data.effects:
                if effect_exec:
                    effect_exec(payload_s)
                    applied += 1
                log({"kind": "dsl_after_skill_effect",
                     "buff_id": buff.buff_id, "effect_id": payload_s})
            else:
                log({"kind": "dsl_payload_missing", "buff_id": buff.buff_id,
                     "payload": payload_s})
        return applied

    def _arity_ok(self, sch: dict, base: dict, buff_id: str,
                  log: Callable[[dict], None]) -> bool:
        need = int(sch.get("arity") or 0)
        have = len(base.get("buffbase_param") or [])
        if have >= need:
            return True
        log({"kind": "schema_mismatch", "buff_id": buff_id,
             "order": base.get("buffbase_order"), "need": need, "have": have})
        return False
