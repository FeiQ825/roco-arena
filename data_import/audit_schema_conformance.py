"""Schema 一致性审计：校验所有 BUFFBASE 行是否符合族 schema。

这是「数据驱动」的运维保障：策划改表后跑一次，结构不符立刻暴露，
而不是等运行时静默错读。

检查项：
1. arity —— 参数组数是否够 schema 声明
2. 引用有效性 —— schema 里 ref/payload 位指向的 id 是否真的存在于 buff/effect 表
3. 未声明族 —— 有引用行但还没有 schema 的族（按被引用行数排序 = 实现优先级）

用法：python3 data_import/audit_schema_conformance.py
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from roco_arena.engine import EngineData


def main() -> int:
    data = EngineData.load()
    schemas = getattr(data, "buff_family_schemas", None) or {}
    # 哪些 buff 被技能/特性真实引用
    used: Counter = Counter()
    for s in list(data.moves.values()) + list(data.features.values()):
        for ref in s.effects or []:
            used[str(ref.get("effect_id"))] += 1

    mismatch: list[dict] = []
    bad_ref: list[dict] = []
    covered_rows = 0
    undeclared = Counter()
    undeclared_used = Counter()

    for base_id, base in data.buff_bases.items():
        order = int(base.get("buffbase_order") or 0)
        params = [(p.get("params") or []) for p in base.get("buffbase_param") or []]
        sch = schemas.get(str(order))
        if not sch:
            n_used = sum(used.get(bid, 0) for bid, b in data.buffs.items()
                         if str(base_id) in {str(x) for x in (b.get("buff_base_ids") or [])})
            undeclared[order] += 1
            if n_used:
                undeclared_used[order] += 1
            continue
        need = int(sch.get("arity") or 0)
        if len(params) < need:
            mismatch.append({"base": base_id, "order": order,
                             "need": need, "have": len(params)})
            continue
        covered_rows += 1
        # 引用有效性
        for op in sch.get("ops") or []:
            for key in ("ref", "payload"):
                if key not in op:
                    continue
                try:
                    idx = int(op[key])
                    val = params[idx][0]
                except (IndexError, TypeError, ValueError):
                    continue
                if val is None:
                    continue
                val_s = str(val)
                if val_s not in data.buffs and val_s not in data.effects:
                    bad_ref.append({"base": base_id, "order": order,
                                    "param": idx, "value": val_s})

    total = len(data.buff_bases)
    print(f"BUFFBASE 总行 {total}")
    print(f"schema 已声明族覆盖 {covered_rows} 行（{covered_rows/total:.1%}）")
    print(f"结构不符（arity）: {len(mismatch)} 行")
    for m in mismatch[:10]:
        print(f"  base {m['base']} order {m['order']}: 需要 {m['need']} 组，实际 {m['have']}")
    print(f"引用无效（ref/payload 指向不存在的 id）: {len(bad_ref)} 行")
    for b in bad_ref[:10]:
        print(f"  base {b['base']} order {b['order']} param[{b['param']}] = {b['value']}")
    print(f"\n未声明族: {len(undeclared)} 族 / {sum(undeclared.values())} 行")
    print("按被引用行数排序（实现优先级）：")
    for order, n in undeclared_used.most_common(12):
        print(f"  order {order:>3}  被引用 {n:>3} 行 / 总 {undeclared[order]:>4} 行")

    out = {"total_rows": total, "declared_rows": covered_rows,
           "arity_mismatch": mismatch, "bad_refs": bad_ref,
           "undeclared_families": dict(undeclared_used)}
    (ROOT / "data" / "schema_conformance.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n→ data/schema_conformance.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
