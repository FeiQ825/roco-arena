"""换人/离场流程：BattleEngine 的 SwitchMixin。

从 turn.py 拆出：主动换人、队伍印记搬运、离场处理、离场钩子。
"""

from __future__ import annotations

from . import buffs as bufmod
from . import marks as markmod
from .state import Action, CombatantState


class SwitchMixin:
    def _switch_locked(self, combatant: CombatantState) -> bool:
        """换人封锁：① 模式 can_switch=0；② switch_lock.yaml 表（20040010-15 族）
        ③ order 4 BFT_BAN param[0]=1（药炉/磐石等数据驱动路径，E0 desc）。"""
        if not self.can_switch:
            return True
        lock_table = (self.data.switch_lock or {}).get("lock_switch") or {}
        if any(b.buff_id in lock_table for b in combatant.active_buffs):
            return True
        from . import buff_orders as _bo4
        return _bo4.ban_locks_switch(self.data, combatant)

    # ---------------- 蓄力状态机（desc_id=1007，charge.yaml E0 锚定） ----------------

    def _carry_team_marks(self, old: CombatantState, incoming: CombatantState) -> None:
        """官方印记属于**队伍**：换人后留在队伍侧，由新上场精灵继续携带。

        引擎把印记存成精灵 buff；换人时把官方 type=4 的印记整体搬到入场者身上，
        等价于官方"换人不消失、由当前在场者承载"。
        """
        if old is None or incoming is None or old is incoming:
            return
        from . import buffs as _bm_marks
        moved: list[str] = []
        for b in list(old.active_buffs):
            bdef = self.data.buffs.get(b.buff_id)
            if not bdef or not bufmod.is_mark_buff(bdef):
                continue
            old.active_buffs.remove(b)
            base_row = self.data.buff_bases.get(
                str((bdef.get("buff_base_ids") or [None])[0]))
            _bm_marks.apply_buff(incoming, bdef, base_row, stacks=int(b.stacks or 1),
                                 source_uid=b.source_uid)
            moved.append(b.buff_id)
        if moved:
            self.log({"kind": "team_marks_carried", "from": old.instance_id,
                      "to": incoming.instance_id, "marks": moved,
                      "evidence": "E0 印记属于队伍，换人不消失"})

    def _resolve_switch(self, side_id: str, action: Action,
                        fire_hooks: bool = True,
                        reason: str = "voluntary") -> None:
        side = self.state.sides[side_id]
        if not action.is_switch or action.switch_slot is None:
            return
        target_idx = action.switch_slot
        if target_idx >= len(side.team) or not side.team[target_idx].is_alive():
            self.log({"kind": "invalid_action", "side": side_id, "reason": "switch_target"})
            return
        old = side.active
        incoming_pet = side.team[target_idx]
        # 主动换人也算「离场」：order 73 感电「每离场1次」等离场钩子必须触发
        if fire_hooks and old is not incoming_pet:
            self._fire_exit_hooks(side_id, old, incoming_pet)
        side.active_index = target_idx
        side.switches += 1
        self._carry_team_marks(old, side.team[target_idx])
        old.reset_stages()  # 属性增减益换人清零（官方口径）
        # 蓄力是在场状态：换人清空层/待放招/被打记录（E4 工程默认，官方无反证）；
        # charge_free/charge_count/能耗修正属精灵自身，跟随保留
        old.charge_stack = 0
        old.charging_move = None
        old.charge_hit_power = None
        # order 107 依赖"本回合换过人"（desc"若敌方本回合更换精灵"）
        self._turn_meta.setdefault(side_id, {})["switched"] = True
        self.log({"kind": "switch_out", "side": side_id, "instance_id": old.instance_id})
        self.log({"kind": "switch_in", "side": side_id,
                  "instance_id": side.team[target_idx].instance_id,
                  "reason": reason})
        incoming = side.team[target_idx]
        # order 107：敌方本回合换了人 → 持有者结算 payload（E0 desc）。
        # 换人结束回合，持有者不会行动，行动后钩子跑不到 → 在换人时立即结算。
        from . import buff_orders as _bo107
        _holder = self.state.sides[self.state.opponent_of(side_id)].active
        if _holder is not None and _holder.is_alive():
            # 同一个 payload id 在 base 里重复 N 次 = 施加 N 层（如嘲弄
            # 20010100×7 = 速度+70%）。跨技能去重时只能取 max 次数，不能把
            # 重复次数压成 1，也不能让行动后的 107 钩子再叠一遍。
            _counts107: dict[str, int] = {}

            def _merge107(ids: list[str]) -> None:
                local: dict[str, int] = {}
                for pid in ids:
                    local[pid] = local.get(pid, 0) + 1
                for pid, n in local.items():
                    _counts107[pid] = max(_counts107.get(pid, 0), n)

            for _ms in (_holder.move_slots or []):
                _merge107(_bo107.enemy_switched_payloads(
                    self.data, _holder, _ms.move))
            _merge107(_bo107.enemy_switched_payloads(self.data, _holder))
            if _counts107:
                from .effects import EffectContext as _EC107
                _ctx107 = _EC107(
                    user=_holder, target=_holder,
                    move=self.data.moves.get("7020360"), slot=None,
                    field=self.state.field, data=self.data, rng=self.rng,
                    log=lambda e, _s=side_id: self.log(
                        {**e, "side": self.state.opponent_of(_s)}),
                    state=self.state,
                    user_side=self.state.opponent_of(side_id),
                )
                _refs107 = [
                    {"effect_id": pid}
                    for pid, n in _counts107.items() for _ in range(max(1, n))
                ]
                self.effect_resolver.resolve(
                    _ctx107, _refs107, moment=None)
                _holder_side = self.state.opponent_of(side_id)
                self._turn_meta.setdefault(_holder_side, {})["order107_applied"] = True
                self.log({"kind": "order107_enemy_switched",
                          "holder_side": _holder_side,
                          "payloads": [str(r["effect_id"]) for r in _refs107],
                          "evidence": "E0 order 107"})
        # 离场继承族（order 10）：离场者的 payload 转交给入场者
        # 锚点：木桶戏法"换入者以木桶状态登场" / 普1"下个入场精灵回复20%生命"
        from . import buff_orders as _bo3
        from . import buffs as _bm
        for pid in _bo3.relay_payload(self.data, old):
            bdef = self.data.buffs.get(pid)
            if bdef:
                base_row = self.data.buff_bases.get(
                    str((bdef.get("buff_base_ids") or [None])[0]))
                _bm.apply_buff(incoming, bdef, base_row, stacks=1,
                               source_uid=old.instance_id)
                self.log({"kind": "relay_buff", "side": side_id,
                          "buff_id": pid, "name": bdef.get("name"),
                          "from": old.instance_id, "to": incoming.instance_id,
                          "evidence": "E0 order 10"})
            elif pid in self.data.effects:
                from .effects import EffectContext
                ctx = EffectContext(
                    user=incoming, target=self.state.sides[
                        self.state.opponent_of(side_id)].active,
                    move=self.data.moves.get("7020360"), slot=None,
                    field=self.state.field, data=self.data, rng=self.rng,
                    log=lambda e, _s=side_id: self.log({**e, "side": _s}),
                    state=self.state, user_side=side_id,
                )
                self.effect_resolver.resolve(ctx, [{"effect_id": pid}], moment=None)
                self.log({"kind": "relay_effect", "side": side_id,
                          "effect_id": pid, "from": old.instance_id,
                          "to": incoming.instance_id, "evidence": "E0 order 10"})
        self.features.on_enter(side_id)
        refresh160 = getattr(self, "_refresh_order160_buffs", None)
        if callable(refresh160):
            refresh160()
        opp = self.state.sides[self.state.opponent_of(side_id)].active
        markmod.switch_in_marks(self.data, incoming, opp,
                                lambda e: self.log({**e, "side": side_id}))
        # 孤傲 200231（E0 desc）：「敌方精灵离场后，其增益和减益会被更换入场的精灵继承」
        # 持有者在**对面**（观察者），离场方的增减益复制到入场者
        if opp is not None and self._fid(self.data, opp) == "200231" and old is not incoming:
            copied = 0
            for b in list(old.active_buffs):
                if b.polarity not in ("positive", "negative"):
                    continue
                bdef = self.data.buffs.get(b.buff_id)
                if not bdef:
                    continue
                base_row = self.data.buff_bases.get(
                    str((bdef.get("buff_base_ids") or [None])[0]))
                _bm.apply_buff(incoming, bdef, base_row, stacks=int(b.stacks),
                               source_uid=old.instance_id)
                copied += 1
            if copied:
                self.log({"kind": "inherit_buffs_on_switch", "side": side_id,
                          "from": old.instance_id, "to": incoming.instance_id,
                          "count": copied, "evidence": "E0 孤傲 200231"})
        # 200142 瞳中倒影（E0 desc）：「自己或其他精灵离场时，自己与更换入场的
        # 精灵交换血量百分比」——自己是离场者或在场的另一方
        self._apply_eye_reflection(side_id, old, incoming)
        # 200126 洁癖（E0 desc）：「离场后，自己的增益和减益会被更换入场的精灵继承」
        self._inherit_own_buffs(side_id, old, incoming)
        # 200304 迎宾（E0 desc）：「自己或其他精灵离场时，更换入场的精灵获得萌化」
        self._apply_welcome_gesture(side_id, old, incoming)

    def _apply_eye_reflection(self, side_id: str, old, incoming) -> None:
        """200142 瞳中倒影：离场时自己与入场者交换血量百分比。"""
        if old is None or incoming is None or old is incoming:
            return
        holder = None
        if self._fid(self.data, old) == "200142":
            holder = old
        else:
            opp_active = self.state.sides[
                self.state.opponent_of(side_id)].active
            if opp_active is not None and self._fid(self.data, opp_active) == "200142":
                holder = opp_active
        if holder is None or holder is incoming:
            return
        r1 = holder.hp / max(1, holder.max_hp)
        r2 = incoming.hp / max(1, incoming.max_hp)
        holder.hp = max(1, min(holder.max_hp, int(holder.max_hp * r2)))
        incoming.hp = max(1, min(incoming.max_hp, int(incoming.max_hp * r1)))
        self.log({"kind": "hp_ratio_swapped", "side": side_id,
                  "a": holder.instance_id, "b": incoming.instance_id,
                  "a_hp": holder.hp, "b_hp": incoming.hp,
                  "evidence": "E0 200142 瞳中倒影 desc 离场换血%"})

    def _inherit_own_buffs(self, side_id: str, old, incoming) -> None:
        """200126 洁癖：离场后，自己的增益/减益被更换入场的精灵继承。"""
        from . import buffs as _bm_126
        if old is None or incoming is None or old is incoming:
            return
        if self._fid(self.data, old) != "200126":
            return
        copied = 0
        for b in list(old.active_buffs):
            if b.polarity not in ("positive", "negative"):
                continue
            bdef = self.data.buffs.get(b.buff_id)
            if not bdef:
                continue
            base_row = self.data.buff_bases.get(
                str((bdef.get("buff_base_ids") or [None])[0]))
            _bm_126.apply_buff(incoming, bdef, base_row, stacks=int(b.stacks),
                               source_uid=old.instance_id)
            copied += 1
        if copied:
            self.log({"kind": "inherit_buffs_on_switch", "side": side_id,
                      "from": old.instance_id, "to": incoming.instance_id,
                      "count": copied, "evidence": "E0 洁癖 200126"})

    def _apply_welcome_gesture(self, side_id: str, old, incoming) -> None:
        """200304 迎宾：自己或其他精灵离场时，更换入场的精灵获得萌化 21020040。"""
        if old is None or incoming is None or old is incoming:
            return
        holder = None
        if self._fid(self.data, old) == "200304":
            holder = old
        else:
            opp_active = self.state.sides[
                self.state.opponent_of(side_id)].active
            if opp_active is not None and self._fid(self.data, opp_active) == "200304":
                holder = opp_active
        if holder is None:
            return
        from .effects import EffectContext
        ctx = EffectContext(
            user=holder, target=incoming,
            move=self.data.moves.get("7020360"), slot=None,
            field=self.state.field, data=self.data, rng=self.rng,
            log=lambda e, _s=side_id: self.log({**e, "side": _s}),
            state=self.state, user_side=side_id,
        )
        self.effect_resolver.resolve(ctx, [{"effect_id": "21020040"}], moment=None)
        self.log({"kind": "welcome_gesture", "side": side_id,
                  "holder": holder.instance_id, "incoming": incoming.instance_id,
                  "buff_id": "21020040",
                  "evidence": "E0 200304 迎宾 desc 离场时入场者获得萌化"})

    # ---------------- 先手 ----------------

    def _mark_exit_flags(self, side_id: str, enemy_side_id: str,
                         move, is_counter_exec: bool) -> None:
        """脱离标记：使用脱离技/持有行动后脱离特性 → 回合末离场换替补。"""
        leave = self.data.leave or {}
        em = (leave.get("exit_moves") or {}).get(move.skill_id)
        actor = self.state.sides[side_id].active
        enemy = self.state.sides[enemy_side_id].active
        if em:
            if em.get("on_counter_only") and not is_counter_exec:
                pass
            elif em.get("enemy_exit_on_counter"):
                if is_counter_exec:
                    enemy.pending_exit = True
                    self.log({"kind": "exit_marked", "side": enemy_side_id,
                              "target": enemy.instance_id,
                              "move": move.name_zh, "reason": "counter_forced"})
            elif em.get("both_sides_exit"):
                actor.pending_exit = True
                enemy.pending_exit = True
                self.log({"kind": "exit_marked", "side": side_id,
                          "target": f"{actor.instance_id}+{enemy.instance_id}",
                          "move": move.name_zh})
            else:
                actor.pending_exit = True
                self._turn_meta.setdefault(side_id, {})["exit_payload"] = dict(em)
                self.log({"kind": "exit_marked", "side": side_id,
                          "target": actor.instance_id, "move": move.name_zh})
        # 脱离特性：行动后脱离（闪电脱离/防过载保护，desc E0）
        ef = (leave.get("exit_features") or {}).get(self._fid(self.data, actor) or "") or {}
        if ef.get("after_any_action"):
            actor.pending_exit = True
            self.log({"kind": "exit_marked", "side": side_id,
                      "target": actor.instance_id, "reason": "feature",
                      "feature": ef.get("name")})

    def _process_exit(self, side_id: str) -> None:
        """回合末脱离处理：强制替补（官方为玩家手选，引擎自动 bench 首只，E4）。"""
        st = self.state
        side = st.sides[side_id]
        cur = side.active
        leave = self.data.leave or {}
        ef = (leave.get("exit_features") or {}).get(self._fid(self.data, cur) or "") or {}
        if not cur.pending_exit:
            # 回合末条件型脱离特性（警惕/奔波命，desc E0）
            if ef.get("turn_end_if_energy_zero") and cur.energy == 0:
                cur.pending_exit = True
                self.log({"kind": "exit_marked", "side": side_id,
                          "target": cur.instance_id, "reason": "feature",
                          "feature": ef.get("name")})
            elif ef.get("turn_end_after_defense") and \
                    (self._turn_meta.get(side_id) or {}).get("category") == "defense":
                cur.pending_exit = True
                self.log({"kind": "exit_marked", "side": side_id,
                          "target": cur.instance_id, "reason": "feature",
                          "feature": ef.get("name")})
        if not cur.pending_exit or not cur.is_alive():
            return
        # 蓄力期间免疫离场效果（目标.md §3.5；官方「蓄力中不受离场影响」）
        if int(getattr(cur, "charge_stack", 0) or 0) > 0:
            cur.pending_exit = False
            self.log({"kind": "exit_immune_charging", "side": side_id,
                      "target": cur.instance_id, "charge_stack": cur.charge_stack,
                      "evidence": "E0 蓄力期间免疫离场效果"})
            return
        bench = [c for c in side.team if c is not cur and c.is_alive()]
        if not bench:
            self.log({"kind": "exit_failed", "side": side_id,
                      "reason": "no_bench", "target": cur.instance_id})
            cur.pending_exit = False
            return
        incoming = bench[0]
        self._fire_exit_hooks(side_id, cur, incoming)
        cur.pending_exit = False
        self._resolve_switch(side_id, Action("switch", switch_slot=side.team.index(incoming)),
                             fire_hooks=False)
        # 离场 payload（普1 回血 / 加大功率能量，desc E0）
        payload = (self._turn_meta.get(side_id) or {}).get("exit_payload") or {}
        if payload.get("inherit_positive"):
            self._inherit_positive_buffs(side_id, cur, incoming)
        if payload.get("next_in_heal_pct"):
            healed = incoming.heal(int(incoming.max_hp * payload["next_in_heal_pct"]))
            self.log({"kind": "heal", "target": incoming.instance_id,
                      "amount": healed, "source": "next_in"})
        if payload.get("next_in_energy"):
            gained = incoming.gain_energy(int(payload["next_in_energy"]))
            self.log({"kind": "energy_gained", "target": incoming.instance_id,
                      "amount": gained, "source": "next_in"})

    def _inherit_positive_buffs(self, side_id: str, old, incoming) -> None:
        """击鼓传花 7160270（E0 desc）：下个入场精灵继承自己的正向增益。"""
        if old is None or incoming is None or old is incoming:
            return
        copied = 0
        for b in list(old.active_buffs):
            if str(getattr(b, "polarity", "")) != "positive":
                continue
            bdef = self.data.buffs.get(b.buff_id)
            if not bdef:
                continue
            base_row = self.data.buff_bases.get(
                str((bdef.get("buff_base_ids") or [None])[0]))
            bufmod.apply_buff(incoming, bdef, base_row,
                              stacks=int(getattr(b, "stacks", 1) or 1),
                              source_uid=old.instance_id)
            copied += 1
        if copied:
            self.log({"kind": "inherit_buffs_on_switch", "side": side_id,
                      "from": old.instance_id, "to": incoming.instance_id,
                      "count": copied,
                      "evidence": "E0 击鼓传花 7160270"})

    def _process_returns(self) -> None:
        """返场（DESC_NOTE_CONF 1024，E0）：精灵离场，并立即入场。

        触发标记 = BUFFBASE order 48 param[0]=5（如安可 20171660 → 20480098、
        远程访问 7110370 → 20480096、检测工具返场 20480140）。
        「本回合入场的精灵免疫此效果」→ entered_turn == 当前回合时立即消耗标记不执行。
        """
        from . import buff_orders as _bo48
        st = self.state
        for sid in list(st.side_ids()):
            side = st.sides[sid]
            cur = side.active
            if cur is None or not cur.is_alive():
                continue
            if not _bo48.order48_return(self.data, cur):
                continue
            _bo48.consume_order48(self.data, cur, _bo48.TRANSE_RETURN)
            entered = cur.ability_state.get("entered_turn")
            if entered is not None and int(entered) == int(st.turn):
                self.log({"kind": "return_immune", "side": sid,
                          "target": cur.instance_id,
                          "reason": "entered_this_turn",
                          "evidence": "E0 DESC_NOTE 1024「本回合入场的精灵免疫此效果」"})
                continue
            if int(getattr(cur, "charge_stack", 0) or 0) > 0:
                self.log({"kind": "return_immune_charging", "side": sid,
                          "target": cur.instance_id,
                          "charge_stack": cur.charge_stack,
                          "evidence": "E0 蓄力期间免疫离场效果"})
                continue
            # 离场：仅结算离场者自身的离场时点（order73 离场 / self_on_exit）
            leave = self.data.leave or {}
            fid = self._fid(self.data, cur) or ""
            eff = ((leave.get("on_exit_hooks") or {}).get("self_on_exit")
                   or {}).get(fid) or {}
            if eff.get("self_energy"):
                gained = cur.gain_energy(int(eff["self_energy"]))
                self.log({"kind": "energy_gained", "target": cur.instance_id,
                          "amount": gained, "source": "return_exit_hook",
                          "feature": eff.get("name")})
            self._apply_event_triggers(cur, 0, side_id=sid)
            cur.reset_stages()
            cur.charge_stack = 0
            cur.charging_move = None
            cur.charge_hit_power = None
            # 立即入场：重跑入场钩子（on_enter 同时刷新 entered_turn）
            self.features.on_enter(sid)
            refresh160 = getattr(self, "_refresh_order160_buffs", None)
            if callable(refresh160):
                refresh160()
            markmod.switch_in_marks(
                self.data, cur, st.sides[st.opponent_of(sid)].active,
                lambda e, _s=sid: self.log({**e, "side": _s}))
            self.log({"kind": "return_event", "side": sid,
                      "target": cur.instance_id,
                      "evidence": "E0 DESC_NOTE 1024 返场：离场并立即入场"})

    def _fire_exit_hooks(self, side_id: str, exiting, incoming) -> None:
        """离场 hook（desc_id=3009，leave.yaml E0 锚定）。"""
        leave = self.data.leave or {}
        hooks = leave.get("on_exit_hooks") or {}
        opp_active = self.state.sides[self.state.opponent_of(side_id)].active

        def fid_of(c):
            return self._fid(self.data, c) or ""

        for fid_, eff in (hooks.get("self_on_exit") or {}).items():
            if fid_of(exiting) == fid_ and eff.get("self_energy"):
                gained = exiting.gain_energy(int(eff["self_energy"]))
                self.log({"kind": "energy_gained", "target": exiting.instance_id,
                          "amount": gained, "source": "exit_hook",
                          "feature": eff.get("name")})
        for fid_, eff in (hooks.get("enemy_on_exit") or {}).items():
            if fid_of(opp_active) == fid_:
                if eff.get("incoming_poison_stacks"):
                    incoming.apply_status("poison", int(eff["incoming_poison_stacks"]))
                    self.log({"kind": "status_applied", "target": incoming.instance_id,
                              "status": "poison", "stacks": eff["incoming_poison_stacks"],
                              "feature": eff.get("name"), "evidence": "E0 desc"})
                if eff.get("incoming_energy_loss"):
                    lost = incoming.lose_energy(int(eff["incoming_energy_loss"]))
                    self.log({"kind": "energy_lost", "target": incoming.instance_id,
                              "amount": lost, "feature": eff.get("name")})
                if eff.get("self_cost_down"):
                    opp_active.ability_state["exit_cost_down"] = (
                        opp_active.ability_state.get("exit_cost_down", 0)
                        + int(eff["self_cost_down"]))
                    self.log({"kind": "exit_hook_cost_down", "side":
                              self.state.opponent_of(side_id),
                              "amount": eff["self_cost_down"],
                              "feature": eff.get("name")})
                if eff.get("self_power_flat"):
                    # 威力层尚未接入自定义平加；如实记录待接
                    opp_active.ability_state.setdefault("pending_power_flat", []).append(
                        int(eff["self_power_flat"]))
                    self.log({"kind": "exit_hook_recorded", "feature": eff.get("name"),
                              "note": "威力+20 待接入威力层（E0 数值已存）"})
        for fid_, eff in (hooks.get("incoming_from_self_exit") or {}).items():
            if fid_of(exiting) == fid_:
                if eff.get("incoming_heal_pct"):
                    healed = incoming.heal(int(incoming.max_hp * eff["incoming_heal_pct"]))
                    self.log({"kind": "heal", "target": incoming.instance_id,
                              "amount": healed, "feature": eff.get("name")})
                if eff.get("incoming_dual_def"):
                    incoming.add_stage("defense", eff["incoming_dual_def"])
                    incoming.add_stage("spdef", eff["incoming_dual_def"])
                    self.log({"kind": "stat_changed", "target": incoming.instance_id,
                              "stat": "dual_def", "delta": eff["incoming_dual_def"],
                              "feature": eff.get("name")})
                if eff.get("incoming_dual_atk"):
                    incoming.add_stage("atk", eff["incoming_dual_atk"])
                    incoming.add_stage("spatk", eff["incoming_dual_atk"])
                    self.log({"kind": "stat_changed", "target": incoming.instance_id,
                              "stat": "dual_atk", "delta": eff["incoming_dual_atk"],
                              "feature": eff.get("name")})
                for flag in ("incoming_immune_parasite", "incoming_immune_freeze",
                             "incoming_immune_burn"):
                    if eff.get(flag):
                        incoming.ability_state[flag[len("incoming_"):]] = True
                        self.log({"kind": "exit_hook_immune", "target": incoming.instance_id,
                                  "flag": flag[len("incoming_"):],
                                  "feature": eff.get("name")})
        # order 73：离场时点 payload（快充/感电/电容循环/重启，E0 desc）
        self._apply_event_triggers(exiting, 0)

