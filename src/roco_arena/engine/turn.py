"""BattleEngine: 回合流水线（结构先行，未定案项全部走配置/事件）。"""

from __future__ import annotations

import random
from dataclasses import replace
from typing import Any

from .data import EngineData
from . import buffs as bufmod
from . import triggers as featmod
from . import marks as markmod
from .damage import DamageContext, DamageModel
from .effects import EffectContext, EffectResolver
from .state import Action, BattleState, CombatantState
from .turn_magic import MagicMixin
from .turn_status import StatusMixin
from .turn_switch import SwitchMixin
from . import effect_extras  # noqa: F401  # 注册 effect_id 级扩展处理器

class BattleEngine(MagicMixin, StatusMixin, SwitchMixin):
    MAX_TURNS_DEFAULT = 50
    GATHER_ENERGY_DEFAULT = 5

    def __init__(self, state: BattleState, data: EngineData, seed: int = 0,
                 pvp_config=None):
        self.state = state
        self.data = data
        self.rng = random.Random(seed)
        self.pvp_config = pvp_config
        pvp = data.pvp_rules or {}
        battle = data.battle_rules or {}
        self.max_turns = int((pvp.get("max_turns") or battle.get("turn", {}).get("max_turns") or 50))
        self.gather_energy = int((pvp.get("energy", {}) or {}).get("gather_amount", 5))
        self.switch_ends_turn = bool((pvp.get("switch", {}) or {}).get("ends_turn", False))
        # 配置系统优先：config0 官方基准 / 玩家自定义
        if pvp_config is not None:
            self.max_turns = int(pvp_config.get("turn.max_turns", self.max_turns))
            self.switch_ends_turn = bool(
                pvp_config.get("turn.switch_ends_turn", self.switch_ends_turn))
            self.forced_switch_selection = bool(
                pvp_config.get("turn.forced_switch_selection", False))
            # 官方 PVP 文本（PVP_MATCH_TIPS_CONF[4]）：上回合用过防御的精灵，
            # 本回合无法再使用防御类技能（Skill_Type=3）；由 config0 开启。
            self.defense_no_repeat = bool(
                pvp_config.get("turn.defense_no_repeat", False))
            self.gather_energy = int(pvp_config.get("energy.gather_amount",
                                                    self.gather_energy))
        else:
            self.forced_switch_selection = False
            self.defense_no_repeat = False
        # 模式 profile：按 mode_id 匹配官方 BATTLE_CONF 流程行（PVP 1V1 优先）
        self.mode_profile = self._mode_profile()
        mode_battle = (self.mode_profile or {}).get("battle") or {}
        prof_round = mode_battle.get("max_round")
        if prof_round:
            self.max_turns = int(prof_round)
        # 官方 BATTLE_CONF 流程字段（battle_modes.json → battle.*）
        self.can_switch = bool(mode_battle.get("can_switch", True))
        self.can_escape = bool(mode_battle.get("can_escape", True))
        self.can_use_item = bool(mode_battle.get("can_use_item", False))
        self.is_mark_close = bool(mode_battle.get("is_mark_close", False))
        if pvp_config is not None:
            self.max_turns = int(pvp_config.get("turn.max_turns", self.max_turns))
            self.can_switch = bool(pvp_config.get("turn.can_switch", self.can_switch))
            self.can_escape = bool(pvp_config.get("turn.can_escape", self.can_escape))
            self.can_use_item = bool(pvp_config.get("turn.can_use_item", self.can_use_item))
        self.team_num = int((self.mode_profile or {}).get("team_num") or 0)
        # 同速权重：BATTLE_GLOBAL_CONFIG.battle_Random_speed=[3,2]（E0）
        tie = ((data.global_config or {}).get("battle_Random_speed") or {}).get("numList")
        self.tie_weights = [int(x) for x in (tie or [1, 1]) if int(x) > 0] or [1, 1]
        if pvp_config is not None:
            _tie = pvp_config.get("order.tie_weights")
            if isinstance(_tie, list) and len(_tie) >= 2:
                self.tie_weights = [int(x) for x in _tie if int(x) > 0] or [1, 1]
        dmg_rules = battle.get("damage", {})
        # order 133 条件容器用的游戏内时间（官方在服务端；可 env 覆盖，E2 码义 / E4 默认值）
        import os as _os
        gt = (battle.get("game_time") or {})
        weekend = bool(gt.get("weekend", False))
        night = bool(gt.get("night", False))
        env_t = (_os.environ.get("ROCO_GAME_TIME") or "").strip().lower()
        if env_t == "weekend":
            weekend, night = True, False
        elif env_t == "weekday":
            weekend, night = False, False
        elif env_t == "night":
            night = True
        elif env_t == "day":
            night = False
        self.game_time = {"weekend": weekend, "night": night}
        self.rules = {
            "damage": {
                "crit_enabled": dmg_rules.get("crit_enabled", False),
                "accuracy_enabled": dmg_rules.get("accuracy_enabled", False),
                "random_enabled": False,
                "random_range": dmg_rules.get("random_range"),
                "stab": 1.0,
                # 本系加成由 PETBASE.*_enhance 承担（实测 1.248）；配置 stab≠1.0 会双算，
                # 保留字段只为告警，不参与计算（damage.py 固定 stab=1.0）
                "stab_value": dmg_rules.get("stab", 1.0),
            },
        }
        if pvp_config is not None:
            self.rules["damage"]["crit_enabled"] = bool(
                pvp_config.get("damage.crit_enabled",
                               self.rules["damage"]["crit_enabled"]))
            self.rules["damage"]["accuracy_enabled"] = bool(
                pvp_config.get("damage.accuracy_enabled",
                               self.rules["damage"]["accuracy_enabled"]))
        # 配置存在但引擎未实现的开关：显式告警，避免“打开了以为生效”（土办法对照 §三）
        for flag in ("crit_enabled", "accuracy_enabled"):
            if self.rules["damage"].get(flag):
                self.log({"kind": "config_unimplemented", "area": "damage",
                          "flag": flag,
                          "note": "字段暂无实现，打开不会生效；见 docs/引擎与机制.md"})
        if float(self.rules["damage"].get("stab_value") or 1.0) != 1.0:
            self.log({"kind": "config_ignored", "area": "damage", "flag": "stab",
                      "value": self.rules["damage"]["stab_value"],
                      "note": "本系加成由 PETBASE.*_enhance 承担；配置 stab 会造成 1.25×1.25 双算，已忽略"})
        self.damage_model = DamageModel(data, self.rules)
        self.effect_resolver = EffectResolver()
        from .buff_dsl import BuffDsl
        self.buff_dsl = BuffDsl(data, rng=self.rng)
        # 技能替换用技能池（species_id → 官方技能池 id 列表）；未注入时 scope=1 不生效
        self._skill_pools: dict | None = None
        self.features = featmod.FeatureRuntime(self)
        self._turn_meta: dict[str, dict] = {}
        self._countered_power: dict[str, float] = {}
        self._counter_variant: dict[str, Any] = {}
        # 本回合因力竭被强制换人的侧（换人后不应再执行原 action，官方口径）
        self._faint_switched: set[str] = set()

    def _refresh_battle_memory(self) -> None:
        """回合末刷新"上回合…"类规则记忆（类别/应对/未攻击计数）。"""
        for sid in self.state.side_ids():
            meta = self._turn_meta.get(sid, {})
            c = self.state.sides[sid].active
            c.last_turn_category = meta.get("category")
            c.last_turn_counter = bool(meta.get("counter"))
            if meta.get("attack"):
                c.turns_without_attack = 0
            else:
                c.turns_without_attack += 1

    def _mode_profile(self) -> dict | None:
        mid = self.state.mode_id
        for m in self.data.battle_modes:
            if m.get("pvp_mode_id") == mid or m.get("name_zh") == mid \
                    or m.get("battle_config_id") and str(m.get("battle_config_id")) == str(mid):
                return m
        return None

    # ---------------- 开局 ----------------
    def battle_start(self) -> None:
        """开局：印记模式注入 + 双方登场特性（cast_moment=12）。协议 OP_ENTER 对齐点。

        幂等：生产入口（runner）与测试/脚本可能都会调用，重复调用不应重复
        触发登场特性或重复写 battle_start 事件。
        """
        if self.state.started:
            return
        self.state.started = True
        marks_cfg = (self.data.battle_rules or {}).get("marks") or {}
        mark_classes = {}
        for bid, row in (getattr(self.data, "mark_layer", {}) or {}).items():
            kind = (row or {}).get("kind")
            mark_classes[str(bid)] = (
                "negative" if kind in ("turn_end_damage", "switch_in_hp_pct",
                                       "switch_in_energy") else "positive")
        _max_pos = int(marks_cfg.get("max_positive", 1))
        _max_neg = int(marks_cfg.get("max_negative", 1))
        if self.pvp_config is not None:
            _max_pos = int(self.pvp_config.get("marks.max_positive", _max_pos))
            _max_neg = int(self.pvp_config.get("marks.max_negative", _max_neg))
        for sid in self.state.side_ids():
            for c in self.state.sides[sid].team:
                c.ability_state["marks_closed"] = self.is_mark_close
                c.ability_state["max_positive_marks"] = _max_pos
                c.ability_state["max_negative_marks"] = _max_neg
                c.ability_state["mark_classes"] = mark_classes
        self.log({"kind": "battle_start"})
        self.features.on_battle_start(self.state)

    # ---------------- 事件 ----------------
    def log(self, event: dict[str, Any]) -> None:
        event = {"seq": len(self.state.events), "turn": self.state.turn, **event}
        self.state.events.append(event)

    # ---------------- 合法动作 ----------------
    def legal_actions(self, side_id: str) -> list[Action]:
        side = self.state.sides[side_id]
        cur = side.active
        actions: list[Action] = []
        # 玩家魔法是玩家级动作，官方可和精灵技能同回合使用（抓包 perform：
        # group1=7010010 魔法、group2=宠物技能）。这里把合法目标作为可选
        # magic_target 附到普通动作上；kind="magic" 保留为“只放魔法+不行动”。
        magic_id = side.magic_skill or cur.magic_skill
        magic_uses = side.magic_uses if side.magic_skill else cur.magic_uses
        magic_targets: list[int] = []
        if magic_id and magic_uses > 0 and side.magic_cooldown <= 0:
            from . import player_magic as _pm
            # 只有官方 is_release 的玩家魔法才提供；未发布/剧情魔法即使被
            # 旧队伍或脚本塞进 magic_skill，也不能在战斗中使用。
            # allow_npc_magic 仅用于 NPC/boss 数据回归，不是玩家入口。
            if (self.state.allow_npc_magic
                    or self._magic_allowed(magic_id)):
                magic_targets = [i for i in side.alive_indices()
                                 if _pm.target_ok(self.data, magic_id, side.team[i])]
        if cur.statuses.get("stun") or any(
                b.buff_id in ("20060020", "20060021") for b in getattr(cur, 'active_buffs', [])):
            return [Action("wait")]
        from . import buff_orders as _bo6_ban
        _action_bans = _bo6_ban.order6_action_bans(self.data, cur)
        if 1 in _action_bans and 2 in _action_bans:
            return [Action("wait")]
        if not cur.is_alive():
            # E4 工程默认：力竭强制下场不受"禁止更换"拦截（官方数据无反证，
            # 不放行则无解局面；见 switch_lock.yaml evidence）
            for i in side.alive_indices():
                actions.append(Action("switch", switch_slot=i))
            return actions or [Action("wait")]

        if 1 not in _action_bans:
            actions.append(Action("gather"))
        # 逃跑：BATTLE_CONF.can_escape=1（PVP 全模式）。AI 不使用，但合法动作必须暴露。
        if self.can_escape:
            actions.append(Action("flee"))
        choice_table = getattr(self.data, "choices", None) or {}
        # order 6 正位宝剑：只能用指定位次的技能（desc E0）
        from . import buff_orders as _bo6
        allowed_slots = _bo6.slot_restriction(self.data, cur)
        for slot in cur.active_moves():
            if 2 in _action_bans:
                break
            if allowed_slots is not None and slot.slot_index not in allowed_slots:
                continue
            if (self.defense_no_repeat and cur.last_turn_category == "defense"
                    and self._action_category(slot.move) == "defense"):
                continue
            cd = cur.cooldowns.get(slot.slot_index, 0)
            cost = self._energy_cost(cur, slot.move, slot)
            # order 24（石头大餐）：能量不足时有抵押生命替代 → 仍可选
            from . import buff_orders as _bo24
            can_borrow = (cur.energy < cost and cd <= 0 and cur.hp > 1
                          and _bo24.hp_for_energy_bp(self.data, cur) > 0)
            if (cur.energy >= cost or can_borrow) and cd <= 0:
                ch = choice_table.get(slot.move.skill_id)
                if ch and ch.get("branches"):
                    # 选择技（desc_id=3019）：每个分支一个可选行动
                    for ci in range(len(ch["branches"])):
                        actions.append(Action("move", move_slot=slot.slot_index,
                                              choice=ci))
                else:
                    actions.append(Action("move", move_slot=slot.slot_index))
        if not self._switch_locked(cur):
            for i in side.alive_indices():
                if i != side.active_index:
                    actions.append(Action("switch", switch_slot=i))
        # 玩家魔法（队伍级，每场限次）：只对满足 desc 目标限制的我方精灵提供。
        # kind="magic" 表示本回合只放魔法（测试/兼容）；常规 PVP 用下面的
        # magic_target 组合动作，魔法与精灵技能同回合结算。
        for i in magic_targets:
            actions.append(Action("magic", magic_target=i))
        # 蓄力锁定（desc_id=1007）：蓄力状态下默认只能"再次选择蓄力中的技能"
        # 来释放，以及 desc 明示的豁免技（龙血/龙守望"可在蓄力状态下使用"）。
        # 嫉妒/游弋（"蓄力状态下可以使用任一携带技能"）解全部锁定。
        # 官方证据：20880010 无回合数+is_clean_when_rest=1 → 蓄力是持续状态，
        # 不是自动行动；7100100"蓄力"是状态展示技而非行动。
        if self._charge_locked(cur):
            exempt_ids = set((self.data.charge or {}).get("charge_exempt") or [])
            ch_actions: list[Action] = []
            for slot in cur.active_moves():
                if slot.move.skill_id == cur.charging_move:
                    # 释放：不再检查能量（蓄力时已支付，E4 工程默认）
                    ch_actions.append(Action("move", move_slot=slot.slot_index))
                elif slot.move.skill_id in exempt_ids:
                    if (self.defense_no_repeat
                            and cur.last_turn_category == "defense"
                            and self._action_category(slot.move) == "defense"):
                        continue
                    cd = cur.cooldowns.get(slot.slot_index, 0)
                    cost = self._energy_cost(cur, slot.move, slot)
                    if cur.energy >= cost and cd <= 0:
                        ch_actions.append(Action("move", move_slot=slot.slot_index))
            # 聚能/换人保留蓄力（is_clean_when_rest 只在离场清）
            ch_actions.append(Action("gather"))
            if not self._switch_locked(cur):
                for i in side.alive_indices():
                    if i != side.active_index:
                        ch_actions.append(Action("switch", switch_slot=i))
            return self._attach_magic_targets(ch_actions, magic_targets)
        return self._attach_magic_targets(actions, magic_targets) or [Action("wait")]

    @staticmethod
    def _attach_magic_targets(actions: list[Action], targets: list[int]) -> list[Action]:
        """把玩家魔法目标附到普通动作上（魔法 + 技能/换人/聚能同回合）。"""
        if not targets:
            return actions
        combos: list[Action] = []
        for a in actions:
            if a.kind in ("move", "switch", "gather", "wait") and a.magic_target is None:
                combos.extend(replace(a, magic_target=i) for i in targets)
        return actions + combos

    def _charge_locked(self, c: CombatantState) -> bool:
        """蓄力锁定：待释放大招待自动释放；嫉妒/游弋（desc"蓄力状态下可以使用
        任一携带技能"）解锁。"""
        if not (c.charge_stack > 0 and c.charging_move):
            return False
        fm = (self.data.charge or {}).get("features") or {}
        feat = fm.get(self._fid(self.data, c) or "") or {}
        return not feat.get("unlock_all_while_charging")

    def _total_segments(self, actor: CombatantState, enemy: CombatantState,
                        move, slot=None, is_first: bool | None = None) -> int:
        """连击段数（desc_id=3005，E0）：基础段数 + 连击数，含固定/动态修正。

        - 无差别过滤/强制过滤：全场连击数固定为 N（覆盖）
        - 自由飘：每层萌化 +3；侵蚀：敌方每层中毒 +1（动态）
        - 咔咔冲刺/乘风连击：行动后累积进 combo_count（见 _after_action_fight_hooks）
        """
        fm_all = (self.data.feature_modifiers or {}).get("modifiers", {})
        actor_mod = fm_all.get(self._fid(self.data, actor) or "") or {}
        enemy_mod = fm_all.get(self._fid(self.data, enemy) or "") or {}
        for m in (actor_mod, enemy_mod):
            if m.get("combo_fix"):
                return int(m["combo_fix"])          # 全场固定（含敌我）
        if enemy_mod.get("combo_fix_enemy"):
            return int(enemy_mod["combo_fix_enemy"])  # 只固定对手（我方）

        # 连击数来源两路：运行时计数器（乘风连击）+ order 45 buff（咔咔冲刺 payload）
        from . import buff_orders as _bo45
        _variant59 = _bo45.order59_variant(self.data, move, is_first)
        _base_move = self.data.moves.get(_variant59) if _variant59 else move
        base = self._combo_segments(_base_move)
        extra = (int(getattr(actor, "combo_count", 0) or 0)
                 + _bo45.combo_count_delta(self.data, actor, move)
                 + int(actor.ability_state.pop("combo_bonus_once", 0) or 0))
        # order 64 op=3：奉献「连击数+1」（7130120 → 20640020，E2 抓包 6 段）
        from . import buff_orders as _bo64
        combo_add, combo_cap = _bo64.skill_combo_bonus(
            self.data, actor, move, slot=slot)
        extra += combo_add
        # 奉献计数（20640090）：每次虫系技能 +1 层，虫群/虫群过境受它影响，
        # 总段数上限 6（2064002 param[5]，E2 抓包：24 层仍 6 段）。
        dev = _bo64.devotion_stacks(actor)
        if dev and move.skill_id in _bo64.DEVOTION_COMBO_SKILLS:
            extra += dev
            if combo_cap is None:
                combo_cap = _bo64.DEVOTION_COMBO_CAP
        # order 91 数据路径（侵蚀/自由飘/多维击打）：按监视 buff 层数加连击
        from . import buff_orders as _bo91
        data91 = _bo91.order91_combo_bonus(self.data, actor, enemy, move)
        if data91:
            extra += data91
        # order63 技能自带条件（过敏原：敌方中毒 +2 / 耍赖：自身减益 +1）
        data63 = _bo45.order63_combo_bonus(self.data, actor, enemy, move)
        if data63:
            extra += data63
        # order40 target=3：双方队伍萌化层数 → 月光合奏连击 +N
        data40 = _bo45.order40_team_combo_bonus(self.data, self.state, move)
        if data40:
            extra += data40
        # order 108 属性码 3：身上实际挂载的连击 buff（嫁祸 21080150 ×6）
        extra += _bo45.order108_combo_add(self.data, actor)
        pb = actor_mod.get("combo_per_buff")
        if pb and not data91:
            b = next((x for x in actor.active_buffs
                      if x.buff_id == pb.get("buff_id")), None)
            if b:
                extra += b.stacks * int(pb.get("plus") or 0)
        peb = actor_mod.get("combo_per_enemy_buff")
        if peb and not data91:
            ids = set(peb.get("buff_ids") or [])
            n = sum(x.stacks for x in enemy.active_buffs if x.buff_id in ids)
            extra += n * int(peb.get("plus") or 0)
        total = max(1, base + extra)
        if combo_cap is not None:
            total = min(total, combo_cap)
        return total

    def _after_action_fight_hooks(self, side_id: str, move, is_first: bool) -> None:
        """行动后连击数累积（desc E0）：咔咔冲刺先手+1 / 乘风连击翼系+1。"""
        actor = self.state.sides[side_id].active
        fm = (self.data.feature_modifiers or {}).get("modifiers", {})
        m = fm.get(self._fid(self.data, actor) or "") or {}
        gained = 0
        # order 43（数据驱动优先）：先手行动后施加 payload（咔咔冲刺 → order45 连击 buff）；
        # 数据路径命中时**不再走** yaml 的 combo_on_first_strike，避免同一效果加两次
        from . import buff_orders as _bo43
        data_payloads = _bo43.order43_first_strike_payloads(self.data, actor) if is_first else []
        if data_payloads:
            from . import buffs as _bm43
            for pid in data_payloads:
                bdef = self.data.buffs.get(pid)
                if not bdef:
                    continue
                base = self.data.buff_bases.get(str((bdef.get("buff_base_ids") or [None])[0]))
                _bm43.apply_buff(actor, bdef, base, stacks=1,
                                 source_uid=actor.instance_id)
                self.log({"kind": "combo_payload_applied", "side": side_id,
                          "target": actor.instance_id, "buff_id": pid,
                          "evidence": "E0 order 43"})
        elif m.get("combo_on_first_strike") and is_first:
            gained += int(m["combo_on_first_strike"])
        ca = m.get("combo_after_element")
        if ca and move.element == ca.get("element"):
            gained += int(ca.get("plus") or 0)
        if gained:
            actor.combo_count += gained
            self.log({"kind": "combo_gained", "side": side_id,
                      "target": actor.instance_id, "amount": gained,
                      "total": actor.combo_count, "evidence": "E0 desc 连击数"})

    def _combo_segments(self, move) -> int:
        """连击族（1032xxx）：param[0]=段数（desc "n连击"，E0）。"""
        for ref in (move.effects or []):
            eid = str(ref.get("effect_id") or "")
            if not eid.startswith("1032"):
                continue
            eff = self.data.effects.get(eid)
            if not eff:
                continue
            ps = [p.get("params") or [] for p in (eff.get("effect_param") or [])]
            if ps and ps[0]:
                try:
                    return max(1, int(ps[0][0] or 1))
                except (TypeError, ValueError):
                    return 1
        return 1

    def _charge_entry_blocked(self, c: CombatantState, move) -> bool:
        """使用蓄力大招时是否直接释放（不进蓄力）：免蓄层 / 画龙点睛计数。"""
        if c.charge_free > 0:
            return True
        cm = ((self.data.charge or {}).get("charged_moves") or {}).get(move.skill_id) or {}
        free_after = cm.get("free_after")
        return bool(free_after and c.charge_count >= free_after)

    def _energy_cost(self, actor: CombatantState, move, slot=None) -> int:
        """技能能耗 = 基础（含沙暴地面减半）+ 修正 delta。

        order 79 对流：「自己的能耗增加变为能耗降低，降低变为增加」
        → delta 整体取反，基础值不受影响。
        """
        base = int(move.energy_cost or 0)
        from . import buff_orders as _bo
        # order 79 技能效果 [[3],[0]]：本技能能耗固定为基础值（岩脉崩毁 7080340）
        _fixed = _bo.order79_fixed_cost(self.data, move)
        if _fixed is not None:
            return max(0, int(_fixed))
        # 基因编辑 200318：基础能耗 = 上回合双方使用技能能耗之和
        if str(self._fid(self.data, actor) or "") == "200318":
            _ge = int(actor.ability_state.get("gene_edit_cost", -1))
            if _ge >= 0:
                base = _ge
        # order 32 mode=2：技能能耗设为固定值（节流术「本回合不扣能耗」→ 0）
        _override = _bo.energy_cost_override(self.data, actor, move)
        if _override is not None:
            base = _override
        # 天气改能耗：读 weathers.yaml 的 energy_cost 修饰（沙暴→stone 系减半）
        if self.state.field.weather:
            _w = self.data.weather(self.state.field.weather) or {}
            _en = self.data.type_chart.zh2en.get(move.element)
            for _mod in _w.get("modifiers") or []:
                if (_mod.get("scope") == "energy_cost"
                        and _mod.get("element") == _en):
                    base = int(base * float(_mod.get("value", 1.0)))
        delta = 0
        # 官方能耗增加 buff（base 2032024 族：param[3]=每层+1；base 重复即层数，
        # 如安眠容器 payload [2032024, 2032024] = +2）
        for b in getattr(actor, "active_buffs", []):
            bdef = self.data.buffs.get(b.buff_id)
            if not bdef:
                continue
            for bid in bdef.get("buff_base_ids") or []:
                if str(bid) == "2032024":
                    delta += max(1, int(getattr(b, "stacks", 1) or 1))
        # 洄游（desc E0）："每次进入蓄力状态，获得全技能能耗永久-2"
        delta -= int(getattr(actor, "ability_state", {}).get("charge_cost_down", 0))
        # 珊瑚骨（desc E0）：敌方离场时自己获得全技能能耗-3
        delta -= int(getattr(actor, "ability_state", {}).get("exit_cost_down", 0))
        from . import buff_orders as _bo
        # 技能强化族（order 64 op=2）：技能能耗变化（能量守恒"-1"，E0 desc）
        delta += _bo.skill_cost_add(self.data, actor, move, slot=slot)
        # 能耗变化族（order 32 param[3]：聒噪"+2"/冰系友善"-1"，E0 desc）
        delta += _bo.energy_cost_add(self.data, actor, move)
        # 迸发族（order 93 类型2）：本次技能能耗变化（生物电/超导"能耗-2"）
        delta += _bo.burst_cost_add(self.data, actor, move)
        # 通用印记层：cost_mod（湿润印记 -1/层 等）
        delta += markmod.held_mark_mods(self.data, actor, "cost_mod")
        # order 141 倾轧：能耗变化效果翻倍（E0 desc）
        _mult = _bo.order141_cost_mult(self.data, actor)
        if _mult != 1:
            delta *= _mult
        # order 66 盲拧：4号位（index=3）能耗 -4
        if slot is not None and int(getattr(slot, "slot_index", -1)) == 3:
            delta -= int(actor.ability_state.get("order66_slot4_cost_down") or 0)
        # 槽位级修正（order 108 code2 / order 120）
        _slot_power, _slot_cost = _bo.slot_mods(self.data, slot)
        if _slot_cost:
            delta += _slot_cost
        # 四轴机床 200229（order 119）：4 号位技能本场未使用过 → 能耗 -3
        if slot is not None:
            delta += _bo.order119_cost_down(self.data, actor, slot)
        # energy_rule 动态能耗（SKILL_CONF.energy_rule；官方 Enum）
        # 永久累计（重击/水炮/跳水/冲撞/岩土暴击…）+ 当场条件（彼岸之手/硬化/
        # 毒液渗透/四维降解/清洗/间歇泉/蹦跶/月蚀/限时特惠/气沉丹田）
        from . import energy_rules as _er
        if slot is not None:
            delta += int(getattr(slot, "energy_rule_delta", 0) or 0)
        delta += _er.dynamic_delta(self, actor, move, slot)
        # order 79 对流：增减反转（E0 desc）
        if _bo.order79_invert(self.data, actor):
            delta = -delta
        # 官方能量全整数（E2：真实战斗 energy 事件 0..10 无小数），收敛为 int
        return int(max(0, base + delta))

    # ---------------- 单回合 ----------------
    def step(self, action_player: Action, action_opponent: Action) -> str | None:
        if self.state.finished:
            return self.state.winner
        st = self.state
        # 力竭强制换人独立阶段（官方 EnterSelectRidPet）：只接受 switch，
        # 换人后不消耗回合，下一次 step 再正常选技能。
        pending = [sid for sid in st.side_ids()
                   if st.sides[sid].forced_switch_pending]
        if pending:
            st.phase = "forced_switch"
            for sid in pending:
                act = action_player if sid == "player" else action_opponent
                side = st.sides[sid]
                if not act.is_switch:
                    self.log({"kind": "forced_switch_required", "side": sid,
                              "given": act.kind,
                              "evidence": "官方 EnterSelectRidPet"})
                    return None
                self._resolve_switch(sid, act, reason="forced")
                side.forced_switch_pending = False
            winner = self.check_winner()
            if winner:
                return self._finish(winner)
            return None
        st.phase = "turn_start"
        self._turn_meta = {}
        self._countered_power = {}
        self._counter_variant = {}
        self._faint_switched = set()

        # 逃跑（BATTLE_CONF.can_escape=1）：主动逃跑判负；双方同时逃跑判平。
        fled = [side for side, act in (("player", action_player),
                                      ("opponent", action_opponent))
                if act.kind == "flee"]
        if fled:
            self.log({"kind": "battle_fled", "sides": fled,
                      "evidence": "E0 BATTLE_CONF.can_escape=1"})
            if len(fled) == 2:
                return self._finish(None)
            return self._finish("opponent" if "player" in fled else "player")

        # 0. 传动（order 115）：官方 DESC_NOTE「回合开始时，带传动 X 的技能向下移动 X 位」。
        # 放在回合开始（不是回合末），使本回合行动读到的槽位就是移动后的结果；
        # 与 order 66 的相对顺序沿用旧实现（传动先、盲拧后）。
        self._apply_gearshift()
        # 0a. order 66 盲拧：每回合开始打乱技能顺序
        self._apply_order66_shuffle()
        # 0a. 在场光环（order 92：冰封"在场时敌方全技能能耗+1"）
        self._apply_aura_buffs()
        # order 153 生命阈值 buff（盛宴：生命<50% 获得吸血100%）
        self._apply_hp_threshold_buffs()
        # order 39 天气条件增益（得寸进尺：雨天 → 双攻+100%）
        self._apply_weather_buffs()
        # order 160 上回合系别条件：热成像/冷光源本回合 payload
        self._refresh_order160_buffs()
        # order 130 致死预判（预警/哨兵：敌方技能能打死我 → 速度+50）
        self._apply_lethal_watch()

        # 0. 技能替换（order 132 借用/取念/复写："每回合随机变成…"）
        self._apply_skill_rewrite("player")
        self._apply_skill_rewrite("opponent")

        # 0b. 玩家魔法与精灵动作同回合（官方抓包 perform：先魔法，后宠物技能）。
        # 组合动作 = 普通动作 + magic_target；这里先结算魔法，再把动作还原成
        # 纯技能/换人/聚能，避免 magic 再占一次行动。
        if action_player.magic_target is not None and action_player.kind != "magic":
            self._execute_magic("player", "opponent",
                                Action("magic", magic_target=action_player.magic_target))
            action_player = replace(action_player, magic_target=None)
        if action_opponent.magic_target is not None and action_opponent.kind != "magic":
            self._execute_magic("opponent", "player",
                                Action("magic", magic_target=action_opponent.magic_target))
            action_opponent = replace(action_opponent, magic_target=None)

        # 1. 换人阶段：任一方换人 → 本回合结束；迅捷是特例（入场后自动使用）
        if action_player.is_switch or action_opponent.is_switch:
            if action_player.is_switch and action_opponent.is_switch:
                # 双方同时换人：入场顺序按速度/同速权重（官方无并列字段；
                # 不再固定 player 先，保证两侧对称且事件可审计）
                first, _, second, _ = self._determine_order(
                    "player", action_player, "opponent", action_opponent)
                self.log({"kind": "switch_both", "first": first,
                          "design": "双方同时换人：先比当前速度，完全同速按"
                                    " player=3/opponent=2 权重（E3 补全）",
                          "evidence": "BATTLE_GLOBAL_CONFIG.battle_Random_speed；"
                                      "官方无并列字段"})
                self._resolve_switch(first, action_player if first == "player" else action_opponent)
                self._resolve_switch(second, action_player if second == "player" else action_opponent)
            else:
                self._resolve_switch("player", action_player)
                self._resolve_switch("opponent", action_opponent)
            # 迅捷（desc_id=1005）：主动换人入场后，自动使用第一个能量够的迅捷技能
            if action_player.is_switch:
                self._swift_on_switch("player")
            if action_opponent.is_switch:
                self._swift_on_switch("opponent")
            st.phase = "switch_phase"
            winner = self.check_winner()
            if winner:
                return self._finish(winner)
            if self.switch_ends_turn:
                self._flush_order151()
                self._turn_end()
                self._refresh_battle_memory()
                st.turn += 1
                st.phase = "next_turn"
                winner = self.check_winner()
                if winner:
                    return self._finish(winner)
                if st.turn > self.max_turns:
                    return self._finish(self._timeout_winner())
                return None
            # 官方客户端口径（BattleManager.OnBattleCmdSyncNotify）：
            # 每回合每个玩家只提交一个 BATTLE_REQ_TYPE（CAST_SKILL / CHANGE_PET /
            # CATCH_PET / ROLE_MAGIC 互斥），换人即本回合行动。对手仍正常行动，
            # 攻击目标已是新上场精灵。
            # 观战 r12「401 换上场后 7150260」不是"换人+技能同回合"：7150260 飞羽
            # 自带 desc_id=1005 迅捷，由 _swift_on_switch 入场自动释放。
            # 若外部显式传入 switch+move_slot 组合，这里仍允许执行（扩展接口），
            # 但 legal_actions 不把它作为常规选项，避免与官方"一回合一个指令"冲突。
            if action_player.is_switch:
                action_player = (Action("move", move_slot=action_player.move_slot)
                                 if action_player.move_slot is not None
                                 else Action("none"))
            if action_opponent.is_switch:
                action_opponent = (Action("move", move_slot=action_opponent.move_slot)
                                   if action_opponent.move_slot is not None
                                   else Action("none"))

        # 2. 先手判定（含官方应对：应对成功必定先手）
        st.phase = "order_build"
        counter_side = self._detect_counter(action_player, action_opponent)
        if counter_side:
            other = st.opponent_of(counter_side)
            first_side, first_action = counter_side, (
                action_player if counter_side == "player" else action_opponent)
            second_side, second_action = other, (
                action_opponent if counter_side == "player" else action_player)
        else:
            first_side, first_action, second_side, second_action = self._determine_order(
                "player", action_player, "opponent", action_opponent,
            )

        # 3. 先手行动
        st.phase = "action_execute"
        winner = self._execute_action(first_side, first_action, second_side, second_action, is_first=True)
        if winner:
            return self._finish(winner)

        # 力竭强制换人：新上场的精灵本回合不行动（官方「倒下换人后本回合不行动」）
        if second_side in self._faint_switched:
            self.log({"kind": "action_skipped", "side": second_side,
                      "reason": "faint_switch",
                      "evidence": "E0 力竭换人后本回合不行动"})
        else:
            # 打断（desc_id=1011）：应对成功附带打断 → 对方本回合行动作废
            int_meta = (self._turn_meta.get(first_side) or {}).get("interrupt")
            if int_meta:
                second_action = self._apply_interrupt(first_side, second_side,
                                                      second_action, int_meta)

            # 4. 后手行动
            winner = self._execute_action(second_side, second_action, first_side, first_action, is_first=False)
            if winner:
                return self._finish(winner)

        # 5. 回合末
        st.phase = "turn_end"
        # order 151 资源转化（能量/过量治疗 → payload），回合结束前结算
        self._flush_order151()
        self._turn_end()
        self._refresh_battle_memory()
        st.turn += 1
        st.phase = "next_turn"
        winner = self.check_winner()
        if winner:
            return self._finish(winner)
        if st.turn > self.max_turns:
            return self._finish(self._timeout_winner())
        return None

    def _timeout_winner(self) -> str | None:
        """50 回合上限判胜：先比剩余魔力值，相等再比全队剩余血量，仍相等平局。

        魔力值 = SideState.available_hp（PVP 4/4，力竭按 consume_role_hp 扣）；
        血量 = 该方队伍所有精灵当前 HP 之和（力竭为 0）。
        """
        st = self.state
        sides = st.side_ids()
        mp = {s: int(st.sides[s].available_hp) for s in sides}
        best_mp = max(mp.values())
        top = [s for s in sides if mp[s] == best_mp]
        basis = "mp"
        if len(top) == 1:
            winner = top[0]
        else:
            hp = {s: sum(max(0, int(c.hp)) for c in st.sides[s].team)
                  for s in sides}
            best_hp = max(hp.values())
            top = [s for s in top if hp[s] == best_hp]
            basis = "hp"
            winner = top[0] if len(top) == 1 else None
        self.log({"kind": "turn_limit_judgement", "turn": st.turn,
                  "max_turns": self.max_turns, "basis": basis,
                  "mp": mp,
                  "hp": {s: sum(max(0, int(c.hp)) for c in st.sides[s].team)
                         for s in sides},
                  "winner": winner,
                  "evidence": "50回合上限：魔力 → 剩余血量 → 平局"})
        return winner

    # ---------------- 行动执行 ----------------
    def _weather_element_rewrite(self, move):
        """天光 7060220：技能系别随天气，伤害计算前生效。

        官方标记在技能 effect → buff base 参数里：``[skill_id],[element_code],[0]``。
        buff 20400420 的 6 个 base 是互斥候选；只取与当前天气 ``element_code``
        匹配的那个（无天气/缺 element_code 时按光系 6）。
        """
        for ref in (move.effects or []):
            bdef = self.data.buffs.get(str(ref.get("effect_id") or ""))
            if not bdef:
                continue
            for base in (bdef.get("_bases") or []):
                for bp in (base.get("buffbase_param") or []):
                    for eid in (bp.get("params") or []):
                        eff = self.data.effects.get(str(eid))
                        if not eff or int(eff.get("effect_order") or 0) != 85:
                            continue
                        groups = [p.get("params") or []
                                  for p in (eff.get("effect_param") or [])]
                        if len(groups) < 2 or not groups[0]:
                            continue
                        if str(groups[0][0]) != move.skill_id:
                            continue
                        to_code = int((groups[1][0] if groups[1] else 0) or 0)
                        wdef = self.data.weather(self.state.field.weather) or {}
                        if to_code != int(wdef.get("element_code") or 6):
                            continue
                        dst = next((z for z, c in self.data.element_zh2code.items()
                                    if c == to_code), None)
                        if dst and dst != move.element:
                            self.log({"kind": "skill_element_weather",
                                      "move": move.skill_id,
                                      "weather": self.state.field.weather,
                                      "from": move.element, "to": dst,
                                      "evidence": "E0 天光 desc"})
                            return replace(move, element=dst)
        return move

    def _apply_tooth_change(self, side_id: str, actor) -> None:
        """换牙 200331：驱散自己的减益后，物攻永久+50%（最多 1 次）。"""
        if str(self._fid(self.data, actor) or "") != "200331":
            return
        if actor.ability_state.get("tooth_change_used"):
            return
        if not actor.ability_state.pop("dispelled_own_debuff", False):
            return
        bdef = self.data.buffs.get("23033120")
        base = (self.data.buff_bases.get(
            str((bdef.get("buff_base_ids") or [None])[0])) if bdef else None)
        if bdef:
            bufmod.apply_buff(actor, bdef, base, stacks=1,
                              source_uid=actor.instance_id)
        actor.ability_state["tooth_change_used"] = True
        self.log({"kind": "tooth_change_atk", "side": side_id,
                  "target": actor.instance_id,
                  "evidence": "E0 换牙 驱散自己减益→物攻+50%"})

    def _apply_high_snow(self, side_id: str, enemy, actor) -> None:
        """高吹雪 200335：使敌方获得 10 层冻结后，天气变暴风雪 5 回合（最多 1 次）。"""
        if str(self._fid(self.data, actor) or "") != "200335":
            return
        if actor.ability_state.get("high_snow_used"):
            return
        freeze = next((b for b in (enemy.active_buffs or [])
                       if b.buff_id == "20580010"), None)
        if not freeze or int(getattr(freeze, "stacks", 0) or 0) < 10:
            return
        actor.ability_state["high_snow_used"] = True
        self.state.field.weather = "snowstorm"
        self.state.field.weather_turns = 5
        self.state.field.weather_source = "200335"
        self.state.field.order_rule = "normal"
        self.log({"kind": "high_snow_weather", "side": side_id,
                  "weather": "snowstorm", "remaining_turns": 5,
                  "evidence": "E0 高吹雪 desc 10层冻结→暴风雪5回合"})

    def _apply_two_diff_moves(self, actor, enemy, move, side_id: str) -> None:
        """200292 大火球 / 200291 大雪球：2 次不同系技能后触发，随后特性重置。"""
        from . import buffs as _bm2
        fid = str(self._fid(self.data, actor) or "")
        cfg = ((self.data.charge or {}).get("features") or {}).get(fid) or {}
        if cfg.get("free_after_2_diff_moves") and move.element == "火":
            seen = actor.ability_state.setdefault("fireball_moves", [])
            if move.skill_id not in seen:
                seen.append(move.skill_id)
            if len(seen) >= 2:
                actor.charge_free += 1
                actor.ability_state["fireball_moves"] = []
                self.log({"kind": "charge_free_granted", "side": side_id,
                          "source": "200292", "moves": list(seen),
                          "evidence": "E0 大火球 2次不同火系技能后免蓄"})
        if fid == "200291" and move.element == "冰":
            seen = actor.ability_state.setdefault("snowball_moves", [])
            if move.skill_id not in seen:
                seen.append(move.skill_id)
            if len(seen) >= 2:
                actor.ability_state["snowball_moves"] = []
                bdef = self.data.buffs.get("20580010")
                base = (self.data.buff_bases.get(
                    str((bdef.get("buff_base_ids") or [None])[0]))
                    if bdef else None)
                if bdef:
                    _bm2.apply_buff(enemy, bdef, base, stacks=4,
                                    source_uid=actor.instance_id)
                self.log({"kind": "snowball_freeze", "side": side_id,
                          "target": enemy.instance_id, "stacks": 4,
                          "moves": list(seen),
                          "evidence": "E0 大雪球 2次不同冰系技能后4层冻结"})

    def _apply_choice_branch(self, meta, actor: CombatantState,
                             enemy: CombatantState, move, slot, side_id: str,
                             damage: int) -> None:
        """执行一个 3019 选择分支（buff / effect 两类）。"""
        if not meta:
            return
        if meta.get("kind") == "buff":
            for bid, stk in ((meta.get("buff_id"), meta.get("stacks") or 1),
                             (meta.get("extra_buff_id"),
                              meta.get("extra_stacks") or 0)):
                if not bid:
                    continue
                bdef = self.data.buffs.get(str(bid))
                if not bdef:
                    continue
                base = self.data.buff_bases.get(
                    str((bdef.get("buff_base_ids") or [None])[0]))
                inst = bufmod.apply_buff(actor, bdef, base, stacks=int(stk),
                                         source_uid=actor.instance_id)
                if inst:
                    self.log({"kind": "buff_applied", "target": actor.instance_id,
                              "buff_id": str(bid), "name": bdef.get("name"),
                              "stacks": inst.stacks, "source": "choice_branch"})
        elif meta.get("kind") == "effect":
            eid = str(meta.get("effect_id") or "")
            scope = meta.get("target") or "enemy"
            tgts = [actor] if scope == "self" else (
                [actor, enemy] if scope == "both" else [enemy])
            for tgt in tgts:
                # user 也设为 tgt：驱散族按 effect.type 选目标（type=1→user / 2→target），
                # 选择分支的 scope 需要两者一致，否则「双方」会重复作用在自己身上
                cctx = EffectContext(
                    user=tgt, target=tgt, move=move, slot=slot,
                    field=self.state.field, data=self.data, rng=self.rng,
                    log=self.log, damage_dealt=damage,
                    state=self.state, user_side=side_id,
                )
                self.effect_resolver.resolve(cctx, [{"effect_id": eid}], moment=None)
            self.log({"kind": "choice_effect", "side": side_id,
                      "move": move.skill_id, "effect_id": eid,
                      "target": scope,
                      "evidence": "E0 desc_id=3019 选择分支"})

    def _apply_burst_payloads(self, side_id: str, enemy_side_id: str,
                              actor: CombatantState, enemy: CombatantState,
                              move, slot=None) -> None:
        """order 93 kind=4 迸发 payload：buff（超负荷等）与即时 effect。"""
        from . import buff_orders as _bo
        for pid, target_code in _bo.burst_payload_buffs(
                self.data, actor, move):
            target = enemy if target_code == 3 else actor
            if target is None or not target.is_alive():
                continue
            bdef = self.data.buffs.get(pid)
            if not bdef:
                continue
            base = self.data.buff_bases.get(
                str((bdef.get("buff_base_ids") or [None])[0]))
            bufmod.apply_buff(target, bdef, base, stacks=1,
                              source_uid=actor.instance_id)
            self.log({"kind": "order93_burst_payload", "side": side_id,
                      "skill": move.skill_id, "target": target.instance_id,
                      "buff_id": pid, "target_code": target_code,
                      "evidence": "E0 order93 kind4 payload"})
        for eid, target_code in _bo.burst_payload_effects(
                self.data, actor, move):
            target = enemy if target_code == 3 else actor
            if target is None or not target.is_alive():
                continue
            from .effects import EffectContext
            ctx = EffectContext(
                user=actor, target=target, move=move, slot=slot,
                field=self.state.field, data=self.data, rng=self.rng,
                log=lambda e, _s=side_id: self.log({**e, "side": _s}),
                state=self.state, user_side=side_id,
            )
            self.effect_resolver.resolve(ctx, [{"effect_id": eid}], moment=None)
            self.log({"kind": "order93_burst_effect", "side": side_id,
                      "skill": move.skill_id, "target": target.instance_id,
                      "effect_id": eid, "target_code": target_code,
                      "evidence": "E0 order93 kind4 effect"})

    def _apply_order64_payloads(self, ctx, side_id: str,
                                enemy_side_id: str, move,
                                damage_result=None) -> None:
        """执行 order 64 op=3 的附加 payload。

        数据链见 `engine/buff_orders.skill_payloads`：payload 可以是 buff 或
        effect；effect 走 `EffectResolver`，其中 effect_id 级特例在
        `engine/effect_extras.py` 注册（如 1001030 追加系别伤害）。

        触发码（BUFFBASE order64 第 6 组）：
        * 12 = 技能使用时立即执行（奉献/中毒/吸血等）；
        * 9  = “下一次攻击”：变化技（含重组本体）只挂起，攻击命中后才执行，
               执行后消耗来源 buff（重组 20642030/20642040）。
        """
        from . import buff_orders as _bo
        for ids, target_type, trigger, source_buff in _bo.skill_payloads(
                self.data, ctx.user, move, slot=getattr(ctx, "slot", None)):
            if trigger == _bo.ORDER64_TRIGGER_NEXT_ATTACK and not move.is_attack():
                continue
            target = (self.state.sides[enemy_side_id].active
                      if target_type == 3 else ctx.user)
            if target is None or not target.is_alive():
                continue
            for pid in ids:
                sid = str(pid)
                if sid in self.data.buffs:
                    bdef = self.data.buffs[sid]
                    base = self.data.buff_bases.get(
                        str((bdef.get("buff_base_ids") or [None])[0]))
                    bufmod.apply_buff(target, bdef, base, stacks=1,
                                      source_uid=ctx.user.instance_id)
                    self.log({"kind": "devotion_payload_buff",
                              "side": side_id, "target": target.instance_id,
                              "buff_id": sid, "skill": move.skill_id,
                              "evidence": "E2 order64 op3 奉献收益"})
                    # payload 载体自带 order17 trigger_type=None 时，获得即展开
                    # （维管束重构 20642091 → 1019003 +3 能量）；tt=7 留给回合末。
                    if (self.features._prelude_parts(self.data, bdef)
                            and self.features._base_trigger(
                                self.data, {"effect_id": sid}) is None):
                        tgt_side = next(
                            (s for s in self.state.side_ids()
                             if self.state.sides[s].active is target), side_id)
                        foe_side = self.state.opponent_of(tgt_side)
                        self.features._expand_prelude(
                            tgt_side, target,
                            self.state.sides[foe_side].active, bdef)
                elif sid in self.data.effects:
                    self.effect_resolver.resolve(
                        ctx, [{"effect_id": sid}], moment=None)
            if trigger == _bo.ORDER64_TRIGGER_NEXT_ATTACK and source_buff:
                # 一次性触发：重组 buff 用后移除（add_max=1，“下一次攻击”）
                ctx.user.active_buffs = [
                    b for b in ctx.user.active_buffs
                    if str(b.buff_id) != str(source_buff)]
                self.log({"kind": "order64_next_attack_consumed",
                          "side": side_id, "buff_id": source_buff,
                          "skill": move.skill_id,
                          "evidence": "E0 重组「下一次攻击时」"})

    def _execute_action(self, side_id: str, action: Action,
                        enemy_side_id: str, enemy_action: Action, is_first: bool,
                        force_release: bool = False,
                        extra_release: bool = False) -> str | None:
        side = self.state.sides[side_id]
        enemy_side = self.state.sides[enemy_side_id]
        actor = side.active
        enemy = enemy_side.active
        self._refresh_dynamic_ability_buffs()

        if action.kind == "magic":
            return self._execute_magic(side_id, enemy_side_id, action)

        if action.kind == "gather":
            self._turn_meta[side_id] = {"category": None, "attack": False, "counter": False}
            # 聚能 = 官方技能 7000010「获得5点能量」→ effect 1019005（E0）
            gained = self._gather_official(actor)
            side.gathers += 1          # order 100 盗魂铃「首次入场前敌方每聚能1次」
            self.log({"kind": "gather", "side": side_id, "amount": gained,
                      "source": "7000010 effect 1019005"})
            # 储备金 200330：「自己每使用1次聚能」→ order64 作用范围含聚能技能
            # 7000010，附加 payload 20176330（回合末物攻 +50%）
            _gm = self.data.moves.get("7000010")
            if _gm is not None:
                _gctx = EffectContext(
                    user=actor, target=self.state.sides[enemy_side_id].active,
                    move=_gm, slot=None, field=self.state.field, data=self.data,
                    rng=self.rng,
                    log=lambda e, _s=side_id: self.log({**e, "side": _s}),
                    state=self.state, user_side=side_id)
                self._apply_order64_payloads(_gctx, side_id, enemy_side_id, _gm)
            return None

        if action.kind == "switch":
            self._turn_meta[side_id] = {"category": None, "attack": False, "counter": False}
            self._resolve_switch(side_id, action)
            return None

        if action.kind != "move":
            self.log({"kind": "action_skipped", "side": side_id, "reason": action.kind})
            return None

        slot_idx = action.move_slot
        slot = next((m for m in actor.move_slots if m.slot_index == slot_idx), None)
        if slot is None:
            self.log({"kind": "invalid_action", "side": side_id, "reason": "no_slot"})
            return None
        move = slot.move
        # BRT_SKILL 快照：只消耗本次行动开始前已存在的 buff。行动内临时挂载的
        # 吸血/条件 buff（如困兽 20540023）由本次伤害消费，不在行动末误删。
        _skill_buff_ids = self._skill_buffs_to_consume(actor)

        # 官方应对模式：技能转为"应对！X"变体执行（能耗按变体行，官方 0）
        variant = getattr(self, "_counter_variant", {}).pop(side_id, None)
        is_counter_exec = variant is not None
        if variant is not None:
            self.log({"kind": "counter_mode", "side": side_id,
                      "base_id": slot.move.skill_id,
                      "variant_id": variant.skill_id,
                      "variant_name": variant.name_zh})
            move = variant
        fm = (self.data.feature_modifiers or {}).get("modifiers", {})
        rw = (fm.get(self._fid(self.data, actor)) or {}).get("element_rewrite")
        if rw and move.element in rw:
            move = replace(move, element=rw[move.element])   # 展翅：普系→翼系（desc E0）
        # 天光 7060220：技能系别随天气（order85 标记，伤害前生效）
        move = self._weather_element_rewrite(move)
        _cat = self._action_category(move)
        # 官方 PVP 文本：上回合用过防御类技能 → 本回合不能再防御
        # （额外释放/强制释放不属于玩家主动选择防御，不拦截）
        if (self.defense_no_repeat and not extra_release and not force_release
                and actor.last_turn_category == "defense"
                and _cat == "defense"):
            self.log({"kind": "defense_blocked", "side": side_id,
                      "skill_id": move.skill_id,
                      "move_id": move.skill_id, "name_zh": move.name_zh,
                      "evidence": "E0 PVP_MATCH_TIPS_CONF 4：上回合用过防御→本回合无法防御"})
            return None
        _prev107 = bool((self._turn_meta.get(side_id) or {}).get("order107_applied"))
        self._turn_meta[side_id] = {
            "category": _cat,
            "attack": bool(move.is_attack()),
            "counter": is_counter_exec,
            # order 148 合拍需要比对「系别/类型/能耗」
            "element": move.element,
            "cost": int(move.energy_cost or 0),
        }
        # 换人阶段可能已结算 order107；行动阶段重写 meta 时要保留防重标记。
        if _prev107:
            self._turn_meta[side_id]["order107_applied"] = True

        # order 42（ET_BUFF_CONVERT）：毒雾「敌方所有增益 → 同层数中毒」
        from . import buff_orders as _bo42
        _rule42 = _bo42.order42_convert_rule(self.data, move)
        if _rule42:
            from . import buffs as _bm42
            victims = [enemy] if _rule42["scope"] == 2 else [actor]
            converted = 0
            for victim in victims:
                for b in list(getattr(victim, "active_buffs", []) or []):
                    if getattr(b, "polarity", None) != "positive":
                        continue
                    converted += int(b.stacks or 1)
                    _bm42.remove_buff(victim, b.buff_id)
            converted = min(converted, _rule42["cap"])
            if converted > 0:
                for pid in _rule42["payloads"]:
                    bdef = self.data.buffs.get(pid)
                    if not bdef:
                        continue
                    base = self.data.buff_bases.get(
                        str((bdef.get("buff_base_ids") or [None])[0]))
                    _bm42.apply_buff(victims[0], bdef, base, stacks=converted,
                                     source_uid=actor.instance_id)
                self.log({"kind": "buff_converted", "side": side_id,
                          "target": victims[0].instance_id, "stacks": converted,
                          "payloads": _rule42["payloads"],
                          "evidence": "E0 order 42（ET_BUFF_CONVERT）"})

        # order 43（ET_BUFF_BY_HP）：按血量条件施加 payload。
        # 只接解释器在 moment=11 不执行的 cm=7 引用（撕咬连击 / 困兽吸血要在伤害计算前就位）；
        # cm=11 引用（极限撕裂）由 effect_orders 的同一解析执行，这里不再重复施加。
        from . import buff_orders as _bo43hp
        _rule43 = _bo43hp.order43_hp_rule(self.data, move, moments={7})
        if _rule43:
            _name43, _br43 = _bo43hp.order43_branch(actor, _rule43)
            if _br43["buffs"] or _br43["effects"]:
                _tgt43 = enemy if (_br43["target"] == "enemy" and enemy is not None) else actor
                for _eid43 in _br43["effects"]:
                    _eff43 = self.data.effects.get(_eid43) or {}
                    if int(_eff43.get("effect_order") or 0) == 32:      # ET_MULTIPLE = 连击数
                        groups = [(p.get("params") or []) for p in _eff43.get("effect_param") or []]
                        try:
                            n = int((groups[0] or [1])[0] or 1)
                        except (TypeError, ValueError, IndexError):
                            n = 1
                        actor.ability_state["combo_bonus_once"] = (
                            int(actor.ability_state.get("combo_bonus_once") or 0) + n)
                if _br43["buffs"]:
                    from . import buffs as _bm43hp
                    for _bid43 in _br43["buffs"]:
                        bdef = self.data.buffs.get(_bid43)
                        if not bdef:
                            continue
                        base = self.data.buff_bases.get(
                            str((bdef.get("buff_base_ids") or [None])[0]))
                        _bm43hp.apply_buff(_tgt43, bdef, base, stacks=1,
                                           source_uid=actor.instance_id)
                self.log({"kind": "hp_condition_payload", "side": side_id,
                          "skill": move.skill_id, "threshold": _rule43["threshold"],
                          "branch": _name43,
                          "buffs": _br43["buffs"], "effects": _br43["effects"],
                          "evidence": "E0 order 43（ET_BUFF_BY_HP）"})

        # 守护技（Skill_Type=3）：本回合减伤 buff 只持续本回合，回合末移除
        if _cat == "defense":
            from . import buff_orders as _bo_def
            ids = []
            for refx in move.effects or []:
                eid = str(refx.get("effect_id"))
                bdef = self.data.buffs.get(eid)
                if not bdef:
                    continue
                if _bo_def.damage_reduction_base(eid, self.data):
                    ids.append(eid)
            if ids:
                actor.ability_state["defense_buffs"] = ids
                self.log({"kind": "defense_buffs_marked", "side": side_id,
                          "buffs": ids, "evidence": "E0 desc 本回合减伤"})

        # 蓄力释放（desc_id=1007）：再次选择正在蓄力的技能 = 释放，不再收费
        # （T1 蓄力时已支付；官方无反证，E4 工程默认记入 charge.yaml）
        ch = (self.data.charge or {})
        is_release = bool(actor.charging_move
                          and actor.charge_stack > 0
                          and move.skill_id == actor.charging_move)
        # order 15 额外释放：同一技能第二次结算不再收费（官方「释放2次」不是两次耗能）
        cost = 0 if (is_release or extra_release) else self._energy_cost(actor, move, slot)
        if actor.energy < cost:
            # order 24：能量不足时用生命抵押（石头大餐/骗局/虚假破产，desc E0）
            from . import buff_orders as _bo24
            conv_bp = _bo24.hp_for_energy_bp(self.data, actor)
            if conv_bp > 0 and actor.hp > 1:
                missing = cost - actor.energy
                pay = int(actor.max_hp * conv_bp / 10000) * missing
                real = min(pay, max(0, actor.hp - 1))
                actor.hp -= real
                self.log({"kind": "hp_paid_for_energy", "side": side_id,
                          "target": actor.instance_id, "energy_missing": missing,
                          "hp_paid": real, "hp_left": actor.hp,
                          "evidence": "E0 order 24"})
                actor.lose_energy(actor.energy)
            else:
                # 兜底：聚能并记录，而不是假装用了技能
                gained = actor.gain_energy(self.gather_energy)
                self.log({"kind": "gather", "side": side_id, "amount": gained,
                          "reason": "invalid_fallback_insufficient_energy"})
                return None
        else:
            actor.lose_energy(cost)
        # 整点报时 200246：累计消耗能量（回合末检查恰好 12）
        if cost:
            actor.ability_state["energy_spent_total"] = (
                int(actor.ability_state.get("energy_spent_total", 0)) + int(cost))
        uses_before = slot.use_count          # rule 4/13「使用后」口径用行动前次数
        slot.use_count += 1                   # 额外释放同样是一次真实释放
        # order 15 噼啪！：入场后首次行动，所选技能使用次数额外 +1（desc E0，无能量部分）
        if actor.ability_state.pop("first_action_bonus", False):
            slot.use_count += 1
            self.log({"kind": "first_action_bonus", "side": side_id,
                      "instance_id": actor.instance_id, "slot": slot.slot_index,
                      "use_count": slot.use_count, "evidence": "E0 order 15"})
        # order 93 kind=4：迸发使本技能使用次数额外 +N（双联脉冲 7110350）
        from . import buff_orders as _bo_burst
        _burst_uses = _bo_burst.burst_use_count_add(self.data, actor, move)
        if _burst_uses:
            slot.use_count += _burst_uses
            self.log({"kind": "order93_use_count", "side": side_id,
                      "target": actor.instance_id, "skill": move.skill_id,
                      "delta": _burst_uses, "use_count": slot.use_count,
                      "evidence": "E0 order93 kind4 → order108 code5"})
        # 最近使用技能（order 161 翻垃圾桶：敌方最近使用过的技能）
        side.last_move_id = move.skill_id
        # 队伍级技能使用史（order 100「入场前己方精灵每放1次X系技能」，E0 参数）
        if move.element:
            side.element_uses[move.element] = side.element_uses.get(move.element, 0) + 1
            side.turn_elements.add(move.element)
        # order 100 params[5]：按实际能耗统计（圣龙的心愿「每使用1次能耗3的技能」）
        if not extra_release:
            side.skill_cost_uses[int(cost)] = (
                side.skill_cost_uses.get(int(cost), 0) + 1)
        # order34 effect：按技能类别统计（定向精炼/拨浪鼓）
        side.kind_uses[_cat] = side.kind_uses.get(_cat, 0) + 1

        # ---- 蓄力状态机（desc_id=1007，charge.yaml E0 锚定） ----
        cm = (ch.get("charged_moves") or {}).get(move.skill_id)
        is_charge_action = move.skill_id in (ch.get("charge_actions") or {})
        exempt = move.skill_id in (ch.get("charge_exempt") or [])
        segments = 1
        if is_release:
            # 释放：段数 = 蓄力层数（积蓄"每蓄一回合，释放次数+1"），清状态
            segments = max(1, actor.charge_stack)
            actor.charge_stack = 0
            actor.charging_move = None
            self.log({"kind": "charge_release", "side": side_id,
                      "move_id": move.skill_id, "name_zh": move.name_zh,
                      "segments": segments})
        elif (cm or is_charge_action) and not exempt and not force_release:
            if not self._charge_entry_blocked(actor, move):
                actor.charge_stack += 1
                actor.charge_count += 1
                actor.charging_move = move.skill_id if cm else None
                # order68 蓄力监听：深红龙击/画龙点睛等技能 carrier 计数
                from . import buff_orders as _bo68c
                _bo68c.order68_notify(self.data, self.state, "20880010",
                                      actor, log=self.log)
                cf = (ch.get("features") or {}).get(self._fid(self.data, actor) or "") or {}
                if cf.get("cost_down_per_charge"):
                    down = int(cf["cost_down_per_charge"])   # 洄游：全技能能耗永久-2
                    actor.ability_state["charge_cost_down"] = (
                        actor.ability_state.get("charge_cost_down", 0) + down)
                self.log({"kind": "charge_start", "side": side_id,
                          "move_id": move.skill_id, "name_zh": move.name_zh,
                          "stack": actor.charge_stack,
                          "locked": bool(cm)})
                winner = self._after_action_faint(side_id, enemy_side_id)
                return winner
            elif actor.charge_free > 0:
                actor.charge_free -= 1   # "下次技能无需蓄力"消耗 1 层

        # 选择技分支（desc_id=3019 / fork_road）：只执行选中分支
        choice_meta = None
        ch_row = (getattr(self.data, "choices", None) or {}).get(move.skill_id)
        if ch_row and ch_row.get("branches"):
            ci = action.choice if action.choice is not None else 0
            branches = ch_row["branches"]
            ci = max(0, min(ci, len(branches) - 1))
            choice_meta = branches[ci]
            # 猫精灵的礼物 200307：同一选择技「明」「暗」各用 1 次 = 完整 1 次
            _side = self.state.sides[side_id]
            _mask = int(_side.choice_branches.get(move.skill_id, 0)) | (1 << ci)
            if _mask == 0b11 and int(_side.choice_branches.get(move.skill_id, 0)) != 0b11:
                _side.choice_complete += 1
                self.log({"kind": "choice_pair_complete", "side": side_id,
                          "move": move.skill_id,
                          "complete": _side.choice_complete,
                          "evidence": "E0 200307 desc 明和暗各1次"})
                _mask = 0            # 重新累计下一次完整使用
            _side.choice_branches[move.skill_id] = _mask
            self.log({"kind": "choice_applied", "side": side_id,
                      "move": move.skill_id, "branch": ci,
                      "fork_text": (ch_row.get("fork_text") or [None])[ci]
                      if ci < len(ch_row.get("fork_text") or []) else None,
                      "kind_of": choice_meta.get("kind")})

        # order 23「技能使用时」payload（trigger_type=12，p8=0）：嫁祸的
        # 连击 buff、生命戏法的代价/威力需要在段数与伤害前生效。
        self.features.order23_skill_triggers(side_id, move, phase="pre_action")

        # 连击段数（desc_id=3005 连击数 + 1032xxx 基础段数）
        segments = max(segments, self._total_segments(
            actor, enemy, move, slot=slot, is_first=is_first))
        # order23 行动前施加的连击 buff（嫁祸 21080150）属于本次行动，需在
        # 行动末消费；一并并入本次快照。
        _skill_buff_ids |= self._combo_buff_ids(actor)

        self.log({"kind": "move_used", "side": side_id, "move_id": move.skill_id,
                  "name_zh": move.name_zh, "target": enemy.instance_id,
                  "segments": segments})
        # 200292 大火球 / 200291 大雪球：2 次不同系技能后触发，随后重置
        self._apply_two_diff_moves(actor, enemy, move, side_id)

        # 技能使用史（1034xxx 队伍行动历史族，E0 "使用过X类技能"）
        if move.category in ("physical", "magic"):
            actor.used_skill_kinds.add(move.category)
        if getattr(move, "skill_type", None) == 2:
            actor.used_skill_kinds.add("status")
        elif getattr(move, "skill_type", None) == 3:
            actor.used_skill_kinds.add("defense")

        # 怨力打击（desc E0）："蓄力期间受到攻击，本技能威力变为敌方技能威力的3倍"
        charge_meta = cm or {}
        revenge = charge_meta.get("revenge")
        if revenge and actor.charge_hit_power:
            new_power = int(actor.charge_hit_power * revenge)
            self.log({"kind": "charge_revenge", "side": side_id,
                      "base_power": move.base_power(), "hit_power": actor.charge_hit_power,
                      "revenge_power": new_power})
            move = replace(move, power_params=[new_power] + list(move.power_params[1:]))
        actor.charge_hit_power = None

        # 选择分支：威力加成 / 连击段数
        if choice_meta:
            if choice_meta.get("kind") == "power_bonus" and choice_meta.get("power_add"):
                add = int(choice_meta["power_add"])
                move = replace(move, power_params=[move.base_power() + add]
                               + list(move.power_params[1:]))
            elif choice_meta.get("kind") == "combo":
                cid = str(choice_meta.get("effect_id") or "")
                cef = self.data.effects.get(cid) or {}
                cps = [p.get("params") or [] for p in (cef.get("effect_param") or [])]
                if cps and cps[0]:
                    segments = max(segments, int(cps[0][0] or 1))

        # order 23 攻击前 payload（params[8]=3，例：月牙雪糕 200205 先按敌方
        # 冻结层数挂星陨印记，再结算本次攻击）。
        self.features.order23_skill_triggers(
            side_id, move, phase="pre_attack")

        # order 8：无视敌方系别抵抗（应对！虫击 / 草虫冲击换人条件）
        from . import buff_orders as _bo_ir
        _ignore_resist = _bo_ir.ignore_resistance_for_move(
            self.data, actor, move, slot=slot)

        damage = 0
        last_result = None
        _freeze_double = False
        if move.is_attack() and enemy.is_alive():
            for seg in range(segments):
                ctx = DamageContext(
                    attacker=actor, defender=enemy, move=move, slot=slot,
                    field=self.state.field, data=self.data, rng=self.rng,
                    is_counter_exec=is_counter_exec,
                    countered_power=self._countered_power.get(side_id, 0.0),
                    enemy_team=list(enemy_side.team),
                    first_strike=bool(is_first),
                    state=self.state,
                    actual_cost=cost,
                    uses_before=uses_before,
                    ignore_resistance=_ignore_resist,
                )
                self.rules["_runtime_weather"] = self.state.field.weather
                result = self.damage_model.compute(ctx)
                if getattr(ctx, "freeze_double", False):
                    _freeze_double = True
                last_result = result
                damage += enemy.take_damage(result.damage)
                # order 11 params[5]=1：减免的伤害转为回复（无畏之心 应对！）
                from . import buff_orders as _bo_heal
                if (result.pre_reduction > result.damage
                        and _bo_heal.damage_reduction_heals(self.data, enemy)):
                    healed = enemy.heal(result.pre_reduction - result.damage)
                    if healed:
                        self.log({"kind": "damage_to_heal", "side": enemy_side_id,
                                  "target": enemy.instance_id, "amount": healed,
                                  "evidence": "E0 order 11 params[5]=1"})
                # 目标已力竭：停止后续连击段。否则后续段会继续打尸体，
                # 并触发受击钩子/把 hp_before_damage 写成 0（化茧回滚错误）。
                if not enemy.is_alive():
                    break
            fp_def = (self.data.feature_modifiers or {}).get("modifiers", {})
            slower = (fp_def.get(self._fid(self.data, enemy)) or {}).get("slower_damage_taken_mult")
            if slower and is_first:
                extra = int(damage * (slower - 1.0))
                if extra > 0:
                    damage += enemy.take_damage(extra)
                self.log({"kind": "slower_penalty", "side": enemy_side_id,
                          "extra": extra, "evidence": "E0 展翅 desc"})
            if _freeze_double and int(enemy.statuses.get("freeze", 0)) > 0:
                enemy.statuses["freeze"] = int(enemy.statuses["freeze"]) * 2
                self.log({"kind": "freeze_doubled", "side": enemy_side_id,
                          "target": enemy.instance_id,
                          "freeze": enemy.statuses["freeze"],
                          "evidence": "E0 order 29 应对状态：冻结翻倍（每回合只翻一次）"})
            enemy.last_hit_by = f"{actor.instance_id}|{slot.slot_index}"
            enemy.ability_state["damaged_this_turn"] = True
            from . import energy_rules as _er_hit
            _er_hit.on_attacked(self, enemy_side_id, enemy)
            self.log({
                "kind": "damage_dealt", "side": side_id, "target": enemy.instance_id,
                "amount": damage, "power": last_result.power, "type_mult": last_result.type_mult,
                "weather_mult": last_result.weather_mult,
                "ignore_resistance": bool(_ignore_resist),
                "unsupported_rule": last_result.unsupported_rule,
                "segments": segments,
            })
            if last_result.unsupported_rule is not None:
                self.log({"kind": "unsupported_rule", "rule": last_result.unsupported_rule,
                          "move_id": move.skill_id})

            # order 151 草木苏醒时：攻击后重置累计属性
            self._reset_order151_on_attack(side_id)

            # 蓄力类吸血（desc E0）：龙之利爪 50%；傲慢特性蓄力技 50%
            drain_bp = int(charge_meta.get("drain_bp") or 0)
            # order 54 吸血族（渴求 50% / 贪婪 100%，desc E0）
            from . import buff_orders as _bo54
            drain_bp = max(drain_bp, _bo54.order54_drain_bp(self.data, actor))
            if not drain_bp:
                cf2 = (ch.get("features") or {}).get(self._fid(self.data, actor) or "") or {}
                if cm and cf2.get("drain_bp"):
                    drain_bp = int(cf2["drain_bp"])   # 傲慢：蓄力技能获得 50% 吸血
            if drain_bp and damage > 0:
                healed = actor.heal(int(damage * drain_bp / 10000.0))
                if healed:
                    self.log({"kind": "heal", "target": actor.instance_id,
                              "amount": healed, "source": "charge_drain",
                              "evidence": "E0 desc 吸血50%"})

            # rule10 彗星 7021060：使用后消耗全部生命（E0 desc）
            if move.skill_id == "7021060" and actor.is_alive():
                actor.hp = 0
                self.log({"kind": "self_hp_consumed", "side": side_id,
                          "target": actor.instance_id,
                          "evidence": "E0 desc 使用后消耗全部生命"})

            # 蓄力记录：被打的蓄力者记住对方技能威力（怨力打击用）
            if enemy.charge_stack > 0:
                enemy.charge_hit_power = int(last_result.power or 0)
                self.log({"kind": "charge_hit_recorded", "side": enemy_side_id,
                          "target": enemy.instance_id,
                          "hit_power": enemy.charge_hit_power})

            # 星陨印记系统（官方 desc 锚定；触发伤害数值 E4 服务端公式）
            self._star_fall_after_hit(side_id, enemy_side_id, move, slot, damage)
            # 受击触发族（order 19）：受到攻击伤害后，payload 给自己(0)/攻击者(-1)
            if damage > 0:
                self._apply_hit_triggers(enemy_side_id, side_id)
            # 一次性威力 buff（order 23 params[10]=1：伺机而动"下一次攻击"）命中后消耗
            self._consume_power_buffs(actor)

        # 应对成功触发族（order 67）：防御/状态/攻击应对成功 → payload
        self._apply_counter_triggers(side_id, move, is_counter_exec)

        # 官方 effect 引用 + 插件原语（引用原样传入：rt/level 等官方字段不得丢失）
        ectx = EffectContext(
            user=actor, target=enemy, move=move, slot=slot,
            field=self.state.field, data=self.data, rng=self.rng,
            log=self.log, damage_dealt=damage,
            state=self.state, user_side=side_id,
            # 追加伤害/后续 effect 可复用本次攻击的结算结果与模型
            damage_result=last_result, damage_model=self.damage_model,
            engine=self,
        )
        self.effect_resolver.resolve(ectx, list(move.plugin_effects or []))
        # 技能使用时：cast_moment=11（主体）
        self.effect_resolver.resolve(ectx, list(move.effects), moment=11)
        # cast_moment=9 的 order48 返场 buff（远程访问 7110370）立即结算
        self._process_returns()
        # order142 自身 payload 需在 order64 消费前落地（赤子之心/示弱）
        self._apply_self_payload_family(side_id)
        # order 64 op3 附加 payload（奉献随机收益：中毒/吸血）
        self._apply_order64_payloads(ectx, side_id, enemy_side_id, move,
                                     damage_result=last_result)
        # order 93 kind=4 迸发 payload（超负荷：敌方全技能能耗+1）
        self._apply_burst_payloads(side_id, enemy_side_id, actor, enemy, move,
                                   slot=slot)
        # 电子音乐 200303：雷鸣天气 + 电系技能 → 敌方获得引电
        if (damage > 0
                and str(self._fid(self.data, actor) or "") == "200303"
                and self.state.field.weather == "thunder"
                and move.element == "电"):
            _edef = self.data.buffs.get("20011586")
            if _edef is not None:
                _ebase = self.data.buff_bases.get(
                    str((_edef.get("buff_base_ids") or [None])[0]))
                bufmod.apply_buff(enemy, _edef, _ebase, stacks=1,
                                  source_uid=actor.instance_id)
                self.log({"kind": "order40_thunder_conduct", "side": enemy_side_id,
                          "target": enemy.instance_id, "buff_id": "20011586",
                          "evidence": "E0 200303 desc 雷鸣+电系→引电"})
        # 高吹雪 200335：使敌方获得 10 层冻结后，天气变暴风雪 5 回合（最多 1 次）
        self._apply_high_snow(side_id, enemy, actor)
        # 换牙 200331：驱散自己减益后，物攻永久+50%（最多 1 次）
        self._apply_tooth_change(side_id, actor)
        # 选择分支：buff 类直接施加 / effect 类走驱散等运行时
        self._apply_choice_branch(choice_meta, actor, enemy, move, slot,
                                  side_id, damage)
        # 有求必应 200306：使用选择技后额外使用另一种选择效果（E0 desc）
        if (choice_meta and ch_row and len(ch_row.get("branches") or []) > 1
                and str(self._fid(self.data, actor) or "") == "200306"):
            branches = ch_row["branches"]
            other = 1 if (ci == 0 and len(branches) > 1) else 0
            self._apply_choice_branch(branches[other], actor, enemy, move, slot,
                                      side_id, damage)
            self.log({"kind": "order_choice_extra", "side": side_id,
                      "move": move.skill_id, "main": ci, "extra": other,
                      "evidence": "E0 200306 desc 额外使用另一种选择效果"})
            # 使用任意技能后该技能冷却 1 回合（+1 补偿回合末递减）
            actor.cooldowns[slot.slot_index] = 2

        # 每连击段触发：cast_moment=23（"每次连击赋予1层星陨"，E0）——执行 segments 次
        if segments > 1 and any(
                int(r.get("cast_moment") or 0) == 23 for r in (move.effects or [])):
            for _ in range(segments):
                self.effect_resolver.resolve(ectx, list(move.effects), moment=23)

        # order 77 第二行：使用后对敌方施加 payload（贪心算法「使用后敌方 6 层灼烧」）
        from . import buff_orders as _bo77
        _after77 = _bo77.order77_after_use(self.data, actor, move, slot.slot_index)
        if _after77:
            for pid in _after77:
                bdef = self.data.buffs.get(pid)
                if not bdef:
                    continue
                base = self.data.buff_bases.get(
                    str((bdef.get("buff_base_ids") or [None])[0]))
                bufmod.apply_buff(enemy, bdef, base, stacks=1,
                                  source_uid=actor.instance_id)
            self.log({"kind": "order77_after_use", "side": side_id,
                      "payloads": _after77, "target": enemy.instance_id,
                      "evidence": "E0 order 77 第二行"})

        # order 37 模式 3：按携带的 0 能耗技能数放大双攻（贮藏 7130210）
        _scale37 = _bo77.order37_carry_scale(self.data, actor, move)
        if _scale37:
            for _ in range(int(_scale37["times"])):
                self.effect_resolver.resolve(
                    ectx, [{"effect_id": pid} for pid in _scale37["payloads"]],
                    moment=None)
            self.log({"kind": "order37_carry_scale", "side": side_id,
                      "times": int(_scale37["times"]),
                      "payloads": _scale37["payloads"],
                      "evidence": "E0 贮藏 desc；次数口径 E3"})

        # 冻结斩杀线：层数/生命变化后立即结算（E2：25 层→486 封顶→同组 skill 内力竭）
        self._check_freeze_execution(enemy_side_id)
        self._check_freeze_execution(side_id)

        # 巧变（order 146）：使用后变成池内随机技能，能耗-1（E0 池定义；能耗-1 E3）
        self._apply_qiaobian(side_id, slot)

        # energy_rule：使用后永久能耗变化 / 其他槽位触发 / 重置（E0 desc）
        from . import energy_rules as _er_use
        _er_use.after_use(self, side_id, actor, move, slot, is_counter_exec)

        # 特性被动（BUFFBASE.trigger_type=12 / cast_moment=11，含系别过滤）
        self.features.after_skill_use(side_id, move)

        # order 23 触发式 payload（params[6]/[7]：碰瓷/灵魂灼伤/燃烧效率/
        # 与星星同行/嫁祸等；p8=2 的攻击技能要求本次确实造成伤害）
        self.features.order23_skill_triggers(
            side_id, move, phase="after_skill", damage_dealt=damage)

        # 行动后连击数累积（咔咔冲刺/乘风连击，E0 desc）
        self._after_action_fight_hooks(side_id, move, is_first)

        # 批量 payload 族（desc 全族一致确认）：
        #   142 单 buff 自施加 / 117 技能位次 / 107 敌方本回合换人
        self._apply_payload_families(side_id, enemy_side_id, slot, is_first, move)

        # 技能后族（Buff schema order 35：系别/技能类别匹配 → 施加 payload）
        def _dsl_effect_exec(eid: str, _actor=actor, _enemy=enemy, _sid=side_id) -> None:
            ctx = EffectContext(
                user=_actor, target=_enemy, move=move, slot=slot,
                field=self.state.field, data=self.data, rng=self.rng,
                log=lambda e, _s=_sid: self.log({**e, "side": _s}),
                state=self.state, user_side=_sid,
            )
            self.effect_resolver.resolve(ctx, [{"effect_id": str(eid)}], moment=None)

        self.buff_dsl.run_after_skill(
            actor, enemy, move,
            lambda e, _s=side_id: self.log({**e, "side": _s}),
            effect_exec=_dsl_effect_exec,
            type_mult=(last_result.type_mult if last_result else None))

        # order 56（裁决/滋养/点燃/净化）：造成克制伤害 → 首个技能替换为愿力冲击变体
        from . import buff_orders as _bo56
        _wish56 = _bo56.order56_skill(
            self.data, actor, (last_result.type_mult if last_result else None))
        if _wish56 and actor.move_slots:
            _old56 = actor.move_slots[0].move.skill_id
            if _old56 != _wish56:
                actor.move_slots[0].move = self.data.moves[_wish56]
                self.log({"kind": "order56_wish_replace", "side": side_id,
                          "from": _old56, "to": _wish56,
                          "name": self.data.moves[_wish56].name_zh,
                          "evidence": "E0 order 56 造成克制伤害后替换首个技能"})

        # 打断（desc_id=1011）：应对执行的变体声明打断（step 读取后取消对方行动）
        if is_counter_exec:
            int_skill = ((self.data.interrupt or {}).get("interrupt_skills")
                         or {}).get(move.skill_id)
            if int_skill:
                self._turn_meta.setdefault(side_id, {})["interrupt"] = dict(int_skill)

        # 脱离（desc_id=1003）：标记回合末离场（含行动后脱离特性）
        self._mark_exit_flags(side_id, enemy_side_id, move, is_counter_exec)
        # 迸发计时：一次行动后消耗一次（order 93/101）
        if "burst_left" in actor.ability_state:
            actor.ability_state["burst_left"] = max(
                0, int(actor.ability_state["burst_left"]) - 1)
        if actor.ability_state.pop("exit_after_action", False):
            actor.pending_exit = True
            self.log({"kind": "exit_marked", "side": side_id,
                      "target": actor.instance_id, "reason": "order130_sentinel",
                      "evidence": "E0 order 130 哨兵「行动后脱离」"})

        # rule 39：上回合未攻击且本技能带该规则 → 永久累计 +1（desc E0）
        if move.damage_rule == 39 and int(getattr(actor, "turns_without_attack", 0) or 0) >= 1:
            slot.cond_growth_stacks = int(getattr(slot, "cond_growth_stacks", 0) or 0) + 1
            self.log({"kind": "rule39_growth", "side": side_id,
                      "slot": slot.slot_index, "skill": move.skill_id,
                      "stacks": slot.cond_growth_stacks,
                      "evidence": "E0 绵里藏针 上回合未攻击 → 永久+20"})

        # 技能自带冷却族（order 62：防御"用后冷却1回合"，E0 desc）
        from . import buff_orders as _bo2
        _cd = _bo2.self_cooldown_turns(self.data, move)
        if _cd:
            # +1 补偿回合末递减：官方"冷却N回合"= 接下来 N 回合不可用
            actor.cooldowns[slot.slot_index] = _cd + 1
            self.log({"kind": "skill_cooldown_set", "side": side_id,
                      "move_id": move.skill_id, "turns": _cd,
                      "evidence": "E0 order 62"})

        # 本次行动已消费 BRT_SKILL buff（连击整组 / 其他按 reduce_param 扣除）
        self._consume_skill_buffs(actor, _skill_buff_ids)
        # 生命格 / 强制换人
        winner = self._after_action_faint(side_id, enemy_side_id)
        if winner:
            return winner
        # order 33 ET_USEALL：主体效果结算完后释放技能子集（疾风连袭 7150320）
        if ectx.force_casts:
            _fc_win = self._run_force_casts(side_id, enemy_side_id, is_first,
                                            ectx.force_casts)
            if _fc_win:
                return _fc_win
        # order 15 持续型额外释放（双刃 200134 / 轻盈 20150010）：
        # 「技能可以释放2次」= 同一技能再完整结算一次（不再耗能、不重复 use_count）
        if not extra_release and enemy.is_alive():
            if self._order15_extra_release(actor, move):
                self.log({"kind": "extra_release", "side": side_id,
                          "instance_id": actor.instance_id,
                          "move_id": move.skill_id,
                          "evidence": "E0 order15 + 双刃 desc 技能释放2次"})
                return self._execute_action(
                    side_id, action, enemy_side_id, enemy_action, is_first,
                    extra_release=True)
        return None

    def _run_force_casts(self, side_id: str, enemy_side_id: str,
                         is_first: bool,
                         requests: list[dict]) -> str | None:
        """order 33 ET_USEALL：把候选技能作为额外释放再结算一次。

        官方锚点（E0 desc）：
          疾风连袭 7150320「释放自己释放过的迅捷技能，其能耗之和的二分之一
          加至本技能能耗，每次使用后能耗+1」。
        口径：
          * 候选与能耗合计由 `energy_rules.useall_targets` 统一给出；
          * 额外释放不再次扣能量（已计入源技能能耗），不再进入蓄力；
          * 不计入 order15 的「再释放一次」，但真实计入 use_count / 使用史；
          * 额外释放期间保留源技能的 `_turn_meta`（合拍/基因编辑/应对标记）。
        """
        st = self.state
        saved_meta = dict(self._turn_meta.get(side_id) or {})
        try:
            for req in requests:
                for slot_index in req.get("slot_indices") or []:
                    cur = st.sides[side_id].active
                    foe = st.sides[enemy_side_id].active
                    if (st.finished or cur is None or not cur.is_alive()
                            or foe is None or not foe.is_alive()):
                        break
                    slot = next((s for s in (cur.move_slots or [])
                                 if int(getattr(s, "slot_index", -1)) == int(slot_index)),
                                None)
                    if slot is None:
                        continue
                    self.log({"kind": "force_cast_release", "side": side_id,
                              "source_skill": req.get("skill_id"),
                              "skill_id": slot.move.skill_id,
                              "name_zh": slot.move.name_zh,
                              "slot": int(slot_index),
                              "effect_id": req.get("effect_id"),
                              "evidence": "E0 order33 释放技能子集"})
                    out = self._execute_action(
                        side_id, Action("move", move_slot=int(slot_index)),
                        enemy_side_id, Action("wait"), is_first,
                        force_release=True, extra_release=True)
                    if out:
                        return out
        finally:
            self._turn_meta[side_id] = saved_meta
        return None

    def _order15_extra_release(self, actor: CombatantState, move) -> bool:
        """持续型 order15：本次技能是否再释放一次（不含仅首次/蓄力/系别不符）。"""
        from . import buff_orders as _bo15
        rule = _bo15.order15_rule(self.data, actor)
        if not rule or rule["first_only"] or rule["charge_only"]:
            return False
        ch = self.data.charge or {}
        if (move.skill_id in (ch.get("charged_moves") or {})
                or move.skill_id in (ch.get("charge_actions") or {})):
            return False
        if rule["elements"]:
            code = self.data.element_zh2code.get(move.element or "")
            if code is None or int(code) not in rule["elements"]:
                return False
        return True

    def _star_fall_after_hit(self, side_id: str, enemy_side_id: str,
                             move, slot, damage: int) -> None:
        """星陨印记系统（官方 desc 锚定；触发伤害数值 E4 服务端公式）。

        - 非幻系攻击命中带印记目标 → 消耗全部层数（守望星减半）造成幻系伤害
        - 施加表技能命中 → 赋予对应层数（应对防御翻倍；超新星馈赠每使用+1）
        - 玳龟/乌龟塔：受击方特性 → 攻击方获得星陨层数
        """
        if damage <= 0 or not move.is_attack():
            return
        sf = getattr(self.data, "star_fall", None) or {}
        if not sf:
            return
        actor = self.state.sides[side_id].active
        enemy = self.state.sides[enemy_side_id].active
        mark_id = sf.get("mark_buff_id", "20940010")
        mark_bdef = self.data.buffs.get(mark_id)
        mark_bbase = self.data.buff_bases.get(str((mark_bdef.get("buff_base_ids") or [None])[0])) if mark_bdef else None
        if not mark_bdef:
            return
        # 同一印记有两种编码（order 143 配对表）：读取时必须两种都认
        from . import buff_orders as _bo143
        _pair = _bo143.mark_pairs_all(self.data).get(str(mark_id))
        _mark_ids = {str(mark_id)} | ({_pair} if _pair else set())

        def fid(c):
            row = self.data.petbase.get(str(getattr(c, "species_id", "")))
            return str(row.get("pet_feature")) if row and row.get("pet_feature") else None

        fp_table = sf.get("feature_passives") or {}

        # 1) 非幻系命中触发：消耗全部层数 → 幻系伤害（数值 E4）
        mark = next((b for b in enemy.active_buffs if b.buff_id in _mark_ids), None)
        _had_mark = bool(mark and mark.stacks > 0)
        if mark and mark.stacks > 0 and move.element != "幻":
            fp_att = fp_table.get(fid(actor) or "", {})
            consume = max(1, mark.stacks // 2) if fp_att.get("star_consume_half") else mark.stacks
            mark.stacks -= consume
            if mark.stacks <= 0:
                bufmod.remove_buff(enemy, mark_id)
            self.log({"kind": "star_fall_trigger", "side": enemy_side_id,
                      "target": enemy.instance_id, "stacks_consumed": consume,
                      "damage_type": "幻系", "damage": None,
                      "evidence": "E4 伤害数值服务端公式；层数消耗规则 E0"})

        # 2) 施加表：命中赋予星陨层数（应对防御翻倍；超新星馈赠每使用+1）
        grants = sf.get("grant_stacks") or {}
        stacks = grants.get(move.skill_id)
        base_sid = getattr(move, "counter_base", None)
        if stacks is None and base_sid:
            stacks = grants.get(base_sid)
            if stacks is not None and getattr(move, "is_counter_variant", False):
                stacks *= 2   # 二律背反：应对防御额外使层数翻倍（effect_param[7]=2，E0）
        growth = isinstance(stacks, int) and base_sid in ("7001150", "7190310", "7880045")
        if stacks is not None and growth:
            stacks += max(0, slot.use_count - 1)   # 每使用一次赋予层数永久+1
        # 技能自带的星陨 ref（20940010/20940011）已经会挂载 → 表内不再重复施加
        _skill_marks = any(
            str(r.get("effect_id")) in _mark_ids for r in (move.effects or []))
        if stacks and not _skill_marks:
            bufmod.apply_buff(enemy, mark_bdef, mark_bbase, stacks=int(stacks),
                              source_uid=actor.instance_id)
            self.log({"kind": "star_fall_grant", "side": enemy_side_id,
                      "stacks": int(stacks)})
        # 2b) 条件施加（E0 desc）：量子涨落 7190500「若敌方没有星陨印记，则获得3层」
        #     条件按命中前判断（_had_mark），被判定的已有印记仍按步骤1消耗。
        if not _had_mark and stacks is None:
            _cond_n = (sf.get("grant_if_absent") or {}).get(move.skill_id)
            if _cond_n:
                bufmod.apply_buff(enemy, mark_bdef, mark_bbase,
                                  stacks=int(_cond_n),
                                  source_uid=actor.instance_id)
                self.log({"kind": "star_fall_grant", "side": enemy_side_id,
                          "stacks": int(_cond_n), "condition": "absent",
                          "skill": move.skill_id,
                          "evidence": "E0 desc 若敌方没有星陨印记则获得3层"})

        # 3) 受击方被动：玳龟/乌龟塔 → 攻击方获得星陨层数
        gain = (fp_table.get(fid(enemy) or "", {})).get("gain_stacks_on_hit")
        if gain:
            bufmod.apply_buff(actor, mark_bdef, mark_bbase, stacks=int(gain),
                              source_uid=enemy.instance_id)
            self.log({"kind": "star_fall_gain", "side": side_id, "stacks": int(gain)})

    def _combo_buff_ids(self, actor: CombatantState) -> set[str]:
        """当前挂载的 order108 属性码 3（连击）BRT_SKILL buff id。"""
        out: set[str] = set()
        for b in getattr(actor, "active_buffs", []) or []:
            bdef = self.data.buffs.get(b.buff_id)
            if not bdef:
                continue
            if not any(int(r.get("reduce_type") or 0) == 12
                       for r in (bdef.get("buff_group_reduce") or [])):
                continue
            for bid in bdef.get("buff_base_ids") or []:
                base = self.data.buff_bases.get(str(bid))
                if not base or int(base.get("buffbase_order") or 0) != 108:
                    continue
                groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
                if groups and groups[0] and int(groups[0][0] or 0) == 3:
                    out.add(b.buff_id)
                    break
        return out

    def _skill_buffs_to_consume(self, actor: CombatantState) -> set[str]:
        """行动前快照：带 BRT_SKILL（reduce_type=12）的已挂载 buff id。"""
        out: set[str] = set()
        for b in getattr(actor, "active_buffs", []) or []:
            bdef = self.data.buffs.get(b.buff_id)
            if not bdef:
                continue
            if any(int(r.get("reduce_type") or 0) == 12
                   for r in (bdef.get("buff_group_reduce") or [])):
                out.add(b.buff_id)
        return out

    def _consume_skill_buffs(self, actor: CombatantState,
                             buff_ids: set[str]) -> None:
        """行动后消耗 BRT_SKILL buff。

        * order108 属性码 3（嫁祸/自由飘 21080150 等）：整组消耗并参与本次段数；
        * 其他 BRT_SKILL（沙滩节拍 20642290 / 思维之盾 20320271）：按
          reduce_param[0]（最少 1 层）扣减；本次技能后才挂上的不在此集合中，
          因此「下次行动」类效果会保留到下一次行动。
        """
        from . import buffs as _bufmod
        for bid in buff_ids:
            b = _bufmod.get_buff(actor, bid)
            if b is None:
                continue
            bdef = self.data.buffs.get(bid) or {}
            red = next((r for r in (bdef.get("buff_group_reduce") or [])
                        if int(r.get("reduce_type") or 0) == 12), None)
            if red is None:
                continue
            is_combo = False
            for base_id in bdef.get("buff_base_ids") or []:
                base = self.data.buff_bases.get(str(base_id))
                if not base or int(base.get("buffbase_order") or 0) != 108:
                    continue
                groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
                if groups and groups[0] and int(groups[0][0] or 0) == 3:
                    is_combo = True
                    break
            stacks = int(getattr(b, "stacks", 0) or 0)
            if is_combo:
                _bufmod.remove_buff(actor, bid)
                self.log({"kind": "combo_buff_consumed",
                          "target": actor.instance_id, "buff_id": bid,
                          "stacks": stacks,
                          "evidence": "E0 order108 属性码3 + BRT_SKILL(12)"})
                continue
            amount = max(1, int((red.get("reduce_param") or [1])[0] or 1))
            used = min(stacks, amount)
            if stacks <= used:
                _bufmod.remove_buff(actor, bid)
                remaining = 0
            else:
                b.stacks = stacks - used
                remaining = b.stacks
            self.log({"kind": "skill_buff_consumed",
                      "target": actor.instance_id, "buff_id": bid,
                      "stacks_used": used, "remaining": remaining,
                      "evidence": "E0 buff_group_reduce reduce_type=12 (BRT_SKILL)"})

    def _after_action_faint(self, actor_side: str, enemy_side: str) -> str | None:
        for sid in (enemy_side, actor_side):
            winner = self._check_side_faints(sid)
            if winner:
                return winner
        return None

    def _consume_power_buffs(self, c) -> None:
        """一次性威力 buff 消耗（order 23 params[10]=1，E0 伺机而动"下一次攻击时"）。"""
        from . import buffs as bufmod
        ids = c.ability_state.pop("consume_power_buffs", [])
        for bid in dict.fromkeys(ids):
            inst = bufmod.get_buff(c, bid)
            if inst is None:
                continue
            if inst.stacks > 1:
                inst.stacks -= 1
            else:
                bufmod.remove_buff(c, bid)
            self.log({"kind": "power_buff_consumed", "target": c.instance_id,
                      "buff_id": bid, "evidence": "E0 order23 params[10]=1"})

    def _apply_trigger_payloads(self, owner, recipient, payloads: list[str],
                                source: str, effect_target=None) -> None:
        """触发族 payload 统一落地：buff 施加给 recipient，effect 走解析器（不猜）。"""
        from . import buffs as bufmod
        for pid in payloads:
            bdef = self.data.buffs.get(pid)
            if bdef:
                base = self.data.buff_bases.get(str((bdef.get("buff_base_ids") or [None])[0]))
                bufmod.apply_buff(recipient, bdef, base, stacks=1,
                                  source_uid=owner.instance_id)
                self.log({"kind": f"{source}_buff", "owner": owner.instance_id,
                          "target": recipient.instance_id, "buff_id": pid,
                          "name": bdef.get("name"), "evidence": f"E0 {source}"})
                continue
            ctx = EffectContext(
                user=owner, target=(effect_target or recipient),
                move=self.data.moves.get("7020360"),
                slot=None, field=self.state.field, data=self.data, rng=self.rng,
                log=self.log, state=self.state, user_side="")
            self.effect_resolver.resolve(ctx, [{"effect_id": pid}], moment=None)
            self.log({"kind": f"{source}_effect", "owner": owner.instance_id,
                      "target": (effect_target or recipient).instance_id, "effect_id": pid,
                      "evidence": f"E0 {source}"})

    def _apply_event_triggers(self, owner, timing: int, effect_target=None,
                              side_id: str | None = None) -> None:
        """order 73 事件时点族（离场/力竭 → payload）。

        timing=0 离场：快充回能/感电计数/电容循环/重启（payload 给自己）。
        timing=2 力竭：按 payload 语义分派（E0 desc 锚定）——
          · 增益属性 buff（虚假宝箱 200235「自己力竭时敌方获得攻防+20%」）→ 敌方
          · order 113（不朽 200230「力竭4回合后复活」）→ 挂在自己身上计时
        """
        from . import buff_orders as bford
        payloads = bford.event_trigger_payloads(self.data, owner, timing)
        if not payloads:
            return
        if timing == bford.EVENT_FAINT:
            enemy = None
            if side_id:
                enemy = self.state.sides[self.state.opponent_of(side_id)].active
            applied = 0
            for pid in payloads:
                bdef = self.data.buffs.get(pid)
                if not bdef:
                    continue
                bases = [(self.data.buff_bases.get(str(x)) or {})
                         for x in (bdef.get("buff_base_ids") or [])]
                if any(int(b.get("buffbase_order") or 0) == 113 for b in bases):
                    base = bases[0]
                    params = [(bp.get("params") or [])
                              for bp in base.get("buffbase_param") or []]
                    try:
                        turns = int((params[0] or [0])[0] or 0)
                        revive_payloads = [str(v) for v in (params[1] or [])
                                           if isinstance(v, int)]
                    except (TypeError, ValueError, IndexError):
                        turns, revive_payloads = 0, []
                    owner.ability_state["revive_in"] = max(1, turns)
                    owner.ability_state["revive_payloads"] = revive_payloads
                    self.log({"kind": "revive_scheduled", "owner": owner.instance_id,
                              "turns": turns, "payloads": revive_payloads,
                              "evidence": "order 113 + E0 不朽 desc"})
                    applied += 1
                    continue
                polarity = str(bdef.get("polarity") or "")
                target = enemy if (enemy is not None and polarity == "positive"
                                   and enemy.is_alive()) else owner
                # 走解析器：属性类 buff 需要 stat stage 换算（+10%/层）
                ctx = EffectContext(
                    user=owner, target=target,
                    move=self.data.moves.get("7020360"), slot=None,
                    field=self.state.field, data=self.data, rng=self.rng,
                    log=lambda e, _s=side_id: self.log({**e, "side": _s}),
                    state=self.state, user_side=side_id,
                )
                self.effect_resolver.resolve(ctx, [{"effect_id": pid}], moment=None)
                applied += 1
                self.log({"kind": "event_trigger_faint", "owner": owner.instance_id,
                          "target": target.instance_id, "buff_id": pid,
                          "name": bdef.get("name"), "evidence": "E0 order 73 力竭时点"})
            if applied:
                self.log({"kind": "event_trigger_applied", "owner": owner.instance_id,
                          "timing": timing, "count": applied})
            return
        self._apply_trigger_payloads(owner, owner, payloads, "event_trigger",
                                     effect_target=effect_target or owner)
        # order 64 型 payload：按 params[1] 指向的技能位生效
        # （感电：离场时本技能使用次数永久+1 → 21080091 = order108 code5 +1）
        for pid in payloads:
            bdef = self.data.buffs.get(pid)
            if not bdef:
                continue
            for x in bdef.get("buff_base_ids") or []:
                base = self.data.buff_bases.get(str(x))
                if not base or int(base.get("buffbase_order") or 0) != 64:
                    continue
                groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
                if len(groups) < 5:
                    continue
                target_skill = str((groups[1] or [""])[0])
                slot = next((s for s in owner.move_slots
                             if s.move.skill_id == target_skill), None)
                if slot is None:
                    continue
                for sub in groups[4]:
                    sb = self.data.buffs.get(str(sub))
                    if not sb:
                        continue
                    for sx in sb.get("buff_base_ids") or []:
                        sb_base = self.data.buff_bases.get(str(sx))
                        if not sb_base or int(sb_base.get("buffbase_order") or 0) != 108:
                            continue
                        sg = [(bp.get("params") or []) for bp in sb_base.get("buffbase_param") or []]
                        if len(sg) < 4:
                            continue
                        try:
                            code = int((sg[0] or [0])[0] or 0)
                            val = int((sg[3] or [0])[0] or 0)
                        except (TypeError, ValueError, IndexError):
                            continue
                        if code == 5:          # 使用次数
                            slot.use_count += val
                            self.log({"kind": "slot_use_count_changed",
                                      "skill": target_skill, "delta": val,
                                      "use_count": slot.use_count,
                                      "evidence": "E0 order 108 code5"})

    def _apply_kill_triggers(self, killer, victim, move=None) -> None:
        """击败触发族（order 46 BFT_KILL_BUFF，E0 desc：吞噬/恶魔的晚宴/疾行）。

        params[3] = payload 列表；重复 N 次 = 施加 N 次（恶魔的晚宴 20011528×5 = 双攻+50%）。
        """
        from . import buff_orders as bford
        self._apply_trigger_payloads(killer, killer,
                                     bford.kill_payloads(self.data, killer, move=move),
                                     "kill_trigger", effect_target=victim)

    def _apply_counter_triggers(self, side_id: str, move, is_counter_exec: bool) -> None:
        """应对成功触发族（order 67，E0：受身"防御应对成功→速度+40"/马步"状态应对→+10能量"）。"""
        if not is_counter_exec:
            return
        from . import buff_orders as bford
        actor = self.state.sides[side_id].active
        enemy = self.state.sides[self.state.opponent_of(side_id)].active
        payloads = bford.order67_payloads(self.data, actor, list(move.counter_types or []))
        for pid, target_code in payloads:
            # order67 params[2]：-1=施加给敌方（守望者「敌方获得萌化」），0/1=自己
            tgt = enemy if target_code == -1 else actor
            self._apply_trigger_payloads(actor, tgt, [pid], "counter_trigger",
                                         effect_target=enemy)
        # 腾挪 200236/200281（攻击应对）/ 好象坏象 200238/200283（状态应对）：
        # 应对 1 次后回满能量和生命，变为棋绮后（E0 desc，order67 [3]=1/2 类型码）
        fid = str(self._fid(self.data, actor) or "")
        _transform = False
        if fid in ("200236", "200238", "200281", "200283"):
            _transform = True                       # 应对 1 次
        elif fid in ("200237", "200282"):
            # 保卫：防御技能应对 2 次后才变身
            _n = int(actor.ability_state.get("guard_counter_n", 0)) + 1
            actor.ability_state["guard_counter_n"] = _n
            _transform = _n >= 2
            self.log({"kind": "guard_counter", "side": side_id,
                      "instance_id": actor.instance_id, "count": _n,
                      "evidence": "E0 200237 防御技能应对2次"})
        if _transform:
            target_pb = self._chess_queen_form(actor)
            if target_pb:
                from . import forms as _forms
                _forms.apply_petbase(actor, self.data, target_pb,
                                     "chess_transform", self.log)
            actor.hp = actor.max_hp
            actor.energy = actor.max_energy
            self.log({"kind": "chess_transform", "side": side_id,
                      "instance_id": actor.instance_id,
                      "feature_id": fid, "petbase": target_pb,
                      "hp": actor.hp, "energy": actor.energy,
                      "evidence": "E0 order67 + 腾跃/好象坏象/保卫 desc"})

    def _chess_queen_form(self, cur: CombatantState) -> str | None:
        """应对变身目标：同源进化列表里的「棋绮后」（3552/3557）。"""
        row = self.data.petbase.get(str(cur.species_id)) or {}
        ids = list(row.get("evolution_pet_id") or [])
        if not ids:
            base = self.data.petbase.get(str(row.get("degenerate_pet_id") or "")) or {}
            ids = list(base.get("evolution_pet_id") or [])
        for pid in ids:
            r = self.data.petbase.get(str(pid)) or {}
            if "棋绮后" in (r.get("name") or ""):
                return str(pid)
        return None

    def _apply_hit_triggers(self, owner_side: str, attacker_side: str) -> None:
        """受击触发族（order 19，E0 desc）：payload 按 params[4] 给自己(0)或攻击者(-1)。"""
        from . import buff_orders as bford
        owner = self.state.sides[owner_side].active
        attacker = self.state.sides[attacker_side].active
        # 星陨印记：玳龟类特性已由 star_fall.yaml 的 gain_stacks_on_hit 按 desc 实现，
        # order 19 的同一 payload 跳过，避免双计（该行 payload 重复 3 次但 desc 只有 2 层）。
        sf = getattr(self.data, "star_fall", {}) or {}
        mark_id = str(sf.get("mark_buff_id", "20940010"))
        gain = (((sf.get("feature_passives") or {})
                 .get(self._fid(self.data, owner) or "") or {})
                .get("gain_stacks_on_hit"))
        for mode, payloads in bford.order19_payloads(self.data, owner):
            if gain:
                payloads = [x for x in payloads if x != mark_id]
                if not payloads:
                    continue
            target = owner if mode == 0 else attacker
            self._apply_trigger_payloads(owner, target, payloads, f"hit_trigger_m{mode}",
                                         effect_target=attacker)

    def _apply_qiaobian(self, side_id: str, slot) -> None:
        """巧变（order 146）：使用后变为池内随机技能，能耗-1。

        池定义来自官方 desc（E0：`巧变：火系攻击技能` 等）；能耗-1 为规则口径（E3）。
        """
        from . import buff_orders as bo
        sid_now = getattr(slot.move, "skill_id", "")
        spec = (self.data.qiaobian or {}).get(sid_now)
        energy_delta = -1
        if not spec:
            actor = self.state.sides[side_id].active
            spec = bo.qiaobian_order146_spec(self.data, actor, slot.move)                 if actor is not None else None
            if not spec:
                return
            energy_delta = int(spec.get("energy_delta") or -1)
        pool = [sid for sid in (spec.get("pool") or [])
                if sid in self.data.moves and sid != sid_now]
        if not pool:
            return
        chosen = self.data.moves[self.rng.choice(pool)]
        chosen = replace(chosen, energy_cost=max(0, int(chosen.energy_cost) + energy_delta))
        self.log({"kind": "qiaobian", "side": side_id,
                  "from": sid_now, "to": chosen.skill_id,
                  "name_zh": chosen.name_zh, "pool_size": len(pool),
                  "clause": spec.get("clause"),
                  "pool_id": spec.get("pool_id"),
                  "buff_id": spec.get("buff_id"),
                  "evidence": "E0 desc 巧变池 / order146；能耗-1 E3"})
        slot.move = chosen
        slot.energy_rule_delta = 0
        slot.energy_rule_reset_at = 0

    @staticmethod
    def _swap_skill_identity(a, b) -> None:
        """交换两槽的技能身份与计数（保留 slot_index / 冷却键）。"""
        for attr in ("move", "use_count", "entry_count", "counter_successes",
                     "ko_count", "original_move", "energy_rule_delta",
                     "energy_rule_reset_at"):
            va, vb = getattr(a, attr), getattr(b, attr)
            setattr(a, attr, vb)
            setattr(b, attr, va)

    def _apply_gearshift(self) -> None:
        """传动（order 115）：带「传动 X」的技能向下移 X 位（回合末执行，下回合生效）。

        数值来自官方 desc（E0）；「向下」= 槽位序号增大、末尾环绕（E3 假设）。
        """
        gear = self.data.gearshift or {}
        if not gear:
            return
        for sid in self.state.side_ids():
            c = self.state.sides[sid].active
            if not c.is_alive():
                continue
            slots = c.move_slots
            n = len(slots)
            if n < 2:
                continue
            moved = False
            moved_idx: list[int] = []
            gear_total = 0
            # 先按原始槽位快照待移动技能：倒序遍历时若发生末尾环绕，
            # 被移到低位的技能不能被循环再次处理（否则传动1会移动两次）。
            pending: list[tuple[object, int]] = []
            for slot in reversed(slots):
                amount = (gear.get(slot.move.skill_id) or {}).get("amount")
                if amount:
                    pending.append((slot, int(amount)))
                    gear_total += int(amount)
            for slot, amount in pending:
                i = next((k for k, s in enumerate(slots) if s is slot), None)
                if i is None:
                    continue
                j = (i + amount) % n
                if i != j:
                    self._swap_skill_identity(slots[i], slots[j])
                    moved = True
                    moved_idx.extend([i, j])
            # order 163 风速仪 200319「携带的技能每累计传动8，自己获得1层风起印记」
            # BUFFBASE 2163001(order163) params[0]=20011608（计数 buff，add_max=8）
            if gear_total and str(self._fid(self.data, c) or "") == "200319":
                total = int(c.ability_state.get("gearshift_total", 0)) + gear_total
                gain, total = divmod(total, 8)
                if gain:
                    # desc 奖励是风起印记（20210040），不是计数 buff 本身
                    bdef = self.data.buffs.get("20210040")
                    base = (self.data.buff_bases.get(
                        str((bdef.get("buff_base_ids") or [None])[0]))
                        if bdef else None)
                    if bdef:
                        bufmod.apply_buff(c, bdef, base, stacks=gain,
                                          source_uid=c.instance_id)
                    self.log({"kind": "order163_wind_vane", "side": sid,
                              "target": c.instance_id, "gain": gain,
                              "buff_id": "20210040",
                              "evidence": "E0 风速仪 每累计传动8→风起印记"})
                c.ability_state["gearshift_total"] = total
            if moved:
                self.log({"kind": "gearshift", "side": sid,
                          "order": [sl.move.skill_id for sl in slots],
                          "evidence": "E0 desc 传动X；方向/环绕 E3"})
                # order 106：位次变化的技能获得永久修正（齿轮扭矩=技能行 / 机械变式=特性行）
                from . import buff_orders as _bo106
                feat_payloads: list[str] = []
                for base in _bo106._bases_of(self.data, c, _bo106.ORDER_POSITION_CHANGE):
                    for p in base.get("buffbase_param") or []:
                        for v in p.get("params") or []:
                            if isinstance(v, int) and str(v) in self.data.buffs:
                                feat_payloads.append(str(v))
                for idx in dict.fromkeys(moved_idx):
                    slot = slots[idx]
                    payloads = _bo106.order106_payloads(self.data, slot.move)
                    for pid in payloads:
                        slot.slot_buffs[pid] = int(slot.slot_buffs.get(pid, 0)) + 1
                    for pid in feat_payloads:
                        slot.slot_buffs[pid] = int(slot.slot_buffs.get(pid, 0)) + 1
                    if payloads or feat_payloads:
                        self.log({"kind": "position_change_buff", "side": sid,
                                  "slot": idx, "skill": slot.move.skill_id,
                                  "payloads": payloads or feat_payloads,
                                  "evidence": "E0 order 106"})

    def _estimate_max_incoming(self, side_id: str) -> int:
        """估算敌方单个技能对本方在场精灵的最大伤害（用真实 DamageModel）。"""
        st = self.state
        me = st.sides[side_id].active
        foe = st.sides[st.opponent_of(side_id)].active
        if me is None or foe is None or not me.is_alive():
            return 0
        best = 0
        for slot in foe.move_slots:
            mv = slot.move
            if not mv.is_attack():
                continue
            try:
                ctx = DamageContext(
                    attacker=foe, defender=me, move=mv, slot=slot,
                    field=st.field, data=self.data, rng=None,
                    enemy_team=list(st.sides[side_id].team),
                    state=st,
                    actual_cost=int(mv.energy_cost or 0),
                    uses_before=int(slot.use_count),
                    dry_run=True,          # 估算禁止任何状态副作用（魔能爆扣能量等）
                )
                res = self.damage_model.compute(ctx)
            except Exception:      # 估算失败不该影响正常回合
                continue
            best = max(best, int(res.damage))
        return best

    def _apply_lethal_watch(self) -> None:
        """order 130：敌方技能足够击败自己 → 回合开始获得 payload（速度+50）。"""
        from . import buff_orders as _bo130
        from . import buffs as _bm130
        for sid in self.state.side_ids():
            cur = self.state.sides[sid].active
            if cur is None or not cur.is_alive():
                continue
            payloads = _bo130.order130_payloads(self.data, cur)
            if not payloads:
                continue
            incoming = self._estimate_max_incoming(sid)
            if incoming < cur.hp:
                continue
            for pid in payloads:
                bdef = self.data.buffs.get(pid)
                if not bdef:
                    continue
                base = self.data.buff_bases.get(
                    str((bdef.get("buff_base_ids") or [None])[0]))
                _bm130.apply_buff(cur, bdef, base, stacks=1,
                                  source_uid=cur.instance_id)
                # 哨兵：payload 里带 order35 的脱离 buff → 行动后脱离（desc E0）
                if base and int(base.get("buffbase_order") or 0) == 35:
                    cur.ability_state["exit_after_action"] = True
            self.log({"kind": "lethal_watch", "side": sid,
                      "incoming": incoming, "hp": cur.hp,
                      "payloads": payloads, "evidence": "E0 order 130"})

    def _apply_order71_bench(self) -> None:
        """order 71：场下精灵回合末触发（E0 desc 锚定）。

        - 200373 救生员「回合结束时，若场上的己方精灵处于水系环境且生命低于50%，
          自己立即替换该精灵」：场下持有者的 order71 base 2071004 [20390060],[4]
          → 20390060 的 order39 水系条件 → effect 1043014（order43 阈值50%）
          → buff 20480171（order48 [6] 替换）。
        - 200168 自发电「在场下时回合结束时攻击提升10%」：base 2071002
          [20010010, 20010020],[0] → 双攻 +10% 挂给场下持有者自己。
        """
        from . import buff_orders as _bo71
        from . import buffs as _bm71
        from .effects import EffectContext
        st = self.state
        for sid in st.side_ids():
            side = st.sides[sid]
            active = side.active
            if active is None or not active.is_alive():
                continue
            bench = [c for c in side.team if c is not active and c.is_alive()]
            if not bench:
                continue
            enemy = st.sides[st.opponent_of(sid)].active
            for holder in bench:
                for base in _bo71._bases_of(self.data, holder,
                                            _bo71.ORDER_BENCH_TURN_END):
                    rule = _bo71.order71_rule(base)
                    if not rule or not rule["payloads"]:
                        continue
                    target = (active if rule["target"] == _bo71.ORDER71_TARGET_ACTIVE
                              else holder)
                    ctx = EffectContext(
                        user=target, target=enemy,
                        move=self.data.moves.get("7020360"), slot=None,
                        field=st.field, data=self.data, rng=self.rng,
                        log=lambda e, _s=sid: self.log({**e, "side": _s}),
                        state=st, user_side=sid,
                    )
                    replaced = False
                    for pid in rule["payloads"]:
                        bdef = self.data.buffs.get(pid)
                        if bdef is None:
                            continue
                        cond_base = _bo71.order39_base_of_buff(self.data, bdef)
                        if cond_base is not None:
                            # 条件载体（救生员 20390060）：当场按当前战场条件结算
                            cond = _bo71.order39_parse_base(self.data, cond_base)
                            if not cond or not _bo71.order39_condition_holds(
                                    self.data, cond["element_code"], st.field):
                                continue
                            for eid in cond["effect_payloads"]:
                                self.effect_resolver.resolve(
                                    ctx, [{"effect_id": eid}], moment=None)
                            for bid in cond["payloads"]:
                                self.effect_resolver.resolve(
                                    ctx, [{"effect_id": bid, "level": 1}], moment=None)
                            if _bo71.order48_self_replace(self.data, target):
                                replaced = True
                            continue
                        # 普通 payload buff（自发电 +10%）：挂给目标 → 属性同步
                        # target 同时作为 user/target，避免 _targets 按技能
                        # target_code 把 buff 挂到敌方
                        self_ctx = EffectContext(
                            user=target, target=target,
                            move=self.data.moves.get("7020360"), slot=None,
                            field=st.field, data=self.data, rng=self.rng,
                            log=lambda e, _s=sid: self.log({**e, "side": _s}),
                            state=st, user_side=sid,
                        )
                        self.effect_resolver.resolve(
                            self_ctx, [{"effect_id": pid, "level": 1}], moment=None)
                        self.log({"kind": "order71_bench_payload", "side": sid,
                                  "holder": holder.instance_id,
                                  "target": target.instance_id, "buff_id": pid,
                                  "evidence": "E0 order 71 desc"})
                    if replaced and holder.is_alive():
                        self.log({"kind": "order71_lifeguard_switch", "side": sid,
                                  "from": active.instance_id,
                                  "to": holder.instance_id,
                                  "evidence": "E0 200373 desc 回合末水系环境且生命<50% 自己替换"})
                        # 卸掉触发用的替换标记与条件载体
                        _bm71.remove_buff(active, "20480171")
                        _bm71.remove_buff(active, "20390060")
                        side.active_index = side.team.index(holder)
                        self.features.on_enter(sid)

    def _apply_weather_buffs(self) -> None:
        """order 39 / order 40 天气条件增益（E0 desc）。

        - order39：得寸进尺雨天→双攻+100%（环境部分暂只认同名系别环境）；
        - order40 target=1：流沙统治者沙暴→速度+50、滴眼液雨天→水系吸血、
          冰雪魂魄暴风雪→冰系威力+100%。
        条件成立时挂 payload；条件消失时移除并回滚属性层。
        """
        from . import buff_orders as _bo39
        from . import buffs as _bm39
        from .effects import EffectContext, apply_stat_attrs, stat_attrs_of

        def _apply_buff(cur, sid, pid, weather, kind):
            inst = _bm39.get_buff(cur, pid)
            bdef = self.data.buffs.get(pid)
            if not bdef:
                return
            if cur is not None and self.state.field.weather == weather and inst is None:
                ctx = EffectContext(
                    user=cur, target=cur, move=self.data.moves.get("7020360"),
                    slot=None, field=self.state.field, data=self.data,
                    rng=self.rng,
                    log=lambda e, _s=sid: self.log({**e, "side": _s}),
                    state=self.state, user_side=sid,
                )
                self.effect_resolver.resolve(ctx, [{"effect_id": str(pid)}],
                                             moment=None)
                self.log({"kind": f"{kind}_applied", "side": sid,
                          "buff_id": pid, "weather": weather,
                          "evidence": "E0 天气条件"})
            elif inst is not None and self.state.field.weather != weather:
                apply_stat_attrs(cur, stat_attrs_of(self.data, bdef),
                                 stacks=int(inst.stacks or 1), sign=-1)
                _bm39.remove_buff(cur, pid)
                self.log({"kind": f"{kind}_removed", "side": sid,
                          "buff_id": pid, "weather": weather,
                          "evidence": "E0 天气条件"})

        for sid in self.state.side_ids():
            cur = self.state.sides[sid].active
            if cur is None or not cur.is_alive():
                continue
            # order39
            rule = _bo39.order39_weather_rule(self.data, cur)
            if rule:
                code = int(rule.get("element_code") or 0)
                elem_zh = next((z for z, c in (self.data.element_zh2code or {}).items()
                                if c == code), None)
                active = _bo39.order39_condition_holds(
                    self.data, code, self.state.field)
                weather = (self.state.field.weather if active
                           else "__inactive__")
                for pid in rule["payloads"]:
                    inst = _bm39.get_buff(cur, pid)
                    bdef = self.data.buffs.get(pid)
                    if not bdef:
                        continue
                    if active and inst is None:
                        ctx = EffectContext(
                            user=cur, target=cur,
                            move=self.data.moves.get("7020360"),
                            slot=None, field=self.state.field, data=self.data,
                            rng=self.rng,
                            log=lambda e, _s=sid: self.log({**e, "side": _s}),
                            state=self.state, user_side=sid,
                        )
                        self.effect_resolver.resolve(
                            ctx, [{"effect_id": str(pid)}], moment=None)
                        self.log({"kind": "weather_buff_applied", "side": sid,
                                  "buff_id": pid,
                                  "weather": self.state.field.weather or "environment",
                                  "environment": elem_zh,
                                  "evidence": "E0 order 39"})
                    elif not active and inst is not None:
                        apply_stat_attrs(cur, stat_attrs_of(self.data, bdef),
                                         stacks=int(inst.stacks or 1), sign=-1)
                        _bm39.remove_buff(cur, pid)
                        self.log({"kind": "weather_buff_removed", "side": sid,
                                  "buff_id": pid, "evidence": "E0 order 39"})
            # order40 target=1
            for orule in _bo39.order40_weather_rules(self.data, cur):
                for pid in orule["payloads"]:
                    _apply_buff(cur, sid, pid, orule["weather"],
                                "order40_weather")

    def _refresh_order160_buffs(self) -> None:
        """order 160：上回合双方使用过的系别 → 本回合热成像/冷光源 payload。

        payload buff（20642000/20642010）由 order64 op1 mode2 结算为对应系别
        +100% 威力；条件消失时移除，避免跨回合残留。
        """
        from . import buff_orders as _bo160
        st = self.state
        last: set[str] = set()
        for s in st.sides.values():
            last |= set(getattr(s, "last_turn_elements", set()) or set())
        for sid in st.side_ids():
            cur = st.sides[sid].active
            if cur is None or not cur.is_alive():
                continue
            payloads = _bo160.order160_payloads(self.data, cur, last)
            owned = cur.ability_state.setdefault("order160_owned", set())
            for pid in list(owned):
                if pid in payloads:
                    continue
                bufmod.remove_buff(cur, pid)
                owned.discard(pid)
                self.log({"kind": "order160_removed", "side": sid,
                          "target": cur.instance_id, "buff_id": pid,
                          "evidence": "E0 order 160 条件消失"})
            for pid in payloads:
                bdef = self.data.buffs.get(pid)
                if not bdef:
                    continue
                if bufmod.get_buff(cur, pid) is None:
                    base = self.data.buff_bases.get(
                        str((bdef.get("buff_base_ids") or [None])[0]))
                    bufmod.apply_buff(cur, bdef, base, stacks=1,
                                      source_uid=cur.instance_id)
                    self.log({"kind": "order160_applied", "side": sid,
                              "target": cur.instance_id, "buff_id": pid,
                              "last_turn_elements": sorted(last),
                              "evidence": "E0 order 160 上回合系别"})
                owned.add(pid)

    def _try_fatal_save(self, side_id: str, cur: CombatantState) -> bool:
        """order 38 致命伤害保命（不死鸟/化茧，desc E0）。

        次数在参数位无法自证（两行的次数位置不一致），因此按 desc 锚定在
        `data/game/official/fatal_save.yaml`。payload 取该特性行 order 38 base 的
        params[2]/params[4]；order 17 型 payload（不灭之炎 15×灼烧）按 desc 给敌方。
        """
        from . import buff_orders as _bo
        from . import buffs as bufmod

        rule = (self.data.fatal_save or {}).get(str(getattr(cur, "ability_id", "") or ""))
        _buff_limit = _bo.buff_fatal_save_limit(self.data, cur)
        if not rule and _buff_limit:
            # 守护技/临时 buff 型保命（血气「应对攻击：本回合受到致命伤害保留1生命」）
            rule = {"name_zh": "临时保命", "limit": _buff_limit, "hp_after": 1}
        if not rule:
            return False
        used = int(cur.ability_state.get("fatal_save_used", 0))
        if used >= int(rule.get("limit") or 0):
            return False
        # 化茧：最低形态无法获得萌化退化 → 不触发（E2 用户实测）
        if rule.get("requires_degenerate"):
            row = (self.data.petbase or {}).get(str(cur.species_id)) or {}
            if not row.get("degenerate_pet_id"):
                return False
        payloads: list[str] = []
        for base in _bo._bases_of(self.data, cur, _bo.ORDER_FATAL_SAVE):
            groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
            for idx in (2, 4):
                if len(groups) > idx:
                    payloads.extend(str(v) for v in groups[idx]
                                    if isinstance(v, int)
                                    and (str(v) in self.data.buffs or str(v) in self.data.effects))
        cur.ability_state["fatal_save_used"] = used + 1
        if _buff_limit:
            _bo.consume_buff_fatal_save(self.data, cur)
        hp_after = rule.get("hp_after")
        if hp_after == "pre_damage":
            # 化茧 desc「免疫此次伤害」：回滚到本次伤害前 HP（E2 抓包 96→0→96）
            cur.hp = max(1, min(cur.max_hp,
                                int(getattr(cur, "hp_before_damage", 0) or 1)))
        else:
            cur.hp = max(1, int(hp_after or 1))
        cur.fainted = False
        self.log({"kind": "fatal_save", "side": side_id, "instance_id": cur.instance_id,
                  "ability_id": cur.ability_id, "name": rule.get("name_zh"),
                  "used": used + 1, "limit": rule.get("limit"),
                  "payloads": payloads, "evidence": "E0 desc + fatal_save.yaml"})
        enemy = self.state.sides[self.state.opponent_of(side_id)].active
        for pid in payloads:
            bdef = self.data.buffs.get(pid)
            if not bdef:
                self._apply_trigger_payloads(cur, cur, [pid], "fatal_save",
                                             effect_target=enemy)
                continue
            base_ids = bdef.get("buff_base_ids") or []
            base = self.data.buff_bases.get(str(base_ids[0])) if base_ids else None
            if base and base.get("buffbase_order") == _bo.ORDER_ENTRY_PRELUDE:
                # order 17 型：desc「敌方获得15层灼烧」→ payload 给敌方
                # 官方已按层数展开（15 个 20070020 = 15 层），逐个施加 1 层即可，
                # 不要再乘一层循环（否则 15×15 撞 add_max 变成 99 层）
                inner = [str(v) for v in ((base.get("buffbase_param") or [{}])[0].get("params") or [])
                         if isinstance(v, int) and str(v) in self.data.buffs]
                for sub in inner:
                    sb = self.data.buffs.get(sub)
                    sb_base = (self.data.buff_bases.get(str((sb.get("buff_base_ids") or [None])[0]))
                               if sb else None)
                    if sb:
                        bufmod.apply_buff(enemy, sb, sb_base, stacks=1,
                                          source_uid=cur.instance_id)
                self.log({"kind": "fatal_save_payload", "target": enemy.instance_id,
                          "payloads": inner, "evidence": "E0 order17 → 敌方"})
                continue
            bufmod.apply_buff(cur, bdef, base, stacks=1, source_uid=cur.instance_id)
            # 萌化 21020040「退化到上一阶」：fatal_save 直接调 apply_buff，
            # 不经过 EffectResolver 的 buff 钩子，这里补一次退化。
            if str(pid) == "21020040":
                from . import forms as _forms
                _forms.degenerate(cur, self.data, self.log)
        return True

    def _order86_turn_end(self) -> None:
        """order 86（E0 desc）：驱散敌方 1 层印记，成功后己方获得 1 次随机奉献。"""
        from . import buff_orders as _bo86
        from . import buffs as _bm86
        st = self.state
        for sid in st.side_ids():
            cur = st.sides[sid].active
            if cur is None or not cur.is_alive():
                continue
            rule = _bo86.order86_rule(self.data, cur)
            if not rule:
                continue
            foe = st.sides[st.opponent_of(sid)].active
            if foe is None or not foe.is_alive():
                continue
            marks = [b for b in foe.active_buffs
                     if bufmod.is_mark_buff(self.data.buffs.get(b.buff_id))]
            if not marks:
                continue
            target = marks[0]
            target.stacks -= 1
            removed = target.stacks <= 0
            if removed:
                _bm86.remove_buff(foe, target.buff_id)
            self.log({"kind": "order86_dispel", "side": sid,
                      "target": foe.instance_id, "buff_id": target.buff_id,
                      "removed": removed, "evidence": "E0 order 86"})
            pool_effect = rule["pools"][0] if rule["pools"] else None
            eff = self.data.effects.get(str(pool_effect)) if pool_effect else None
            choices: list[str] = []
            if eff:
                for p in eff.get("effect_param") or []:
                    for v in p.get("params") or []:
                        if isinstance(v, int) and str(v) in self.data.buffs:
                            choices.append(str(v))
            if not choices:
                choices = list(rule["buff_payloads"])
            if choices:
                gift = self.rng.choice(choices)
                bdef = self.data.buffs.get(gift)
                if bdef:
                    base_row = self.data.buff_bases.get(
                        str((bdef.get("buff_base_ids") or [None])[0]))
                    _bm86.apply_buff(cur, bdef, base_row, stacks=1,
                                     source_uid=cur.instance_id)
                    self.log({"kind": "order86_gift", "side": sid,
                              "buff_id": gift, "name": bdef.get("name"),
                              "evidence": "E0 order 86 随机奉献"})

    def _tick_revives(self) -> None:
        """order 113 复活计时：力竭 N 回合后按 payload 复活（不朽 E0 desc）。

        payload 里 ET_REVIVE_BAG_PET(65) 的 params[3] 是复活血量万分比
        （1065002 = [0],[0],[1],[10000],[1] → 100%）。ET_ANIMATION(81) 只表现，忽略。
        """
        for sid in self.state.side_ids():
            for c in self.state.sides[sid].team:
                left = c.ability_state.get("revive_in")
                if left is None:
                    continue
                left = int(left) - 1
                if left > 0:
                    c.ability_state["revive_in"] = left
                    self.log({"kind": "revive_countdown", "side": sid,
                              "instance_id": c.instance_id, "left": left})
                    continue
                c.ability_state.pop("revive_in", None)
                payloads = c.ability_state.pop("revive_payloads", []) or []
                hp_bp = 10000
                extras: list[str] = []
                for pid in payloads:
                    eff = self.data.effects.get(str(pid))
                    if not eff:
                        extras.append(str(pid))
                        continue
                    order = int(eff.get("effect_order") or 0)
                    groups = [p.get("params") or [] for p in eff.get("effect_param") or []]
                    if order == 65:      # ET_REVIVE_BAG_PET
                        try:
                            hp_bp = int((groups[3] or [10000])[0] or 10000)
                        except (TypeError, ValueError, IndexError):
                            hp_bp = 10000
                    elif order == 81:    # ET_ANIMATION
                        continue
                    else:
                        extras.append(str(pid))
                c.fainted = False
                c.hp = max(1, int(c.max_hp * hp_bp / 10000))
                self.log({"kind": "revived", "side": sid,
                          "instance_id": c.instance_id, "hp": c.hp,
                          "hp_bp": hp_bp, "evidence": "order 113 + E0 不朽 desc"})
                for pid in extras:
                    ctx = EffectContext(
                        user=c, target=c, move=self.data.moves.get("7020360"),
                        slot=None, field=self.state.field, data=self.data,
                        rng=self.rng, log=lambda e, _s=sid: self.log({**e, "side": _s}),
                        state=self.state, user_side=sid,
                    )
                    self.effect_resolver.resolve(ctx, [{"effect_id": pid}], moment=None)

    def _check_side_faints(self, side_id: str) -> str | None:
        side = self.state.sides[side_id]
        cur = side.active
        if cur.is_alive():
            return None
        if self._try_fatal_save(side_id, cur):
            return None
        self.log({"kind": "faint", "side": side_id, "instance_id": cur.instance_id})
        # order 73 力竭时点（虚假宝箱 → 敌方攻防+20% / 不朽 → 复活计时）
        from . import buff_orders as _bo73f
        self._apply_event_triggers(cur, _bo73f.EVENT_FAINT, side_id=side_id)
        # 击杀归属：最后命中者的该技能 slot 击杀计数 +1（rule 11 击杀成长）
        hitter = cur.last_hit_by
        if hitter and "|" in hitter:
            ai, si = hitter.split("|", 1)
            for other_sid in self.state.side_ids():
                for c in self.state.sides[other_sid].team:
                    if c.instance_id == ai:
                        s2 = next((ms for ms in c.move_slots
                                   if str(ms.slot_index) == si), None)
                        if s2 is not None:
                            s2.ko_count += 1
                        self._apply_kill_triggers(
                            c, cur, move=(s2.move if s2 is not None else None))
        # 官方逐精灵生命格消耗（PETBASE.consume_role_hp，E0；默认 1）
        loss = int(getattr(cur, "consume_role_hp", 1) or 1)
        # order 104 魔力格修正：正=少扣（诈死 +1），负=多扣（御驾亲征 -3 → 共扣 4）
        from . import buff_orders as _bo104
        save = _bo104.role_hp_save(self.data, cur)
        if save:
            before_loss = loss
            loss = max(0, loss - save)
            self.log({"kind": "role_hp_saved", "side": side_id,
                      "instance_id": cur.instance_id,
                      "delta": save, "saved": max(0, before_loss - loss),
                      "extra_lost": max(0, loss - before_loss),
                      "evidence": "E0 order 104（账面可为负=多扣）"})
        # 飓风 200211（E0 desc）：被敌方精灵击败时，自己额外损失 1 点魔力
        if str(self._fid(self.data, cur) or "") == "200211":
            loss += 1
            self.log({"kind": "hurricane_extra_mp", "side": side_id,
                      "instance_id": cur.instance_id,
                      "evidence": "E0 200211 desc 被击败额外损失1点魔力"})
        side.available_hp = max(0, side.available_hp - loss)
        self.log({"kind": "mp_lost", "side": side_id, "amount": loss,
                  "remaining": side.available_hp})
        alive = side.alive_indices()
        if side.available_hp <= 0 or not alive:
            return self.state.opponent_of(side_id)
        if self.forced_switch_selection:
            # 官方 EnterSelectRidPet：力竭后进入独立选择阶段，玩家/Agent 选替补；
            # 这里不自动换人，下一步 step 只接受 switch。
            side.forced_switch_pending = True
            self.log({"kind": "forced_switch_pending", "side": side_id,
                      "fainted": cur.instance_id,
                      "alive_slots": alive,
                      "evidence": "官方 EnterSelectRidPet"})
            return None
        side.active_index = alive[0]
        side.switches += 1
        self._faint_switched.add(side_id)
        self._carry_team_marks(cur, side.team[side.active_index])
        self.log({"kind": "switch_in", "side": side_id,
                  "instance_id": side.team[side.active_index].instance_id,
                  "reason": "forced"})
        self.features.on_enter(side_id)
        incoming = side.team[side.active_index]
        opp = self.state.sides[self.state.opponent_of(side_id)].active
        markmod.switch_in_marks(self.data, incoming, opp,
                                lambda e: self.log({**e, "side": side_id}))
        return None

    def _fid(self, data, c) -> str | None:
        # 显式 ability_id 优先（API/测试可覆盖）；否则回落到物种的 pet_feature
        aid = getattr(c, "ability_id", None)
        if aid:
            return str(aid)
        row = data.petbase.get(str(getattr(c, "species_id", "")))
        return str(row.get("pet_feature")) if row and row.get("pet_feature") else None

    def _action_category(self, move) -> str | None:
        """官方行动类别（Skill_Type）：attack=攻击技 / status=变化技 / defense=守护技。"""
        if move.is_attack():
            return "attack"
        st = getattr(move, "skill_type", None)
        if st == 2:
            return "status"
        if st == 3:
            return "defense"
        return None

    def _bump_counter_slot(self, side_id: str, slot_index: int | None) -> None:
        """应对成功 → 该技能位的「应对成功次数」+1（rule 9 能量刃「每应对成功1次威力永久+90」）。"""
        if slot_index is None:
            return
        cur = self.state.sides[side_id].active
        if cur is None:
            return
        cur.counter_successes += 1     # 精灵级：供 rule 9「每应对成功1次」读取
        from . import energy_rules as _er_cnt
        _er_cnt.on_counter_success(self, side_id, slot_index)
        for ms in cur.move_slots:
            if ms.slot_index == slot_index:
                ms.counter_successes += 1
                self.log({"kind": "counter_slot_counted", "side": side_id,
                          "slot": slot_index, "skill": ms.move.skill_id,
                          "counter_successes": ms.counter_successes,
                          "evidence": "E0 desc 每应对成功1次"})
                return

    def _detect_counter(self, action_player: Action, action_opponent: Action) -> str | None:
        """官方应对检测（E0 结构 + E2 触发条件）。

        结构：'应对！X' 变体 ↔ 基础技能 'X' 同名配对（179/179）；
        基础技能 desc 官方标签声明应对类型：1015 应对状态 / 1016 应对攻击 / 1017 应对防御。
        触发条件（E2 结构推导）：对手行动类别与应对类型匹配时应对成功，
        应对成功必定先手（官方游戏文本），技能转为变体执行。
        双方同时成立时按速度判先；完全同速按固定侧权重（player=w0/opponent=w1）。
        """
        def move_of(action):
            if not action.is_move:
                return None
            side = self.state.sides[
                "player" if action is action_player else "opponent"]
            return next((m.move for m in side.active.move_slots
                         if m.slot_index == action.move_slot), None)

        mp, mo = move_of(action_player), move_of(action_opponent)
        if mp is None or mo is None:
            return None
        cat_p, cat_o = self._action_category(mp), self._action_category(mo)
        can_p = bool(mp.counter_types) and mp.counter_variant
        can_o = bool(mo.counter_types) and mo.counter_variant
        p_counters = can_p and cat_o in mp.counter_types
        o_counters = can_o and cat_p in mo.counter_types
        if p_counters:
            self._counter_variant["player"] = self.data.moves[mp.counter_variant]
            self._countered_power["player"] = float(mo.power_params[0] if mo.power_params else 0)
            self._grant_free_on_counter("player")
            self._bump_counter_slot("player", action_player.move_slot)
            self.log({"kind": "counter_success", "side": "player",
                      "counter_types": mp.counter_types, "vs": cat_o,
                      "assumption": "E2: 对手行动类别与应对类型匹配即成功"})
            self.state.sides["player"].counters += 1
        if o_counters:
            self._counter_variant["opponent"] = self.data.moves[mo.counter_variant]
            self._countered_power["opponent"] = float(mp.power_params[0] if mp.power_params else 0)
            self._grant_free_on_counter("opponent")
            self._bump_counter_slot("opponent", action_opponent.move_slot)
            self.log({"kind": "counter_success", "side": "opponent",
                      "counter_types": mo.counter_types, "vs": cat_p,
                      "assumption": "E2: 对手行动类别与应对类型匹配即成功"})
            self.state.sides["opponent"].counters += 1
        if p_counters and o_counters:
            pa = self.state.sides["player"].active
            pb = self.state.sides["opponent"].active
            self.log({"kind": "counter_both",
                      "note": "双方应对均生效；行动顺序按速度，同速走固定侧权重"
                              "（player=w0, opponent=w1）",
                      "evidence": "E0 应对成功必定先手 + BATTLE_GLOBAL_CONFIG.battle_Random_speed"})
            if pa.effective_speed() == pb.effective_speed():
                return self._tie_break_first("player", "opponent", "counter_both")
            return "player" if pa.effective_speed() > pb.effective_speed() else "opponent"
        return "player" if p_counters else ("opponent" if o_counters else None)

    def _grant_free_on_counter(self, side_id: str) -> None:
        """上古战龙（desc E0）："应对成功时，下次技能无需蓄力"。"""
        c = self.state.sides[side_id].active
        feat = ((self.data.charge or {}).get("features") or {})
        if (feat.get(self._fid(self.data, c) or "") or {}).get("free_on_counter"):
            c.charge_free += 1
            self.log({"kind": "charge_free_granted", "side": side_id,
                      "target": c.instance_id, "source": "上古战龙",
                      "evidence": "E0 desc"})
        # 野性感官（desc E0）："应对成功后，下次行动先手+1"（desc_id=1020 先手层数）
        fm = (self.data.feature_modifiers or {}).get("modifiers", {})
        m = fm.get(self._fid(self.data, c) or "") or {}
        if m.get("priority_after_counter"):
            c.ability_state["priority_mod"] = (
                int(c.ability_state.get("priority_mod", 0))
                + int(m["priority_after_counter"]))
            self.log({"kind": "priority_granted", "side": side_id,
                      "target": c.instance_id, "plus": m["priority_after_counter"],
                      "source": m.get("name_zh"), "evidence": "E0 desc 先手+1"})

    # ---------------- 打断（desc_id=1011，interrupt.yaml E0 锚定） ----------------
    def _apply_interrupt(self, first_side: str, second_side: str,
                         second_action: Action, meta: dict) -> Action:
        """打断：对方本回合行动作废；眩晕/冷却/能量回复按 desc 附带效果。"""
        foe = self.state.sides[second_side].active
        self.log({"kind": "interrupted", "side": second_side,
                  "target": foe.instance_id,
                  "stun_next_turn": bool(meta.get("stun_next_turn"))})
        if meta.get("stun_next_turn"):
            # "敌方下回合获得眩晕"：本回合末衰减 1 → 下回合全程锁定
            foe.statuses["stun"] = 2
        # 威慑（desc E0）：打断时自己双攻+30%，被打断的技能进入2回合冷却
        iftr = ((self.data.interrupt or {}).get("interrupt_feature") or {})
        featur = iftr.get(self._fid(self.data,
                        self.state.sides[first_side].active) or "")
        if featur:
            ab = featur.get("atk_bonus")
            if ab:
                foe_parent = self.state.sides[first_side].active
                foe_parent.add_stage("atk", ab)
                foe_parent.add_stage("spatk", ab)
                self.log({"kind": "interrupt_bonus", "side": first_side,
                          "atk_bonus": ab, "evidence": "E0 威慑 desc"})
        if second_action.is_move and featur and featur.get("interrupted_cooldown"):
            foe.cooldowns[second_action.move_slot] = int(featur["interrupted_cooldown"])
            self.log({"kind": "interrupt_cooldown", "side": second_side,
                      "slot": second_action.move_slot,
                      "turns": featur["interrupted_cooldown"]})
        if second_action.is_move and meta.get("energy_refund_from_cost"):
            slot = next((m for m in foe.move_slots
                         if m.slot_index == second_action.move_slot), None)
            if slot:
                gained = self.state.sides[first_side].active.gain_energy(
                    int(slot.move.energy_cost))
                self.log({"kind": "energy_gained", "target":
                          self.state.sides[first_side].active.instance_id,
                          "amount": gained, "source": "interrupt_refund",
                          "evidence": "E0 截拳 desc"})
        return Action("wait")

    # ---------------- 行动时动态属性（变形活画 200243） ----------------
    def _refresh_dynamic_ability_buffs(self) -> None:
        """变形活画 200243：敌方每有 1 层正向增益 → 自己 20011595（速度+5）。

        数据链：order40 2040101（target=2 敌方正向增益）→ 20011596 标记 →
        order40 2040099（target=4）→ 20011595。这里按 E0 desc 直接同步最终
        速度 buff 层数，威力部分由 order63 2063008 在伤害前动态计数。
        """
        from . import buffs as _bm_dyn
        from .effects import apply_stat_attrs, stat_attrs_of
        for sid in self.state.side_ids():
            cur = self.state.sides[sid].active
            if cur is None or not cur.is_alive():
                continue
            if str(self._fid(self.data, cur) or "") != "200243":
                continue
            enemy = self.state.sides[self.state.opponent_of(sid)].active
            n = sum(int(getattr(b, "stacks", 1) or 1)
                    for b in getattr(enemy, "active_buffs", []) or []
                    if str((self.data.buffs.get(str(b.buff_id)) or {})
                           .get("polarity") or "") == "positive")
            inst = _bm_dyn.get_buff(cur, "20011595")
            have = int(getattr(inst, "stacks", 0) or 0) if inst else 0
            if have == n:
                continue
            bdef = self.data.buffs.get("20011595")
            if not bdef:
                continue
            delta = n - have
            base = self.data.buff_bases.get(
                str((bdef.get("buff_base_ids") or [None])[0]))
            if delta > 0:
                _bm_dyn.apply_buff(cur, bdef, base, stacks=delta,
                                   source_uid=cur.instance_id)
            elif n <= 0:
                _bm_dyn.remove_buff(cur, "20011595")
            else:
                inst.stacks = n
            apply_stat_attrs(cur, stat_attrs_of(self.data, bdef),
                             stacks=abs(delta), sign=1 if delta > 0 else -1)
            self.log({"kind": "dynamic_ability_buff", "side": sid,
                      "target": cur.instance_id, "buff_id": "20011595",
                      "stacks": n, "enemy_positive_layers": n,
                      "evidence": "E0 变形活画 200243 desc"})

    # ---------------- 脱离（desc_id=1003，leave.yaml E0 锚定） ----------------
    def _tie_weights_for_sides(self, side_a: str, side_b: str) -> tuple[int, int]:
        """同速权重按固定阵营语义绑定：player/challenger=w0，opponent/rival=w1。

        设计口径（E3）：BATTLE_GLOBAL_CONFIG.battle_Random_speed=[3,2] 固定解释为
        玩家/挑战方 3、对手/应战方 2；不随 `_determine_order` 的实参顺序翻转。
        未知侧名才回退到调用顺序。
        """
        w = list(getattr(self, "tie_weights", None) or [1, 1])
        w0 = max(1, int(w[0])) if w else 1
        w1 = max(1, int(w[1])) if len(w) > 1 else w0

        def _for_side(side: str) -> int:
            if side in ("player", "team_a", "a", "challenger"):
                return w0
            if side in ("opponent", "team_b", "b", "rival"):
                return w1
            return w0 if side == side_a else w1

        return _for_side(side_a), _for_side(side_b)

    def _tie_break_first(self, side_a: str, side_b: str,
                         context: str | None = None) -> str:
        """完全同速时按固定侧权重抽先手，并记录统一 speed_tie 事件。"""
        wa, wb = self._tie_weights_for_sides(side_a, side_b)
        first = self.rng.choices((side_a, side_b), weights=(wa, wb))[0]
        payload = {
            "kind": "speed_tie",
            "weights": [wa, wb],
            "side_order": [side_a, side_b],
            "first": first,
            "design": "player/challenger=w0, opponent/rival=w1",
            "evidence": "E0 BATTLE_GLOBAL_CONFIG.battle_Random_speed；方向为 E3 设计口径",
        }
        if context:
            payload["context"] = context
        self.log(payload)
        return first

    def _determine_order(self, side_a: str, action_a: Action,
                         side_b: str, action_b: Action):
        self._refresh_dynamic_ability_buffs()
        pa = self.state.sides[side_a].active
        pb = self.state.sides[side_b].active
        pri_a = self._priority(side_a, action_a, pa, pb)
        pri_b = self._priority(side_b, action_b, pb, pa)
        spd_a = pa.effective_speed()
        spd_b = pb.effective_speed()
        if self.state.field.order_rule == "slower_first":
            spd_a, spd_b = -spd_a, -spd_b
        if (pri_a, spd_a) > (pri_b, spd_b):
            return side_a, action_a, side_b, action_b
        if (pri_a, spd_a) < (pri_b, spd_b):
            return side_b, action_b, side_a, action_a
        # 同速：BATTLE_GLOBAL_CONFIG.battle_Random_speed=[3,2]（E0）。
        # 权重绑定 player/challenger=3、opponent/rival=2（E3 方向设计）。
        first = self._tie_break_first(side_a, side_b)
        if first == side_a:
            return side_a, action_a, side_b, action_b
        return side_b, action_b, side_a, action_a

    def _priority(self, side_id: str, action: Action, actor: CombatantState,
                  enemy: CombatantState) -> float:
        if not action.is_move:
            return 0.0
        slot = next((m for m in actor.move_slots if m.slot_index == action.move_slot), None)
        if slot is None:
            return 0.0
        pri = float(slot.move.priority)
        fm = (self.data.feature_modifiers or {}).get("modifiers", {})
        fmod = fm.get(self._fid(self.data, actor)) or {}
        q = fmod.get("priority_plus_if_cost_lt")
        if q and slot.move.energy_cost < q["cost_lt"]:
            pri += q["plus"]   # 快锤：能耗<3 获得迅捷（desc 锚定 E0）
        # 先手层数（desc_id=1020，E0）：野性感官应对后+1 / 修长+1 / 迅捷技能+1
        pri += fmod.get("priority_flat", 0)
        # 本场首次使用的技能获得迅捷（起飞加速 200093 / 相争 280029）
        if fmod.get("first_skill_swift") and slot.use_count == 0:
            pri += 1
        if fmod.get("swift_priority") and actor.ability_state.get("swift"):
            pri += fmod["swift_priority"]   # 相争：拥有迅捷效果的技能先手+1
        # 飓风 200211（E0 desc）：其他翼系己方精灵携带相同技能 → 本技能迅捷
        if str(self._fid(self.data, actor) or "") == "200211":
            side = self.state.sides.get(side_id)
            same = any(
                mate is not actor and "翼" in (getattr(mate, "elements", None) or [])
                and any(ms.move.skill_id == slot.move.skill_id
                        for ms in (mate.move_slots or []))
                for mate in ((side.team if side else []) or [])
            )
            if same:
                pri += 1
                self.log({"kind": "hurricane_swift", "side": side_id,
                          "instance_id": actor.instance_id,
                          "move_id": slot.move.skill_id,
                          "evidence": "E0 200211 desc 同技能翼系队友→迅捷"})
        pri += int(actor.ability_state.get("priority_mod", 0))
        # order 108：先手度增减（修长+1 / 麻痹-1，desc E0）
        from . import buff_orders as _bo108
        pri += _bo108.order108_priority_mod(self.data, actor)
        return pri

    # ---------------- 回合末 ----------------
    def _set_owned_stacks(self, owner: CombatantState, buff_id: str,
                          want: int, reason: str) -> None:
        """把 owner 身上的特性产物 buff 层数对齐到 want（0=移除）。"""
        bdef = self.data.buffs.get(str(buff_id))
        if not bdef:
            return
        inst = bufmod.get_buff(owner, str(buff_id))
        cap = int(bdef.get("add_max") or 99)
        target = max(0, min(int(want), cap))
        if target <= 0:
            if inst is not None:
                bufmod.remove_buff(owner, str(buff_id))
                self.log({"kind": "feature_buff_cleared", "instance_id": owner.instance_id,
                          "buff_id": str(buff_id), "reason": reason})
            return
        if inst is not None:
            if int(inst.stacks) != target:
                inst.stacks = target
                self.log({"kind": "feature_buff_refreshed",
                          "instance_id": owner.instance_id,
                          "buff_id": str(buff_id), "stacks": target,
                          "reason": reason})
            return
        base = self.data.buff_bases.get(
            str((bdef.get("buff_base_ids") or [None])[0]))
        bufmod.apply_buff(owner, bdef, base, stacks=target,
                          source_uid=owner.instance_id)
        self.log({"kind": "feature_buff_applied", "instance_id": owner.instance_id,
                  "buff_id": str(buff_id), "stacks": target, "reason": reason})

    def _run_gain_prelude_effects(self, side_id: str, cur: CombatantState,
                                  buff_id: str) -> None:
        """order17 trigger_type=None 的 effect payload：buff 获得时展开一次。

        未来可期 20230170 的 base 2017007 → 1004005 清除计数器链
        (20400010/20350080/20010300)，保证「锻炼完毕」只转化一次。
        """
        bdef = self.data.buffs.get(str(buff_id))
        if not bdef:
            return
        enemy = self.state.sides[self.state.opponent_of(side_id)].active
        ctx = EffectContext(
            user=cur, target=enemy, move=self.data.moves.get("7020360"),
            slot=None, field=self.state.field, data=self.data, rng=self.rng,
            log=lambda e, _s=side_id: self.log({**e, "side": _s}),
            state=self.state, user_side=side_id,
        )
        for base_id in bdef.get("buff_base_ids") or []:
            base = self.data.buff_bases.get(str(base_id))
            if not base or int(base.get("buffbase_order") or 0) != 17:
                continue
            if base.get("trigger_type") is not None:
                continue
            groups = [(p.get("params") or [])
                      for p in base.get("buffbase_param") or []]
            if not groups:
                continue
            effects = [str(v) for v in groups[0]
                       if isinstance(v, int) and str(v) in self.data.effects]
            for eid in dict.fromkeys(effects):
                self.effect_resolver.resolve(ctx, [{"effect_id": eid}],
                                             moment=None)
                self.log({"kind": "prelude_effect_on_gain", "side": side_id,
                          "buff_id": str(buff_id), "effect_id": eid,
                          "evidence": "E0 order17 tt=None effect payload"})

    def _refresh_field_scale(self) -> None:
        """order 158：双方场上不同增益/印记种类数 → 自身属性层数。

        200309 守护之心：每有 1 种不同增益 → 物防 +20%（payload 20010056）
        200310 和弦共振：每有 1 种不同印记 → 魔攻 +50%（payload 20011588）
        """
        from . import buff_orders as _bo
        # order 100 mode 3 技能载体计数（过充电/离岸流）：先同步再跑 order40 监视
        self._sync_order100_skill_counters()
        st = self.state
        actives = [st.sides[s].active for s in st.side_ids()
                   if st.sides[s].active is not None and st.sides[s].active.is_alive()]
        for sid in st.side_ids():
            cur = st.sides[sid].active
            if cur is None or not cur.is_alive():
                continue
            for rule in _bo.count_scale_rules(self.data, cur):
                n = _bo.field_kind_count(self.data, actives, rule["source"])
                for pid in rule["payloads"]:
                    self._set_owned_stacks(cur, pid, n * rule["per"],
                                           "order158_count_scale")
                self.log({"kind": "order158_count_scale", "side": sid,
                          "instance_id": cur.instance_id,
                          "source": rule["source"], "kinds": n,
                          "payloads": rule["payloads"],
                          "evidence": "E0 order158 参数位 + desc"})
            self._refresh_order40_watch(sid)

    def _sync_order100_skill_counters(self) -> None:
        """order 100 mode 3 技能载体：按聚能/系别技能使用次数同步计数 buff。

        过充电 7110470 → 23110480([21],mode3,payload 23110471)：
          聚能次数 → 23110471(max1) → order40 23110490 → 23110470 本技能威力+30
        离岸流 7050550 → 23105520([5],mode3,payload 23105510)：
          水系技能使用次数 → 23105510(max2) → order40 23105530 → 23105500 本技能能耗-3
        """
        from . import buff_orders as _bo
        changed: set[str] = set()
        for sid in self.state.side_ids():
            side = self.state.sides[sid]
            cur = side.active
            if cur is None or not cur.is_alive():
                continue
            enemy_side = self.state.sides[self.state.opponent_of(sid)]
            for b in list(cur.active_buffs):
                bdef = self.data.buffs.get(b.buff_id)
                if not bdef:
                    continue
                rule = _bo.entry_debt_rule(self.data, bdef)
                if not rule or int(rule.get("mode") or 0) != 3:
                    continue
                n = _bo.entry_debt_count(self.data, rule, side, enemy_side)
                for pid in dict.fromkeys(rule["payloads"]):
                    pb = self.data.buffs.get(pid)
                    if not pb:
                        continue
                    cap = int(pb.get("add_max") or 0) or int(n)
                    want = max(0, min(int(n), cap))
                    inst = bufmod.get_buff(cur, pid)
                    have = int(getattr(inst, "stacks", 0) or 0) if inst else 0
                    if want == have:
                        continue
                    if want <= 0:
                        if inst is not None:
                            bufmod.remove_buff(cur, pid)
                    elif inst is None:
                        base = self.data.buff_bases.get(
                            str((pb.get("buff_base_ids") or [None])[0]))
                        bufmod.apply_buff(cur, pb, base, stacks=want,
                                          source_uid=cur.instance_id)
                    else:
                        inst.stacks = want
                    changed.add(sid)
                    self.log({"kind": "order100_skill_counter", "side": sid,
                              "target": cur.instance_id, "buff_id": pid,
                              "stacks": want, "count": n,
                              "evidence": "E0 order100 mode3 聚能/系别技能次数"})
        for sid in changed:
            self._refresh_order40_watch(sid)

    def _refresh_order40_watch(self, sid: str) -> None:
        """order 40 监视族单方刷新（从 _refresh_field_scale 抽出，供入场/回合末复用）。"""
        from . import buff_orders as _bo
        st = self.state
        cur = st.sides[sid].active
        if cur is None or not cur.is_alive():
            return
        # order 40：目标=敌方（宇宙之眼）/ 目标=2（海象冰屋：自己赋予的冻结层数）
        enemy = st.sides[st.opponent_of(sid)].active
        # 变形活画 200243 的 order40 链在行动时由 _refresh_dynamic_ability_buffs
        # 动态同步速度；破坏攻击顺序的 turn-end 刷新跳过，避免覆盖临时层数。
        if str(self._fid(self.data, cur) or "") == "200243":
            return
        for rule in _bo.order40_watch_rules(self.data, cur):
            scope = rule.get("scope") or (
                "enemy" if rule.get("target") == 4 else "self")
            if scope == "guardian":
                # 守护者只在入场按其他己方萌化结算一次，回合末不能清掉
                continue
            if scope == "freeze_given":
                total = int(cur.ability_state.get("freeze_given", 0) or 0)
            elif scope == "self":
                # target=2 的其余条目：watch 列表是自身计数/状态
                # （未来可期 20010300、冷冻 20680200、离岸流 23105510 等）
                total = _bo.watched_stacks(cur, rule["watch"])
            else:
                total = _bo.watched_stacks(enemy, rule["watch"])
            want = total // int(rule["per"] or 1)
            buff_payloads = [p for p in rule["payloads"]
                             if p in self.data.buffs]
            if len(buff_payloads) != len(rule["payloads"]):
                continue            # effect payload 非可达段，留给专门运行时
            # payload 在参数里重复 N 次 = 每触发一次施加 N 层
            # （海象冰屋 [20010100,20010100] → 每层冻结 +20%）
            from collections import Counter as _Counter
            owned = cur.ability_state.setdefault("order40_owned", set())
            owned_stacks = cur.ability_state.setdefault(
                "order40_owned_stacks", {})
            base_key = str(rule.get("base_id") or rule.get("target"))
            additive = int(rule.get("mode") or 0) == 1
            for pid, times in _Counter(buff_payloads).items():
                own_key = f"{base_key}:{pid}"
                want_stacks = want * times
                if want_stacks <= 0 and own_key not in owned:
                    # 该规则从未授予过此 buff：不能清掉由 order68 等其它
                    # 路径施加的同名 payload（灵扰 20642070 等）。
                    continue
                _inst = bufmod.get_buff(cur, pid)
                had_buff = _inst is not None
                if additive:
                    # mode=1：本规则只维护自己贡献的层数，保留技能直接施加的基数。
                    # 分光 7060280：直接 20010020×2（+20%）+ 每系别额外×1。
                    prev_owned = int(owned_stacks.get(own_key, 0) or 0)
                    cur_stacks = int(getattr(_inst, "stacks", 0) or 0) if _inst else 0
                    base_stacks = max(0, cur_stacks - prev_owned)
                    total_want = base_stacks + want_stacks
                    self._set_owned_stacks(cur, pid, total_want,
                                           "order40_watch_add")
                    if want_stacks > 0:
                        owned.add(own_key)
                        owned_stacks[own_key] = want_stacks
                        if not had_buff:
                            self._run_gain_prelude_effects(sid, cur, pid)
                    else:
                        owned.discard(own_key)
                        owned_stacks.pop(own_key, None)
                    continue
                self._set_owned_stacks(cur, pid, want_stacks, "order40_watch")
                if want_stacks > 0:
                    owned.add(own_key)
                    if not had_buff:
                        self._run_gain_prelude_effects(sid, cur, pid)
                else:
                    owned.discard(own_key)
                    owned_stacks.pop(own_key, None)
            self.log({"kind": "order40_watch", "side": sid,
                      "instance_id": cur.instance_id,
                      "target": rule.get("target"),
                      "scope": scope,
                      "watched": rule["watch"], "stacks": total,
                      "payloads": buff_payloads,
                      "evidence": "E0 order40 参数位 + desc"})

    def _refresh_level_features(self) -> None:
        """order 167 / 168：等级变化与等级阈值属性。

        200327 恶龙的奢望：首次 +39，之后每回合末 -10；
        200328 圣龙的心愿：入场前按己方能耗 3 技能次数 +2/次（order100 payload）；
        280041 圣龙的守护：每提升 1 级物攻 +5%，低于 80 级受伤 +30%。
        低于阈值时施加 order11 buff（23000070/71/80），回到阈值以上移除。
        """
        from . import buff_orders as _bo
        for sid in self.state.side_ids():
            cur = self.state.sides[sid].active
            if cur is None or not cur.is_alive():
                continue
            # 200327 的 +39（order17 tt=None 入场展开）与 -10（tt=7 回合末展开）
            # 已由 triggers 的 order17 payload 通用链完成，这里只折算剩余层数。
            _bo.apply_level_buffs(self.data, cur, self.log)
            for rule in _bo.level_threshold_rules(self.data, cur):
                if rule["per_gain"]:
                    want = int(cur.ability_state.get("level_gain_total", 0) or 0)
                    reason = "order168_per_level"
                else:
                    want = 1 if int(cur.level) < int(rule["threshold"]) else 0
                    reason = f"order168_below_{rule['threshold']}"
                for pid in rule["payloads"]:
                    self._set_owned_stacks(cur, pid, want, reason)

    def _order22_faint_rules(self, cur: CombatantState) -> list[dict]:
        """order22 effect：按力竭数给 payload。299901 = 只数己方队伍。"""
        feat = self.data.features.get(str(self._fid(self.data, cur) or ""))
        out: list[dict] = []
        for ref in (feat.effects if feat else []) or []:
            row = self.data.effects.get(str(ref.get("effect_id")))
            if not row or int(row.get("effect_order") or 0) != 22:
                continue
            groups = [(p.get("params") or []) for p in row.get("effect_param") or []]
            payloads = []
            if len(groups) > 3:
                payloads = [str(v) for v in groups[3]
                            if isinstance(v, int) and str(v) in self.data.buffs]
            if not payloads:
                continue
            own_only = any(299901 in (g or []) for g in groups)
            out.append({"payloads": payloads,
                        "scope": "own" if own_only else "both"})
        return out

    def _expire_depth_focus(self) -> None:
        """专注力 200149：物攻 +100% 只持续入场首回合，回合末移除。"""
        for sid in self.state.side_ids():
            cur = self.state.sides[sid].active
            if cur is None:
                continue
            if str(self._fid(self.data, cur) or "") != "200149":
                continue
            if bufmod.get_buff(cur, "20010014") is not None:
                bufmod.remove_buff(cur, "20010014")
                self.log({"kind": "order_depth_focus_expired", "side": sid,
                          "target": cur.instance_id,
                          "evidence": "E0 200149 desc 入场首回合"})

    def _refresh_faint_count(self) -> None:
        """order22：每有 1 只力竭 → 双攻 +30%（3 层）。

        280024 悼亡 = 双方队伍（无 299901）；200140 悲悯 = 己方队伍（299901）。
        """
        st = self.state
        both = sum(1 for sid in st.side_ids()
                   for c in st.sides[sid].team if not c.is_alive())
        for sid in st.side_ids():
            cur = st.sides[sid].active
            if cur is None or not cur.is_alive():
                continue
            own = sum(1 for c in st.sides[sid].team if not c.is_alive())
            for rule in self._order22_faint_rules(cur):
                n = own if rule["scope"] == "own" else both
                for pid in rule["payloads"]:
                    self._set_owned_stacks(cur, pid, n * 3,
                                           "order22_faint_count")
                self.log({"kind": "order22_faint_count", "side": sid,
                          "instance_id": cur.instance_id,
                          "scope": rule["scope"], "fainted": n,
                          "payloads": rule["payloads"], "stacks": n * 3,
                          "evidence": "E0 order22 每只力竭双攻+30%"})

    def _turn_end(self) -> None:
        st = self.state
        # 基因编辑 200318：记录双方本回合技能能耗 → 下回合基础能耗之和
        for _sid in st.side_ids():
            st.sides[_sid].last_move_cost = int(
                (self._turn_meta.get(_sid) or {}).get("cost") or 0)
        _gene_total = sum(st.sides[_s].last_move_cost for _s in st.side_ids())
        for _sid in st.side_ids():
            _cur = st.sides[_sid].active
            if (_cur is not None and _cur.is_alive()
                    and str(self._fid(self.data, _cur) or "") == "200318"):
                _cur.ability_state["gene_edit_cost"] = _gene_total
                self.log({"kind": "gene_edit_cost", "side": _sid,
                          "instance_id": _cur.instance_id,
                          "cost": _gene_total,
                          "evidence": "E0 200318 desc 上回合双方能耗之和"})
        self._refresh_field_scale()
        self._refresh_level_features()
        self._refresh_faint_count()
        self._expire_depth_focus()
        # 玩家魔法冷却（愿力强化 3 回合）：用后本回合末先 -1，之后每回合末 -1
        for _sid in st.side_ids():
            _side = st.sides[_sid]
            if _side.magic_cooldown > 0:
                _side.magic_cooldown -= 1
        # 整点报时 200246：回合末累计消耗能量恰好 12 → 回满生命和能量（每场 1 次）
        for _sid in st.side_ids():
            _cur = st.sides[_sid].active
            if _cur is None or not _cur.is_alive():
                continue
            if str(self._fid(self.data, _cur) or "") != "200246":
                continue
            if _cur.ability_state.get("clock_restore_used"):
                continue
            if int(_cur.ability_state.get("energy_spent_total", 0)) == 12:
                _cur.ability_state["clock_restore_used"] = True
                _cur.hp = _cur.max_hp
                _cur.energy = _cur.max_energy
                self.log({"kind": "clock_restore", "side": _sid,
                          "target": _cur.instance_id, "hp": _cur.hp,
                          "energy": _cur.energy,
                          "evidence": "E0 整点报时 desc 累计消耗12→回满"})
        # 天气
        if st.field.weather and st.field.weather_turns > 0:
            self._weather_end_turn()
            st.field.weather_turns -= 1
            if st.field.weather_turns <= 0:
                self.log({"kind": "weather_end", "weather": st.field.weather})
                st.field.weather = None
                st.field.order_rule = "normal"

        # order 75 回合末放大器（双向光速额外1次 / 陨落不触发 / 复方汤剂只放大中毒）
        from . import buff_orders as _bo75
        actives = [st.sides[s].active for s in st.side_ids()
                   if st.sides[s].active.is_alive()]
        amp = _bo75.turn_end_amplifier(self.data, actives)
        markmod_bo = _bo75   # order 52 与 75 共用同一模块引用
        if amp["suppress"] or amp["extra"] or amp["only"]:
            # only 是 set：事件要能 JSON 序列化（生产 battle_events 落库）
            self.log({"kind": "turn_end_amplifier",
                      **{**amp, "only": sorted(amp.get("only") or [])},
                      "evidence": "E0 order 75"})

        # 状态同步：官方状态 buff 是主表示，引擎 statuses 是结算用的镜像，
        # 任何路径（技能/受击触发/payload）挂上的状态 buff 都要在结算前对齐。
        # 用 data.status_of_buff 精确匹配，避免 2001158 子串命中 20011586。
        for sid in st.side_ids():
            cur = st.sides[sid].active
            if cur is None:
                continue
            for b in cur.active_buffs:
                status = self.data.status_of_buff(b.buff_id)
                if status and int(b.stacks) > int(cur.statuses.get(status, 0)):
                    cur.statuses[status] = int(b.stacks)

        # 状态结算（双方在场）
        for sid in st.side_ids():
            cur = st.sides[sid].active
            if not cur.is_alive():
                continue
            times = self._turn_end_times(amp, self._status_buff_ids(data=self.data, cur=cur))
            for _ in range(times):
                self._status_tick(sid, cur)
            # 结算后回写：statuses 是结算表示，buff 层数必须跟它一致，
            # 否则下一回合的「buff→statuses 取 max」会把衰减过的层数顶回去。
            for b in list(cur.active_buffs):
                status = self.data.status_of_buff(b.buff_id)
                if not status:
                    continue
                b.stacks = int(cur.statuses.get(status, 0))
                if b.stacks <= 0:
                    cur.active_buffs.remove(b)

        # 官方 Buff 结算（双方在场）
        for sid in st.side_ids():
            cur = st.sides[sid].active
            if not cur.is_alive():
                continue
            self._buff_end_turn(sid)
            mark_times = self._turn_end_times(amp, None)
            for _ in range(mark_times):
                markmod.turn_end_damage_marks(self.data, cur,
                                              lambda e: self.log({**e, "side": sid}))
            # 声明式 Buff 族回合末触发（order 17 ASSIGN："每回合回X能量"等）
            self._run_dsl_turn_end(sid)
            # energy_rule 3：回合结束时本技能能耗永久变化（冲撞 -1）
            from . import energy_rules as _er_te
            _er_te.on_turn_end(self, sid)
            # 回合末条件 payload（order 27：顺势"没受伤→+2能量" / 刺激愈合"受伤→回10%"）
            self._run_turn_end_cond_payloads(sid)
            # order 52 模式 0：回合末若能量为 0 → 结算 payload（莫比乌斯「回10能量」）
            if cur.energy <= 0:
                zero_effects = markmod_bo.energy_zero_effects(self.data, cur)
                if zero_effects:
                    zctx = EffectContext(
                        user=cur, target=st.sides[st.opponent_of(sid)].active,
                        move=self.data.moves.get("7020360"), slot=None,
                        field=st.field, data=self.data, rng=self.rng,
                        log=lambda e, _s=sid: self.log({**e, "side": _s}),
                        state=st, user_side=sid,
                    )
                    self.effect_resolver.resolve(zctx, [{"effect_id": e} for e in zero_effects],
                                                 moment=None)
                    self.log({"kind": "energy_zero_effect", "side": sid,
                              "effects": zero_effects, "evidence": "E0 order 52"})
            # order 52 模式 1（囤积）：「每有1能量，获得双防+10%」→ 层数随能量变化，
            # 按 delta 加减 stage，避免每回合重复累加
            scale = markmod_bo.energy_scale_rule(self.data, cur)
            if scale and scale["per_energy_bp"]:
                want = int(cur.energy) * scale["per_energy_bp"] / 10000.0
                got = float(cur.ability_state.get("energy_scaled_def", 0.0) or 0.0)
                delta = want - got
                if abs(delta) > 1e-9:
                    for stat in ("defense", "spdef"):
                        cur.add_stage(stat, delta)
                    cur.ability_state["energy_scaled_def"] = want
                    self.log({"kind": "energy_scaled_stage", "side": sid,
                              "energy": int(cur.energy), "defense_pct": round(want, 4),
                              "evidence": "E0 order 52 模式1"})
            # 星地善良 200166：场上己方能量=0 → 持有该特性的场下精灵立即替换上场
            if cur.energy <= 0:
                side = st.sides[sid]
                bench = [c for c in side.team if c is not cur and c.is_alive()]
                holder = markmod_bo.order52_replace_holder(self.data, bench, int(cur.energy))
                if holder is not None:
                    self.log({"kind": "order52_forced_switch", "side": sid,
                              "from": cur.instance_id, "to": holder.instance_id,
                              "evidence": "E0 星地善良 desc"})
                    side.active_index = side.team.index(holder)
                    self.features.on_enter(sid)
            # 引用型回合末印记（治疗/光合印记，base param[0]=effect 引用）
            for eid, times in markmod.turn_end_effect_marks(self.data, cur, rng=self.rng):
                enemy = st.sides[st.opponent_of(sid)].active
                mctx = EffectContext(
                    user=cur, target=enemy, move=self.data.moves.get("7020360"),
                    slot=None, field=st.field, data=self.data, rng=self.rng,
                    log=lambda e, _s=sid: self.log({**e, "side": _s}),
                    state=st, user_side=sid,
                )
                for _ in range(times):
                    self.effect_resolver.resolve(mctx, [{"effect_id": eid}], moment=None)

        # 特性回合末触发（cast_moment=10 / trigger_type=7）
        for sid in st.side_ids():
            self.features.on_turn_end(sid)
        # 返场（order48 mode=5）：回合末 payload 施加后在回合末结算
        self._process_returns()
        # order167 等级在 on_turn_end 展开后再刷新一次阈值（恶龙 -10 后跨过 80 级）
        self._refresh_level_features()

        # 冷却递减
        for sid in st.side_ids():
            for c in st.sides[sid].team:
                for k in list(c.cooldowns.keys()):
                    c.cooldowns[k] -= 1
                    if c.cooldowns[k] <= 0:
                        del c.cooldowns[k]

        # 眩晕衰减（打断施加 stun=2：本回合末→1，下回合全程锁定→回合末清零）
        for sid in st.side_ids():
            cur = st.sides[sid].active
            if cur.statuses.get("stun"):
                cur.statuses["stun"] -= 1
                if cur.statuses["stun"] <= 0:
                    cur.statuses.pop("stun", None)
                    if bufmod.get_buff(cur, "20060040") is not None:
                        bufmod.remove_buff(cur, "20060040")
                    self.log({"kind": "stun_end", "side": sid,
                              "target": cur.instance_id})

        # order 109 资源转移结算（系统发育分给场下 / 戏耍转成敌方伤害）
        for sid in st.side_ids():
            side = st.sides[sid]
            cur = side.active
            if cur is None:
                continue
            bench = [c for c in side.team if c is not cur and c.is_alive()]
            pend_e = int(cur.ability_state.pop("share_energy_pending", 0) or 0)
            pend_h = int(cur.ability_state.pop("share_hp_pending", 0) or 0)
            if bench and (pend_e or pend_h):
                target = self.rng.choice(bench)
                if pend_e:
                    target.gain_energy(pend_e)
                if pend_h:
                    target.heal(pend_h)
                self.log({"kind": "bench_share", "side": sid,
                          "to": target.instance_id, "energy": pend_e, "hp": pend_h,
                          "evidence": "E0 order 109（回合末结算 E3）"})
            pend_hit = int(cur.ability_state.pop("heal_to_enemy_pending", 0) or 0)
            if pend_hit:
                foe = st.sides[st.opponent_of(sid)].active
                if foe is not None and foe.is_alive():
                    dealt = foe.take_damage(pend_hit)
                    self.log({"kind": "heal_to_enemy", "side": sid,
                              "target": foe.instance_id, "amount": dealt,
                              "evidence": "E0 order 109（回合末结算 E3）"})

        # 守护技减伤 buff 到期（只持续本回合）
        from . import buffs as _bm_def
        for sid in st.side_ids():
            cur = st.sides[sid].active
            if cur is None:
                continue
            for bid in cur.ability_state.pop("defense_buffs", []) or []:
                _bm_def.remove_buff(cur, bid)
                self.log({"kind": "defense_buff_expired", "side": sid,
                          "buff_id": bid, "evidence": "E0 desc 本回合减伤"})

        # order 148 合拍：与敌方本回合技能逐项比对，每相同 1 项施加 1 次 payload
        from . import buff_orders as _bo148
        from . import buffs as _bm148
        for sid in st.side_ids():
            cur = st.sides[sid].active
            if cur is None or not cur.is_alive():
                continue
            rule148 = _bo148.order148_rule(self.data, cur)
            if not rule148:
                continue
            mine = self._turn_meta.get(sid) or {}
            foe = self._turn_meta.get(st.opponent_of(sid)) or {}
            n = _bo148.order148_matches(rule148, mine, foe)
            if n <= 0:
                continue
            for pid in rule148["payloads"]:
                bdef = self.data.buffs.get(pid)
                if not bdef:
                    continue
                base = self.data.buff_bases.get(
                    str((bdef.get("buff_base_ids") or [None])[0]))
                for _ in range(n):
                    _bm148.apply_buff(cur, bdef, base, stacks=1,
                                      source_uid=cur.instance_id)
                self.log({"kind": "order148_match", "side": sid,
                          "matched": n, "buff_id": pid,
                          "evidence": "E0 order 148"})

        # order 34 伪造账单：治疗反转只持续「本回合」，回合末清理
        for sid in st.side_ids():
            for c in st.sides[sid].team:
                if c.ability_state.pop("heal_reverse_bp", None) is not None:
                    self.log({"kind": "heal_reverse_expired", "side": sid,
                              "instance_id": c.instance_id, "evidence": "E0 order 34"})
        # order 71：场下精灵回合末触发（救生员 200373 / 自发电 200168；E0 desc）
        self._apply_order71_bench()
        # 脱离（desc_id=1003）：回合末离场换替补
        for sid in st.side_ids():
            self._process_exit(sid)

        # 印记上限替换事件（apply_buff 只记在 ability_state，回合末落日志）
        for sid in st.side_ids():
            for c in st.sides[sid].team:
                for ev in c.ability_state.pop("mark_events", []) or []:
                    self.log({"kind": "mark_replaced", "side": sid,
                              "replaced": ev.get("replaced"), "new": ev.get("new"),
                              "class": ev.get("class"),
                              "evidence": "E0 marks max_positive/max_negative=1"})

        # order 86 扫拖一体：回合末驱散敌方 1 层印记 → 己方获得 1 次随机奉献
        self._order86_turn_end()

        # order 113：力竭复活计时（不朽 200230「力竭4回合后复活」）
        self._tick_revives()

        # 回合末伤害可能打死在场精灵（中毒/灼烧/寄生/冻结力竭/印记）：
        # 补生命格与强制换人，避免死宠留在场上进入下一回合
        for sid in st.side_ids():
            self._check_side_faints(sid)

        # 逐回合系别记录轮转（order 160 冷光源用）
        for sid in st.side_ids():
            side = st.sides[sid]
            side.last_turn_elements = set(side.turn_elements)
            side.turn_elements = set()
        # 传动已在下一回合 step 开头执行（官方「回合开始时」），回合末不再重复。

    def _apply_payload_families(self, side_id: str, enemy_side_id: str,
                                slot, is_first: bool, move=None) -> None:
        """批量 payload 族：142 / 117 / 107（E0 desc 全族一致 + 参数自证）。

        move 用于技能行自带的 117/107 规则（不依赖先挂 buff）。
        """
        from . import buff_orders as bo
        actor = self.state.sides[side_id].active

        def apply_to(tgt, pid: str, reason: str, stacks: int = 1) -> None:
            bdef = self.data.buffs.get(pid)
            if bdef:
                from . import buffs as _bm
                base_row = self.data.buff_bases.get(
                    str((bdef.get("buff_base_ids") or [None])[0]))
                _bm.apply_buff(tgt, bdef, base_row, stacks=stacks,
                               source_uid=actor.instance_id)
                self.log({"kind": "payload_applied", "side": side_id,
                          "target": tgt.instance_id, "buff_id": pid,
                          "name": bdef.get("name"), "stacks": stacks,
                          "reason": reason})
            elif pid in self.data.effects:
                from .effects import EffectContext
                ctx = EffectContext(
                    user=actor, target=tgt, move=self.data.moves.get("7020360"),
                    slot=None, field=self.state.field, data=self.data,
                    rng=self.rng,
                    log=lambda e, _s=side_id: self.log({**e, "side": _s}),
                    state=self.state, user_side=side_id,
                )
                self.effect_resolver.resolve(ctx, [{"effect_id": pid}], moment=None)
                self.log({"kind": "payload_effect", "side": side_id,
                          "effect_id": pid, "reason": reason})

        # 监视 buff 触发族（order 63/68）：目标有监视 buff 时施加 payload
        for pid in bo.watched_payloads(self.data, actor,
                                       self.state.sides[enemy_side_id].active):
            apply_to(self.state.sides[enemy_side_id].active, pid, "63/68_watched")
        # 技能自带 order63（心灵洞悉：星陨层数 = 敌方印记总层数）
        enemy_now = self.state.sides[enemy_side_id].active
        for pid, stacks in bo.order63_skill_payloads(
                self.data, actor, enemy_now, move):
            apply_to(enemy_now, pid, "63_skill_watched", stacks=stacks)
        # 印记施加（order 49 param[1]=1）与萌化（order 102 param[0]=1）：给敌方
        enemy = self.state.sides[enemy_side_id].active
        for pid in bo.order49_mark_payloads(self.data, actor):
            apply_to(enemy, pid, "49_mark")
        for pid in bo.order102_moe_payloads(self.data, actor):
            apply_to(enemy, pid, "102_moe")
        if slot is not None:
            for pid in bo.slot_position_payloads(self.data, actor,
                                                 slot.slot_index + 1, slot.move):
                apply_to(actor, pid, "117_slot_position")
        if ((self._turn_meta.get(enemy_side_id) or {}).get("switched")
                and not (self._turn_meta.get(side_id) or {}).get("order107_applied")):
            for pid in bo.enemy_switched_payloads(self.data, actor, move):
                apply_to(actor, pid, "107_enemy_switched")

    def _apply_self_payload_family(self, side_id: str) -> None:
        """order142：技能使用时把 payload 施加给自己（需早于 order64 消费）。"""
        from . import buff_orders as bo
        from . import buffs as bufmod
        actor = self.state.sides[side_id].active
        enemy = self.state.sides[self.state.opponent_of(side_id)].active
        for pid in bo.self_payloads(self.data, actor):
            bdef = self.data.buffs.get(pid)
            if bdef:
                base_row = self.data.buff_bases.get(
                    str((bdef.get("buff_base_ids") or [None])[0]))
                bufmod.apply_buff(actor, bdef, base_row, stacks=1,
                                  source_uid=actor.instance_id)
                self.log({"kind": "payload_applied", "side": side_id,
                          "target": actor.instance_id, "buff_id": pid,
                          "name": bdef.get("name"), "reason": "142_self"})
            elif pid in self.data.effects:
                from .effects import EffectContext
                ctx = EffectContext(
                    user=actor, target=enemy, move=self.data.moves.get("7020360"),
                    slot=None, field=self.state.field, data=self.data,
                    rng=self.rng,
                    log=lambda e, _s=side_id: self.log({**e, "side": _s}),
                    state=self.state, user_side=side_id,
                )
                self.effect_resolver.resolve(ctx, [{"effect_id": pid}], moment=None)
                self.log({"kind": "payload_effect", "side": side_id,
                          "effect_id": pid, "reason": "142_self"})

    def _gather_official(self, actor: CombatantState) -> int:
        """聚能：读官方技能 7000010 的 effect 1019005（+5 能量，E0）。"""
        eff_def = self.data.effects.get("1019005") or {}
        groups = [p.get("params") or [] for p in (eff_def.get("effect_param") or [])]
        amount = int((groups[0][0] if groups and groups[0] else self.gather_energy) or 5)
        return actor.gain_energy(amount)

    def _flush_order151(self) -> None:
        """order 151（E0 desc）：每回复 1 能量 / 每过量回复 X% 生命 → 施加 payload。

        能量：读 `energy_gained_total` 增量，逐点施加；
        过量治疗：读 `overheal_bp`，每阈值（万分比）施加一次；
        payload 极性 negative（如中毒）→ 敌方，否则自己。
        草木苏醒时（模式B/C=1）攻击后重置：由 `_reset_order151_on_attack` 清 buff。
        """
        from . import buff_orders as _bo151
        from . import buffs as _bm151
        for sid in self.state.side_ids():
            cur = self.state.sides[sid].active
            if cur is None or not cur.is_alive():
                continue
            rules = _bo151.order151_rules(self.data, cur)
            if not rules:
                continue
            enemy = self.state.sides[self.state.opponent_of(sid)].active
            for rule in rules:
                applied = 0
                if rule["kind"] == "energy":
                    total = int(cur.ability_state.get("energy_gained_total") or 0)
                    done = int(cur.ability_state.get("energy_gain_processed") or 0)
                    times = max(0, total - done)
                    if times:
                        cur.ability_state["energy_gain_processed"] = total
                        for _ in range(times):
                            for pid in rule["payloads"]:
                                bdef = self.data.buffs.get(pid)
                                if not bdef:
                                    continue
                                tgt = (enemy if str(bdef.get("polarity")) == "negative"
                                       else cur)
                                base_row = self.data.buff_bases.get(
                                    str((bdef.get("buff_base_ids") or [None])[0]))
                                _bm151.apply_buff(tgt, bdef, base_row, stacks=1,
                                                  source_uid=cur.instance_id)
                                applied += 1
                elif rule["kind"] == "total_heal":
                    # 累计实际回复（维管束重构）：每 1% 最大生命给 payload +1 层
                    total_hp = int(cur.ability_state.get("healed_total") or 0)
                    total_bp = (total_hp * 10000 // max(1, int(cur.max_hp)))
                    done = int(cur.ability_state.get("heal_processed_bp") or 0)
                    times = max(0, (total_bp - done) // 100)
                    if times:
                        cur.ability_state["heal_processed_bp"] = done + times * 100
                        for _ in range(times):
                            for pid in rule["payloads"]:
                                bdef = self.data.buffs.get(pid)
                                if not bdef:
                                    continue
                                base_row = self.data.buff_bases.get(
                                    str((bdef.get("buff_base_ids") or [None])[0]))
                                _bm151.apply_buff(cur, bdef, base_row, stacks=1,
                                                  source_uid=cur.instance_id)
                                applied += 1
                else:
                    accum = int(cur.ability_state.get("overheal_bp") or 0)
                    step = max(1, int(rule["threshold_bp"]))
                    times = accum // step
                    if times:
                        cur.ability_state["overheal_bp"] = accum - times * step
                        for _ in range(times):
                            for pid in rule["payloads"]:
                                bdef = self.data.buffs.get(pid)
                                if not bdef:
                                    continue
                                tgt = (enemy if str(bdef.get("polarity")) == "negative"
                                       else cur)
                                base_row = self.data.buff_bases.get(
                                    str((bdef.get("buff_base_ids") or [None])[0]))
                                _bm151.apply_buff(tgt, bdef, base_row, stacks=1,
                                                  source_uid=cur.instance_id)
                                applied += 1
                if applied:
                    self.log({"kind": "order151_convert", "side": sid,
                              "kind_of": rule["kind"], "count": applied,
                              "evidence": "E0 order 151"})

    def _reset_order151_on_attack(self, side_id: str) -> None:
        """草木苏醒时：攻击后重置已累计的属性（desc E0「攻击后重置」）。"""
        from . import buff_orders as _bo151
        from . import buffs as _bm151
        cur = self.state.sides[side_id].active
        if cur is None:
            return
        for rule in _bo151.order151_rules(self.data, cur):
            if not rule.get("reset_on_attack"):
                continue
            for pid in rule["payloads"]:
                while _bm151.get_buff(cur, pid) is not None:
                    _bm151.remove_buff(cur, pid)
            cur.ability_state["energy_gain_processed"] = int(
                cur.ability_state.get("energy_gained_total") or 0)
            self.log({"kind": "order151_reset", "side": side_id,
                      "target": cur.instance_id, "payloads": rule["payloads"],
                      "evidence": "E0 草木苏醒时 攻击后重置"})

    def _apply_hp_threshold_buffs(self) -> None:
        """order 153（E0 desc）：生命低于阈值时获得 payload（盛宴 吸血100%）。"""
        from . import buff_orders as _bo153
        from . import buffs as _bm153
        from .effects import EffectContext as _EC153
        for sid in self.state.side_ids():
            cur = self.state.sides[sid].active
            if cur is None or not cur.is_alive() or cur.max_hp <= 0:
                continue
            hp_bp = cur.hp / cur.max_hp * 10000
            for rule in _bo153.order153_rules(self.data, cur):
                if hp_bp >= rule["hp_bp"]:
                    continue
                for pid in rule["payloads"]:
                    if pid in self.data.buffs and _bm153.get_buff(cur, pid):
                        continue
                    ctx = _EC153(
                        user=cur, target=cur, move=self.data.moves.get("7020360"),
                        slot=None, field=self.state.field, data=self.data,
                        rng=self.rng,
                        log=lambda e, _s=sid: self.log({**e, "side": _s}),
                        state=self.state, user_side=sid,
                    )
                    self.effect_resolver.resolve(ctx, [{"effect_id": pid}], moment=None)
                self.log({"kind": "hp_threshold_buff", "side": sid,
                          "hp_bp": int(hp_bp), "threshold": rule["hp_bp"],
                          "payloads": rule["payloads"],
                          "evidence": "E0 order 153 盛宴"})

    def _apply_order66_shuffle(self) -> None:
        """盲拧 200170（E0 desc）：回合开始打乱技能顺序，4号位技能能耗-4。"""
        for sid in self.state.side_ids():
            cur = self.state.sides[sid].active
            if cur is None or not cur.is_alive():
                continue
            if not cur.ability_state.get("order66_shuffle"):
                continue
            moves = [s.move for s in cur.move_slots]
            self.rng.shuffle(moves)
            for slot, mv in zip(cur.move_slots, moves):
                slot.move = mv
            self.log({"kind": "skills_shuffled", "side": sid,
                      "target": cur.instance_id,
                      "order": [s.move.skill_id for s in cur.move_slots],
                      "evidence": "E0 盲拧 回合开始打乱技能顺序"})

    def _apply_aura_buffs(self) -> None:
        """在场光环（order 92）：持有者给指定方施加光环 buff（每回合确保存在）。"""
        from . import buff_orders as bo
        from . import buffs as bufmod
        st = self.state
        for sid in st.side_ids():
            cur = st.sides[sid].active
            if not cur or not cur.is_alive():
                continue
            # 血脉索引族（order 89 模式1）：按 blood_id 施加对应 buff
            from . import buffs as _bm2
            for bid in bo.blood_index_buffs(self.data, cur):
                if any(x.buff_id == bid for x in cur.active_buffs):
                    continue
                bdef = self.data.buffs.get(bid)
                if not bdef:
                    continue
                base = self.data.buff_bases.get(
                    str((bdef.get("buff_base_ids") or [None])[0]))
                _bm2.apply_buff(cur, bdef, base, stacks=1,
                                source_uid=cur.instance_id)
                self.log({"kind": "blood_buff_applied", "side": sid,
                          "target": cur.instance_id, "buff_id": bid,
                          "blood_id": cur.blood_id, "evidence": "E0 order 89"})
            for bid, side_code in bo.aura_buff_ids(self.data, cur):
                # side_code：1=己方，2=敌方，3=双方（魔术帽/无差别过滤/强制过滤），
                # 4=除自己外（非玩家测试行，按敌方处理）。
                if side_code == 1:
                    target_sides = [sid]
                elif side_code == 3:
                    target_sides = [sid, st.opponent_of(sid)]
                else:
                    target_sides = [st.opponent_of(sid)]
                for target_side in target_sides:
                    tgt = st.sides[target_side].active
                    if not tgt or not tgt.is_alive():
                        continue
                    if any(x.buff_id == bid for x in tgt.active_buffs):
                        continue
                    bdef = self.data.buffs.get(bid)
                    if not bdef:
                        continue
                    base = self.data.buff_bases.get(
                        str((bdef.get("buff_base_ids") or [None])[0]))
                    bufmod.apply_buff(tgt, bdef, base, stacks=1,
                                      source_uid=cur.instance_id)
                    self.log({"kind": "aura_applied", "side": target_side,
                              "source": cur.instance_id, "buff_id": bid,
                              "name": bdef.get("name"), "evidence": "E0 order 92"})

    def _apply_skill_rewrite(self, side_id: str) -> None:
        """技能替换（order 132，E0 desc "每回合随机变成…"）。"""
        from . import buff_orders as bo
        st = self.state
        side = st.sides[side_id]
        cur = side.active
        if not cur or not cur.is_alive():
            return
        rule = bo.skill_rewrite_rule(self.data, cur)
        if not rule:
            # 规则消失 → 恢复原技能
            for slot in cur.move_slots:
                if slot.original_move is not None:
                    slot.move = slot.original_move
                    slot.original_move = None
            return
        enemy_team = st.sides[st.opponent_of(side_id)].team
        pools = None
        if rule.get("scope") == 1 and self._skill_pools is not None:
            pools = self._skill_pools.get(cur.species_id)
        cands = bo.rewrite_candidates(self.data, rule, cur, side.team,
                                      enemy_team, pools)
        if not cands:
            return
        changed = 0
        for slot in cur.move_slots:
            new_id = cands[self.rng.randrange(len(cands))] if cands else None
            new_move = self.data.moves.get(new_id) if new_id else None
            if not new_move or new_move.skill_id == slot.move.skill_id:
                continue
            if slot.original_move is None:
                slot.original_move = slot.move
            slot.move = new_move
            changed += 1
        if changed:
            self.log({"kind": "skill_rewritten", "side": side_id,
                      "target": cur.instance_id, "slots": changed,
                      "rule": rule, "evidence": "E0 order 132"})

    def _run_turn_end_cond_payloads(self, side_id: str) -> None:
        """order 27：回合结束按"本回合是否受伤"施加 payload（E0 desc）。"""
        from . import buff_orders as bo
        from . import buffs as bufmod
        cur = self.state.sides[side_id].active
        if not cur or not cur.is_alive():
            return
        damaged = bool(cur.ability_state.pop("damaged_this_turn", False))
        for pid in bo.turn_end_cond_payloads(self.data, cur, damaged):
            bdef = self.data.buffs.get(pid)
            if bdef:
                base_row = self.data.buff_bases.get(
                    str((bdef.get("buff_base_ids") or [None])[0]))
                bufmod.apply_buff(cur, bdef, base_row, stacks=1,
                                  source_uid=cur.instance_id)
                self.log({"kind": "turn_end_cond_payload", "side": side_id,
                          "buff_id": pid, "name": bdef.get("name"),
                          "damaged": damaged, "evidence": "E0 order 27"})
            elif pid in self.data.effects:
                from .effects import EffectContext
                enemy = self.state.sides[self.state.opponent_of(side_id)].active
                ctx = EffectContext(
                    user=cur, target=enemy, move=self.data.moves.get("7020360"),
                    slot=None, field=self.state.field, data=self.data, rng=self.rng,
                    log=lambda e, _s=side_id: self.log({**e, "side": _s}),
                    state=self.state, user_side=side_id,
                )
                self.effect_resolver.resolve(ctx, [{"effect_id": pid}], moment=None)
                self.log({"kind": "turn_end_cond_effect", "side": side_id,
                          "effect_id": pid, "damaged": damaged,
                          "evidence": "E0 order 27"})

    def _run_dsl_turn_end(self, side_id: str) -> None:
        """回合末执行 schema 声明为 instant 的 Buff 族（当前 order 17）。"""
        cur = self.state.sides[side_id].active
        if not cur or cur.fainted:
            return
        enemy = self.state.sides[self.state.opponent_of(side_id)].active

        def run_effect(eid: str, target=None, _sid=side_id, _cur=cur,
                       _enemy=enemy) -> None:
            from .effects import EffectContext
            ctx = EffectContext(
                user=target if target is not None else _cur,
                target=_enemy, move=self.data.moves.get("7020360"),
                slot=None, field=self.state.field, data=self.data, rng=self.rng,
                log=lambda e, _s=_sid: self.log({**e, "side": _s}),
                state=self.state, user_side=_sid,
            )
            self.effect_resolver.resolve(ctx, [{"effect_id": eid}], moment=None)

        self.buff_dsl.run_instant(
            cur, enemy, lambda e, _s=side_id: self.log({**e, "side": _s}),
            effect_exec=run_effect, state=self.state, side_id=side_id)

    def _buff_end_turn(self, side_id: str) -> None:
        cur = self.state.sides[side_id].active
        if not cur or cur.fainted:
            return

        def heal_source(instance_id: str, amount: int) -> int:
            for sid in self.state.side_ids():
                for c in self.state.sides[sid].team:
                    if c.instance_id == instance_id and c.is_alive():
                        healed = c.heal(amount)
                        return healed
            return 0

        bufmod.tick_buffs(cur, self.data,
                          lambda e: self.log({**e, "side": side_id}),
                          heal_source=heal_source)

    # ---------------- 胜负 ----------------
    def check_winner(self) -> str | None:
        st = self.state
        pa, pb = st.sides["player"], st.sides["opponent"]
        if pb.available_hp <= 0 or pb.all_fainted():
            return "player"
        if pa.available_hp <= 0 or pa.all_fainted():
            return "opponent"
        return None

    def _finish(self, winner: str | None) -> str | None:
        self.state.finished = True
        self.state.winner = winner
        self.state.phase = "battle_end"
        self.log({"kind": "battle_end", "winner": winner, "turn": self.state.turn})
        return winner

