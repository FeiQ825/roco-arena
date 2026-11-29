"""状态/天气结算：BattleEngine 的 StatusMixin。

从 turn.py 拆出：天气回合末、状态同步/伤害/冻结斩杀线。
"""

from __future__ import annotations

from .state import CombatantState


class StatusMixin:
    def _element_matches(self, elements, en: str) -> bool:
        """英文系别码匹配精灵的系别（CombatantState.elements 存中文，如 ["冰"]）。"""
        if en in elements:
            return True
        zh = next((z for z, e in self.data.type_chart.zh2en.items() if e == en), None)
        return bool(zh and zh in elements)

    def _status_immune(self, cur: CombatantState, status: str) -> bool:
        """官方 desc 系别免疫（中毒/灼烧/寄生/冻结，statuses.yaml.immunity_elements）。"""
        elems = (self.data.status(status) or {}).get("immunity_elements") or []
        return any(self._element_matches(cur.elements, en) for en in elems)

    def _weather_end_turn(self) -> None:
        st = self.state
        w = st.field.weather
        wdef = self.data.weather(w)
        if not wdef:
            return
        for mod in wdef.get("end_turn") or []:
            if mod.get("target") == "both":
                status = mod.get("apply_status")
                immune = mod.get("immune_element")
                stacks = int(mod.get("stacks", 1))
                for sid in st.side_ids():
                    cur = st.sides[sid].active
                    if not cur.is_alive():
                        continue
                    if immune and self._element_matches(cur.elements, immune):
                        continue
                    cur.apply_status(status, stacks)
                    self.log({"kind": "status_applied", "side": sid,
                              "status": status, "stacks": cur.statuses.get(status, 0),
                              "source": "weather"})

    def _status_buff_ids(self, data, cur: CombatantState) -> set[str]:
        """当前在场精灵身上的状态 → 对应的官方 buff id（order 75 限定用）。"""
        out: set[str] = set()
        for status in (cur.statuses or {}):
            entry = data.status(status) or {}
            official = entry.get("official") or {}
            raw = str(official.get("buff_id") or "")
            for part in raw.replace("/", " ").split():
                digits = "".join(ch for ch in part if ch.isdigit())
                if len(digits) >= 7:
                    out.add(digits)
            base = str(official.get("buffbase_id") or "")
            if base:
                out.add(base)
        return out

    def _turn_end_times(self, amp: dict, buff_ids: set[str] | None) -> int:
        """order 75：回合末结算次数（0=不触发，1=正常，2=额外一次）。"""
        if amp.get("suppress"):
            return 0
        only = amp.get("only") or set()
        if only:
            # 限定族（复方汤剂）：只放大匹配 buff 的那一项；buff_ids=None 表示印记类，不放大
            if not buff_ids or not (buff_ids & only):
                return 1
        return 1 + int(amp.get("extra") or 0)

    def _heal_after_enemy_status(self, side_id: str, status: str, amount: int) -> None:
        """order 154：敌方受到指定状态伤害时，自己回复等量生命（仁心/耐活王，E0 desc）。"""
        if amount <= 0:
            return
        from . import buff_orders as _bo154
        enemy_side = self.state.opponent_of(side_id)
        watcher = self.state.sides[enemy_side].active
        watched = _bo154.heal_on_enemy_status_buffs(self.data, watcher)
        if not watched:
            return
        buff_map = {"poison": {"20070010", "20070011", "20070012"},
                    "burn": {"20070020", "20070021"}}
        if not (watched & buff_map.get(status, set())):
            return
        healed = watcher.heal(amount)
        self.log({"kind": "heal_on_enemy_status", "side": enemy_side,
                  "instance_id": watcher.instance_id, "status": status,
                  "amount": healed, "evidence": "E0 order 154"})

    def _status_tick_fraction(self, status: str, default: float) -> float:
        """状态每层每回合扣血比例：优先官方 BUFFBASE 参数，statuses.yaml 仅兜底。

        官方结构：
          中毒/灼烧 = BFT_DAM(order7)，params[2][0] 为万分比（300/200）
          寄生     = BFT_ABSORB(order5)，params[1][0] 为万分比（200）
        """
        buff_id = ((self.data.status(status).get("official") or {}).get("buff_id"))
        bdef = self.data.buffs.get(str(buff_id)) if buff_id else None
        for base_id in (bdef or {}).get("buff_base_ids") or []:
            base = self.data.buff_bases.get(str(base_id)) or {}
            groups = [(bp.get("params") or []) for bp in base.get("buffbase_param") or []]
            order = int(base.get("buffbase_order") or 0)
            idx = 2 if order == 7 else (1 if order == 5 else None)
            if idx is not None and len(groups) > idx and groups[idx]:
                try:
                    bp = int(groups[idx][0] or 0)
                except (TypeError, ValueError):
                    bp = 0
                if bp > 0:
                    return bp / 10000.0
        return default

    def _status_tick(self, side_id: str, cur: CombatantState) -> None:
        data = self.data
        # 中毒
        stacks = cur.statuses.get("poison", 0)
        if stacks > 0:
            frac = self._status_tick_fraction("poison", 0.03)
            dmg = int(cur.max_hp * frac * stacks)
            actual = cur.take_damage(dmg)
            self.log({"kind": "status_ticked", "side": side_id, "status": "poison",
                      "amount": actual, "dam_type": 0, "restraint_type": 0,
                      "evidence": "抓包 damage.dam_type=0（状态伤害无系别）"})
            self._heal_after_enemy_status(side_id, "poison", actual)
        # 灼烧
        stacks = cur.statuses.get("burn", 0)
        if stacks > 0:
            frac = self._status_tick_fraction("burn", 0.02)
            dmg = int(cur.max_hp * frac * stacks)
            actual = cur.take_damage(dmg)
            decay = max(1, stacks // 2)
            lost = max(0, stacks - decay)
            cur.statuses["burn"] = decay
            self.log({"kind": "status_ticked", "side": side_id, "status": "burn",
                      "amount": actual, "decayed_to": decay,
                      "dam_type": 0, "restraint_type": 0,
                      "evidence": "抓包 damage.dam_type=0（状态伤害无系别）"})
            self._heal_after_enemy_status(side_id, "burn", actual)
            # order 111：对手改写灼烧衰减（煤渣草=增长 / 焰色反应=转中毒）
            from . import buff_orders as _bo111
            watcher = self.state.sides[self.state.opponent_of(side_id)].active
            rule111 = _bo111.burn_decay_rule(self.data, watcher)
            if rule111 and lost > 0:
                if rule111["mode"] == _bo111.BURN_GROW:
                    cur.statuses["burn"] = stacks + lost
                    self.log({"kind": "burn_decay_overridden", "side": side_id,
                              "mode": "grow", "stacks": cur.statuses["burn"],
                              "evidence": "E0 order 111"})
                elif rule111["convert_to"] == "20070010":
                    if self._status_immune(cur, "poison"):
                        self.log({"kind": "buff_immune_element", "side": side_id,
                                  "status": "poison", "stacks": lost,
                                  "evidence": "E0 BUFF_CONF desc 毒系免疫"})
                    else:
                        cur.apply_status("poison", lost)
                    self.log({"kind": "burn_decay_overridden", "side": side_id,
                              "mode": "to_poison", "stacks": lost,
                              "evidence": "E0 order 111"})
        # 寄生
        stacks = cur.statuses.get("leech", 0)
        if stacks > 0:
            frac = self._status_tick_fraction("leech", 0.02)
            dmg = int(cur.max_hp * frac * stacks)
            actual = cur.take_damage(dmg)
            self.log({"kind": "status_ticked", "side": side_id, "status": "leech",
                      "amount": actual, "dam_type": 0, "restraint_type": 0,
                      "evidence": "抓包 damage.dam_type=0（状态伤害无系别）"})
            # 官方 desc（E0）：「并恢复敌方等量生命值」——来源在 buff 的 source_uid 上
            if actual > 0 and not getattr(cur, "ability_state", {}).get("immune_parasite"):
                src = next((b.source_uid for b in cur.active_buffs
                            if b.buff_id == "20050010" and b.source_uid), None)
                if src:
                    for sid2 in self.state.side_ids():
                        for c2 in self.state.sides[sid2].team:
                            if c2.instance_id == src and c2.is_alive():
                                healed = c2.heal(actual)
                                if healed:
                                    self.log({"kind": "leech_heal", "side": sid2,
                                              "target": src, "amount": healed,
                                              "evidence": "E0 寄生 desc"})
                                break
        # 引电（官方 BUFF_CONF 20011586：累计2层后，受到25%最大生命值的电系伤害）
        stacks = cur.statuses.get("charge", 0)
        spec = data.status("charge").get("trigger") or {}
        need = max(1, int(spec.get("stacks", 2) or 2))
        if stacks >= need:
            frac = float(spec.get("damage_fraction_max_hp", 0.25) or 0.25)
            dmg = int(cur.max_hp * frac)
            actual = cur.take_damage(dmg)
            consume = max(1, int(spec.get("consume_stacks", need) or need))
            cur.statuses["charge"] = max(0, stacks - consume)
            self.log({"kind": "status_ticked", "side": side_id, "status": "charge",
                      "amount": actual, "consumed": consume,
                      "dam_type": 0, "restraint_type": 0})
        # 冻结：不是回合末扣血，而是斩杀线（官方 desc E0 + 抓包 E2）
        self._check_freeze_execution(side_id)
        # 眩晕：回合内已由 legal_actions/执行阶段处理

    # ---------------- 冻结斩杀线（官方定案：desc E0 + 抓包 E2） ----------------
    def _freeze_kill_line(self, c: CombatantState) -> int:
        """kill_at_hp = min(max_hp, floor(max_hp × 每层万分比 × 层数 / 10000))。

        官方 desc（BUFF_CONF 20580010，E0）：
          "冻结5%生命，若当前生命低于冻结比例，则力竭。（冰系精灵免疫此效果）"
        BUFFBASE 2058001 buffbase_param=[[1],[500],[0],[50]]：
          [1]=500 → 5.00% 最大生命/层（万分比）；[2]=0 → 无系别（实测 dam_type=0）
        抓包实测（E2，max_hp=486 的精灵，协议 instant_kill_change/result）四点全中：
          5 层→121（486×25%=121.5 向下取整）｜10 层→243｜15 层→364.5→364｜25 层→封顶 100%=486
        """
        stacks = c.statuses.get("freeze", 0)
        if stacks <= 0 or c.max_hp <= 0:
            return 0
        spec = (self.data.status("freeze") or {}).get("kill_line") or {}
        per_stack = int(spec.get("per_stack_permyriad", 500))
        cap = int(spec.get("cap_permyriad", 10000))
        ratio = min(cap, per_stack * stacks)
        return min(c.max_hp, c.max_hp * ratio // 10000)

    def _check_freeze_execution(self, side_id: str) -> bool:
        """当前生命 ≤ 斩杀线 → 力竭：伤害=当前生命，随后移除冻结。

        抓包证据（E2，perform 序列）：冻结 25 层 → instant_kill 486（=max_hp 封顶）
        → BPT_BUFF_TRIGGER{frozen_death:true} → BPT_DAMAGE{source_id:20580010,
        dam_type:0, restraint_type:0, damage_result:486, hp_result:0} → BPT_DEATH → BCT_REMOVE。
        """
        c = self.state.sides[side_id].active
        line = self._freeze_kill_line(c)
        c.kill_at_hp = line
        if line <= 0 or not c.is_alive() or c.hp > line:
            return False
        dmg = c.hp
        actual = c.take_damage(dmg)
        c.statuses["freeze"] = 0
        c.kill_at_hp = 0
        self.log({"kind": "frozen_death", "side": side_id, "target": c.instance_id,
                  "source_id": "20580010", "kill_at_hp": line, "damage": actual,
                  "dam_type": 0, "restraint_type": 0,
                  "evidence": "E2 抓包 20580010/486 力竭"})
        return True
