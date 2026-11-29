#!/usr/bin/env python3
"""战斗规则（BATTLE_RULE_CONF）→ official/battle_rules_official.json。

官方表当前版本解包（E0）：273 行，id 10020-10026 是【首领】战斗规则
（诡计多端/养分汲取/奇思妙想/电光火石/入梦/噩梦/梦魇），每行带一组 buff。
`EFFECT_CONF` order25（ET_CHANGE_FIELD）的参数就是这里的 rule id，
不是“地表元素”（SKILL_CONF 799 段的“电系地表”等是测试文案）。

用法：python data_import/import_official_battle_rules.py
"""

from __future__ import annotations

import json
from pathlib import Path

from _common import ROOT, CV, OFF, load_table, dump_official  # noqa: E402


def main() -> int:
    rows = load_table("BATTLE_RULE_CONF")
    payload = {
        "schema_version": 1,
        "source": "current_version BATTLE_RULE_CONF（E0）",
        "note": "order25(ET_CHANGE_FIELD) 的 params[0] 引用本表 id；不是地表元素",
        "counts": {"rows": len(rows)},
        "rules": rows,
    }
    dump_official("battle_rules_official.json", payload)
    print(f"rules: {len(rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
