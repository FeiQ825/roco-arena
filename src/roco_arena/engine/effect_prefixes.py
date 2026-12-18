"""官方 effect 的 eid 前缀族分支（1028/1029/1092/1034/1003/...）。

与 `effect_orders.py` 同构，只是分派键是 effect id 前 4 位（官方 id 段就是族标识），
不是 `effect_order`。顺序敏感：本模块在 order 前段 5 个分支之后、
`effect_orders` 的 order 后段之前执行（与原解释器一致）。

命中并消费 → `return True`；不命中 → `return False`。
"""

from __future__ import annotations

from . import buffs as bufmod
from .effects import _apply_weather_state, stat_attrs_of


def apply_prefix_effects(resolver, ctx, view, eff_def, ref: dict | None = None) -> bool:
    """按 effect id 前缀分派；返回 True 表示已消费。

    `eff_def` 是当前 EFFECT_CONF 行（兜底分支按 add_des 判能量族时需要）。
    `ref` 是触发本效果的 skill_result 引用行；引用链（1034 队伍历史 /
    1003 应对容器 / 1053 按层缩放）递归执行子效果时原样透传。
    """
    eid, order, etype = view.eid, view.order, view.etype
    groups, p0, params_flat = view.groups, view.p0, view.params_flat
    g = view.g

    if eid.startswith("1029"):
        ctx.field.weather = None
        ctx.field.weather_turns = 0
        ctx.field.weather_source = None
        ctx.field.order_rule = "normal"
        ctx.log({"kind": "weather_reset", "effect_id": eid,
                 "evidence": "E0 7990050 重置天气 desc"})
        return True

    # ---- 1028xxx 天气设置族（[[code],[0],[duration]]，desc E0 落雨/沙涌/冬至）----
    if eid.startswith("1028"):
        wc = (getattr(ctx.data, "weather_codes", None) or {})
        code = int(g(0, 0, 0) or 0)
        dur = int(g(2, 0, 8) or 8)
        info = (wc.get("codes") or {}).get(code)
        if info:
            _apply_weather_state(ctx.field, ctx.data, info["id"], dur,
                                 ctx.move.skill_id)
            ctx.log({"kind": "weather_set", "weather": info["id"],
                     "name_zh": info.get("name_zh"), "remaining_turns": dur,
                     "effect_id": eid, "evidence": "E0 desc 改天气"})
            return True

    # ---- 1092xxx 天气延长族（[[op=4],[turns]]，汇流 desc "延长4回合"）----
    if eid.startswith("1092"):
        op = int(g(0, 0, 0) or 0)
        turns = int(g(1, 0, 0) or 0)
        if op == 4 and ctx.field.weather and turns:
            ctx.field.weather_turns += turns
            ctx.log({"kind": "weather_extended", "weather": ctx.field.weather,
                     "added": turns, "remaining_turns": ctx.field.weather_turns,
                     "effect_id": eid, "evidence": "E0 desc 天气回合数延长"})
        else:
            ctx.log({"kind": "weather_extend_noop", "effect_id": eid,
                     "op": op, "turns": turns,
                     "weather": ctx.field.weather})
        return True

    # ---- 1034xxx 队伍行动历史族（"每有一个精灵使用过X类技能"）----
    # 结构：[0],[sub],[cat],[per_unit],[buff/effect ids],[scope],...
    #   sub=3 → 魔攻技能（聚魔 E0）；cat=2 → 状态类（状态接力 E0）；
    #   cat=3 → 防御类（鳞脊 E0）；scope 299901=己方 / 299904=对手
    if eid.startswith("1034") and len(groups) >= 5:
        sub = int(g(1, 0, 0) or 0)
        cat = int(g(2, 0, 0) or 0)
        per = int(g(3, 0, 1) or 1)
        payload = [str(x) for x in groups[4]]
        scope = int(g(5, 0, 299901) or 299901)
        kind = ("magic" if sub == 3 else
                "status" if cat == 2 else
                "defense" if cat == 3 else None)
        state = getattr(ctx, "state", None)
        if kind and state is not None and ctx.user_side is not None:
            side = state.sides[ctx.user_side]
            n = sum(1 for m in side.team if kind in m.used_skill_kinds)
            if n > 0:
                total = n * per
                foe = (state.sides[state.opponent_of(ctx.user_side)].active
                       if scope == 299904 else ctx.user)
                for pid in dict.fromkeys(payload):
                    bdef = ctx.data.buffs.get(pid)
                    if bdef:
                        base = ctx.data.buff_bases.get(
                            str((bdef.get("buff_base_ids") or [None])[0]))
                        bufmod.apply_buff(foe, bdef, base, stacks=total,
                                          source_uid=ctx.user.instance_id)
                    elif pid in ctx.data.effects:
                        resolver._apply_official_effect(
                            ctx, ctx.data.effects[pid], ref)
                ctx.log({"kind": "team_history_applied", "kind_of": kind,
                         "members": n, "total_stacks": total,
                         "target": foe.instance_id, "effect_id": eid,
                         "evidence": "E0 desc 每有一个我方精灵使用过X类技能"})
                return True
            ctx.log({"kind": "team_history_zero", "kind_of": kind,
                     "effect_id": eid})
            return True

    # ---- 1003xxx 应对分支容器（param[1..] 引用其他 effect id，递归执行）----
    # 应对！芳香诱引"连击数+2"→ 1004055（E0 结构：引用链）
    if eid.startswith("1003") and len(groups) >= 2:
        ref_ids = [str(x) for grp in groups[1:] for x in grp
                   if str(x) in ctx.data.effects]
        if ref_ids:
            for rid in ref_ids:
                resolver._apply_official_effect(ctx, ctx.data.effects[rid], ref)
            ctx.log({"kind": "effect_chain", "effect_id": eid,
                     "chain": ref_ids, "evidence": "E2 引用链结构"})
            return True

    # ---- 1039002 愿力强化标记（实际替换由 turn._apply_wish_power 完成）----
    if eid == "1039002":
        ctx.log({"kind": "wish_power_marker", "target": ctx.user.instance_id,
                 "effect_id": eid,
                 "evidence": "E0 7010020 愿力强化 desc"})
        return True

    # ---- 1038xxx 血脉强化族（param[1]=buff/effect 引用, param[3]=持续回合）----
    # 官方链（E0）：光合治愈 1038008 → [1005015(ET_RECOVER 15%), 20173890(回合末15%)]
    #             噩梦纠缠 1038018 → [20560120(order56 技能替换), 20010700(全属性+10%)]
    # 引用既可能是 BUFF_CONF，也可能是 EFFECT_CONF；两者都要执行。
    if eid.startswith("1038"):
        ref_ids = [str(x) for x in (groups[1] if len(groups) > 1 else [])]
        dur = int(g(3, 0, 0) or 0)
        applied: list[str] = []
        effects: list[str] = []
        for rid in ref_ids:
            bdef = ctx.data.buffs.get(rid)
            if bdef:
                before = next((x.stacks for x in ctx.user.active_buffs
                               if x.buff_id == rid), 0)
                base = ctx.data.buff_bases.get(
                    str((bdef.get("buff_base_ids") or [None])[0]))
                inst = bufmod.apply_buff(ctx.user, bdef, base, stacks=1,
                                         source_uid=ctx.user.instance_id)
                if not inst:
                    continue
                if dur:
                    inst.remaining_turns = dur
                applied.append(rid)
                if before == 0:
                    # order1 属性族：apply_buff 只挂实例，等级/平加换算在这里补
                    from .effects import apply_stat_attrs
                    attrs_1038 = stat_attrs_of(ctx.data, bdef)
                    apply_stat_attrs(ctx.user, attrs_1038)
                    for attr in attrs_1038:
                        delta = (attr.get("flat_value")
                                 if attr.get("flat_value")
                                 else (int(attr.get("repeat") or 1)
                                       * int(attr.get("per_level_bp") or 0)
                                       / 10000.0 * int(attr.get("sign", 1))))
                        ctx.log({"kind": "stat_changed",
                                 "target": ctx.user.instance_id,
                                 "stat": attr["stat"], "delta": round(float(delta), 6),
                                 "attr_code": attr.get("attr_code"),
                                 "buff_id": rid, "effect_id": eid,
                                 "evidence": "E0 order1 血脉强化"})
                    # order56 随机技能替换（噩梦纠缠 2056012 [2],[7],[4],[1]）
                    from . import buff_orders as _bo56
                    for _base in bdef.get("buff_base_ids") or []:
                        _brow = ctx.data.buff_bases.get(str(_base)) or {}
                        if _brow.get("buffbase_order") != _bo56.ORDER_SKILL_RANDOM:
                            continue
                        changes = _bo56.order56_randomize_skills(
                            ctx.data, ctx.user, _brow, ctx.rng)
                        if changes:
                            ctx.log({"kind": "skills_randomized",
                                     "target": ctx.user.instance_id,
                                     "buff_id": rid, "effect_id": eid,
                                     "changes": changes,
                                     "evidence": "E0 order56 同系别同类型随机"})
                continue
            eff = ctx.data.effects.get(rid)
            if eff:
                resolver._apply_official_effect(ctx, eff, {"effect_id": rid})
                effects.append(rid)
        if applied or effects:
            ctx.log({"kind": "buff_applied", "target": ctx.user.instance_id,
                     "buffs": list(dict.fromkeys(applied)),
                     "effects": list(dict.fromkeys(effects)), "turns": dur,
                     "effect_id": eid, "evidence": "E0 desc 血脉强化"})
            return True

    # ---- 1051xxx 关键字标记族（param[2]=标记码；翼击 desc"迅捷"=1005）----
    if eid.startswith("1051"):
        flag = int(g(2, 0, 0) or 0)
        if flag == 1:
            ctx.user.ability_state["swift"] = True
            ctx.log({"kind": "swift_granted", "target": ctx.user.instance_id,
                     "effect_id": eid, "evidence": "E0 desc 迅捷"})
        else:
            ctx.log({"kind": "effect_unresolved", "effect_id": eid,
                     "type": etype, "param0": p0, "prefix": eid[:4],
                     "params": params_flat[:8], "partial": True,
                     "note": f"1051 flag={flag} 未锚定"})
        return True

    # ---- 1053xxx 源 buff 层数 → 目标 buff 族（E0 以毒攻毒/腐化/食腐）----
    # 结构：[源 buff_ids], [目标 buff/effect ids × 每次层数], [scope]
    # 源层数在敌方身上计数（"敌方每有1层X"），目标按 type：
    #   1/3 → 自己（以毒攻毒"自己获得魔攻+30%"）；2 → 敌方（霜天"敌方获得能耗+1"）
    # scope 语义未完全统一（299901/3/1/0 混用），标 E3：按 type 路由，
    # 个别与 desc 不符的（腐化 t=1 但 desc 目标=敌方）记 route_mismatch 供后续锚定。
    if eid.startswith("1053") and len(groups) >= 3:
        src_ids = [str(x) for x in groups[0]]
        dst_ids = [str(x) for x in groups[1]]
        scope = int(g(2, 0, 0) or 0)
        src_stacks = sum(b.stacks for b in ctx.target.active_buffs
                         if b.buff_id in src_ids)
        if src_stacks <= 0:
            ctx.log({"kind": "source_stack_zero", "effect_id": eid,
                     "src_ids": src_ids[:4]})
            return True
        if ctx.payload_target is not None:
            # order23 显式 payload 目标优先（月牙雪糕 200205：敌方冻结→敌方星陨）
            dst_target = ctx.payload_target
        else:
            # 第三组为官方目标/范围码：0 / 299901 = 自己；1/2/3 = 敌方
            # （霜天 1053003 g2=1、腐化 1053020 g2=3、焚毁 1053031 g2=0）
            scope_code = int(g(2, 0, 0) or 0)
            dst_target = (ctx.target if scope_code in (1, 2, 3)
                          else ctx.user)
        applied = 0
        for _ in range(src_stacks):
            for did in dst_ids:
                bdef = ctx.data.buffs.get(did)
                if bdef:
                    base = ctx.data.buff_bases.get(
                        str((bdef.get("buff_base_ids") or [None])[0]))
                    bufmod.apply_buff(dst_target, bdef, base, stacks=1,
                                      source_uid=ctx.user.instance_id)
                    applied += 1
                elif did in ctx.data.effects:
                    resolver._apply_official_effect(ctx, ctx.data.effects[did], ref)
                    applied += 1
        ctx.log({"kind": "stack_scaling_applied", "effect_id": eid,
                 "src_stacks": src_stacks, "dst_ids": list(dict.fromkeys(dst_ids)),
                 "applied_layers": applied, "scope": scope,
                 "target": dst_target.instance_id,
                 "evidence": "E0 desc 每有1层X"})
        return True   # 已处理，不能继续落到末尾记 effect_unresolved

    # ---- 1011xxx 吸血族（param[0]=万分比；蝙蝠100%/龙之利爪50%，E0 desc）----
    if eid.startswith("1011"):
        bp = int(g(0, 0, 0) or 0)
        if bp > 0 and ctx.damage_dealt > 0:
            healed = ctx.user.heal(int(ctx.damage_dealt * bp / 10000.0))
            ctx.log({"kind": "heal", "target": ctx.user.instance_id,
                     "amount": healed, "source": "effect_drain",
                     "fraction": bp / 10000.0, "effect_id": eid,
                     "evidence": "E0 desc 吸血"})
        return True

    # ---- 1018xxx 偷取能量族（param[0]=能量数；小偷小摸2/大捞一笔3，E0 desc）----
    if eid.startswith("1018"):
        n = int(g(0, 0, 0) or 0)
        if n > 0:
            lost = ctx.target.lose_energy(n)
            gained = ctx.user.gain_energy(lost)
            ctx.log({"kind": "energy_stolen", "from": ctx.target.instance_id,
                     "to": ctx.user.instance_id, "amount": lost,
                     "gained": gained, "effect_id": eid,
                     "evidence": "E0 desc 偷取能量"})
        return True

    # ---- 1004xxx op=1 极性驱散族（param[1]: 1=增益 / 2=减益，E0 大厨消毒法）----
    if eid.startswith("1004") and p0 == 1:
        polarity_want = str(g(1, 0, 0) or "")
        # 参数语义（E0 desc + 同族对照）：
        #   [2]=最多驱散「几种」增益（0/缺失=不限）
        #   [3]=最多驱散「几层」增益（0/缺失=不限）
        # 消毒法 1004052 [1],[1],[0],[5]「驱散5层增益」；
        # 飞羽   1004054 [1],[1],[1],[0]「驱散1种增益」；
        # 大厨/晒太阳 [1],[1],[99],[99]「驱散所有增益」。
        max_types = int(g(2, 0, 99) or 0)
        max_layers = int(g(3, 0, 99) or 0)
        if max_types <= 0:
            max_types = 999
        if max_layers <= 0:
            max_layers = 999
        target = ctx.target if etype == 2 else ctx.user
        # 官方 effect 参数 1/2 直接对位 BUFF_TYPE：1=增益 / 2=减益
        want_polarity = {"1": "positive", "2": "negative"}.get(polarity_want)
        if want_polarity:
            removed = 0
            types_left, layers_left = max_types, max_layers
            for b in list(target.active_buffs):
                if types_left <= 0 or layers_left <= 0:
                    break
                bdef = ctx.data.buffs.get(b.buff_id)
                if not bdef or str(bdef.get("polarity") or "") != want_polarity:
                    continue
                before = int(getattr(b, "stacks", 0) or 0)
                if before <= 0:
                    continue
                n = before if layers_left >= 999 else min(before, layers_left)
                b.stacks -= n
                removed += n
                if b.stacks <= 0:
                    bufmod.remove_buff(target, b.buff_id)
                types_left -= 1
                layers_left -= n
                ctx.log({"kind": "buff_dispelled", "target": target.instance_id,
                         "buff_id": b.buff_id, "stacks": n, "effect_id": eid,
                         "polarity": "增益" if want_polarity == "positive" else "减益",
                         "evidence": "E0 desc 驱散增益/减益"})
            if removed and target is ctx.user and want_polarity == "negative":
                # 换牙 200331：驱散自己的减益后，获得物攻永久+50%
                target.ability_state["dispelled_own_debuff"] = True
            if removed == 0:
                ctx.log({"kind": "dispel_noop", "effect_id": eid,
                         "target": target.instance_id,
                         "polarity": want_polarity})
        else:
            ctx.log({"kind": "effect_unresolved", "effect_id": eid,
                     "prefix": eid[:4], "params": params_flat[:6],
                     "partial": True, "note": "1004 op=1 极性未知"})
        return True

    # ---- 1031xxx 应对变体映射（param[0]=变体技能 id，元数据非效果）----
    if eid.startswith("1031") and str(g(0, 0, 0) or "") in ctx.data.moves:
        ctx.log({"kind": "counter_variant_map", "effect_id": eid,
                 "variant_id": str(g(0, 0, 0)),
                 "note": "应对变体映射元数据，效果由应对系统执行"})
        return True

    # ---- 1016xxx 随机池族（param[0]=次数，param[1..]=候选 buff 池）----
    # 虫群智慧"己方队伍获得2次随机奉献"、叠加态"随机16层属性增益"（E0）
    if eid.startswith("1016") and len(groups) >= 2:
        times = int(g(0, 0, 1) or 1)
        pool = [str(x) for grp in groups[1:] for x in grp if str(x) in ctx.data.buffs]
        if pool and times > 0:
            applied = []
            for _ in range(times):
                bid = ctx.rng.choice(pool) if ctx.rng is not None else pool[0]
                bdef = ctx.data.buffs.get(bid)
                base = ctx.data.buff_bases.get(
                    str((bdef.get("buff_base_ids") or [None])[0]))
                inst = bufmod.apply_buff(ctx.user, bdef, base, stacks=1,
                                         source_uid=ctx.user.instance_id)
                if inst:
                    applied.append(bid)
            if applied:
                ctx.log({"kind": "random_pool_applied",
                         "target": ctx.user.instance_id, "times": times,
                         "pool_size": len(pool), "effect_id": eid,
                         "applied_last": applied[-1],
                         "evidence": "E0 desc 随机x次"})
                return True

    # ---- 1032xxx 连击族：段数由回合执行层消费，此处仅确认已识别 ----
    if eid.startswith("1032"):
        ctx.log({"kind": "combo_declared", "effect_id": eid,
                 "segments": int(g(0, 0, 1) or 1),
                 "note": "连击段数在 _execute_action 消费"})
        return True

    # ---- 1019xxx 能量变动族（param[0] 正=获得 / 负=失去）----
    # 队伍技（带 order 81 标记，如富养化）由 1081 分支统一下发到场下：
    # 这里的自身回能要跳过，避免"自己+场下"双份
    if eid.startswith("1019") and p0 is not None:
        _has_bench_marker = any(
            int((ctx.data.effects.get(str(r.get("effect_id"))) or {})
                .get("effect_order") or 0) == 81
            for r in (getattr(ctx.move, "effects", []) or []))
        if _has_bench_marker:
            ctx.log({"kind": "energy_redirected_to_bench", "effect_id": eid,
                     "amount": int(p0),
                     "evidence": "E0 desc 为场下每个精灵回复能量"})
            return True
        amount = int(p0)
        if amount > 0:
            receiver = ctx.payload_target or ctx.user
            gained = receiver.gain_energy(amount)
            ctx.log({"kind": "energy_gained", "target": receiver.instance_id,
                     "amount": gained, "effect_id": eid,
                     "evidence": "E0 desc 回复能量"})
        elif amount < 0:
            # 1019xxx 负值是「敌方失去能量」；旧实现默认 receiver=user，
            # 导致恶作剧/魔镜/小型打劫/冥暗诅咒全部反扣自己。
            state = getattr(ctx, "state", None)
            if eid == "1019011":
                # 小型打劫「敌方队伍中所有精灵失去1能量」：同一技能里
                # 出现两次相同引用，按同一 ctx 去重，只结算一次全队。
                if getattr(ctx, "_team_energy_1019011", False):
                    return True
                setattr(ctx, "_team_energy_1019011", True)
                if state is not None and ctx.user_side is not None:
                    team = None
                    if ctx.payload_target is not None:
                        for sid in state.side_ids():
                            if ctx.payload_target in state.sides[sid].team:
                                team = state.sides[sid].team
                                break
                    if team is None:
                        team = state.sides[state.opponent_of(ctx.user_side)].team
                    total = 0
                    for pet in team:
                        if pet.is_alive():
                            lost = pet.lose_energy(-amount)
                            total += lost
                            ctx.log({"kind": "energy_lost",
                                     "target": pet.instance_id,
                                     "amount": lost, "effect_id": eid,
                                     "evidence": "E0 小型打劫 敌方全队失去能量"})
                    if total == 0:
                        ctx.log({"kind": "energy_lost_noop", "effect_id": eid,
                                 "amount": -amount})
                    return True
                receiver = ctx.payload_target or ctx.target
            elif eid == "1019018":
                # 幽1「双方失去8能量；应对防御：自身不失去能量」
                if getattr(ctx, "_done_energy_1019018", False):
                    return True
                setattr(ctx, "_done_energy_1019018", True)
                receivers = [ctx.target]
                if not getattr(ctx.move, "is_counter_variant", False):
                    receivers.insert(0, ctx.user)
                seen_ids: set[str] = set()
                for receiver in receivers:
                    if receiver is None:
                        continue
                    if receiver.instance_id in seen_ids:
                        continue
                    seen_ids.add(receiver.instance_id)
                    lost = receiver.lose_energy(-amount)
                    ctx.log({"kind": "energy_lost",
                             "target": receiver.instance_id,
                             "amount": lost, "effect_id": eid,
                             "evidence": "E0 幽1 双方失去能量"})
                return True
            else:
                receiver = ctx.payload_target or ctx.target or ctx.user
            if receiver is None:
                return True
            lost = receiver.lose_energy(-amount)
            ctx.log({"kind": "energy_lost", "target": receiver.instance_id,
                     "amount": lost, "effect_id": eid,
                     "evidence": "E0 desc 敌方失去能量"})
        return True

    # ---- 1005xxx 治疗族（param[1] 万分比）----
    if eid.startswith("1005"):
        bp = int(g(1, 0, 0) or 0)
        if bp > 0:
            healed = ctx.user.heal(int(ctx.user.max_hp * bp / 10000.0))
            ctx.log({"kind": "heal", "target": ctx.user.instance_id,
                     "amount": healed, "fraction_max_hp": bp / 10000.0,
                     "effect_id": eid, "evidence": "E0 desc 回复x%生命"})
            return True

    # ---- 1023xxx 队伍系别族（存在该系别 → 施加 param[4] buff）----
    if eid.startswith("1023"):
        elem_code = int(g(0, 0, 0) or 0)
        buff_ids = [str(x) for x in (groups[4] if len(groups) > 4 else [])]
        state = getattr(ctx, "state", None)
        if state is not None and ctx.user_side is not None and buff_ids:
            side = state.sides[ctx.user_side]
            present = [m for m in side.team if m.is_alive()
                       and elem_code in {ctx.data.element_zh2code.get(e)
                                         for e in m.elements}]
            if present:
                for bid in dict.fromkeys(buff_ids):
                    bdef = ctx.data.buffs.get(bid)
                    if not bdef:
                        continue
                    base = ctx.data.buff_bases.get(
                        str((bdef.get("buff_base_ids") or [None])[0]))
                    inst = bufmod.apply_buff(ctx.user, bdef, base, stacks=1,
                                             source_uid=ctx.user.instance_id)
                    if inst:
                        ctx.log({"kind": "buff_applied", "target": ctx.user.instance_id,
                                 "buff_id": bid, "name": bdef.get("name"),
                                 "stacks": inst.stacks, "effect_id": eid,
                                 "element_code": elem_code,
                                 "team_members": len(present),
                                 "evidence": "E0 desc 队伍中存在X系"})
                return True
        ctx.log({"kind": "team_element_absent", "effect_id": eid,
                 "element_code": elem_code, "partial": True})
        return True

    # ---- 1880xxx 施加 buff 族（param[0]=buff_id，param[2]=层数；E0 毒囊/炙热波动）----
    if eid.startswith("1880"):
        first = str(g(0, 0) or "")
        bdef = ctx.data.buffs.get(first)
        if bdef and not str(first).startswith("78800"):
            pass   # 下面是 788xxxx 引用形态，单独处理
        if bdef is None and first.startswith("788"):
            # 788xxxx = 间接 buff 引用（另一张表的 id 段），按未解处理
            ctx.log({"kind": "effect_unresolved", "effect_id": eid,
                     "type": etype, "param0": p0, "prefix": eid[:4],
                     "params": params_flat[:8], "partial": True,
                     "note": "788xxxx 间接引用段，待锚定"})
            return True
        if bdef:
            stacks = int(g(2, 0, 1) or 1)
            base = ctx.data.buff_bases.get(
                str((bdef.get("buff_base_ids") or [None])[0]))
            target = ctx.user if etype == 1 else ctx.target
            inst = bufmod.apply_buff(target, bdef, base, stacks=stacks,
                                     source_uid=ctx.user.instance_id)
            if inst:
                ctx.log({"kind": "buff_applied", "target": target.instance_id,
                         "buff_id": first, "name": bdef.get("name"),
                         "stacks": inst.stacks, "effect_id": eid,
                         "evidence": "E0 desc 赋予x层"})
                return True

    # ---- 1064xxx 携带技能系别计数族（param[0]=系别码；E0 溶解扩散/冻土/偏振）----
    # 结构：[系别码],[0],[0],[0],[payload buff 列表],[299901]
    # 携带该系别技能（count > 0）时把 groups[4] 的 payload 以 1 层挂给持有者：
    #   偏振 200074（1064012..30 → 20111160.. 20111340，order11 -40% 减伤）
    #   完全偏振 280010（1064031..49 → 20980010.. 20980180，order98 系别标记）
    # 旧实现只记 count，payload 永远不挂 → 200074 的 -40% 一直是空转。
    if eid.startswith("1064"):
        code = int(g(0, 0, 0) or 0)
        state = getattr(ctx, "state", None)
        if state is not None and ctx.user_side is not None:
            side = state.sides[ctx.user_side]
            cnt = 0
            for mate in side.team:
                for slot in mate.move_slots:
                    if ctx.data.element_zh2code.get(slot.move.element) == code:
                        cnt += 1
            ctx.user.ability_state["carried_element_count"] = cnt
            payloads = [str(v) for v in (groups[4] if len(groups) > 4 else [])
                        if isinstance(v, int) and str(v) in ctx.data.buffs]
            applied: list[str] = []
            if cnt > 0 and payloads:
                for pid in dict.fromkeys(payloads):
                    bdef = ctx.data.buffs[pid]
                    base = ctx.data.buff_bases.get(
                        str((bdef.get("buff_base_ids") or [None])[0]))
                    inst = bufmod.apply_buff(ctx.user, bdef, base, stacks=1,
                                             source_uid=ctx.user.instance_id)
                    if inst is not None:
                        applied.append(pid)
            ctx.log({"kind": "carried_element_count", "target": ctx.user.instance_id,
                     "element_code": code, "count": cnt, "effect_id": eid,
                     "payloads": applied,
                     "evidence": "E0 desc 每携带1个X系技能"})
            return True

    # ---- 1001xxx 血量操作族（op=1 固定；sub 2=设为% / 3=消耗当前% / 1=消耗全部）----
    if eid.startswith("1001") and p0 == 1:
        if eid == "1001006":
            # 充分燃烧 7040280（E0 desc）：「使敌方身上的灼烧翻倍，并触发1次灼烧伤害」。
            # 1001006 与 HP 设置型 1001xxx 共享前缀，但结构 g4=20070020（灼烧 buff）
            # 表明它是状态伤害触发；旧通用分支把 g2=200 当成 2% 生命设置，直接把
            # 敌方压到 2% 生命。现按官方灼烧 buff base order7 的 2%/层计算。
            target = ctx.target
            burn_buffs = [b for b in target.active_buffs
                          if ctx.data.status_of_buff(b.buff_id) == "burn"]
            total_before = sum(int(getattr(b, "stacks", 0) or 0)
                               for b in burn_buffs)
            if total_before > 0:
                first = burn_buffs[0]
                bdef = ctx.data.buffs.get(first.buff_id)
                base = (ctx.data.buff_bases.get(
                    str((bdef.get("buff_base_ids") or [None])[0]))
                    if bdef else None)
                if bdef and base:
                    bufmod.apply_buff(target, bdef, base, stacks=total_before,
                                      source_uid=ctx.user.instance_id)
                    target.statuses["burn"] = (
                        int(target.statuses.get("burn", 0) or 0) + total_before)
                total_after = total_before * 2
                # 灼烧 base order7 参数[2]=每层万分比（200=2%）
                frac = 0.02
                for x in (bdef.get("buff_base_ids") or []) if bdef else []:
                    xrow = ctx.data.buff_bases.get(str(x)) or {}
                    if int(xrow.get("buffbase_order") or 0) != 7:
                        continue
                    xgroups = [(p.get("params") or [])
                               for p in xrow.get("buffbase_param") or []]
                    if len(xgroups) > 2 and xgroups[2]:
                        frac = int(xgroups[2][0] or 200) / 10000.0
                    break
                dmg = int(target.max_hp * frac * total_after)
                actual = target.take_damage(dmg)
                ctx.log({"kind": "burn_triggered", "target": target.instance_id,
                         "stacks_before": total_before,
                         "stacks_after": total_after, "damage": actual,
                         "effect_id": eid,
                         "evidence": "E0 充分燃烧 desc 灼烧翻倍并触发1次灼烧伤害"})
            return True
        sub = int(g(1, 0, 0) or 0)
        val = int(g(2, 0, 0) or 0)
        # 1001 族是「生命操作」：默认对自己（消耗/设置/失去生命），
        # 只有 desc 明确指向敌方时才作用敌方（充分燃烧等）。
        desc = getattr(ctx.move, "desc", "") or ""
        target = (ctx.target if any(k in desc for k in ("敌方", "对手"))
                  else ctx.user)
        if sub == 1:
            lost = target.take_damage(target.hp)
            ctx.log({"kind": "hp_paid", "target": target.instance_id,
                     "amount": lost, "effect_id": eid,
                     "evidence": "E0 desc 消耗全部生命"})
        elif sub == 2:
            pct = val / 10000.0
            new_hp = max(1, min(target.max_hp, int(target.max_hp * pct)))
            # 「以 x% 生命开始战斗」是**设置**而不是伤害：直接赋值，不能再对差值
            # 调 take_damage（旧实现 HP400→80 后又扣 320，等于扣两次）
            target.hp = new_hp
            ctx.log({"kind": "hp_set", "target": target.instance_id,
                     "pct": pct, "hp": target.hp, "effect_id": eid,
                     "evidence": "E0 desc 以x%生命开始战斗"})
        elif sub == 3:
            pct = val / 10000.0
            lost = target.take_damage(int(target.hp * pct))
            ctx.log({"kind": "hp_paid", "target": target.instance_id,
                     "amount": lost, "pct": pct, "effect_id": eid,
                     "evidence": "E0 desc 消耗当前x%生命"})
        elif sub == 4:
            # 固定伤害（刺肤「对攻击自己的精灵造成50威力物理伤害」）
            fixed = int(g(3, 0, 0) or 0)
            dealt = target.take_damage(fixed)
            ctx.log({"kind": "fixed_damage", "target": target.instance_id,
                     "amount": dealt, "effect_id": eid,
                     "evidence": "E0 desc 固定威力反伤"})
        else:
            ctx.log({"kind": "effect_unresolved", "effect_id": eid,
                     "type": etype, "param0": p0, "prefix": eid[:4],
                     "params": params_flat[:8], "partial": True,
                     "note": f"1001 sub={sub} 未锚定"})
        return True

    if (etype == 1 and p0 == 2 and len(params_flat) > 1 and params_flat[1]
            and order != 27 and order != 36 and order != 41 and order != 67):
        frac = params_flat[1] / 10000.0
        healed = ctx.user.heal(int(ctx.user.max_hp * frac))
        ctx.log({"kind": "heal", "target": ctx.user.instance_id, "amount": healed,
                 "effect_id": eid, "fraction_max_hp": frac,
                 "evidence": "E2 effect_param 官方结构"})
        return True

    # 能量族（判据收紧，E2）：type=3 + add_des="获得能量"（desc 验证 25/26）
    # + param[0] ∈ 1..20（验证样本 1~10；type=3 全族含非能量成员，不能只看 type）
    if (etype == 3 and eff_def.get("add_des") == "获得能量"
            and params_flat and params_flat[0] and 1 <= params_flat[0] <= 20):
        gained = ctx.user.gain_energy(int(params_flat[0]))
        ctx.log({"kind": "energy_gained", "target": ctx.user.instance_id,
                 "amount": gained, "effect_id": eid,
                 "evidence": "E2 effect_param+add_des 官方结构"})
        return True

    # ---- order 16 随机点数族（游戏的本质 200338/200340：入场随机 1~20/1~6 点）----
    # 1330003 [1],[23033801..23033809]；1330008 [1],[23033842..23033847]

    return False
