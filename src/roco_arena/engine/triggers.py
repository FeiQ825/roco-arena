"""特性被动触发引擎：官方 BUFFBASE.trigger_type / skill_result.cast_moment 解释器。

官方链路（E0 结构）：
    PETBASE_CONF.pet_feature → SKILL_CONF 特性行(2000xx) → skill_result[].effect_id
    → BUFF_CONF → buff_base_ids → BUFFBASE_CONF.trigger_type + buffbase_param

已解码触发语义（数据交叉验证，E2）：
- BUFFBASE.trigger_type: 7=回合结束(38/91 描述一致), 12=使用技能时(param[0]=系别码过滤),
  60=自己回合结束时返场(3 行, 未实现)
- skill_result.cast_moment: 10=回合末, 11=技能使用时(与 client_trigger_type 一致),
  12=登场时(双极/狮吼), 26=常驻监听(未实现), 其余未知

未解包依赖：特性数值载荷位于未公开被动效果表（1004xxx/1005xxx 家族，如氧循环
param[4]=1005010）；数值走 feature_impl.yaml（E0 描述锚定，明确标注）。
未知触发一律记事件不猜。
"""

from __future__ import annotations

from typing import Any

from .data import EngineData
from . import buffs as bufmod
from .effects import EffectContext, EffectResolver, stat_attrs_of
from .state import BattleState, CombatantState

# 已解码 cast_moment（E2，特性样本验证）
MOMENT_TURN_END = 10
MOMENT_ON_SKILL_USE = 11
MOMENT_ON_ENTER = 12
MOMENT_ALWAYS = 26

# 已解码 BUFFBASE.trigger_type（E2）
TT_TURN_END = 7
TT_ON_SKILL_USE = 12
TT_RETURN = 60

_DECODED_MOMENTS = {MOMENT_TURN_END, MOMENT_ON_SKILL_USE, MOMENT_ON_ENTER, MOMENT_ALWAYS}
_DECODED_TT = {TT_TURN_END, TT_ON_SKILL_USE, TT_RETURN}


class FeatureRuntime:
    """挂在 BattleEngine 上的特性触发层；效果经 EffectResolver 走官方链。"""

    def __init__(self, engine):
        self.engine = engine
        self.resolver = EffectResolver()
        # 仅用于"未触发登场效果"的提示事件去重（信息性），
        # 触发本身不去重：官方"登场时"语义=每次登场都触发（含换人再上场）
        self._present_logged: set[str] = set()

    # ---------------- 数据访问 ----------------
    def feature_of(self, combatant: CombatantState) -> Any | None:
        """特性 MoveDef：显式 ability_id 优先，否则 species_id → PETBASE.pet_feature。"""
        data = self.engine.data
        fid = getattr(combatant, "ability_id", None)
        if not fid:
            row = data.petbase.get(str(getattr(combatant, "species_id", ""))) or {}
            fid = row.get("pet_feature")
        if not fid:
            return None
        return data.features.get(str(fid))

    def _ctx(self, user: CombatantState, target: CombatantState,
             feature, side_id: str | None = None) -> EffectContext:
        return EffectContext(
            user=user, target=target, move=feature, slot=None,
            field=self.engine.state.field, data=self.engine.data,
            rng=self.engine.rng, log=self.engine.log,
            state=self.engine.state, user_side=side_id,
        )

    def _base_trigger(self, data: EngineData, ref: dict) -> dict | None:
        """ref → BUFF_CONF → 首个 BUFFBASE（带 trigger_type 的）。"""
        eid = ref.get("effect_id")
        buff = data.buffs.get(str(eid))
        if not buff:
            return None
        for base_id in buff.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if base and base.get("trigger_type") is not None:
                return base
        return None

    MOMENT_BY_HOOK = {"on_enter": 12, "after_skill_use": 11, "on_turn_end": 10}

    def _fire(self, side_id: str, ref: dict, user: CombatantState,
              target: CombatantState, feature, hook: str) -> None:
        ctx = self._ctx(user, target, feature, side_id=side_id)
        self.engine.log({"kind": "feature_trigger", "side": side_id,
                         "feature_id": feature.skill_id,
                         "feature_name": feature.name_zh, "hook": hook})
        # 特性行不过滤 cast_moment（被动技能语义=特性激活时，由 hook 决定时机）
        self.resolver.resolve(ctx, [ref], moment=None)

    # ---------------- order 17 预载 payload（回合末/入场）----------------
    # 结构（E0 参数）：[payload 列表],[概率万分比],[0/1 按层数],[0]
    #   GM被动 2017017 [1019010],[10000],[0]「回合末恢复10能量」
    #   再生   2017003 [1005005],[10000],[1]「回合结束恢复5%最大生命」
    #   储备金 2017633 [20680251],[10000],[1]（buff 载体 5 层 → 物攻 +50%）
    #   恶龙   2017497 [23032730],[10000],[0]「回合结束等级 -10」
    # trigger_type=7 → 回合末；trigger_type=None → 入场时一次性展开。
    ORDER_PRELUDE = 17

    def _prelude_parts(self, data: EngineData, buff_def: dict):
        """返回 (payload_ids, mode) 或 None。

        groups[2][0] 是目标/模式码（与 desc 交叉，E0）：
          0 = 自己（默认）；1 = 自己且按载体层数展开（储备金 200330）；
          2 = 敌方（毒蘑菇 200158 / 吸积盘 200189 / 蚀刻 200187 /
              幸福铃音 200339 / 扫拖一体 200255 的 desc 均写「敌方…」）。
        """
        for base_id in buff_def.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if not base or int(base.get("buffbase_order") or 0) != self.ORDER_PRELUDE:
                continue
            groups = [(p.get("params") or []) for p in base.get("buffbase_param") or []]
            if not groups:
                continue
            payloads = [int(v) for v in groups[0] if isinstance(v, int)]
            mode = 0
            if len(groups) > 2 and groups[2]:
                try:
                    mode = int(groups[2][0] or 0)
                except (TypeError, ValueError):
                    mode = 0
            return payloads, mode
        return None

    @staticmethod
    def _enemy_target_move(data: EngineData):
        """order17 目标码=2 时让 resolver._targets 选 ctx.target 的 move。

        _targets 用「move.target_code == 9 → 自己，否则 ctx.target」分派；
        feature 行 target_code=9，直接传给 buff 结算会被判成自己。
        """
        for mid in ("7020360",):
            m = data.moves.get(mid)
            if m is not None and getattr(m, "target_code", None) != 9:
                return m
        for m in data.moves.values():
            if getattr(m, "target_code", None) not in (None, 9):
                return m
        return data.moves.get("7020360")

    def _expand_prelude(self, side_id: str, cur: CombatantState,
                        enemy: CombatantState, bdef: dict, stacks: int = 1,
                        feature=None) -> bool:
        data = self.engine.data
        parts = self._prelude_parts(data, bdef)
        if not parts:
            return False
        payloads, mode = parts
        times = max(1, int(stacks)) if mode == 1 else 1
        ctx = self._ctx(cur, enemy, feature or self.feature_of(cur),
                        side_id=side_id)
        if mode == 2:
            ctx.move = self._enemy_target_move(data)
        applied, resolved = [], []
        for pid in payloads:
            key = str(pid)
            if key in data.buffs:
                # 走 resolver：包含属性等级换算（stat_attrs_of）/免疫/萌化等，
                # 与技能施加路径一致；直接 apply_buff 会漏掉 stat stage。
                self.resolver.resolve(
                    ctx, [{"effect_id": key, "level": times}], moment=None)
                applied.append(key)
            elif key in data.effects:
                for _ in range(times):
                    self.resolver.resolve(ctx, [{"effect_id": key}], moment=None)
                resolved.append(key)
        if applied or resolved:
            self.engine.log({"kind": "prelude_payload", "side": side_id,
                             "instance_id": cur.instance_id,
                             "buff_id": str(bdef.get("id")),
                             "buff_payloads": applied, "effects": resolved,
                             "times": times,
                             "evidence": "E0 order17 参数位 + desc"})
            if applied:
                # payload 里的 order167 等级 buff 立即折算（恶龙 +39 / -10）
                from . import buff_orders as _bo_lv
                _bo_lv.apply_level_buffs(data, cur, self.engine.log)
        return True

    def _fire_impl(self, side_id: str, user: CombatantState,
                   target: CombatantState, feature, hook: str,
                   condition: dict) -> None:
        """描述锚定实现（feature_impl.yaml，E0 数值）。"""
        impl = (self.engine.data.feature_impl.get(feature.skill_id) or {}).get(hook)
        if not impl:
            return
        elem_code = impl.get("element_code")
        if elem_code is not None:
            used_code = self.engine.data.element_zh2code.get(condition.get("element_zh"))
            if used_code != elem_code:
                return
        frac = impl.get("heal_fraction_max_hp")
        if frac:
            healed = user.heal(int(user.max_hp * float(frac)))
            self.engine.log({"kind": "impl_effect", "side": side_id,
                             "feature_id": feature.skill_id,
                             "feature_name": feature.name_zh,
                             "effect": "heal_fraction_max_hp",
                             "amount": healed, "evidence": "E0-desc"})

    # ---------------- 钩子 ----------------
    def on_battle_start(self, state: BattleState) -> None:
        for sid in state.side_ids():
            self.on_enter(sid)

    def _immediate_ref(self, data: EngineData, ref: dict) -> bool:
        """ref 是即时型：order1 生命操作 effect（cm=11/12）或 buff 无 trigger_type。"""
        eid = str(ref.get("effect_id") or "")
        eff = (getattr(data, "effects", None) or {}).get(eid)
        if eff is not None:
            # 放开 order1 生命操作（疏松 200005 / 铃兰晚钟 200223 直接用 effect）
            # 与 order18 偷取能量（200155 小偷小摸 / 280015 大捞一笔「入场时偷取
            # 敌方 N 能量」→ 1018xxx）；
            # 1004117（order4）等仍需专门运行时不在此执行。
            # order70：契约的形状 200137（effect 1070001，入场时按咕噜球施加
            # 20011551/52/53，E2 协议样本 battle_1128_module 组6 命中 20011551）。
            # order19：地脉馈赠 280007 的 1019010「立即回复10能量」。
            # order66：盲拧 200170 的 1066001「回合开始打乱技能 + 4号位能耗-4」。
            # order77：图书守卫者 200244 / 构装契约者 200245（魔力值=1 条件 payload）。
            _order = int(eff.get("effect_order") or 0)
            _cm = int(ref.get("cast_moment") or 0)
            if _order in (1, 18, 19, 66, 70, 77):
                return _cm in (0, 11, 12)
            if _order == 16:
                # 随机点数族（游戏的本质 200338/200340=1330003/1330008）：
                # groups[0][0] 是「抽取次数」=1 才是入场随机 buff（对自身）。
                # 1016019（抓到你了，抽取次数 2、目标是敌方）已有专门入场块，
                # 不能在此重复解析，否则会对自身再挂一层冻结。
                try:
                    _times = int((eff.get("effect_param") or [{}])[0]
                                 .get("params", [None])[0] or 0)
                except (TypeError, ValueError, IndexError):
                    _times = 0
                return _times == 1 and _cm in (0, 11, 12)
            return False
        buff = data.buffs.get(eid)
        if not buff:
            return False
        base_ids = buff.get("buff_base_ids") or []
        if not base_ids:
            return False
        for bid in base_ids:
            base = data.buff_bases.get(str(bid))
            if base and base.get("trigger_type") is not None:
                return False
        return True

    def _apply_team_synergy(self, side_id: str, owner: CombatantState,
                            ref: dict) -> bool:
        """队伍组成联动（官方结构 E0）：EFFECT type=3 & param0=系别码(1..20)。

        param 结构 [系别码, …, BUFF引用, 标记]：队伍中该系精灵数 = buff 层数。
        虫群鼓舞（每有1只其他虫系→攻防速+10%）、壮胆（存在虫系→双攻+50%）等。
        层数 = 该系队友数（E0 desc"每有1只"计数口径）。
        """
        data = self.engine.data
        eid = str(ref.get("effect_id") or "")
        # order64 effect（1064001/1064002/1064011）：p0 是「携带该系技能数」
        # 条件，不是队伍系别组成，由 on_enter 的 carrier_count 通用逻辑结算。
        if eid in ("1064001", "1064002", "1064011"):
            return False
        row = data.effects.get(eid)
        if not row or row.get("type") != 3:
            return False
        ps = [p.get("params", [None])[0] for p in (row.get("effect_param") or []) if p.get("params")]
        if not ps or not isinstance(ps[0], int) or not (1 <= ps[0] <= 20):
            return False
        code = ps[0]
        zh = next((z for z, c in data.element_zh2code.items() if c == code), None)
        if not zh:
            return False
        buff_id = next((str(x) for x in ps if str(x) in data.buffs), None)
        if not buff_id:
            return False
        team = self.engine.state.sides[side_id].team
        desc = (self.feature_of(owner).desc if self.feature_of(owner) else "") or ""
        exclude_self = "其他" in desc
        count = sum(1 for c in team
                    if c is not owner or not exclude_self
                    if zh in (data.pet_elements or {}).get(str(c.species_id), []))
        if count <= 0:
            return False
        bdef = data.buffs[buff_id]
        bbase = data.buff_bases.get(str((bdef.get("buff_base_ids") or [None])[0]))
        inst = bufmod.apply_buff(owner, bdef, bbase, stacks=count,
                                 source_uid=owner.instance_id)
        if inst:
            from .effects import apply_stat_attrs
            apply_stat_attrs(owner, stat_attrs_of(data, bdef), stacks=count)
            self.engine.log({"kind": "team_synergy", "side": side_id,
                             "element": zh, "members": count,
                             "buff_id": buff_id, "buff_name": bdef.get("name")})
        return True

    def _handle_container(self, side_id: str, owner: CombatantState,
                          ref: dict) -> None:
        """容器 buff 处理（条件门控版）。

        官方结构：容器 base = [条件选择器, payload 引用列表]（安眠 [3]+[能耗+2, 回合末载体]；
        张弛有度 双分支 [1]/[2]）。条件码语义（哪个码=入夜/周末）尚未解码，
        无证据前**不施加 payload**——按"条件未满足"处理，不假装效果常驻。
        解码 + 时间上下文到位后，在此按条件结算 payload。
        """
        data = self.engine.data
        buff = data.buffs.get(str(ref.get("effect_id")))
        if not buff:
            return
        base_ids = buff.get("buff_base_ids") or []
        if not base_ids:
            return
        gt = getattr(self.engine, "game_time", None) or {}
        # 多分支容器（张弛有度 2133001/2133002）逐分支判定：命中几个执行几个
        for base_id in base_ids:
            base = data.buff_bases.get(str(base_id))
            if not base:
                continue
            cond = None
            payloads = []
            for p in base.get("buffbase_param") or []:
                for x in p.get("params") or []:
                    if isinstance(x, int) and str(x) in data.buffs:
                        payloads.append(x)
                    elif isinstance(x, int) and x != 0 and cond is None:
                        cond = x
            if not payloads:
                continue
            # order 133 条件码（E2：desc 与 payload 对位推出）
            #   1 = 周末（张弛有度 → 双攻+40%） 2 = 其他时间（→ 双防+40%） 3 = 入夜（安眠）
            if base.get("buffbase_order") != 133:
                continue
            if cond == 1:
                ok = bool(gt.get("weekend"))
            elif cond == 2:
                ok = not bool(gt.get("weekend"))
            elif cond == 3:
                ok = bool(gt.get("night"))
            else:
                ok = None
            if ok is False:
                self.engine.log({"kind": "feature_condition_false", "side": side_id,
                                 "condition_code": cond, "payloads": payloads,
                                 "game_time": gt, "evidence": "E2 order 133"})
                continue
            if ok is None:
                self.engine.log({"kind": "feature_condition_pending", "side": side_id,
                                 "condition_code": cond, "payloads": payloads,
                                 "note": "条件码不在 1/2/3 内，未施加"})
                continue
            for pid in payloads:
                from .effects import EffectContext
                ctx = EffectContext(
                    user=owner, target=owner, move=data.moves.get("7020360"),
                    slot=None, field=self.engine.state.field, data=data,
                    rng=self.engine.rng,
                    log=lambda e, _s=side_id: self.engine.log({**e, "side": _s}),
                    state=self.engine.state, user_side=side_id,
                )
                self.engine.effect_resolver.resolve(ctx, [{"effect_id": str(pid)}],
                                                    moment=None)
            self.engine.log({"kind": "feature_condition_met", "side": side_id,
                             "condition_code": cond, "payloads": payloads,
                             "game_time": gt, "evidence": "E2 order 133"})

    # cm=24「携带技能状态」可挂载的 buff 族：消费者只读 active_buffs / _bases_of。
    # 未列入的：
    #   117/52/43/42/106/91/76/62/37/8 —— 消费端自带 move.effects 自读，挂载会双计；
    #   150 —— 选择分支载荷（choices.yaml 选择系统处理）；
    #   100/17/151 —— 需额外展开路径，见各自实现/未解事项。
    _SKILL_CARRIER_ORDERS = {
        6, 17, 19, 35, 40, 53, 64, 67, 68, 73, 89, 93, 100, 132, 142, 151, 160,
    }

    def _mount_skill_state_carriers(self, side_id: str,
                                    cur: CombatantState) -> None:
        """挂载真实技能自带的常驻状态载体（cast_moment=24）。

        例如冷冻 7090500 → 20680190(68)+20401170(40)，恋恋不舍 7160440 →
        20680240(68)+20401190(40)，借用 7020841 → 21320010(132)，
        双联脉冲 7110350 → 20930100(93) 等。
        选择分支载荷是 order150，不在此挂载。
        """
        data = self.engine.data
        removed = cur.ability_state.get("removed_buffs") or set()
        present = {str(b.buff_id) for b in (cur.active_buffs or [])}
        for slot in getattr(cur, "move_slots", []) or []:
            for ref in getattr(slot.move, "effects", None) or []:
                if int(ref.get("cast_moment") or 0) != 24:
                    continue
                bid = str(ref.get("effect_id") or "")
                if not bid or bid in removed or bid in present:
                    continue
                bdef = data.buffs.get(bid)
                if not bdef:
                    continue
                orders = {
                    int((data.buff_bases.get(str(x)) or {}).get("buffbase_order") or 0)
                    for x in bdef.get("buff_base_ids") or []
                }
                if not (orders & self._SKILL_CARRIER_ORDERS):
                    continue
                base = data.buff_bases.get(
                    str((bdef.get("buff_base_ids") or [None])[0]))
                stacks = int(ref.get("level") or 1)
                inst = bufmod.apply_buff(cur, bdef, base, stacks=stacks,
                                         source_uid=cur.instance_id)
                if inst is not None:
                    present.add(bid)
                    self.engine.log({"kind": "skill_state_mounted",
                                     "side": side_id,
                                     "target": cur.instance_id,
                                     "buff_id": bid, "stacks": inst.stacks,
                                     "move": slot.move.skill_id,
                                     "orders": sorted(orders),
                                     "evidence": "E0 skill_result cm=24"})

    def _expand_skill_preludes(self, side_id: str, cur: CombatantState) -> None:
        """cm=24 技能状态带 order17 预载 payload（trigger_type=None）：入场一次性展开。

        例：分光 7060280 → 20173640（18 个 order23 系别标记）；蓝移 7190530 →
        23190533。tt=7 的（水波术 20172340 / 抛石 20172360）由 on_turn_end 展开，
        不在此处理。同一 buff 每只精灵只展开一次（ability_state.prelude_applied）。
        """
        data = self.engine.data
        state = self.engine.state
        enemy_side = state.opponent_of(side_id)
        enemy = state.sides[enemy_side].active
        done = cur.ability_state.setdefault("prelude_applied", set())
        for slot in getattr(cur, "move_slots", []) or []:
            for ref in getattr(slot.move, "effects", None) or []:
                if int(ref.get("cast_moment") or 0) != 24:
                    continue
                bid = str(ref.get("effect_id") or "")
                b17 = data.buffs.get(bid)
                if not b17 or not self._prelude_parts(data, b17):
                    continue
                if self._base_trigger(data, ref) is not None:
                    continue     # tt=7 等由 on_turn_end 处理
                if bid in done:
                    continue
                done.add(bid)
                self.engine.log({"kind": "skill_prelude", "side": side_id,
                                 "buff_id": bid, "move": slot.move.skill_id,
                                 "evidence": "E0 order17 技能载体入场展开"})
                self._expand_prelude(side_id, cur, enemy, b17,
                                     feature=self.feature_of(cur))

    def on_enter(self, side_id: str) -> None:
        """登场时：即时型 ref（目标 buff 所有 base 无 trigger_type）入场即挂，含换人再上场。

        官方"首次登场"类（如疏松 200005）需单独去重语义，待结构解码后实现。
        """
        state = self.engine.state
        cur = state.sides[side_id].active
        # 本回合入场记录：DESC_NOTE 1024「返场」对「本回合入场的精灵」免疫
        cur.ability_state["entered_turn"] = int(state.turn)
        # 入场次数（rule 32 落雷「每次入场，威力永久+40」）：每次真正登场 +1
        for _ms in getattr(cur, "move_slots", []) or []:
            _ms.entry_count += 1
        # 技能状态载体（cast_moment=24）：order40/68 需要常驻监听，不能等施放后才挂
        self._mount_skill_state_carriers(side_id, cur)
        # order17 技能载体：tt=None 的入场 payload（分光/蓝移等）一次性展开
        self._expand_skill_preludes(side_id, cur)
        # 过充电/离岸流等 order100 mode3 技能载体：入场即按当前聚能/系别次数同步计数
        sync = getattr(self.engine, "_sync_order100_skill_counters", None)
        if callable(sync):
            sync()
        # order 93/101 迸发计时：入场后首次行动可用；连续负荷 +1 次。
        # 必须放在 feature 判空之前：无特性精灵的技能自身也可带 order93 carrier。
        from . import buff_orders as _bo101
        if any(True for _ in _bo101._bases_of(self.engine.data, cur, _bo101.ORDER_BURST)):
            cur.ability_state["burst_left"] = 1 + _bo101.order101_extend(self.engine.data, cur)
        feature = self.feature_of(cur)
        if not feature:
            return
        # order 114：能量可超过上限（多人宿舍/盗魂铃）→ 标记一次，gain_energy 读
        from . import buff_orders as _bo114
        if _bo114.energy_uncapped(self.engine.data, cur):
            cur.ability_state["energy_uncapped"] = True
        # order 72：总技能能耗条件（保守派「总能耗<4 → 双防+80%」）
        _rule72 = _bo114.order72_total_cost_rule(self.engine.data, cur)
        if _rule72:
            total = sum(int(getattr(s.move, "energy_cost", 0) or 0)
                        for s in (cur.move_slots or []))
            if total < int(_rule72["threshold"]):
                from . import buffs as _bm72
                for pid in _rule72["payloads"]:
                    bdef = self.engine.data.buffs.get(pid)
                    if not bdef:
                        continue
                    base = self.engine.data.buff_bases.get(
                        str((bdef.get("buff_base_ids") or [None])[0]))
                    _bm72.apply_buff(cur, bdef, base, stacks=1,
                                     source_uid=cur.instance_id)
                    self.engine.log({"kind": "order72_buff", "side": side_id,
                                     "target": cur.instance_id, "buff_id": pid,
                                     "total_cost": total,
                                     "threshold": _rule72["threshold"],
                                     "evidence": "E0 order 72"})
        # order 84 衡量：入场时复制敌方当前所有正向增益
        if _bo114.order84_active(self.engine.data, cur):
            from . import buffs as _bm84
            enemy = state.sides[state.opponent_of(side_id)].active
            copied = []
            for b in list(getattr(enemy, "active_buffs", []) or []):
                if getattr(b, "polarity", None) != "positive":
                    continue
                bdef = self.engine.data.buffs.get(b.buff_id)
                if not bdef:
                    continue
                base = self.engine.data.buff_bases.get(
                    str((bdef.get("buff_base_ids") or [None])[0]))
                _bm84.apply_buff(cur, bdef, base, stacks=int(b.stacks or 1),
                                 source_uid=enemy.instance_id)
                copied.append(b.buff_id)
            if copied:
                self.engine.log({"kind": "copy_buffs", "side": side_id,
                                 "from": enemy.instance_id, "buffs": copied,
                                 "evidence": "E0 order 84"})
        # order 109 资源转移（系统发育 / 戏耍）
        _r109 = _bo114.order109_rule(self.engine.data, cur)
        if _r109:
            if _r109["mode"] < 0:
                cur.ability_state["heal_to_enemy"] = True
            else:
                if _bo114.RES_ENERGY in _r109["resources"]:
                    cur.ability_state["share_energy_to_bench"] = True
                if _bo114.RES_HP in _r109["resources"]:
                    cur.ability_state["share_hp_to_bench"] = True
        # order 34 模式 0：回能减少（盗魂铃「在场时自己回复的能量-4」）
        _pen = _bo114.order34_energy_penalty(self.engine.data, cur)
        if _pen:
            cur.ability_state["energy_penalty"] = _pen
        # order 155 夺目「额外获得三个未携带的随机技能」（E0 desc；池=官方 PetSkillIndex，E3）
        from . import buff_orders as _bo155
        if (_bo155.order155_active(self.engine.data, cur)
                and not cur.ability_state.get("extra_skills_granted")):
            pool = list((self.engine.data.pet_skill_pools or {}).get(str(cur.species_id)) or [])
            carried = {s.move.skill_id for s in (cur.move_slots or [])}
            cands = [x for x in dict.fromkeys(pool)
                     if x in self.engine.data.moves and x not in carried]
            if cands:
                from .state import MoveSlot as _MS155
                k = min(_bo155.EXTRA_SKILL_COUNT, len(cands))
                picked = self.engine.rng.sample(cands, k)
                for sid155 in picked:
                    cur.move_slots.append(
                        _MS155(self.engine.data.moves[sid155], len(cur.move_slots)))
                cur.ability_state["extra_skills_granted"] = True
                self.engine.log({"kind": "order155_extra_skills", "side": side_id,
                                 "target": cur.instance_id, "skills": picked,
                                 "evidence": "E0 夺目 desc；池=PetSkillIndex（E3）"})
        # order 161 翻垃圾桶「入场时自己未携带的技能位置会变为敌方最近使用过的技能，且能耗-2」
        _fill_delta = _bo114.order161_energy_delta(self.engine.data, cur)
        if _fill_delta:
            from dataclasses import replace as _dc_replace
            foe_side = self.engine.state.sides[self.engine.state.opponent_of(side_id)]
            last_id = getattr(foe_side, "last_move_id", None)
            last_move = self.engine.data.moves.get(str(last_id)) if last_id else None
            if last_move is not None and len(cur.move_slots or []) < 4:
                from .state import MoveSlot as _MS
                idx = len(cur.move_slots or [])
                cheap = _dc_replace(
                    last_move,
                    energy_cost=max(0, int(last_move.energy_cost or 0) + _fill_delta))
                cur.move_slots.append(_MS(cheap, idx))
                self.engine.log({"kind": "order161_fill_slot", "side": side_id,
                                 "slot": idx, "move_id": last_move.skill_id,
                                 "energy_cost": cheap.energy_cost,
                                 "evidence": "E0 order 161"})
        # order 15 噼啪！：标记「下次行动额外 +1 使用次数」
        if _bo114.order15_first_action(self.engine.data, cur):
            cur.ability_state["first_action_bonus"] = True
        # order 87：回能同时回血（腐植循环）
        _heal_bp = _bo114.heal_bp_per_energy(self.engine.data, cur)
        if _heal_bp:
            cur.ability_state["heal_bp_per_energy"] = _heal_bp
        data = self.engine.data
        enemy_side = state.opponent_of(side_id)
        fired = False
        # 官方「首次登场/首次入场」类（疏松 200005 / 铃兰晚钟 200223）：
        # 只在第一次上场时执行特征即时 ref，换人再上场不重复。
        first_entry = not cur.ability_state.get("entered_once")
        cur.ability_state["entered_once"] = True
        first_only = any(k in (getattr(feature, "desc", "") or "")
                         for k in ("首次登场", "首次入场"))
        for ref in feature.effects:
            if first_only and not first_entry:
                continue
            if not ref.get("effect_id"):
                continue
            # order 17 且 trigger_type=None：入场时一次性展开 payload
            # （恶龙的奢望 23032750 → 39×23000100 = 初始等级 +39）
            _b17 = data.buffs.get(str(ref.get("effect_id")))
            if _b17 and self._prelude_parts(data, _b17):
                if self._base_trigger(data, ref) is None:
                    _done = cur.ability_state.setdefault("prelude_applied", set())
                    _key = str(ref.get("effect_id"))
                    if _key not in _done:
                        _done.add(_key)
                        self.engine.log({"kind": "feature_trigger",
                                         "side": side_id,
                                         "feature_id": feature.skill_id,
                                         "feature_name": feature.name_zh,
                                         "hook": "on_enter"})
                        if self._expand_prelude(
                                side_id, cur, state.sides[enemy_side].active,
                                _b17, feature=feature):
                            from . import buff_orders as _bo17
                            _bo17.apply_level_buffs(data, cur, self.engine.log)
                            fired = True
                            continue
            if not self._immediate_ref(data, ref):
                # 200109 守护者：payload 由 order40 入场结算（见下方 helper），
                # 这里的 ET_PURIFY cm6 引用不再重复记 unknown
                if str(feature.skill_id) == "200109":
                    continue
                # 队伍组成联动（type=3 & param0=系别码）：虫群鼓舞/壮胆/虫系友善族
                if self._apply_team_synergy(side_id, cur, ref):
                    fired = True
                    continue
                # 未解码的触发时点/trigger_type 不能静默丢掉：留事件供后续锚定
                _base = self._base_trigger(data, ref) or {}
                _tt = _base.get("trigger_type")
                _cm = int(ref.get("cast_moment") or 0)
                if _tt is not None and int(_tt) not in _DECODED_TT:
                    self.engine.log({"kind": "feature_trigger_unknown",
                                     "side": side_id,
                                     "feature_id": feature.skill_id,
                                     "buff_id": str(ref.get("effect_id")),
                                     "trigger_type": int(_tt),
                                     "note": "trigger_type 未解码，未执行"})
                elif _cm == MOMENT_ALWAYS and str(ref.get("effect_id")) != "1004117":
                    # cm=26 = 常驻监听：若 buff 的族已在 schema 里声明（有专门运行时），
                    # 不再重复报 pending；真正无人处理的才记录
                    _bdef = data.buffs.get(str(ref.get("effect_id"))) or {}
                    _orders = {(data.buff_bases.get(str(x)) or {}).get("buffbase_order")
                               for x in (_bdef.get("buff_base_ids") or [])}
                    _declared = {int(o) for o in (getattr(data, "buff_family_schemas", {}) or {})
                                 if str(o).isdigit()}
                    if not (_orders & _declared):
                        self.engine.log({"kind": "feature_trigger_pending",
                                         "side": side_id,
                                         "feature_id": feature.skill_id,
                                         "buff_id": str(ref.get("effect_id")),
                                         "cast_moment": _cm,
                                         "note": "常驻监听（cm=26）暂无对应运行时"})
                continue
            self._fire(side_id, ref, cur, state.sides[enemy_side].active,
                       feature, hook="on_enter")
            self._handle_container(side_id, cur, ref)
            fired = True
        # order 40 守护者：其他己方每层萌化 → 全技能能耗 -1（payload 20320380）
        from . import buff_orders as _bo40
        guard = _bo40.order40_guardian_stacks(
            data, cur, list(state.sides[side_id].team))
        for pid, stacks in guard:
            bdef = data.buffs.get(pid)
            if not bdef:
                continue
            base_row = data.buff_bases.get(
                str((bdef.get("buff_base_ids") or [None])[0]))
            bufmod.apply_buff(cur, bdef, base_row, stacks=stacks,
                              source_uid=cur.instance_id)
            self.engine.log({"kind": "order40_guardian", "side": side_id,
                             "target": cur.instance_id, "buff_id": pid,
                             "stacks": stacks,
                             "evidence": "E0 200109 desc 每层萌化"})
            fired = True
        # 抓到你了 280012：入场时敌方获得 2 层冻结（order68 参数 [3]=冻结,[5]/[6]=2）
        if str(feature.skill_id) == "280012":
            foe = state.sides[enemy_side].active
            fdef = data.buffs.get("20580010")
            if foe is not None and fdef is not None:
                fbase = data.buff_bases.get(
                    str((fdef.get("buff_base_ids") or [None])[0]))
                bufmod.apply_buff(foe, fdef, fbase, stacks=2,
                                  source_uid=cur.instance_id)
                fired = True
                self.engine.log({"kind": "order68_enter_freeze", "side": side_id,
                                 "target": foe.instance_id, "stacks": 2,
                                 "evidence": "E0 280012 desc 入场2层冻结"})
        # 按携带技能系别数展开（effect order64）：
        #   溶解扩散 200111（毒→20350350×1）/ 溶解腐蚀 280022（毒→20350351×2）
        #   冻土 200120（冰→20230571）
        from . import buff_orders as _bo_carrier
        for _cr in _bo_carrier.carrier_count_rules(data, cur):
            _n = _bo_carrier.carrier_skill_count(
                data, cur, _cr["element_code"])
            if _n <= 0:
                continue
            from collections import Counter as _Counter
            for _pid, _times in _Counter(_cr["payloads"]).items():
                _pdef = data.buffs.get(_pid)
                if _pdef is None:
                    continue
                bufmod.remove_buff(cur, _pid)      # 重复入场不翻倍
                _pbase = data.buff_bases.get(
                    str((_pdef.get("buff_base_ids") or [None])[0]))
                # 参数里重复 N 次 = 每个该系技能施加 N 层
                bufmod.apply_buff(cur, _pdef, _pbase, stacks=_n * _times,
                                  source_uid=cur.instance_id)
            fired = True
            self.engine.log({"kind": "order64_carrier_count", "side": side_id,
                             "target": cur.instance_id,
                             "element_code": _cr["element_code"],
                             "skills": _n, "payloads": _cr["payloads"],
                             "evidence": "E0 order64 effect 每携带1个系别技能"})
        # 专注力 200149：入场首回合物攻 +100%（每层 10%，add_max=10 → 满层）
        if str(feature.skill_id) == "200149":
            _fdef = data.buffs.get("20010014")
            if _fdef is not None:
                _cap = int(_fdef.get("add_max") or 1)
                _inst = bufmod.get_buff(cur, "20010014")
                if _inst is None:
                    _fbase = data.buff_bases.get(
                        str((_fdef.get("buff_base_ids") or [None])[0]))
                    bufmod.apply_buff(cur, _fdef, _fbase, stacks=_cap,
                                      source_uid=cur.instance_id)
                elif int(_inst.stacks) < _cap:
                    _inst.stacks = _cap
                fired = True
                self.engine.log({"kind": "order_depth_focus", "side": side_id,
                                 "target": cur.instance_id,
                                 "buff_id": "20010014", "stacks": _cap,
                                 "evidence": "E0 200149 desc 物攻+100%（10×10%）"})
        # 游弋 280018：蓄力时可用任一技能 + 双防 +100%（charge.yaml dual_def_plus）
        if str(feature.skill_id) == "280018":
            ddef = data.buffs.get("20010053")
            if ddef is not None and bufmod.get_buff(cur, "20010053") is None:
                dbase = data.buff_bases.get(
                    str((ddef.get("buff_base_ids") or [None])[0]))
                bufmod.apply_buff(cur, ddef, dbase, stacks=1,
                                  source_uid=cur.instance_id)
                fired = True
                self.engine.log({"kind": "order68_charge_defense", "side": side_id,
                                 "target": cur.instance_id, "buff_id": "20010053",
                                 "evidence": "E0 280018 desc 双防+100%"})
        if self._apply_entry_debt(side_id, cur, feature, state.sides[enemy_side]):
            fired = True
        # 护犊 200332「队伍中存在被萌化的精灵时，自己获得双防+50%」
        # base 2040162: watch [21020010..21020080] → payload 23033220
        if str(feature.skill_id) == "200332":
            side = state.sides[side_id]
            if any(any(getattr(b, "buff_id", None) == "21020040"
                       for b in (m.active_buffs or []))
                   for m in side.team if m is not cur):
                bdef = data.buffs.get("23033220")
                if bdef:
                    base = data.buff_bases.get(
                        str((bdef.get("buff_base_ids") or [None])[0]))
                    bufmod.apply_buff(cur, bdef, base, stacks=1,
                                      source_uid=cur.instance_id)
                    fired = True
                    self.engine.log({"kind": "order40_team_scion_guard",
                                     "side": side_id,
                                     "target": cur.instance_id,
                                     "buff_id": "23033220",
                                     "evidence": "E0 护犊 desc 队伍有萌化→双防+50%"})
        if not fired and cur.instance_id not in self._present_logged:
            self._present_logged.add(cur.instance_id)
            self.engine.log({"kind": "feature_passive_present", "side": side_id,
                             "feature_id": feature.skill_id,
                             "feature_name": feature.name_zh,
                             "note": "登场效果未解码或非登场触发"})

    def _apply_entry_debt(self, side_id: str, cur: CombatantState, feature,
                          enemy_side) -> bool:
        """order 100 入场欠账族：「入场前己方精灵每…，回复N能量/…」。

        计数来源全部来自官方参数位与 desc（见 buff_orders.ORDER_ENTRY_DEBT）：
        - 系别技能次数（mode 4 + 系别码）
        - 成功应对次数（变体 param[6]=1）
        - 敌方聚能次数（mode 2）
        「初始能量为0」由同一特性行上的 order 17 载荷 effect 1063002 给出。
        """
        from . import buff_orders as bo

        data = self.engine.data
        side = self.engine.state.sides[side_id]
        did = False
        # effect 轴 order34：系别技能 / 防御·状态技能 / 应对 / 敌方聚能换人
        for r34 in bo.entry34_rules(data, cur):
            n34 = bo.entry34_count(data, r34, side, enemy_side)
            if n34 <= 0:
                continue
            ctx34 = self._ctx(cur, enemy_side.active, feature, side_id=side_id)
            for pid in r34["payloads"]:
                for _ in range(n34):
                    self.resolver.resolve(ctx34, [{"effect_id": pid}],
                                          moment=None)
            did = True
            self.engine.log({"kind": "entry34_applied", "side": side_id,
                             "feature_id": feature.skill_id,
                             "count": n34, "payloads": r34["payloads"],
                             "element_code": r34["element_code"],
                             "entry_kind": r34["kind"], "variant": r34["variant"],
                             "evidence": "E0 effect order34 参数位 + desc"})
        rule = None
        for ref in feature.effects or []:
            bdef = data.buffs.get(str(ref.get("effect_id")))
            if not bdef:
                continue
            rule = bo.entry_debt_rule(data, bdef)
            if rule:
                break
        if not rule:
            if did:
                bo.apply_level_buffs(data, cur, self.engine.log)
            return did
        if bo.entry_zero_energy(data, feature.effects):
            before = cur.energy
            cur.energy = 0
            self.engine.log({"kind": "entry_debt_zero_energy", "side": side_id,
                             "feature_id": feature.skill_id,
                             "feature_name": feature.name_zh,
                             "before": before, "after": 0,
                             "evidence": "E2 order17 effect 1063002（desc「初始能量为0」）"})
        n = bo.entry_debt_count(data, rule, side, enemy_side)
        if n <= 0:
            bo.apply_level_buffs(data, cur, self.engine.log)
            return True
        # 层数上限取 payload 自身的 add_max（如淬炼火 desc「最多触发10次」）
        caps = [int(data.buffs[p].get("add_max") or 0)
                for p in rule["payloads"] if p in data.buffs]
        caps = [c for c in caps if c > 0]
        if caps:
            n = min(n, min(caps))
        ctx = self._ctx(cur, enemy_side.active, feature, side_id=side_id)
        payload_refs = [{"effect_id": p} for p in rule["payloads"]]
        for _ in range(n):
            self.resolver.resolve(ctx, payload_refs, moment=None)
        self.engine.log({"kind": "entry_debt_applied", "side": side_id,
                         "feature_id": feature.skill_id,
                         "feature_name": feature.name_zh,
                         "count": n, "payloads": rule["payloads"],
                         "mode": rule["mode"], "variant": rule["variant"],
                         "evidence": "E0 参数位 + desc 锚定（buff_orders.ORDER_ENTRY_DEBT）"})
        # payload 里的 order167 等级 buff（圣龙心愿 +2/次）立即折算
        bo.apply_level_buffs(data, cur, self.engine.log)
        return True

    def _base_effect_refs(self, data: EngineData, ref: dict) -> list[int]:
        """buff 引用 → 其 BUFFBASE 参数里的 EFFECT 引用（数值载荷层）。

        buffbase_param 中的整数值若命中 EFFECT_CONF 行 id，即为官方结构化的
        效果引用（如氧循环 base param[4]=1005010 → EFFECT"恢复" effect_param[1]=10%）。
        """
        eid = ref.get("effect_id")
        buff = data.buffs.get(str(eid))
        if not buff:
            return []
        refs = []
        for base_id in buff.get("buff_base_ids") or []:
            base = data.buff_bases.get(str(base_id))
            if not base:
                continue
            for p in base.get("buffbase_param") or []:
                for x in p.get("params") or []:
                    if isinstance(x, int) and str(x) in data.effects:
                        refs.append(x)
        return refs

    def after_skill_use(self, side_id: str, move) -> None:
        """技能使用后（BUFFBASE.trigger_type=12 / cast_moment=11）。

        系别过滤：buffbase_param[0]（官方 SkillDamType 代码；0/缺省=不过滤）。
        buff 参数中的效果引用（EFFECT.effect_param 数值层）随 buff 一并结构化结算。
        """
        state = self.engine.state
        user = state.sides[side_id].active
        feature = self.feature_of(user)
        if not feature:
            return
        data = self.engine.data
        enemy = state.sides[state.opponent_of(side_id)].active
        used_code = data.element_zh2code.get(move.element)
        fired_any = False
        removed = user.ability_state.get("removed_buffs") or set()
        for ref in feature.effects:
            if not ref.get("effect_id"):
                continue
            if str(ref.get("effect_id")) in removed:
                continue
            base = self._base_trigger(data, ref)
            if not base or base.get("trigger_type") != TT_ON_SKILL_USE:
                continue
            params = (base.get("buffbase_param") or [{}])
            elem_filter = 0
            p0 = (params[0].get("params") or [0])[0] if params else 0
            elem_filter = int(p0 or 0)
            if elem_filter and elem_filter != (used_code or -1):
                continue
            self._fire(side_id, ref, user, enemy, feature,
                       hook="after_skill_use")
            # order 35（技能后 payload 族）由 BuffDsl.run_after_skill 统一结算；
            # order 23 的 p6/p7 payload 由 order23_skill_triggers 统一结算
            # （含目标码 p8/p9 与攻击前/后时点）。这里再扫参数会双结算：
            # 曾把嫁祸 1043005 执行两次（连击 buff 6→12）。
            if base.get("buffbase_order") not in (35, 23):
                # buff 参数中的效果引用 → 结构化数值结算（如氧循环回复 10%）
                for er in self._base_effect_refs(data, ref):
                    ctx = self._ctx(user, enemy, feature, side_id=side_id)
                    self.engine.log({"kind": "feature_effect_ref",
                                     "side": side_id, "effect_id": er})
                    self.resolver.resolve(ctx, [{"effect_id": er}])
            fired_any = True
        if fired_any:
            self._fire_impl(side_id, user, enemy, feature,
                            "on_skill_use", {"element_zh": move.element})

    def order23_skill_triggers(self, side_id: str, move, *,
                               phase: str = "after_skill",
                               damage_dealt: int = 0) -> None:
        """order 23 触发式 payload（params[6]/[7]，E0 参数 + desc 锚定）。

        与 order23_power_bonus 分离：这里处理「使用技能后/攻击前」施加 buff
        或执行 effect（碰瓷/灵魂灼伤/燃烧效率/月牙雪糕/与星星同行/嫁祸等）。
        来源同时覆盖场上 buff 与特性静态引用（trigger_type=None 的载体在入场
        时已挂载，trigger_type=12 的载体由 after_skill_use 刚挂载）。
        """
        from dataclasses import replace as _dc_replace
        from . import buff_orders as _bo23

        state = self.engine.state
        actor = state.sides[side_id].active
        if actor is None or not actor.is_alive():
            return
        enemy = state.sides[state.opponent_of(side_id)].active
        if enemy is None:
            return
        feature = self.feature_of(actor)
        rules = _bo23.order23_payload_rules(
            self.engine.data, actor, move, feature,
            phase=phase, damage_dealt=damage_dealt)
        for rule in rules:
            target = enemy if rule["target"] == "enemy" else actor
            desc = rule.get("desc") or ""
            self.engine.log({
                "kind": "order23_payload_triggered", "side": side_id,
                "feature_id": getattr(feature, "skill_id", None),
                "buff_id": rule["buff_id"], "base_id": rule["base_id"],
                "phase": phase, "move_id": getattr(move, "skill_id", None),
                "target": target.instance_id, "payloads": rule["payloads"],
                "evidence": "E0 order23 params[6]/[7] + desc",
            })
            # buff payload：同 id 重复项聚合为层数（灵魂灼伤 4 层 / 燃烧效率 2 层）
            buff_counts = _bo23.order23_payload_stacks(
                [pid for pid in rule["payloads"]
                 if pid in self.engine.data.buffs], desc)
            for pid, stacks in buff_counts.items():
                ctx = self._ctx(actor, enemy, feature or move, side_id=side_id)
                ctx.payload_target = target
                if target is not actor:
                    # _targets 默认在 move.target_code==9 时判成自己；
                    # 用非 9 的临时技能让 result_target_type=2 落到目标
                    ctx.move = _dc_replace(move, target_code=1)
                self.resolver.resolve(
                    ctx,
                    [{"effect_id": pid, "buff_group_level": stacks,
                      "result_target_type": 1 if target is actor else 2}],
                    moment=None)
            # effect payload：保留施法者/敌方上下文，payload_target 显式标记目标
            for pid in rule["payloads"]:
                if pid not in self.engine.data.effects:
                    continue
                ctx = self._ctx(actor, enemy, feature or move, side_id=side_id)
                ctx.payload_target = target
                self.resolver.resolve(ctx, [{"effect_id": pid}], moment=None)

    def on_turn_end(self, side_id: str) -> None:
        """回合末（cast_moment=10 / BUFFBASE.trigger_type=7）。

        两路：① 特性行自带 moment=10/tt=7 的引用；② 持有中 buff 的 base
        trigger_type=7（如安眠回合末载体 2017345）→ 结算其 param[0] 效果引用。
        """
        state = self.engine.state
        cur = state.sides[side_id].active
        if not cur.is_alive():
            return
        data = self.engine.data
        enemy = state.sides[state.opponent_of(side_id)].active

        # ② 持有 buff 的 tt=7 base → param[0] 效果引用
        one_time_done: list[str] = []

        def mark_one_time(buff) -> None:
            bd = data.buffs.get(buff.buff_id) or {}
            for red in bd.get("buff_group_reduce") or []:
                rp = red.get("reduce_param") or []
                try:
                    if int(red.get("reduce_type") or 0) != 13 or not rp:
                        continue
                    if int(rp[0] or 0) != 999:
                        one_time_done.append(buff.buff_id)
                        return
                except (TypeError, ValueError):
                    continue

        for b in cur.active_buffs:
            bdef = data.buffs.get(b.buff_id)
            if not bdef:
                continue
            for base_id in bdef.get("buff_base_ids") or []:
                base = data.buff_bases.get(str(base_id))
                if not base or base.get("trigger_type") != TT_TURN_END:
                    continue
                # order 17：effect payload 在这里展开（安眠回血/回能）；
                # buff payload 交给 buff_dsl 的 schema 17（apply_ref +
                # scale_by_stacks，储备金 5 层 → +50%）。
                # 双结算防护在 buff_dsl._op_apply_ref：order17 的 effect ref
                # 由这里唯一执行，DSL 跳过。
                if int(base.get("buffbase_order") or 0) == self.ORDER_PRELUDE:
                    groups = [(p.get("params") or [])
                              for p in base.get("buffbase_param") or []]
                    if not groups:
                        continue
                    payloads = [int(v) for v in groups[0]
                                if isinstance(v, int)]
                    mode = 0
                    if len(groups) > 2 and groups[2]:
                        try:
                            mode = int(groups[2][0] or 0)
                        except (TypeError, ValueError):
                            mode = 0
                    times = (max(1, int(getattr(b, "stacks", 1) or 1))
                             if mode == 1 else 1)
                    ctx = self._ctx(cur, enemy, self.feature_of(cur),
                                    side_id=side_id)
                    if mode == 2:
                        ctx.move = self._enemy_target_move(data)
                    for er in dict.fromkeys(
                            str(v) for v in payloads if str(v) in data.effects):
                        self.engine.log({"kind": "buff_turn_end_effect",
                                         "side": side_id, "buff_id": b.buff_id,
                                         "effect_id": er})
                        for _ in range(times):
                            self.resolver.resolve(ctx, [{"effect_id": er}],
                                                  moment=None)
                        mark_one_time(b)
                    continue
                # 280/281 个 tt=7 base 有多组参数：逐组找 effect 引用（旧实现只读第 0 组）
                refs = []
                for _grp in base.get("buffbase_param") or []:
                    refs.extend(_grp.get("params") or [])
                for er in dict.fromkeys(refs):
                    if str(er) in data.effects:
                        ctx = self._ctx(cur, enemy, self.feature_of(cur),
                                        side_id=side_id)
                        self.engine.log({"kind": "buff_turn_end_effect", "side": side_id,
                                         "buff_id": b.buff_id, "effect_id": str(er)})
                        self.resolver.resolve(ctx, [{"effect_id": er}])
                        mark_one_time(b)

        for bid in dict.fromkeys(one_time_done):
            if bufmod.get_buff(cur, bid) is not None:
                bufmod.remove_buff(cur, bid)
                self.engine.log({"kind": "buff_one_time_consumed",
                                 "side": side_id, "buff_id": bid,
                                 "evidence": "E0 buff_group_reduce 13 一次性载体"})

        feature = self.feature_of(cur)
        if not feature:
            return
        removed = cur.ability_state.get("removed_buffs") or set()
        for ref in feature.effects:
            if not ref.get("effect_id"):
                continue
            if str(ref.get("effect_id")) in removed:
                continue
            base = self._base_trigger(data, ref)
            tt = base.get("trigger_type") if base else None
            moment = ref.get("cast_moment")
            if tt == TT_TURN_END or moment == MOMENT_TURN_END:
                _b17 = data.buffs.get(str(ref.get("effect_id")))
                if _b17 and self._prelude_parts(data, _b17):
                    # 只展开 payload，不挂载体：载体若挂载，下一回合会在
                    # ②「持有 buff tt=7」路径再展开一次（恶龙 -10 变成 -20）。
                    self.engine.log({"kind": "feature_trigger", "side": side_id,
                                     "feature_id": feature.skill_id,
                                     "feature_name": feature.name_zh,
                                     "hook": "on_turn_end"})
                    self._expand_prelude(side_id, cur, enemy, _b17,
                                         feature=feature)
                    continue
                self._fire(side_id, ref, cur, enemy, feature, hook="on_turn_end")
            elif str(feature.skill_id) == "200109":
                # 守护者的 cm6 ET_PURIFY 已由 order40 入场结算处理
                continue
            elif moment is None:
                # 无时点 ref（测试/占位特性）不属于回合末
                continue
            elif moment not in (None, MOMENT_TURN_END):
                # moment=11/12/26 等由 on_enter / after_skill / 常驻运行时处理；
                # 在这里记 unknown 只会把 boss 特性（280xxx）的常驻载体误报成缺口。
                continue
            elif tt not in _DECODED_TT:
                self.engine.log({"kind": "feature_trigger_unknown",
                                 "side": side_id, "feature_id": feature.skill_id,
                                 "cast_moment": moment, "trigger_type": tt})
