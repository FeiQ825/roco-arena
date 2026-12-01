"""全表特性运行时冒烟：每条特性跑 battle_start + 2 回合，记录异常与未解析事件。

目的：证明 597 条特性（含不可达段）在引擎里都有可执行入口，而不是只做段位归因。
输出：data/game/official/feature_smoke.json + 控制台摘要
"""

from __future__ import annotations

import json
import sys
import traceback
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock, Action)
from roco_arena.engine.panel import panel_from_petbase

OFF = ROOT / "data" / "game" / "official"
OUT = OFF / "feature_smoke.json"

# effect_failed：单条 effect 抛异常（resolve 不中断）。是代码缺陷而不是"未解码"，
# 同样不能记 ok。
UNRESOLVED = {"unknown_effect", "effect_unresolved", "unsupported_rule",
              "feature_trigger_unknown", "feature_trigger_pending",
              "container_branch_pending", "unknown_feature_ref", "effect_failed"}


def _owner(data, fid: str) -> str | None:
    """形态引用：pet_feature / pet_chaos_feature / pet_glass_feature（含列表）。"""
    for pid, row in data.petbase.items():
        for key in ("pet_feature", "pet_chaos_feature", "pet_glass_feature"):
            val = row.get(key)
            ids = ([str(x) for x in val] if isinstance(val, list)
                   else ([str(val)] if val else []))
            if fid in ids:
                return str(pid)
    return None


def _pet(data, pid, iid, moves):
    row = data.petbase.get(pid) or {}
    panel = panel_from_petbase(row, 60)
    return CombatantState(
        instance_id=iid, species_id=pid, name=row.get("name") or pid, level=60,
        elements=[], ability_id=str(row.get("pet_feature") or "") or None,
        base_stats=StatBlock(hp=panel["hp"], atk=panel["attack"],
                            defense=panel["defense"],
                            spatk=panel["special_attack"],
                            spdef=panel["special_defense"],
                            speed=panel["speed"]),
        hp=panel["hp"], max_hp=panel["hp"], energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)])


def main() -> int:
    data = EngineData.load()
    feats = json.loads((OFF / "features.json").read_text(encoding="utf-8"))["features"]
    report = {}
    exceptions = []
    unresolved = Counter()
    for f in feats:
        fid = f["feature_id"]
        pid = _owner(data, fid)
        # 无形态引用（旧特性/boss 占位）→ 虚拟形态，仍按 ability_id 跑特性运行时
        spawn = pid or "3001"
        pool = [m for m in (data.pet_skill_pools or {}).get(spawn, [])
                if m in data.moves][:4] or ["7020360"]
        a = _pet(data, spawn, "a", pool)
        a.ability_id = fid
        b = _pet(data, "3002", "b", ["7020360"])
        st = BattleState(battle_id="smoke", mode_id="1001")
        st.sides["player"] = SideState("player", "A", [a], 0, 4)
        st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
        st.field = FieldState()
        try:
            eng = BattleEngine(st, data, seed=7)
            eng.max_turns = 4
            eng.battle_start()
            for _ in range(2):
                eng.step(Action("move", move_slot=0), Action("gather"))
        except Exception:
            err = traceback.format_exc().splitlines()[-1][:200]
            report[fid] = {"ok": False, "error": err}
            exceptions.append((fid, err))
            continue
        bad = []
        for e in st.events:
            k = e.get("kind")
            if k in UNRESOLVED:
                unresolved[(k, str(e.get("effect_id") or e.get("rule") or "")[:24])] += 1
                bad.append(k)
        report[fid] = {"ok": not bad, "owner": pid,
                       "events": len(st.events), "unresolved": sorted(set(bad))}

    summary = {
        "features": len(report),
        "ok": sum(1 for v in report.values() if v.get("ok")),
        "failed": sum(1 for v in report.values() if not v.get("ok")),
        "exceptions": len(exceptions),
        "unresolved_top": [{"kind": k, "id": i, "count": n}
                           for (k, i), n in unresolved.most_common(20)],
    }
    OUT.write_text(json.dumps({"summary": summary, "features": report},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    for fid, err in exceptions[:10]:
        print("EXC", fid, err)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
