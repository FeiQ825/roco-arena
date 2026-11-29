"""真实 PVP 自对弈验证：双方均由策略操控，全程走引擎战斗管线。

策略（双方一致，主动对战而非随机）：
- 逐技能评分 = 期望伤害（威力 × 克制倍率 × 攻面板），取最高且能量可支付的
- 无可支付技能 → 聚能
- 当前精灵最优伤害 < 60 且替补对敌克制 ×2 → 换人
输出：console 叙事 + data/selfplay_battle_log.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine.state import Action


def build_pet(data, pid: str, slot_moves: int = 4) -> CombatantState:
    row = data.petbase[pid]
    idx_path = ROOT / "data" / "raw" / "aoe" / "PetSkillIndex.json"
    idx = json.loads(idx_path.read_text(encoding="utf-8"))
    pets_index = {str(e["pet_id"]): e for e in idx.get("entries", [])}
    pool = [str(x) for x in (pets_index.get(pid) or {}).get("move_pool_ids") or []]
    moves = [data.moves[x] for x in pool if x in data.moves][:slot_moves]
    if not moves:
        moves = [next(iter(data.moves.values()))]
    # 形态系别来自官方 main/sub_type（pet_elements.json）；attribute_names 是六维不是系别
    elems = (data.pet_elements or {}).get(str(pid)) or []
    return CombatantState(
        instance_id=f"p{pid}", species_id=pid, name=row.get("name") or pid,
        level=60,
        elements=list(elems),
        base_stats=StatBlock(
            hp=int(row.get("hp_max_race") or 100) * 3,
            atk=int(row.get("phy_attack_race") or 50),
            defense=int(row.get("phy_defence_race") or 50),
            spatk=int(row.get("spe_attack_race") or 50),
            spdef=int(row.get("spe_defence_race") or 50),
            speed=int(row.get("speed_race") or 50),
        ),
        hp=int(row.get("hp_max_race") or 100) * 3,
        max_hp=int(row.get("hp_max_race") or 100) * 3,
        energy=6, max_energy=int(row.get("max_energy") or 10),
        consume_role_hp=int(row.get("consume_role_hp") or 1),
        move_slots=[MoveSlot(m, i) for i, m in enumerate(moves)],
    )


def element_of(data, pet: CombatantState) -> str | None:
    elems = (data.pet_elements or {}).get(str(pet.species_id)) or []
    return elems[0] if elems else None


def choose(engine: BattleEngine, side: str, data) -> Action:
    st = engine.state
    me = st.sides[side]
    foe = st.sides[st.opponent_of(side)]
    legal = engine.legal_actions(side)
    gathers = [a for a in legal if a.kind == "gather"]
    moves = [a for a in legal if a.is_move]
    if not moves:
        return gathers[0] if gathers else (legal[0] if legal else Action("wait"))
    best, best_score = None, -1.0
    for a in moves:
        slot = next((s for s in me.active.move_slots if s.slot_index == a.move_slot), None)
        if slot is None:
            continue
        mv = slot.move
        power = (mv.power_params or [0])[0]
        tm = data.type_chart.multiplier(mv.element, foe.active.elements)
        score = power * tm
        if score > best_score:
            best, best_score = a, score
    if best is None:
        return gathers[0] if gathers else Action("wait")
    slot = next(s for s in me.active.move_slots if s.slot_index == best.move_slot)
    if me.active.energy < engine._energy_cost(me.active, slot.move):
        return gathers[0] if gathers else Action("wait")
    # 换人判断：当前最优太弱且替补有克制
    if best_score < 60:
        for a in legal:
            if a.is_switch:
                cand = me.team[a.switch_slot]
                adv = max((data.type_chart.multiplier(m.element, foe.active.elements)
                           for m in (mm.move for mm in cand.move_slots)), default=1.0)
                if adv >= 2.0:
                    return a
    return best


def main() -> int:
    data = EngineData.load()
    team_a_ids = ["3236", "3369", "3474", "3005", "3002", "3320"]  # 非镜像：幻系星陨队
    team_b_ids = ["3001", "3002", "3370", "3473", "3005", "3320"]  # 均衡队

    def team(ids):
        return [build_pet(data, i) for i in ids]

    ta, tb = team(team_a_ids), team(team_b_ids)
    st = BattleState(battle_id="selfplay-1", mode_id="1001")   # 闪耀大赛 profile
    st.sides["player"] = SideState("player", "星陨队", ta, 0, 4)
    st.sides["opponent"] = SideState("opponent", "镜像队", tb, 0, 4)
    st.field = FieldState()
    engine = BattleEngine(st, data, seed=20261128)
    engine.battle_start()

    narrative = []
    turns = 0
    while not st.finished and turns < engine.max_turns:
        ap = choose(engine, "player", data)
        ao = choose(engine, "opponent", data)
        n0 = len(st.events)
        engine.step(ap, ao)
        turns += 1
        # 本回合叙事
        for e in st.events[n0:]:
            k = e.get("kind")
            if k == "move_used":
                narrative.append(f"T{st.turn} [{e['side']}] {e['name_zh']}")
            elif k == "damage_dealt":
                narrative.append(f"      → 伤害 {e['amount']}（克制x{e['type_mult']}）")
            elif k == "faint":
                narrative.append(f"  ✖ 力竭：{e['instance_id']}")
            elif k == "star_fall_grant":
                narrative.append(f"      ★ 星陨 +{e['stacks']} 层")
            elif k == "star_fall_trigger":
                narrative.append(f"      ★ 星陨触发：消耗 {e['stacks_consumed']} 层（幻系伤害）")
            elif k == "counter_success":
                narrative.append(f"  ⚔ 应对成功 [{e['side']}]（{e.get('counter_types')}）")
            elif k == "switch_in":
                narrative.append(f"  ⇄ 换入 {e['instance_id']}")

    winner = st.winner
    print("\n".join(narrative[-60:]))
    print(f"\n=== 战斗结束：胜方={winner}，回合={st.turn} ===")
    counts = {}
    for e in st.events:
        k = e.get("kind")
        counts[k] = counts.get(k, 0) + 1
    mech = {k: v for k, v in counts.items() if k in (
        "star_fall_grant", "star_fall_trigger", "counter_success", "counter_mode",
        "feature_trigger", "feature_condition_pending", "buff_applied",
        "stat_changed", "heal", "energy_gained", "faint")}
    print("机制触发统计:", json.dumps(mech, ensure_ascii=False))

    out = ROOT / "data" / "selfplay_battle_log.json"
    out.write_text(json.dumps({"turns": st.turn, "winner": winner,
                               "mechanics": mech, "events": st.events},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"→ {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
