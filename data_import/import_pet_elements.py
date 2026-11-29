#!/usr/bin/env python3
"""宠物系别：PETBASE_CONF.unit_type（官方字段，E0）→ pet_elements.json。

`unit_type` 的数值与 SkillDamType 一致（element_codes.yaml）：
  2 普通 / 3 草 / 4 火 / 5 水 / 6 光 / 8 地(stone) / 9 冰 / 10 龙 / 11 电 /
  12 毒 / 13 虫 / 14 武 / 15 翼 / 16 萌 / 17 幽 / 18 恶 / 19 机械 / 20 幻
双系形态直接给两个值（如 3010 恶魔叮 [18,15] = 恶/翼）。
0/1/7/21/22 是特殊码（无系别/废弃/未用），跳过。
"""

from __future__ import annotations

import json
from pathlib import Path

from _common import ROOT, CV, OFF, load_table, dump_official  # noqa: E402

CODE_ZH = {
    2: "普通", 3: "草", 4: "火", 5: "水", 6: "光",
    8: "地", 9: "冰", 10: "龙", 11: "电", 12: "毒", 13: "虫",
    14: "武", 15: "翼", 16: "萌", 17: "幽", 18: "恶", 19: "机械", 20: "幻",
}


def main() -> int:
    rows = load_table("PETBASE_CONF")
    elements: dict[str, list[str]] = {}
    skipped: dict[str, list[int]] = {}
    for pid, row in rows.items():
        codes = [int(x) for x in (row.get("unit_type") or [])]
        zhs = [CODE_ZH[c] for c in codes if c in CODE_ZH]
        if zhs:
            elements[str(pid)] = zhs
        elif codes:
            skipped[str(pid)] = codes

    payload = {
        "schema_version": 2,
        "source": "current_version PETBASE_CONF.unit_type（官方字段，E0；编码=SkillDamType）",
        "counts": {"pets": len(elements), "skipped_special": len(skipped)},
        "elements": elements,
        "skipped_special": skipped,
    }
    dump_official("pet_elements.json", payload)
    print(f"pets: {len(elements)}, skipped: {len(skipped)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
