#!/usr/bin/env python3
"""官方系别克制矩阵 → data/game/official/type_chart.json。

主源（E0）：`data/game/official/type_restraint_official.yaml`
  = 当前版本 TYPE_DICTIONARY 解码；`type_restraint{N}=本系攻击N系`，
  1=克制、-1=抵抗、缺省=普通；id 与 SkillDamType 一致。
倍率（E0）：`data/raw/current_version/BATTLE_GLOBAL_CONFIG.json`
  restraint=1.0 / double_restraint=2.0 / triple_restraint=3.0
  restrained=0.5 / double_restrained=0.75 / triple_restrained=0.99

输出：
    elements: [{zh, en, code(SkillDamType), order}]
    single:   {defender_zh: {attacker_zh: 2.0 | 0.5}}
    multipliers: 官方倍率常量

双系叠加（官方只有倍率常量，没有逐项相乘字段）：
* 纯克制：1 个 → 2.0，2 个 → 3.0，3 个 → 3.0；
* 纯抵抗：1 个 → 0.5，2 个 → 0.75，3 个 → 0.99；
* 混合：克制倍率 × 抵抗倍率（如 1 克 1 抗 = 1.0），标注为推断。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import yaml

from _common import ROOT, CV, OFF, load_table, dump_official  # noqa: E402
MATRIX = OFF / "type_restraint_official.yaml"
OUT = OFF / "type_chart.json"
GLOBAL = CV / "BATTLE_GLOBAL_CONFIG.json"

# SkillDamType（element_codes.yaml，E0）
EN = {
    1: "none", 2: "normal", 3: "grass", 4: "fire", 5: "water", 6: "light",
    7: "earth", 8: "stone", 9: "ice", 10: "dragon", 11: "electric",
    12: "toxic", 13: "insect", 14: "fighting", 15: "wing", 16: "fairy",
    17: "ghost", 18: "dark", 19: "mechanic", 20: "phantom",
}


def load_global() -> dict[str, int]:
    rows = load_table("BATTLE_GLOBAL_CONFIG")
    return {r["key"]: int(r["num"]) for r in rows.values() if "restrain" in str(r.get("key", ""))}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--matrix", type=Path, default=MATRIX)
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args()

    doc = yaml.safe_load(args.matrix.read_text(encoding="utf-8"))
    types = {int(k): v for k, v in (doc.get("types") or {}).items()}

    elements = []
    for tid in sorted(types):
        row = types[tid]
        elements.append({
            "zh": row.get("short") or row.get("name"),
            "en": EN.get(tid, f"type{tid}"),
            "code": tid,
            "order": tid,
            "deprecated": tid == 7,
        })
    zh = {e["code"]: e["zh"] for e in elements if not e.get("deprecated")}

    single: dict[str, dict[str, float]] = {}
    for att_id, row in types.items():
        if att_id not in zh:
            continue
        for def_id, v in (row.get("restraint") or {}).items():
            d = int(def_id)
            if d not in zh:
                continue
            single.setdefault(zh[d], {})[zh[att_id]] = 2.0 if int(v) > 0 else 0.5

    g = load_global()
    mult = {
        "restraint": g["restraint_percent"] / 10000.0,
        "double_restraint": g["double_restraint_percent"] / 10000.0,
        "triple_restraint": g["triple_restraint_percent"] / 10000.0,
        "restrained": g["restrained_percent"] / 10000.0,
        "double_restrained": g["double_restrained_percent"] / 10000.0,
        "triple_restrained": g["triple_restrained_percent"] / 10000.0,
    }
    payload = {
        "schema_version": 1,
        "source": {
            "matrix": "data/game/official/type_restraint_official.yaml（TYPE_DICTIONARY 当前版本解码，E0）",
            "multipliers": "data/raw/current_version/BATTLE_GLOBAL_CONFIG.json（E0）",
        },
        "evidence": "E0",
        "elements": elements,
        "single": single,
        "multipliers": mult,
        "dual_rule": {
            "pure_restraint": {"1": mult["double_restraint"], "2": mult["triple_restraint"], "3": mult["triple_restraint"]},
            "pure_restrained": {"1": mult["restrained"], "2": mult["double_restrained"], "3": mult["triple_restrained"]},
            "mixed": "克制倍率 × 抵抗倍率（官方无常量，推断）",
        },
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {args.out} ({len(elements)} types, {sum(len(v) for v in single.values())} relations)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
