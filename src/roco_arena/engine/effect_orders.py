"""官方 effect 的 order 级分支（效果解释器的主体语义）。

从 `effects.py` 拆出，避免解释器主流程继续膨胀。每个分支：
* 命中并消费 → `return True`；
* 不命中 → 继续往下（末尾 `return False`）。

数据来源仍是官方 `EFFECT_CONF.effect_param`；`EffectView` 只是把
eid/order/etype/params 解包好，handler 不直接碰 resolve 的内部状态。
新增 order 分支加在这里；单条 effect_id 特例走 `effect_registry`
（见 `effect_extras.py`）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from . import buffs as bufmod


@dataclass
class EffectView:
    """一次 effect 引用的只读视图（eid/order/type + 参数解包）。"""
    eid: str
    order: int
    etype: Any
    groups: list[list[Any]]
    p0: Any
    params_flat: list[Any]

    def g(self, i: int, j: int = 0, default=None):
        try:
            return self.groups[i][j]
        except (IndexError, TypeError):
            return default


def apply_order_effects(resolver, ctx, view: EffectView, ref: dict | None = None) -> bool:
    """按 order 分派；返回 True 表示已消费。

    `ref` 是触发本效果的 skill_result 引用行；order 43 生命阈值链式触发
    （嫁祸 1043005 → 1043006）递归执行子效果时原样透传。
    """
    eid, order, etype = view.eid, view.order, view.etype
    groups, p0 = view.groups, view.p0
    g = view.g

    # ---- order 67 effect 轴：让对方离开战场（超级咆哮 7800380）----
    if order == 67 and etype == 3:
        foe = ctx.target
        if foe is not None and foe is not ctx.user:
            foe.pending_exit = True
            ctx.log({"kind": "force_leave", "target": foe.instance_id,
                     "effect_id": eid,
                     "evidence": "E0 7800380 desc 让对方离开战场"})
        return True

    # ---- order 8：无视敌方系别抵抗（伤害前由 turn 扫描生效）----
    if order == 8 and etype == 3:
        ctx.log({"kind": "ignore_resistance_effect", "effect_id": eid,
                 "target": getattr(ctx.user, "instance_id", None),
                 "evidence": "E0 desc 无视敌方系别抵抗（伤害前应用）"})
        return True

    # ---- order 41 战斗内进化（进化之力 7010070 / effect 1041001）----
    # 1041001.effect_param[0]/[1] 是 223 对 (当前形态, 进化目标)：
    # 3136→3137、3137→3138、3002→3033、3005→5001（远古血脉）等。
    if order == 41 and etype == 3 and len(groups) >= 2:
        from . import forms as _forms
        target = ctx.target if ctx.target is not None else ctx.user
        cur_pb = str(target.species_id)
        src = [int(v) for v in (groups[0] or []) if isinstance(v, int)]
        dst = [int(v) for v in (groups[1] or []) if isinstance(v, int)]
        if cur_pb in {str(x) for x in src}:
            i = src.index(int(cur_pb))
            if i < len(dst):
                _forms.apply_petbase(target, ctx.data, str(dst[i]),
                                     "battle_evolution", ctx.log)
                return True
        ctx.log({"kind": "evolution_noop", "target": target.instance_id,
                 "petbase_id": cur_pb, "effect_id": eid,
                 "note": "当前形态不在 1041001 可进化列表"})
        return True

    # ---- order 36 形态切换（首领化 7800250/60/70，E0 desc）----
    # 必须先于通用治疗分支：1036011 [2],[4000611] 会被 1005 治疗族
    # 误判成「回复 400%」。
    if order == 36 and etype == 1 and getattr(ctx.move, "name_zh", "") == "首领形态":
        row = (ctx.data.petbase or {}).get(str(ctx.user.species_id)) or {}
        boss = (row.get("bosspetbase_id_arry") or [None])[0]
        if boss:
            resolver._apply_form_change(ctx, ctx.user, str(boss))
        return True

    # ---- order 27 技能替换 ----
    # 首领化 1027005：[7800250],[7000010]（老技能 → 新技能）
    # 裁决/滋养/点燃/净化 1880xxx：[2],[7700005/2/3/4]（首个技能 → 愿力冲击）
    if order == 27 and etype == 1:
        old_id = str(g(0, 0, 0) or "")
        new_id = str(g(1, 0, 0) or "")
        if new_id in (ctx.data.moves or {}):
            if getattr(ctx.move, "name_zh", "") == "首领形态":
                slots = [s for s in ctx.user.move_slots
                         if s.move.skill_id == old_id]
            else:
                slots = ctx.user.move_slots[:1]
            for slot in slots:
                slot.move = ctx.data.moves[new_id]
                ctx.log({"kind": "skill_replaced",
                         "target": ctx.user.instance_id,
                         "from": old_id, "to": new_id,
                         "evidence": "E0 order27 技能替换"})
                break
        return True


    if order == 16 and etype == 3 and len(groups) >= 2:
        pool = [int(v) for g in groups[1:] for v in g
                if isinstance(v, int) and str(v) in (ctx.data.buffs or {})]
        if pool:
            pid = ctx.rng.choice(pool) if ctx.rng is not None else pool[0]
            bdef = ctx.data.buffs[str(pid)]
            base = ctx.data.buff_bases.get(
                str((bdef.get("buff_base_ids") or [None])[0]))
            bufmod.apply_buff(ctx.user, bdef, base, stacks=1,
                              source_uid=ctx.user.instance_id)
            ctx.log({"kind": "random_point_buff", "buff_id": pid,
                     "pool": len(pool), "effect_id": eid,
                     "evidence": "E0 游戏的本质 desc 随机获得点数"})
        return True

    # ---- order 85：技能系别改写 ----
    # 展翅：[源系别码],[目标系别码],[0]
    # 天光：[目标技能 id],[目标系别码],[0]；buff 20400420 的 6 个 base 是
    #       互斥候选，只接受与当前天气系别匹配的那一个。
    if order == 85 and etype == 3 and len(groups) >= 2 and p0:
        from dataclasses import replace as _dc_replace
        to_code = int((groups[1][0] if groups[1] else 0) or 0)
        dst_zh = next((z for z, c in ctx.data.element_zh2code.items()
                       if c == to_code), None)
        if str(p0) in ctx.data.moves:
            skill_id = str(p0)
            wdef = (ctx.data.weather(ctx.field.weather) or {})
            # 无天气时天光保持本系光（6）；有天气但缺 element_code
            # （雷鸣/霞光梦境）时同样保持光，并记候选跳过。
            expected = int(wdef.get("element_code") or 6)
            if dst_zh and to_code == expected:
                changed = []
                for slot in ctx.user.move_slots:
                    if slot.move.skill_id == skill_id:
                        slot.move = _dc_replace(slot.move, element=dst_zh)
                        changed.append(skill_id)
                ctx.log({"kind": "skill_element_rewritten", "effect_id": eid,
                         "skill": skill_id, "to": dst_zh,
                         "weather": ctx.field.weather, "slots": changed,
                         "evidence": "E0 天光 desc 技能系别随天气"})
            else:
                ctx.log({"kind": "skill_element_candidate_skipped",
                         "effect_id": eid, "skill": skill_id,
                         "to_code": to_code, "expected_code": expected,
                         "weather": ctx.field.weather,
                         "evidence": "E3 雷鸣/霞光梦境缺 element_code"})
            return True
        src_zh = next((z for z, c in ctx.data.element_zh2code.items()
                       if c == int(p0)), None)
        if src_zh and dst_zh:
            changed = []
            for slot in ctx.user.move_slots:
                if slot.move.element == src_zh:
                    slot.move = _dc_replace(slot.move, element=dst_zh)
                    changed.append(slot.move.skill_id)
            ctx.log({"kind": "skill_element_rewritten", "effect_id": eid,
                     "from": src_zh, "to": dst_zh, "slots": changed,
                     "evidence": "E0 展翅 desc 技能系别改写"})
        return True

    # ---- order 31：ET_COUNTER 元数据（payload[0]=应对变体 skill_id）----
    # 真实应对执行由 skill_meta 的 counter_variant 完成，这里只确认映射，
    # 避免把元数据当未解析效果（但耳尖/boss 7880xxx 全部属此族）
    if order == 31 and etype in (2, 3) and p0 and str(p0) in ctx.data.moves:
        ctx.log({"kind": "counter_variant_map", "effect_id": eid,
                 "variant": str(p0),
                 "evidence": "E0 order31 payload=应对变体技能"})
        return True

    # ---- order 25 ET_CHANGE_FIELD：切换战斗规则（BATTLE_RULE_CONF）----
    # 语义与数据链见 engine/battle_rules.py（E0：rule id 10020–10026）。
    if order == 25 and etype == 3:
        from .battle_rules import apply_battle_rule
        apply_battle_rule(ctx, str(p0) if p0 is not None else "")
        return True

    # ---- order 22：队伍系别构成 → payload 层数（虫群鼓舞/壮胆/虫群突袭）----
    # [系别码],[0],[0],[payload],[scope]；desc 含「其他」时排除自己
    if order == 22 and etype == 3 and p0 and 1 <= int(p0) <= 20:
        payloads = [str(v) for v in (groups[3] if len(groups) > 3 else [])
                    if isinstance(v, int) and str(v) in ctx.data.buffs]
        state = getattr(ctx, "state", None)
        zh = next((z for z, c in ctx.data.element_zh2code.items()
                   if c == int(p0)), None)
        count = 0
        if state is not None and getattr(ctx, "user_side", None) and zh:
            desc = getattr(ctx.move, "desc", "") or ""
            for mate in state.sides[ctx.user_side].team:
                if mate is ctx.user and "其他" in desc:
                    continue
                if zh in (ctx.data.pet_elements or {}).get(str(mate.species_id), []):
                    count += 1
        if payloads and count > 0:
            for pid in payloads:
                bdef = ctx.data.buffs[pid]
                base_row = ctx.data.buff_bases.get(
                    str((bdef.get("buff_base_ids") or [None])[0]))
                bufmod.apply_buff(ctx.user, bdef, base_row, stacks=count,
                                  source_uid=ctx.user.instance_id)
        ctx.log({"kind": "team_element_synergy", "effect_id": eid,
                 "element": zh, "count": count, "payloads": payloads,
                 "evidence": "E0 desc 队伍中每有1只X系精灵"})
        return True

    # ---- order 34：己方系别使用次数 / 敌方聚能换人次数 → payload ----
    # [系别码 0=敌方聚能/换人],[0],[0],[mode],[payload],[scope],[-1],[sub]
    if order == 34 and etype == 3:
        mode = int(g(3, 0, 0) or 0)
        payloads = [str(v) for v in (groups[4] if len(groups) > 4 else [])
                    if isinstance(v, int) and str(v) in ctx.data.buffs]
        state = getattr(ctx, "state", None)
        count = 0
        if state is not None and getattr(ctx, "user_side", None):
            if mode == 1 and p0:
                zh = next((z for z, c in ctx.data.element_zh2code.items()
                           if c == int(p0)), None)
                if zh:
                    count = int(state.sides[ctx.user_side]
                                .element_uses.get(zh, 0))
            elif mode == 2:
                foe_side = state.sides[state.opponent_of(ctx.user_side)]
                count = int(foe_side.gathers) + int(foe_side.switches)
        if payloads and count > 0:
            for pid in payloads:
                bdef = ctx.data.buffs.get(pid)
                if not bdef:
                    continue
                base_row = ctx.data.buff_bases.get(
                    str((bdef.get("buff_base_ids") or [None])[0]))
                bufmod.apply_buff(ctx.user, bdef, base_row, stacks=count,
                                  source_uid=ctx.user.instance_id)
        ctx.log({"kind": "entry_count_payload", "effect_id": eid,
                 "mode": mode, "count": count, "payloads": payloads,
                 "evidence": "E0 desc 每使用1次X系技能/每聚能1次"})
        return True

    # ---- order 61：每次入场永久获得 payload（蓄电池/超级电池）----
    if order == 61 and etype == 3:
        payloads = [str(v) for v in (groups[0] if groups else [])
                    if isinstance(v, int) and str(v) in ctx.data.buffs]
        for pid in payloads:
            bdef = ctx.data.buffs[pid]
            base_row = ctx.data.buff_bases.get(
                str((bdef.get("buff_base_ids") or [None])[0]))
            bufmod.apply_buff(ctx.user, bdef, base_row, stacks=1,
                              source_uid=ctx.user.instance_id)
        ctx.log({"kind": "per_entry_payload", "effect_id": eid,
                 "payloads": payloads,
                 "evidence": "E0 desc 每入场1次永久获得"})
        return True

    # ---- order 63：初始能量标记（地脉/结晶水「初始能量为0」）----
    # 注意：该 effect 挂在 order17 buff 的 payload 上，DSL 每回合末还会再执行一次；
    # 真正清零由入场路径（entry_debt_zero_energy）完成，这里只标记，不能改能量，
    # 否则会每回合把刚回复的能量清掉（地脉回归测试即因此失败）。
    if order == 63 and etype == 3:
        ctx.user.ability_state["initial_energy_zero"] = int(p0 or 0)
        ctx.log({"kind": "initial_energy_marked", "target": ctx.user.instance_id,
                 "value": int(p0 or 0), "effect_id": eid,
                 "evidence": "E0 desc 初始能量为0（入场时结算）"})
        return True

    # ---- order 66：盲拧（回合开始打乱技能 + 4号位能耗-4）----
    if order == 66:
        ctx.user.ability_state["order66_shuffle"] = True
        ctx.user.ability_state["order66_slot4_cost_down"] = 4
        ctx.log({"kind": "order66_marked", "target": ctx.user.instance_id,
                 "effect_id": eid,
                 "evidence": "E0 desc 回合开始打乱技能顺序，4号位能耗-4"})
        return True

    # ---- order 77：按魔力条件获得 payload（图书守卫者/构装契约者）----
    # [0],[条件值],[对象 1=自己 2=敌方],[payload]
    if order == 77 and etype == 3 and len(groups) >= 4:
        cond = int(g(1, 0, 1) or 1)
        who = int(g(2, 0, 1) or 1)
        payloads = [str(v) for v in groups[3]
                    if isinstance(v, int) and str(v) in ctx.data.buffs]
        state = getattr(ctx, "state", None)
        side = None
        if state is not None and getattr(ctx, "user_side", None):
            side = state.sides[ctx.user_side if who == 1
                               else state.opponent_of(ctx.user_side)]
        ok = side is not None and int(side.available_hp) == cond
        if ok and payloads:
            for pid in payloads:
                bdef = ctx.data.buffs[pid]
                base_row = ctx.data.buff_bases.get(
                    str((bdef.get("buff_base_ids") or [None])[0]))
                bufmod.apply_buff(ctx.user, bdef, base_row, stacks=1,
                                  source_uid=ctx.user.instance_id)
        ctx.log({"kind": "mp_condition_payload", "effect_id": eid,
                 "condition": cond, "who": who, "met": bool(ok),
                 "payloads": payloads,
                 "evidence": "E0 desc 魔力值为1时获得"})
        return True

    # ---- order 70：契约的形状（按咕噜球档位，缺输入时默认 1 档，E2/E3）----
    # 1070001 参数第 0/1/3 组 = 一/二/三档（20011551/52/53 分别是 5/10/15 条
    # order1 五维+5% 的 1/2/3 倍层）；第 2/4 组是 0 占位，不能按前 3 组顺序取。
    # E2 协议样本 data/protocol/battle_1128_module.json 组6：20013700 →
    # 1070001 → buff_change 20011551（默认档=第 0 组）。
    # 第 5..16 组（12 个特殊咕噜球的双 buff 对）与第 17..24 组（1016017）缺
    # 球 id → 组号映射样本，暂不猜（E4）。
    if order == 70 and etype == 3:
        tiers: list[str] = []
        for idx in (0, 1, 3):
            grp = groups[idx] if len(groups) > idx else []
            for v in grp:
                if isinstance(v, int) and str(v) in ctx.data.buffs:
                    tiers.append(str(v))
        if not tiers:
            for grp in groups:
                for v in grp:
                    if isinstance(v, int) and str(v) in ctx.data.buffs:
                        tiers.append(str(v))
                if tiers:
                    break
        tier = int(ctx.user.ability_state.get("ball_tier") or 1)
        tier = max(1, min(tier, len(tiers) or 1))
        pid = tiers[tier - 1] if tiers else None
        if pid:
            bdef = ctx.data.buffs[pid]
            base_row = ctx.data.buff_bases.get(
                str((bdef.get("buff_base_ids") or [None])[0]))
            bufmod.apply_buff(ctx.user, bdef, base_row, stacks=1,
                              source_uid=ctx.user.instance_id)
        ctx.log({"kind": "ball_tier_payload", "effect_id": eid,
                 "tier": tier, "payload": pid,
                 "evidence": "E2 样本默认档=20011551；2/3 档按 E0 组位 1/3（E3）"})
        return True

    # ================= 扩展族（2026-11-28 玩家池缺口清零）=================

    # ---- order 42 形态B：源 buff（含印记）逐层转化为 payload ----
    # 焚毁 1042017 敌方全部印记 → 20011582 魔攻+20%/层
    # 焚尽 1042015 自己全部印记 → 20010010 物攻+10%×5/层
    # 焚烧烙印 1042014 标记 buff 20011578（层数=已驱散数）→ 敌方 5×灼烧/层
    if (order == 42 and len(groups) >= 4 and isinstance(groups[1], list)
            and any(str(x) in ctx.data.buffs for x in groups[1])):
        src_ids = [str(x) for x in groups[1] if str(x) in ctx.data.buffs]
        payloads = [str(v) for v in groups[2] if isinstance(v, int)]
        converted = 0
        # 先快照源层数，再统一转化：与星星同行 200217 的源池里同时包含
        # 20070011… 和目标 20940010，若边转边扫会把刚生成的星陨再翻倍（3→6）。
        initial: dict[str, tuple[object, int]] = {}
        for sid in dict.fromkeys(src_ids):
            holder = None
            inst = None
            if eid == "1042018":
                # 食腐 7130310：只取敌方（技能目标）的印记，不能误吃己方印记。
                inst = bufmod.get_buff(ctx.target, sid)
                holder = ctx.target if inst is not None else None
            elif ctx.payload_target is not None:
                # order23 触发式转化：如与星星同行 200217 只转化敌方印记
                inst = bufmod.get_buff(ctx.payload_target, sid)
                holder = ctx.payload_target if inst is not None else None
            else:
                inst = bufmod.get_buff(ctx.user, sid)
                if inst is not None:
                    holder = ctx.user
                else:
                    inst = bufmod.get_buff(ctx.target, sid)
                    holder = ctx.target if inst is not None else None
            if holder is not None and inst is not None:
                initial[sid] = (holder, int(inst.stacks or 0))
        for sid, (holder, have) in initial.items():
            # 同一 id 在源列表里重复 = 「每 N 层转化一次」（蚀刻 1042005
            # [20070010, 20070010] → 敌方每 2 层中毒转 1 层中毒印记，E0 desc）
            ratio = max(1, src_ids.count(sid))
            layers = have // ratio
            if layers <= 0:
                continue
            inst = bufmod.get_buff(holder, sid)
            if inst is None:
                continue
            if layers * ratio >= have:
                bufmod.remove_buff(holder, sid)
            else:
                inst.stacks = have - layers * ratio
            if eid == "1042018":
                # 食腐：每驱散 1 层敌方印记，回复自己 10% 生命
                # （官方链路 1042018 → 20011587 → 1053009 → 1005010；
                # 这里直接按同源 effect 1005010 逐层执行，避免技能数组顺序
                # 导致 1053009 先于 cm=6 的 1042018 跑空）。
                heal_eff = ctx.data.effects.get("1005010")
                if heal_eff:
                    for _ in range(layers):
                        resolver._apply_official_effect(ctx, heal_eff, ref)
                converted += layers
                ctx.log({"kind": "buff_converted", "effect_id": eid,
                         "source": sid, "layers": layers,
                         "payloads": ["1005010"], "applied": layers,
                         "evidence": "E0 食腐 desc 每层印记回复10%生命"})
                continue
            for pid in payloads:
                bdef = ctx.data.buffs.get(pid)
                if not bdef:
                    continue
                # 负向 payload → 敌方；正向 → 自己（desc 对位：焚毁/焚尽给自己，
                # 焚烧烙印给敌方灼烧）；印记 payload → 保留在印记原持有者
                # （与星星同行 200217：敌方印记 → 敌方星陨）
                if bufmod.is_mark_buff(bdef):
                    tgt = holder
                else:
                    tgt = (ctx.target
                           if str(bdef.get("polarity")) == "negative"
                           else ctx.user)
                base_row = ctx.data.buff_bases.get(
                    str((bdef.get("buff_base_ids") or [None])[0]))
                # 一次性按层数施加：印记类有同类上限，逐层 apply 会被替换成 1 层
                bufmod.apply_buff(tgt, bdef, base_row, stacks=layers,
                                  source_uid=ctx.user.instance_id)
                converted += layers
            ctx.log({"kind": "buff_converted", "effect_id": eid,
                     "source": sid, "layers": layers,
                     "payloads": payloads, "applied": converted,
                     "evidence": "E0 desc 每驱散1层"})
        if not converted:
            ctx.log({"kind": "buff_convert_noop", "effect_id": eid,
                     "sources": src_ids[:6],
                     "evidence": "E0 desc 每驱散1层（无源 buff 时为空转）"})
        return True

    # ---- order 50：驱散双方印记存入标记 / 转移指定 buff / 偷取印记池 ----
    if order == 50 and len(groups) >= 5:
        # 印记池分支：groups[3] 是 28 个印记 id 的完整池子，groups[4] = 层数
        # （1050010 拟寄生 / 200256 特殊清洁场景：偷 1 层；1050009 应对！翅刃：
        #  count=90=全部——普通翅刃 7130290 走 1004137 驱散，应对变体 7130291
        #  「改为偷取印记」走本分支）。E0 desc 对位。
        pool = [str(v) for v in groups[3]
                if isinstance(v, int) and str(v) in ctx.data.buffs]
        count = int((groups[4] or [0])[0] or 0)
        if len(pool) > 8 and count != 99:
            enemy_pet = ctx.target
            cap = 99 if count >= 90 else max(0, count)
            moved = 0
            for b in list(enemy_pet.active_buffs):
                if moved >= cap:
                    break
                if b.buff_id not in pool:
                    continue
                n = min(int(b.stacks or 0), cap - moved)
                if n <= 0:
                    continue
                b.stacks = int(b.stacks or 0) - n
                if b.stacks <= 0:
                    bufmod.remove_buff(enemy_pet, b.buff_id)
                bdef = ctx.data.buffs.get(b.buff_id)
                base_row = ctx.data.buff_bases.get(
                    str((bdef.get("buff_base_ids") or [None])[0])) if bdef else None
                if bdef and base_row is not None:
                    bufmod.apply_buff(ctx.user, bdef, base_row, stacks=n,
                                      source_uid=ctx.user.instance_id)
                moved += n
            ctx.log({"kind": "marks_stolen", "effect_id": eid,
                     "from": enemy_pet.instance_id, "to": ctx.user.instance_id,
                     "layers": moved, "count": count,
                     "evidence": "E0 desc 偷取敌方印记"})
            return True

    # ---- order 50：驱散双方印记存入标记 / 转移指定 buff ----
    if order == 50 and len(groups) >= 4:
        marker = next((str(v) for v in groups[3]
                       if isinstance(v, int) and str(v) in ctx.data.buffs), None)
        if marker:
            inst = bufmod.get_buff(ctx.user, marker)
            if inst is not None:
                # 反弹：把自己的该 buff 转移给敌方
                layers = int(inst.stacks or 0)
                bufmod.remove_buff(ctx.user, marker)
                bdef = ctx.data.buffs[marker]
                base_row = ctx.data.buff_bases.get(
                    str((bdef.get("buff_base_ids") or [None])[0]))
                bufmod.apply_buff(ctx.target, bdef, base_row, stacks=layers,
                                  source_uid=ctx.user.instance_id)
                ctx.log({"kind": "buff_transferred", "effect_id": eid,
                         "buff_id": marker, "layers": layers,
                         "from": ctx.user.instance_id,
                         "to": ctx.target.instance_id,
                         "evidence": "E0 desc 转移"})
                return True
            # 焚烧烙印：驱散双方所有印记，把总层数写进标记 buff
            state = getattr(ctx, "state", None)
            pets = [ctx.user, ctx.target]
            if state is not None and getattr(ctx, "user_side", None):
                pets = []
                for side in (state.sides[ctx.user_side],
                             state.sides[state.opponent_of(ctx.user_side)]):
                    pets.extend(side.team)
            total = 0
            for pet in pets:
                for b in list(pet.active_buffs):
                    bdef = ctx.data.buffs.get(b.buff_id) or {}
                    if not bufmod.is_mark_buff(bdef):
                        continue
                    total += int(b.stacks or 0)
                    bufmod.remove_buff(pet, b.buff_id)
            if total > 0:
                bdef = ctx.data.buffs[marker]
                base_row = ctx.data.buff_bases.get(
                    str((bdef.get("buff_base_ids") or [None])[0]))
                bufmod.apply_buff(ctx.user, bdef, base_row, stacks=total,
                                  source_uid=ctx.user.instance_id)
            ctx.log({"kind": "marks_purged_to_marker", "effect_id": eid,
                     "marker": marker, "layers": total,
                     "evidence": "E0 desc 驱散双方所有印记"})
            return True

    # ---- order 93 type3（1093001）：引力偏转触发目标星陨 ----
    # 7190521「应对！引力偏转」→ buff 20190520（base order19）受击时把
    # 1093001 施加给攻击者；参数 [2] 记触发模式。设计口径（E3）：
    # 视为立即触发目标身上的星陨印记（消耗层数并记录 star_fall_trigger），
    # 星陨伤害数值仍保持官方缺口的 E4（事件 damage=None）。
    if order == 93 and etype == 3 and eid == "1093001":
        sf = getattr(ctx.data, "star_fall", None) or {}
        mark_id = str(sf.get("mark_buff_id", "20940010"))
        try:
            from . import buff_orders as _bo_pair
            pair = (_bo_pair.mark_pairs_all(ctx.data).get(mark_id) or "")
        except Exception:
            pair = ""
        mark_ids = {mark_id} | ({str(pair)} if pair else set())
        consumed = 0
        tgt = ctx.target
        for b in list(getattr(tgt, "active_buffs", []) or []):
            if str(b.buff_id) not in mark_ids:
                continue
            consumed += int(b.stacks or 0)
            bufmod.remove_buff(tgt, b.buff_id)
        ctx.log({"kind": "star_fall_trigger", "target": tgt.instance_id,
                 "effect_id": eid, "trigger_mode": p0,
                 "stacks_consumed": consumed,
                 "damage_type": "幻系", "damage": None,
                 "evidence": "E3 设计：1093001 触发目标星陨；伤害数值 E4"})
        return True

    # ---- order 52：层数翻倍（增益/减益/指定 buff）----
    if order == 52 and len(groups) >= 2:
        tgt = ctx.target
        p1 = groups[1]
        ids = [str(v) for v in p1 if isinstance(v, int) and str(v) in ctx.data.buffs]
        doubled = 0
        if ids:
            for b in list(tgt.active_buffs):
                if b.buff_id in ids:
                    b.stacks = min(int(b.stacks) * 2, int(b.max_stacks or 99))
                    doubled += 1
        elif p1 and isinstance(p1[0], int) and p1[0] in (1, 2):
            want = "positive" if p1[0] == 1 else "negative"
            for b in list(tgt.active_buffs):
                if str(getattr(b, "polarity", "")) == want:
                    b.stacks = min(int(b.stacks) * 2, int(b.max_stacks or 99))
                    doubled += 1
        ctx.log({"kind": "buff_layers_doubled", "effect_id": eid,
                 "target": tgt.instance_id, "count": doubled,
                 "evidence": "E0 desc 层数翻倍"})
        return True

    # ---- order 57：回复 2 能量并交换两侧技能位置（杠杆置换）----
    if order == 57 and ctx.slot is not None:
        gained = ctx.user.gain_energy(2)
        slots = {s.slot_index: s for s in ctx.user.move_slots}
        left, right = slots.get(ctx.slot.slot_index - 1), slots.get(ctx.slot.slot_index + 1)
        if left is not None and right is not None:
            left.move, right.move = right.move, left.move
        ctx.log({"kind": "adjacent_slots_swapped", "effect_id": eid,
                 "energy": gained,
                 "evidence": "E0 desc 交换两侧技能位置"})
        return True

    # ---- order 81：把同技能的能量效果下发到场下 ----
    # 富养化 7030510：1019003(+3) + 1081001 → 场下每个精灵 +3
    # 养分回流 7030560：1019001(+1) + 1081001 → 场下每个精灵 +1
    if order == 81:
        amount = 0
        for r in (getattr(ctx.move, "effects", []) or []):
            ef = ctx.data.effects.get(str(r.get("effect_id"))) or {}
            if int(ef.get("effect_order") or 0) != 19:
                continue
            ps = [(p.get("params") or []) for p in ef.get("effect_param") or []]
            if ps and ps[0] and isinstance(ps[0][0], int):
                amount = int(ps[0][0])
                break
        state = getattr(ctx, "state", None)
        applied = 0
        if amount and state is not None and getattr(ctx, "user_side", None):
            side = state.sides[ctx.user_side]
            for mate in side.team:
                if mate is side.active or not mate.is_alive():
                    continue
                got = (mate.gain_energy(amount) if amount > 0
                       else mate.lose_energy(-amount))
                applied += 1
                ctx.log({"kind": "bench_energy", "target": mate.instance_id,
                         "amount": got, "effect_id": eid,
                         "evidence": "E0 desc 为场下每个精灵回复能量"})
        ctx.log({"kind": "bench_energy_marker", "effect_id": eid,
                 "amount": amount, "applied": applied,
                 "evidence": "E0 desc 为场下每个精灵回复能量"})
        return True

    # ---- order 83：此技能位置不会改变 ----
    if order == 83 and ctx.slot is not None:
        ctx.slot.position_locked = True
        ctx.log({"kind": "slot_position_locked", "effect_id": eid,
                 "slot": ctx.slot.slot_index,
                 "evidence": "E0 desc 此技能位置不会改变"})
        return True

    # ---- order 88：生命比例变为与敌方相同（假冒）----
    if order == 88 and ctx.target is not None and ctx.target.max_hp > 0:
        mode = p0 if isinstance(p0, int) else 1
        src, dst = (ctx.target, ctx.user) if mode == 1 else (ctx.user, ctx.target)
        ratio = src.hp / src.max_hp
        dst.hp = max(1, min(dst.max_hp, int(dst.max_hp * ratio)))
        ctx.log({"kind": "hp_ratio_copied", "effect_id": eid,
                 "from": src.instance_id, "to": dst.instance_id,
                 "ratio": round(ratio, 4), "hp": dst.hp,
                 "evidence": "E0 desc 生命比例变为与敌方相同"})
        return True

    # ---- order 91 ET_GAIN_TALENT：获得被击败精灵的特性 ----
    # 铭记于月亮 200314「获得自己击败的精灵的特性」；击杀触发链
    # order46 payload 1091001 → 本分支，target 是被击败者。
    if order == 91 and etype == 3:
        victim = ctx.target
        src = getattr(victim, "ability_id", None) if victim is not None else None
        if src:
            gained = ctx.user.ability_state.setdefault("gained_features", [])
            if str(src) not in gained:
                gained.append(str(src))
            ctx.log({"kind": "effect_gain_talent", "effect_id": eid,
                     "owner": ctx.user.instance_id,
                     "from": getattr(victim, "instance_id", None),
                     "feature_id": str(src),
                     "evidence": "E0 order91 ET_GAIN_TALENT（铭记于月亮 desc）"})
        return True

    # ---- order 44：交换生命比例 / 交换增减益 ----
    if order == 44:
        mode = p0 if isinstance(p0, int) else 0
        if mode == 1 and ctx.user.max_hp and ctx.target.max_hp:
            r1 = ctx.user.hp / ctx.user.max_hp
            r2 = ctx.target.hp / ctx.target.max_hp
            ctx.user.hp = max(1, min(ctx.user.max_hp, int(ctx.user.max_hp * r2)))
            ctx.target.hp = max(1, min(ctx.target.max_hp, int(ctx.target.max_hp * r1)))
            ctx.log({"kind": "hp_ratio_swapped", "effect_id": eid,
                     "evidence": "E0 desc 交换生命比例"})
            return True
        if mode == 3:
            moved_u, moved_t = [], []
            ub = [b for b in list(ctx.user.active_buffs)
                  if str(getattr(b, "polarity", "")) in ("positive", "negative")]
            tb = [b for b in list(ctx.target.active_buffs)
                  if str(getattr(b, "polarity", "")) in ("positive", "negative")]
            for b in ub:
                ctx.user.active_buffs.remove(b)
                ctx.target.active_buffs.append(b)
                moved_u.append(b.buff_id)
            for b in tb:
                ctx.target.active_buffs.remove(b)
                ctx.user.active_buffs.append(b)
                moved_t.append(b.buff_id)
            ctx.log({"kind": "buffs_swapped", "effect_id": eid,
                     "to_enemy": moved_u, "to_self": moved_t,
                     "evidence": "E0 desc 交换增益和减益"})
            return True

    # ---- order 47：交换携带的技能 ----
    if order == 47 and p0 == 1:
        ua, ta = ctx.user.move_slots, ctx.target.move_slots
        for su, st_ in zip(ua, ta):
            su.move, st_.move = st_.move, su.move
        ctx.log({"kind": "skills_swapped", "effect_id": eid,
                 "slots": min(len(ua), len(ta)),
                 "evidence": "E0 desc 交换携带的技能"})
        return True

    # ---- order 43 按生命阈值分支（E0 结构，解析见 buff_orders.order43_parse）----
    # [阈值],[高于阈值载荷],[目标码],[低于阈值载荷],[目标码]；载荷里 buff 施加 1 层、
    # effect 递归执行（嫁祸 1043005 → 1043006 → 1043007 逐档连击 +2/+4/+6）。
    if order == 43:
        from . import buff_orders as _bo43
        rule = _bo43.order43_parse(ctx.data, groups)
        if rule:
            name, br = _bo43.order43_branch(ctx.user, rule)
            if br["buffs"] or br["effects"]:
                target = (ctx.target if br["target"] == "enemy" and ctx.target is not None
                          else ctx.user)
                for pid in br["buffs"]:
                    bdef = ctx.data.buffs[pid]
                    base_row = ctx.data.buff_bases.get(
                        str((bdef.get("buff_base_ids") or [None])[0]))
                    bufmod.apply_buff(target, bdef, base_row, stacks=1,
                                      source_uid=ctx.user.instance_id)
                for cid in br["effects"]:
                    resolver._apply_official_effect(ctx, ctx.data.effects[cid], ref)
                ctx.log({"kind": "hp_threshold_payload", "effect_id": eid,
                         "hp_bp": ctx.user.hp * 10000 // max(1, ctx.user.max_hp),
                         "threshold_bp": rule["threshold"], "branch": name,
                         "target": target.instance_id, "buffs": br["buffs"],
                         "effects": br["effects"],
                         "evidence": "E0 order43 [阈值],[高于载荷],[目标码],[低于载荷],[目标码]"})
            return True

    # ---- order 87：跨精灵技能传递（过山车 7070290 / 7900140；E0 desc）----
    if (order == 87 and etype == 3
            and getattr(ctx, "state", None) is not None
            and getattr(ctx, "user_side", None)):
        from . import buff_orders as _bo87
        _side = ctx.state.sides[ctx.user_side]
        _bo87.cross_pet_gearshift(ctx.data, _side.team, log=ctx.log)
        return True

    # ---- order 33 ET_USEALL：释放技能子集（疾风连袭 7150320 / 荟萃 7020750）----
    # 效果本体只是把「待额外释放的技能槽」排进 ctx.force_casts，由 turn._execute_action
    # 在主体效果/行动末结算完后统一执行（见 _run_force_casts）。
    if order == 33 and etype == 1:
        from . import energy_rules as _er33
        eng = getattr(ctx, "engine", None)
        targets = []
        if eng is not None:
            targets = _er33.useall_targets(eng, ctx.user, ctx.move,
                                           getattr(ctx, "slot", None))
        pending = getattr(ctx, "force_casts", None)
        if pending is None:
            pending = []
            try:
                ctx.force_casts = pending
            except Exception:
                pending = None
        entry = {
            "effect_id": eid,
            "skill_id": getattr(ctx.move, "skill_id", None),
            "slot_indices": [int(getattr(ms, "slot_index", 0) or 0)
                             for ms in targets],
            "skill_ids": [getattr(ms.move, "skill_id", None) for ms in targets],
        }
        if pending is not None:
            pending.append(entry)
        ctx.log({"kind": "force_cast_prepared", "effect_id": eid,
                 "skill_id": getattr(ctx.move, "skill_id", None),
                 "targets": entry["skill_ids"], "count": len(targets),
                 "engine": eng is not None,
                 "evidence": "E0 order33 desc 释放技能子集"})
        return True

    return False
