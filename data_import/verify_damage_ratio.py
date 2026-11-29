"""比值对账：同一 caster→target 的多笔伤害互相除，消掉未知的对手防御。

原理（用户指出协议只能抓到自己侧，对手面板不可得）：
  同 caster 打同 target 两次，dmg = round(atk×power×coeff)/def×乘区
  → dmg1/dmg2 = (power1×乘区1)/(power2×乘区2)   （atk/coeff/def 全部约掉）

验证目标：威力 / 克制倍率 / 本系加成 的结构是否正确。
输出：每组的实际比值 vs 预测比值 + 偏差。

用法：python3 data_import/verify_damage_ratio.py
"""

from __future__ import annotations

import json
import math
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPLAYS = ROOT / "data" / "protocol" / "replays"

RESTRAINT = {1: 2.0, 0: 1.0, -1: 0.5}
STAB = 1.25


def main() -> int:
    recs = json.loads((REPLAYS / "pvp_25round_damage_records.json")
                      .read_text(encoding="utf-8"))
    sk = json.loads((ROOT / "data" / "raw" / "current_version" / "SKILL_CONF.json")
                    .read_text(encoding="utf-8"))["RocoDataRows"]

    # 只看技能直接伤害（source 能映射到技能表）
    rows = []
    for r in recs:
        if r["type"] != "DAMAGE" or r.get("is_hit", ["true"])[0] != "true":
            continue
        sid = r["source_id"][0]
        skill = None
        for cand in (sid, sid[:7], sid[:6], str(int(sid) // 100)):
            if cand in sk:
                skill = sk[cand]
                break
        if skill is None:
            continue                       # buff 伤害（中毒 tick 等）不参与
        power = (skill.get("dam_para") or [0])[0]
        if not power:
            continue
        restraint = int(r["restraint_type"][0])
        crit = r.get("is_critical", ["false"])[0] == "true"
        rows.append({
            "caster": r["caster_id"][0], "target": r["target_id"][0],
            "skill": skill.get("name"), "skill_id": sid[:7],
            "power": power, "restraint": restraint,
            "mult": RESTRAINT.get(restraint, 1.0) * (2.0 if crit else 1.0),
            "damage": int(r["original_damage"][0]),
        })

    print(f"技能伤害记录: {len(rows)} 笔")
    groups: dict[tuple, list] = {}
    for x in rows:
        groups.setdefault((x["caster"], x["target"]), []).append(x)

    pairs = 0
    ok = 0
    print("\n=== 同对手比值对账（预测 = 威力×克制之比）===")
    for (caster, target), items in sorted(groups.items()):
        if len(items) < 2:
            continue
        for a, b in combinations(items, 2):
            if a["damage"] == 0 or b["damage"] == 0:
                continue
            pairs += 1
            actual = a["damage"] / b["damage"]
            pred = (a["power"] * a["mult"]) / (b["power"] * b["mult"])
            dev = abs(actual - pred) / pred if pred else 9.9
            mark = "✓" if dev <= 0.08 else f"×dev={dev:.1%}"
            if dev <= 0.08:
                ok += 1
            print(f"  {a['skill']}(p{a['power']}×{a['mult']:g}) {a['damage']} vs "
                  f"{b['skill']}(p{b['power']}×{b['mult']:g}) {b['damage']} | "
                  f"实际 {actual:.3f} 预测 {pred:.3f} {mark}")

    print(f"\n比值吻合（±8%）: {ok}/{pairs}")
    print("说明：比值消掉了 atk/def/等级系数，验证的是威力×克制×本系结构；")
    print("      ±8% 容差来自整数取整与可能的本系差异（本系需 caster 系别，协议无）。")
    (REPLAYS / "damage_ratio_result.json").write_text(
        json.dumps({"pairs": pairs, "ok": ok}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
