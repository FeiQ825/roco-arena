"""玩家魔法（PLAYER_MAGIC_CONF）运行时：BattleEngine 的 MagicMixin。

从 turn.py 拆出，保持方法名不变；由 BattleEngine 继承。
"""

from __future__ import annotations

from .state import Action


class MagicMixin:
    def _magic_allowed(self, magic_id: str | None) -> bool:
        """玩家魔法准入：PVP 配置 > 官方 is_release 默认。"""
        if not magic_id:
            return False
        if self.pvp_config is not None:
            return self.pvp_config.magic_allowed(self.data, magic_id)
        from . import player_magic as pm
        return pm.is_selectable(self.data, magic_id)

    def _execute_magic(self, side_id: str, enemy_side_id: str, action) -> str | None:
        """玩家魔法（PLAYER_MAGIC_CONF → 7010xxx，每场限次）。

        玩家可用（BAG_ITEM_CONF.is_release）：
        - 光合治愈 7010010"立即回复15%生命，每回合结束回复15%，持续3回合"
        - 愿力强化 7010020"技能栏首个技能替换为愿力冲击"
        - 进化之力 7010070"对首领血脉精灵，本场战斗进化"
        闪焰/节流/遁逃/噩梦/唤名/召唤亚瑟是未发布或剧情数据，玩家不可用；
        这里统一拒绝，避免旧队伍/脚本绕过建队校验。
        """
        from .effects import EffectContext
        from . import player_magic as _pm
        side = self.state.sides[side_id]
        user = side.active
        magic_id = side.magic_skill or user.magic_skill
        if not (self.state.allow_npc_magic or self._magic_allowed(magic_id)):
            self.log({"kind": "magic_not_selectable", "side": side_id,
                      "magic": magic_id,
                      "evidence": "PVP 配置 / BAG_ITEM_CONF.is_release 玩家魔法池"})
            return None
        if side.magic_cooldown > 0:
            self.log({"kind": "magic_on_cooldown", "side": side_id,
                      "magic": magic_id, "cooldown": side.magic_cooldown})
            return None
        tgt_idx = action.magic_target if action.magic_target is not None else side.active_index
        if tgt_idx >= len(side.team) or not side.team[tgt_idx].is_alive():
            tgt_idx = side.active_index
        target = side.team[tgt_idx]
        mv = self.data.moves.get(str(magic_id)) if magic_id else None
        if mv is None:
            self.log({"kind": "magic_invalid", "side": side_id, "magic": magic_id})
            return None
        # 官方目标限制（desc E0）：非法目标不消耗次数
        if not _pm.target_ok(self.data, mv.skill_id, target):
            self.log({"kind": "magic_target_invalid", "side": side_id,
                      "magic_id": mv.skill_id, "name_zh": mv.name_zh,
                      "target": target.instance_id,
                      "target_blood": target.blood_id,
                      "requirement": _pm.requirement_text(self.data, mv.skill_id),
                      "evidence": "E0 SKILL_CONF desc 目标限制"})
            return None
        if side.magic_skill:
            if side.magic_uses <= 0:
                self.log({"kind": "magic_no_uses", "side": side_id,
                          "magic": magic_id})
                return None
            side.magic_uses -= 1
            uses_left = side.magic_uses
        else:
            user.magic_uses -= 1
            uses_left = user.magic_uses
        # 官方冷却：愿力强化 desc「冷却3回合」/ PLAYER_MAGIC_CONF.round=3
        cd = _pm.cooldown_of(self.data, mv.skill_id)
        if self.pvp_config is not None and mv.skill_id == "7010020":
            cd = int(self.pvp_config.get("magic.wish_cooldown", cd))
        side.magic_cooldown = cd
        self.log({"kind": "magic_used", "side": side_id, "magic_id": mv.skill_id,
                  "name_zh": mv.name_zh, "target": target.instance_id,
                  "uses_left": uses_left,
                  "cooldown": side.magic_cooldown})
        # 愿力强化 7010020：「技能栏首个技能替换为愿力冲击」（E0 desc）
        # 替换目标 = 该精灵血脉对应的 PET_BLOOD_CONF.blood_skill[0]（E0 一一对应）
        if mv.skill_id == "7010020":
            self._apply_wish_power(target)
        ctx = EffectContext(
            # 玩家魔法全部是「对我方精灵使用」（target_type 10/2），效果目标
            # 必须是被选中的我方精灵，不是敌方。旧实现 target=enemy 会让
            # 进化之力进化对手、遁逃术把对手赶下场。
            user=target, target=target, move=mv, slot=None,
            field=self.state.field, data=self.data, rng=self.rng,
            log=lambda e, _s=side_id: self.log({**e, "side": _s}),
            state=self.state, user_side=side_id,
        )
        # 魔法技能的 effect 引用按"立即"执行（cast_moment=10 在魔法语境=施放时）
        self.effect_resolver.resolve(ctx, list(mv.effects), moment=None)
        self._turn_meta[side_id] = {"category": None, "attack": False,
                                    "counter": False, "magic": mv.skill_id}
        return self._after_action_faint(side_id, enemy_side_id)

    def _is_swift(self, actor: CombatantState, move, slot_no: int | None = None) -> bool:
        """官方迅捷标记：skill_result 里带 1051xxx 关键字族（翼击/龙卷风/风墙…）。

        order 77 的授予（翼轴/快锤/贪心算法/暴食）在此之上叠加，见 swift_granted。
        """
        from . import buff_orders as _bo
        if any(str(r.get("effect_id", "")).startswith("1051") for r in (move.effects or [])):
            return True
        return _bo.order77_grants_swift(self.data, actor, move, slot_no)

    def _swift_on_switch(self, side_id: str) -> None:
        """主动换人入场：自动使用第一个「能量够 + 带迅捷」的技能（E0 官方原文）。

        选招顺序 = 技能栏位次；不额外支付—按正常技能能耗结算。
        找不到合法迅捷技能则什么都不做（换人仍然结束本回合）。
        """
        st = self.state
        side = st.sides[side_id]
        cur = side.active
        if cur is None or not cur.is_alive():
            return
        enemy_side = st.opponent_of(side_id)
        if not st.sides[enemy_side].active.is_alive():
            return
        for slot in sorted(cur.move_slots, key=lambda s: s.slot_index):
            mv = slot.move
            if not self._is_swift(cur, mv, slot.slot_index):
                continue
            if cur.energy < self._energy_cost(cur, mv, slot):
                continue
            if cur.cooldowns.get(slot.slot_index, 0) > 0:
                continue
            self.log({"kind": "swift_trigger", "side": side_id,
                      "instance_id": cur.instance_id, "slot": slot.slot_index,
                      "skill_id": mv.skill_id, "name_zh": mv.name_zh,
                      "evidence": "E0 desc 迅捷 + 目标.md §3.5"})
            self._execute_action(side_id, Action("move", move_slot=slot.slot_index),
                                 enemy_side, Action("wait"), is_first=True)
            return

    def _apply_wish_power(self, target) -> None:
        """愿力强化 7010020：把技能栏首个技能换成该精灵血脉的愿力冲击。

        官方数据（E0）：`PET_BLOOD_CONF.blood_skill[0]` 逐血脉一条，
        普通=7700001 / 草=7700002 / 火=7700003 … 幻=7700019（7700006 保留位）。
        血脉是玩家侧配置（PETBASE 无该字段），未配置时按普通血脉处理。
        """
        blood = str(target.blood_id or 1)
        line = (self.data.blood_lines or {}).get(blood)
        skills = (line or {}).get("blood_skill") or []
        if not skills:
            self.log({"kind": "wish_power_unmapped", "target": target.instance_id,
                      "blood_id": blood,
                      "note": "PET_BLOOD_CONF 无该血脉或没有 blood_skill"})
            return
        new_move = self.data.moves.get(str(skills[0]))
        if new_move is None or not target.move_slots:
            self.log({"kind": "wish_power_unmapped", "target": target.instance_id,
                      "blood_id": blood, "skill": str(skills[0]),
                      "note": "血脉技能不在 SKILL_CONF"})
            return
        slot = target.move_slots[0]
        old = slot.move
        if slot.original_move is None:
            slot.original_move = old
        slot.move = new_move
        self.log({"kind": "wish_power_applied", "target": target.instance_id,
                  "blood_id": blood, "blood_name": (line or {}).get("blood_name"),
                  "from": old.skill_id, "to": new_move.skill_id,
                  "name": new_move.name_zh,
                  "evidence": "E0 PET_BLOOD_CONF.blood_skill[0]"})

