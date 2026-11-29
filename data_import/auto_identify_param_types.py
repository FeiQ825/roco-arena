"""族参数位「类型」识别器（工业化的核心）——不靠 desc 数字，靠数据自证。

思路：参数位里的值本身会暴露类型：
- 值在 BUFF_CONF 里          → buff_ref（payload，可直接接 apply_buff op）
- 值在 EFFECT_CONF 里        → effect_ref（payload，接 resolve op）
- 值在 SKILL_CONF 里         → skill_ref（作用目标技能）
- 同族多行该位 = 1..20 且互不相同 → element_code（系别码）
- 值恒为 0 / None            → empty（占位）
- 小正整数（1..10）           → count / mode / stacks 之一
- 大整数（≥100 且非引用）      → value_bp（万分比）或 turns

按「结构签名」聚类后，每族给出参数位类型模板 + 可直接落地的 op 建议。
输出 data/family_param_types.json，用于批量生成 schema。

用法：
  python3 data_import/auto_identify_param_types.py
  python3 data_import/auto_identify_param_types.py --family 115
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from roco_arena.engine import EngineData

ELEMENT_CODES = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20}


def classify_pos(values: list, data: EngineData) -> tuple[str, dict]:
    """对某个参数位在整族里的取值分布分类。"""
    vals = [v for v in values if v is not None]
    if not vals:
        return "empty", {}
    uniq = set(vals)
    n = len(vals)
    ref_buff = sum(1 for v in vals if isinstance(v, int) and str(v) in data.buffs)
    ref_eff = sum(1 for v in vals if isinstance(v, int) and str(v) in data.effects)
    ref_skill = sum(1 for v in vals if isinstance(v, int) and str(v) in data.moves)
    zeros = sum(1 for v in vals if v == 0)
    ints = [v for v in vals if isinstance(v, int) and v != 0]

    if ref_buff / n >= 0.5:
        return "buff_ref", {"hit": ref_buff, "n": n}
    if ref_eff / n >= 0.5:
        return "effect_ref", {"hit": ref_eff, "n": n}
    if ref_skill / n >= 0.5:
        return "skill_ref", {"hit": ref_skill, "n": n}
    if zeros == n:
        return "empty", {"n": n}
    if uniq <= ELEMENT_CODES and len(uniq) >= 2 and all(1 <= v <= 20 for v in uniq):
        return "element_code", {"uniq": sorted(uniq), "n": n}
    if ints and all(1 <= v <= 10 for v in ints) and len(uniq) <= 4:
        return "small_count", {"uniq": sorted(uniq), "n": n}
    if ints and all(abs(v) >= 100 or v in (-1, -2, -3) for v in ints):
        return "value_bp", {"uniq": sorted(ints)[:6], "n": n}
    return "mixed", {"uniq": sorted(uniq)[:6], "n": n}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--family", type=int, default=None)
    args = ap.parse_args()

    data = EngineData.load()
    declared = {int(k) for k in (data.buff_family_schemas or {})}

    fam_rows: dict[int, list[str]] = defaultdict(list)
    for bid, base in data.buff_bases.items():
        order = int(base.get("buffbase_order") or 0)
        if order in declared:
            continue
        if args.family is not None and order != args.family:
            continue
        fam_rows[order].append(str(bid))

    results: dict[str, dict] = {}
    for order in sorted(fam_rows, key=lambda o: -len(fam_rows[o])):
        base_ids = fam_rows[order]
        max_len = 0
        rows = []
        for bid in base_ids:
            base = data.buff_bases.get(bid) or {}
            grp = [(p.get("params") or []) for p in (base.get("buffbase_param") or [])]
            rows.append(grp)
            max_len = max(max_len, len(grp))
        # 逐位分类（多位参数组取组内各位置分别分类）
        pos_types: dict[int, dict] = {}
        for idx in range(max_len):
            values = []
            for grp in rows:
                if idx < len(grp) and grp[idx]:
                    values.append(grp[idx][0])
            if not values:
                continue
            t, meta = classify_pos(values, data)
            pos_types[idx] = {"type": t, **meta}
        # 结构签名（前 6 位的类型串）
        sig = tuple(f"{i}:{pos_types[i]['type']}" for i in sorted(pos_types)[:6])

        # 可落地性评估：有 buff_ref/effect_ref 且模式稳定 → automatable
        has_ref = any(v["type"] in ("buff_ref", "effect_ref") for v in pos_types.values())
        stable = sum(1 for v in pos_types.values()
                     if v["type"] != "mixed") / max(1, len(pos_types))
        results[str(order)] = {
            "rows": len(base_ids),
            "pos": pos_types,
            "signature": "|".join(sig),
            "has_payload_ref": has_ref,
            "type_stability": round(stable, 2),
            "automatable": bool(has_ref and stable >= 0.7),
        }

    # 汇总
    auto = [o for o, r in results.items() if r["automatable"]]
    print(f"未声明族 {len(results)} 个；结构稳定且有 payload 引用 → 可自动落地 {len(auto)} 个\n")
    print(f"{'order':<6}{'行':<4}{'稳定':<6}{'可自动':<7}参数位类型")
    for order, r in sorted(results.items(), key=lambda x: (-x[1]["automatable"], -x[1]["rows"])):
        pos = "; ".join(f"[{i}]={v['type']}" for i, v in list(r["pos"].items())[:6])
        print(f"{order:<6}{r['rows']:<4}{r['type_stability']:<6}{'✓' if r['automatable'] else '-':<7}{pos[:96]}")

    out = ROOT / "data" / "family_param_types.json"
    out.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
