"""PETBASE_CONF 当前版本解码 → data/game/official/petbase.json（1315 只官方形态）

来源：decode_bindata.py 解码的当前版本 PETBASE_CONF（schema 驱动，E0）。
对账结论（docs/数据与解码.md）：169 只官方真实平衡调整、40 只占位修正、+250 新精灵。

合并策略：
- 当前版本解码为权威（六维/特性/逐精灵 max_energy/consume_role_hp/critical_dam）
- SUM_race 当前 schema 已移除 → 由六维计算
- base_point_limit / nature_ids 等当前 schema 缺失的字段 → aoe 快照回填（同 id 才回填，标注 legacy）

用法：python3 data_import/import_petbase_current.py <decoded PETBASE_CONF.json>
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CANON = ROOT / "data" / "game" / "official" / "petbase.json"
AOE = ROOT / "data" / "raw" / "aoe" / "BinData" / "PETBASE_CONF.json"
RAW_DIR = ROOT / "data" / "raw" / "current_version"

# 回填字段：当前 schema 移除但引擎/测试仍使用的
LEGACY_FILL = ["base_point_limit", "nature_ids"]


def main() -> int:
    src = Path(sys.argv[1])
    cur = json.loads(src.read_text(encoding="utf-8"))["RocoDataRows"]
    aoe = json.loads(AOE.read_text(encoding="utf-8"))["RocoDataRows"]

    rows: dict[str, dict] = {}
    n_filled = 0
    for k, r in cur.items():
        row = dict(r)
        six = [row.get(x) for x in ("hp_max_race", "phy_attack_race", "spe_attack_race",
                                    "phy_defence_race", "spe_defence_race", "speed_race")]
        if all(isinstance(v, int) for v in six):
            row["SUM_race"] = sum(six)
        legacy_src = aoe.get(k)
        if legacy_src:
            for f in LEGACY_FILL:
                if f not in row and f in legacy_src:
                    row[f] = legacy_src[f]
                    n_filled += 1
        rows[k] = row

    doc = {
        "schema_version": 2,
        "source": "当前版本 BinData 解码 PETBASE_CONF（decode_bindata.py，schema 驱动，E0）"
                  " + aoe 快照 legacy 字段回填",
        "retrieved": "2026-11-28",
        "counts": {
            "rows": len(rows),
            "legacy_filled": n_filled,
            "with_feature": sum(1 for r in rows.values() if r.get("pet_feature")),
        },
        "note": "169 只官方平衡调整 + 250 新精灵；逐精灵 max_energy/consume_role_hp/critical_dam 为官方字段。",
        "rows": rows,
    }
    CANON.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, RAW_DIR / "PETBASE_CONF.json")

    # 对账摘要
    yib = rows.get("3043", {})
    mm = rows.get("3001", {})
    print(f"petbase.json: {len(rows)} 行（legacy 回填 {n_filled} 项）→ {CANON}")
    print(f"  伊贝儿 3043: hp_max_race={yib.get('hp_max_race')}（官方 85→94 平衡调整）")
    print(f"  喵喵 3001: hp_max_race={mm.get('hp_max_race')} base_point_limit={mm.get('base_point_limit')} "
          f"max_energy={mm.get('max_energy')} consume_role_hp={mm.get('consume_role_hp')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
