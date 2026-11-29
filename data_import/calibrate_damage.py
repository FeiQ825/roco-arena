"""伤害公式标定：真实 25 回合 PVP 样本 × 候选公式（roco-showdown 参考，假设）。

样本：data/protocol/replays/（33 笔 DAMAGE 事件 + ZONE_BATTLE_ENTER 面板转储）
面板：attribute_info 各维 base_value（物攻74/魔攻176/物防113/魔防182 等真实面板）
候选公式（社区参考，E-假设，待样本裁决）：
  等级系数 = (等级×0.45 + 10) / 41        （60 级 → 37/41）
  显示威力 = round(威力 × 本系加成 × 克制倍率)
  伤害     = floor(round(攻击 × 显示威力 × 等级系数) ÷ 防御) × 最终乘区
  本系 1.25 / 克制 ×2 / 被克 ×0.5（与 BATTLE_GLOBAL restraint_percent=10000/5000 加成制互证）
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPLAYS = ROOT / "data" / "protocol" / "replays"


def parse_enter_panels(txt: str) -> dict[str, dict]:
    """从 enter 文本转储解析 pet_id → 面板/系别。

    块结构（兄弟关系，非嵌套）：pets { battle_inside_pet_info{pet_id…}
    battle_common_pet_info{attribute_info 六维面板…} }——按 pets 条目整体解析。
    """
    pets: dict[str, dict] = {}
    for m in re.finditer(r"pets \{\n(.*?)\n        \}", txt, re.S):
        block = m.group(1)
        pid = re.search(r"pet_id: (\d+)", block)
        if not pid:
            continue
        pet = {"pet_id": pid.group(1)}
        sdt = re.search(r"skill_dam_type: \w+\((\d+)\)", block)
        pet["dam_type"] = int(sdt.group(1)) if sdt else None
        for stat in ("attack", "special_attack", "defense", "special_defense"):
            sm = re.search(stat + r" \{[^}]*?base_value: (\d+)", block)
            if sm:
                pet[stat] = int(sm.group(1))
        pets[pet["pet_id"]] = pet
    return pets


def main() -> int:
    txt = (REPLAYS / "pvp_25round_enter.txt").read_text(encoding="utf-8")
    panels = parse_enter_panels(txt)
    print(f"enter 面板解析: {len(panels)} 只")
    recs = json.loads((REPLAYS / "pvp_25round_damage_records.json").read_text(encoding="utf-8"))
    sk = json.loads((ROOT / "data" / "raw" / "current_version" / "SKILL_CONF.json")
                    .read_text(encoding="utf-8"))["RocoDataRows"]

    mult = {1: 2.0, 0: 1.0, -1: 0.5}
    SAME = 1.25
    lvl_coef = (60 * 0.45 + 10) / 41.0

    rows = []
    for r in recs:
        if r["type"] != "DAMAGE":
            continue
        sid = r["source_id"][0]
        # 协议 source_id 为 9 位 pet-skill id（如 717020000），技能表为前 7 位
        skill = None
        for cand in (sid, sid[:7], sid[:6], str(int(sid) // 100)):
            if cand in sk:
                skill = sk[cand]
                break
        if skill is None:
            continue   # buff 来源（中毒 tick 等）单独核对
        caster = panels.get(r["caster_id"][0], {})
        target = panels.get(r["target_id"][0], {})
        if not caster or not target:
            continue
        physical = (skill.get("damage_type") == 2)
        atk = caster.get("attack") if physical else caster.get("special_attack")
        dfn = target.get("defense") if physical else target.get("special_defense")
        if not atk or not dfn:
            continue
        power = (skill.get("dam_para") or [0])[0]
        restraint = int(r["restraint_type"][0])
        rm = mult.get(restraint, 1.0)
        same = (caster.get("dam_type") == skill.get("skill_dam_type"))
        same_m = SAME if same else 1.0
        disp = round(power * same_m * rm)
        pred = math.floor(round(atk * disp * lvl_coef) / dfn)
        actual = int(r["original_damage"][0])
        rows.append({"skill": skill.get("name"), "power": power, "restraint": restraint,
                     "same": same, "atk": atk, "def": dfn, "pred": pred,
                     "actual": actual, "ratio": round(actual / pred, 4) if pred else None})

    print(f"\n公式检验样本: {len(rows)}（物理按物攻/物防，魔法按魔攻/魔防）")
    exact = sum(1 for x in rows if x["pred"] == x["actual"])
    print(f"精确一致: {exact}/{len(rows)}")
    for x in rows:
        flag = "✓" if x["pred"] == x["actual"] else f"×ratio={x['ratio']}"
        print(f"  {x['skill']:<8} 威力{x['power']:>4} 克制{x['restraint']:>2} 本系{int(x['same'])} "
              f"atk={x['atk']:>4} def={x['def']:>4} pred={x['pred']:>5} actual={x['actual']:>5} {flag}")
    (ROOT / "data" / "protocol" / "replays" / "calibration_result.json").write_text(
        json.dumps({"lvl_coef": lvl_coef, "rows": rows}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    return 0


if __name__ == "__main__":
    main()
