"""从当前版 GROW_LEVEL_CONF 生成 official/growth.json（替换旧 aoe 快照）。

背景（2026-11-28 解码审计）：解码器旧过滤 `"ROW" in stem` 误伤
GROW_*/THROW_* 7 张表，growth.json 一直用旧 aoe 快照。现按当前版重生成。
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "data" / "raw" / "current_version" / "GROW_LEVEL_CONF.json"
OUT = ROOT / "data" / "game" / "official" / "growth.json"

# 官方 ATTR_GLOBAL_CONFIG 成长属性码 → 引擎六维键
GROW_ATTR_TYPE_TO_STAT = {
    1: "hp", 2: "atk", 3: "spatk", 4: "defense", 5: "spdef", 6: "speed",
}


def main() -> int:
    rows = json.loads(SRC.read_text(encoding="utf-8"))["RocoDataRows"]
    levels = []
    for gid, g in sorted(rows.items(), key=lambda kv: int(kv[0])):
        attrs = []
        for a in g.get("attr") or []:
            attrs.append({
                "attr_type": a.get("attr_type"),
                "attr_name": a.get("attr_name"),
                "stat": GROW_ATTR_TYPE_TO_STAT.get(a.get("attr_type")),
                "value": a.get("attr_data"),
            })
        levels.append({
            "growth_level": int(gid),
            "required_level": g.get("require_pet_level"),
            "items": g.get("require_item"),
            "attrs": attrs,
        })
    OUT.write_text(json.dumps({
        "schema_version": 1,
        "source": "BinData GROW_LEVEL_CONF（当前版，2026-11-28 解码）",
        "attr_type_map": {str(k): v for k, v in GROW_ATTR_TYPE_TO_STAT.items()},
        "levels": levels,
    }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}: {len(levels)} levels")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
