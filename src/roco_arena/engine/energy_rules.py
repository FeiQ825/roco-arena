"""SKILL_CONF.energy_rule 动态能耗规则解释器。

官方枚举（`luac_src/Data/Config/Enum.lua`）：
  Enum.EnergyRule 0–8（旧版）/ Enum.ChangeRule 同号复用于新版本（9–42）。
参数数组 = `SKILL_CONF.energy_cost`（与 `damage_rule`/`dam_para` 同构，E0）：
  [基础能耗, ...规则参数]；基础能耗取下标 0（导入时已落 MoveDef.energy_cost）。

已实现（锚点均有官方 desc，E0）：
  3  ER_ROUND         回合结束时本技能能耗永久 +p[1]（冲撞 7020420 -1）
  4  ER_USESELF       每次使用后永久 +p[1]（重击 +1 / 水炮 -1；desc 含「应对」→
                      仅应对成功时：无畏之心 +2，应对变体同数据）
  5  ER_USESKILL      每使用 1 次其他 <p[1] 系别码> 技能，本技能永久 +p[4]
                      （蓄能轰击 普通 -2 / 跳水 水 -1）
  8  ER_SELFSTRESS    应对成功：本技能永久 +p[1]（水刃 -3 / 天洪 -6）
  9  ER_STRESS        每次应对成功（精灵累计）本技能 +p[1]，使用后重置
                      （气沉丹田 -3，desc「每次应对后本技能能耗-3，使用后能耗重置」）
  10 ER_HPCHANGE      每失去 p[1] bp 生命，本技能 +p[2]（彼岸之手 1000bp → -1）
  14 ER_CHECKSKILL    若上次使用攻击技，本技能 +p[3]（硬化 -2）
  19 ER_SPECIFICBUFFNUM 按资源层数 × p[5]：2=自己减益层 / 28=敌方中毒层 /
                      26=敌方印记层（清洗/间歇泉/毒液渗透/四维降解；88 未解不猜）
  26 ER_ATTACKED      每被攻击 1 次，本技能永久 +p[2]（岩土暴击 -1）
  29 ER_CHECKBUFF     自己有减益时 +p[4]（蹦跶 -1）
  37 ER_HP_THRESHOLD  敌方生命低于 p[4]% 时 +p[6]（月蚀 -3）
  40 ER_DEATH         敌方每有 1 只力竭精灵 +p[3]（限时特惠 -1）

未实现（保留数据，不猜）：1 魔能爆（damage_rule 36 已消费全部能量）、
6 疾风连袭/荟萃（释放技能子集）、42 星系团（绩点）、2 测试技。
"""

from __future__ import annotations

from typing import Any

from . import buffs as bufmod

ER_ROUND = 3
ER_USESELF = 4
ER_USESKILL = 5
ER_SELFSTRESS = 8
ER_STRESS = 9
ER_HPCHANGE = 10
ER_CHECKSKILL = 14
ER_SPECIFICBUFFNUM = 19
ER_ATTACKED = 26
ER_CHECKBUFF = 29
ER_HP_THRESHOLD = 37
ER_DEATH = 40


def _rule(move) -> tuple[int, list[int]] | None:
    rule = getattr(move, "energy_rule", None)
    if not rule:
        return None
    params = [int(x) for x in (getattr(move, "energy_cost_rule", None) or [])
              if isinstance(x, (int, float))]
    return int(rule), params


def _side_of(engine, actor):
    for sid in engine.state.side_ids():
        if engine.state.sides[sid].active is actor:
            return sid
    return None


def debuff_layers(actor) -> int:
    """「自己每有1层减益」：负向 buff 层数 + 负向能力等级。"""
    n = 0
    for b in getattr(actor, "active_buffs", []) or []:
        if str(getattr(b, "polarity", "") or "") == "negative":
            n += int(getattr(b, "stacks", 0) or 0)
    for v in (getattr(actor, "stages", {}) or {}).values():
        if v < 0:
            n += int(round(-float(v)))
    return n


def _mark_stacks(data, pet) -> int:
    return sum(int(getattr(b, "stacks", 0) or 0)
               for b in getattr(pet, "active_buffs", []) or []
               if bufmod.is_mark_buff(data.buffs.get(b.buff_id)))


def resource_stacks(data, actor, enemy, res: int) -> int:
    """order energy_rule 19 资源码（desc 锚定）：2 自己减益 / 28 敌方中毒 / 26 敌方印记。"""
    if res == 2:
        return debuff_layers(actor)
    if res == 28:
        return int((enemy.statuses if enemy else {}).get("poison", 0) or 0)
    if res == 26:
        return _mark_stacks(data, enemy) if enemy is not None else 0
    return 0


def dynamic_delta(engine, actor, move, slot=None) -> int:
    """本次使用时动态变化的能耗 delta（不写状态）。"""
    spec = _rule(move)
    if not spec:
        return 0
    rule, p = spec
    data = engine.data
    st = engine.state
    sid = _side_of(engine, actor)
    enemy = None
    if sid is not None:
        enemy = st.sides[st.opponent_of(sid)].active
    if rule == ER_HPCHANGE:
        if len(p) >= 3 and p[1] > 0 and actor.max_hp > 0:
            lost_bp = max(0, (actor.max_hp - actor.hp) * 10000 // actor.max_hp)
            return (lost_bp // p[1]) * p[2]
        return 0
    if rule == ER_CHECKSKILL:
        if len(p) >= 4 and sid is not None:
            last = getattr(st.sides[sid], "last_move_id", None)
            lm = data.moves.get(str(last)) if last else None
            if lm is not None and lm.category in ("physical", "magic"):
                return p[3]
        return 0
    if rule == ER_SPECIFICBUFFNUM:
        if len(p) >= 6:
            return resource_stacks(data, actor, enemy, p[3]) * p[5]
        return 0
    if rule == ER_CHECKBUFF:
        if len(p) >= 5:
            side_code = p[1]
            res = p[2]
            if side_code == 0 and res == 2 and debuff_layers(actor) > 0:
                return p[4]
        return 0
    if rule == ER_HP_THRESHOLD:
        if len(p) >= 7 and enemy is not None and enemy.max_hp > 0:
            if enemy.hp * 100 < p[4] * enemy.max_hp:
                return p[6]
        return 0
    if rule == ER_DEATH:
        if len(p) >= 4 and sid is not None:
            foe_side = st.sides[st.opponent_of(sid)]
            fainted = sum(1 for c in foe_side.team if c.fainted)
            return fainted * p[3]
        return 0
    if rule == ER_STRESS:
        # 气沉丹田：每次应对成功（精灵累计）能耗 -3，使用后重置
        if len(p) >= 2 and slot is not None:
            since = max(0, int(getattr(actor, "counter_successes", 0) or 0)
                        - int(getattr(slot, "energy_rule_reset_at", 0) or 0))
            return since * p[1]
        return 0
    return 0


def after_use(engine, side_id: str, actor, move, slot, is_counter_exec: bool) -> None:
    """技能使用后：rule 4（永久增减）/ rule 5（触发其他槽位）/ rule 9（重置）。"""
    spec = _rule(move)
    if spec is not None:
        rule, p = spec
        if rule == ER_USESELF and len(p) >= 2 and slot is not None:
            delta = p[1]
            # 「应对…：本技能能耗永久+N」→ 仅应对成功时生效（无畏之心）
            if "应对" in (getattr(move, "desc", "") or "") and not is_counter_exec:
                delta = 0
            if delta:
                slot.energy_rule_delta = int(getattr(slot, "energy_rule_delta", 0) or 0) + delta
                engine.log({"kind": "energy_rule_delta", "side": side_id,
                            "skill_id": move.skill_id, "rule": rule,
                            "delta": delta, "total": slot.energy_rule_delta,
                            "evidence": "E0 desc 每次使用后能耗永久变化"})
        elif rule == ER_STRESS and slot is not None:
            # 使用后能耗重置：把计数基线对齐到当前应对成功次数
            slot.energy_rule_reset_at = int(getattr(actor, "counter_successes", 0) or 0)
            slot.energy_rule_delta = 0
            engine.log({"kind": "energy_rule_reset", "side": side_id,
                        "skill_id": move.skill_id,
                        "evidence": "E0 气沉丹田 desc 使用后能耗重置"})
    used_code = engine.data.element_zh2code.get(move.element)
    if used_code is None:
        return
    for ms in getattr(actor, "move_slots", []) or []:
        if ms is slot:
            continue
        sp = _rule(ms.move)
        if not sp:
            continue
        rule2, p2 = sp
        if (rule2 == ER_USESKILL and len(p2) >= 5
                and int(p2[1] or 0) == int(used_code)):
            ms.energy_rule_delta = int(getattr(ms, "energy_rule_delta", 0) or 0) + p2[4]
            engine.log({"kind": "energy_rule_delta", "side": side_id,
                        "skill_id": ms.move.skill_id, "rule": rule2,
                        "delta": p2[4], "total": ms.energy_rule_delta,
                        "trigger_skill": move.skill_id,
                        "evidence": "E0 desc 每使用1次其他系别技能后能耗永久变化"})


def on_counter_success(engine, side_id: str, slot_index: int | None) -> None:
    """应对成功：rule 8（水刃/天洪永久 -N）。rule 9 由 dynamic_delta 累计。"""
    cur = engine.state.sides[side_id].active
    if cur is None or slot_index is None:
        return
    for ms in cur.move_slots:
        if ms.slot_index != slot_index:
            continue
        sp = _rule(ms.move)
        if sp and sp[0] == ER_SELFSTRESS and len(sp[1]) >= 2:
            ms.energy_rule_delta = int(getattr(ms, "energy_rule_delta", 0) or 0) + sp[1][1]
            engine.log({"kind": "energy_rule_delta", "side": side_id,
                        "skill_id": ms.move.skill_id, "rule": sp[0],
                        "delta": sp[1][1], "total": ms.energy_rule_delta,
                        "evidence": "E0 desc 应对成功：本技能能耗永久变化"})
        return


def on_turn_end(engine, side_id: str) -> None:
    """回合末：rule 3（冲撞 回合结束时本技能能耗永久 -1）。"""
    cur = engine.state.sides[side_id].active
    if cur is None or not cur.is_alive():
        return
    for ms in cur.move_slots:
        sp = _rule(ms.move)
        if sp and sp[0] == ER_ROUND and len(sp[1]) >= 2:
            ms.energy_rule_delta = int(getattr(ms, "energy_rule_delta", 0) or 0) + sp[1][1]
            engine.log({"kind": "energy_rule_delta", "side": side_id,
                        "skill_id": ms.move.skill_id, "rule": sp[0],
                        "delta": sp[1][1], "total": ms.energy_rule_delta,
                        "evidence": "E0 冲撞 desc 回合结束时能耗永久-1"})


def on_attacked(engine, side_id: str, target) -> None:
    """被攻击 1 次：rule 26（岩土暴击 本技能能耗永久 -1）。"""
    if target is None:
        return
    for ms in getattr(target, "move_slots", []) or []:
        sp = _rule(ms.move)
        if sp and sp[0] == ER_ATTACKED and len(sp[1]) >= 3:
            ms.energy_rule_delta = int(getattr(ms, "energy_rule_delta", 0) or 0) + sp[1][2]
            engine.log({"kind": "energy_rule_delta", "side": side_id,
                        "skill_id": ms.move.skill_id, "rule": sp[0],
                        "delta": sp[1][2], "total": ms.energy_rule_delta,
                        "evidence": "E0 岩土暴击 desc 每被攻击1次能耗永久-1"})
