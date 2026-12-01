"""全量执行审计：1315 形态 × 特性 + 全部可学技能，逐只在引擎里真实施放。

判级（如实，不虚报）：
- run_ok          真实执行，无未知效果、无未支持规则
- run_partial     执行成功但存在 unknown_effect/effect_unresolved/unsupported_rule/
                  feature_condition_pending（跑了，部分效果未解码）
- error           引擎抛异常（必须为 0，出现即修复）

用法：python3 data_import/run_execution_audit.py [--limit N] [--element 虫]
"""

from __future__ import annotations

import json
import sys
import traceback
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine.state import Action

# effect_failed：单条 effect 抛异常（resolve 不中断技能链）。它是代码缺陷而不是
# "未解码"，同样不能记 ok——应对！阻断的 NameError 曾因此被判 run_ok。
UNKNOWN_MARKS = ("unknown_effect", "effect_unresolved", "unsupported_rule",
                 "feature_condition_pending", "container_branch_pending",
                 "feature_trigger_unknown", "effect_failed")


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--element", default="", help="只审计该系别精灵")
    args = ap.parse_args()

    data = EngineData.load()
    pb = data.petbase
    # 技能池产物（官方 LEVEL_SKILL_CONF + 技能石补充），不运行时读 raw aoe
    pools = json.loads((ROOT / "data" / "game" / "official" / "pet_skill_pools.json")
                       .read_text(encoding="utf-8")).get("pools") or {}
    pets_index = {pid: {"move_pool_ids": ids} for pid, ids in pools.items()}

    forms = list(pb.items())
    if args.element:
        forms = [(k, v) for k, v in forms if args.element in str(v.get("name", "")) or True]
    if args.limit:
        forms = forms[:args.limit]

    results = {}
    errors = []
    n_cast = 0
    for pi, (pid, row) in enumerate(forms):
        species = str(row["id"])
        name = row.get("name")
        element = None
        sdt = row.get("move_type")
        fid = row.get("pet_feature")
        move_ids = (pets_index.get(species) or {}).get("move_pool_ids") or []
        moves = [data.moves[str(x)] for x in move_ids if str(x) in data.moves]

        def fresh_pet() -> CombatantState:
            p = CombatantState(
                instance_id=f"pet-{species}", species_id=species, name=name or species,
                level=60, elements=[],
                base_stats=StatBlock(hp=9999, atk=100, defense=100, spatk=100,
                                     spdef=100, speed=50),
                hp=9999, max_hp=9999, energy=50, max_energy=10,
                consume_role_hp=int(row.get("consume_role_hp") or 1),
                move_slots=[MoveSlot(m, i) for i, m in enumerate(moves)],
            )
            return p

        pet_res = {"feature": fid, "moves": len(moves), "casts": {}}
        try:
            player = fresh_pet()
            foe = CombatantState(
                instance_id="foe", species_id="foe", name="沙包", level=60, elements=[],
                base_stats=StatBlock(hp=99999, atk=50, defense=50, spatk=50, spdef=50, speed=1),
                hp=99999, max_hp=99999, energy=0, max_energy=10,
                move_slots=[MoveSlot(next(iter(data.moves.values())), 0)],
            )
            st = BattleState(battle_id=f"audit-{species}", mode_id="pvp_ranked")
            st.sides["player"] = SideState("player", "攻", [player], 0, 4)
            st.sides["opponent"] = SideState("opponent", "守", [foe], 0, 4)
            st.field = FieldState()
            engine = BattleEngine(st, data, seed=1)
            engine.battle_start()

            # 特性执行状态（battle_start 已触发 on_enter）；门控判定优先于 active
            feat_events = [e["kind"] for e in st.events]
            if fid and str(fid) in data.features:
                if "feature_condition_pending" in feat_events:
                    pet_res["feature_run"] = "gated"
                elif "container_branch_pending" in feat_events:
                    pet_res["feature_run"] = "gated_branch"
                elif "feature_trigger" in feat_events or "container_payload" in feat_events:
                    pet_res["feature_run"] = "active"
                elif "feature_passive_present" in feat_events or "feature_trigger_unknown" in feat_events:
                    pet_res["feature_run"] = "unknown"
                else:
                    pet_res["feature_run"] = "passive_ok"

            # 逐技能真实施放
            for si, slot in enumerate(player.move_slots):
                mark = "run_ok"
                unknown = 0
                player.energy = 50
                player.hp = player.max_hp
                player.statuses.clear()
                player.active_buffs.clear()
                player.stages.clear()
                player.cooldowns.clear()
                # 沙包状态也重置：避免前一技能的毒/冻结污染后一技能的按层缩放判定
                foe.hp = foe.max_hp
                foe.statuses.clear()
                foe.active_buffs.clear()
                foe.stages.clear()
                foe.energy = 0
                n0 = len(st.events)
                try:
                    engine._execute_action("player", Action("move", move_slot=slot.slot_index),
                                           "opponent", Action("gather"), is_first=True)
                except Exception as exc:
                    mark = "error"
                    errors.append({"pet": species, "name": name, "skill": slot.move.skill_id,
                                   "err": f"{type(exc).__name__}: {exc}",
                                   "tb": traceback.format_exc().splitlines()[-3:]})
                for e in st.events[n0:]:
                    if e.get("kind") in UNKNOWN_MARKS:
                        unknown += 1
                if mark == "run_ok" and unknown:
                    mark = "run_partial"
                pet_res["casts"][slot.move.skill_id] = {"mark": mark, "unknown": unknown,
                                                        "name": slot.move.name_zh}
                n_cast += 1
        except Exception as exc:
            mark = "error"
            errors.append({"pet": species, "name": name,
                           "err": f"{type(exc).__name__}: {exc}",
                           "tb": traceback.format_exc().splitlines()[-3:]})
        pet_res["verdict"] = ("error" if any(c["mark"] == "error" for c in pet_res["casts"].values())
                              else "run_partial" if any(c["mark"] == "run_partial" for c in pet_res["casts"].values())
                              else "run_ok")
        results[species] = pet_res
        if args.limit and pi + 1 >= args.limit:
            break

    # ---- 汇总 ----
    per_skill = {}
    for pid, r in results.items():
        for sid, c in r["casts"].items():
            per_skill.setdefault(sid, {"name": c["name"], "marks": Counter()})
            per_skill[sid]["marks"][c["mark"]] += 1
    cast_marks = Counter()
    for sid, s in per_skill.items():
        cast_marks.update(s["marks"])
    feat_runs = Counter(r.get("feature_run") for r in results.values() if r.get("feature_run"))

    summary = {
        "forms": len(results),
        "casts": n_cast,
        "cast_marks": dict(cast_marks),
        "feature_runs": dict(feat_runs),
        "verdicts": Counter(r["verdict"] for r in results.values()),
        "error_count": len(errors),
    }
    out = ROOT / "data" / "execution_audit.json"
    out.write_text(json.dumps({"summary": summary, "errors": errors,
                               "per_skill": {k: {**v, "marks": dict(v["marks"])}
                                             for k, v in per_skill.items()},
                               "pets": results}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    print(f"\n错误明细 {len(errors)} 条:")
    for e in errors[:10]:
        print(f"  {e['pet']} {e['name']} 技能{e['skill']}: {e['err']}")
    print(f"→ {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
