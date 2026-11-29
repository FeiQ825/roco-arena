#!/usr/bin/env python3
"""官方数据产物一键重建（按依赖顺序）。

只跑“官方 raw → official 产物”的确定性脚本；不包含审计（用 audit_all.py）。
适合版本升级后按顺序重建，或 CI 校验产物是否可复现。

顺序：
  1. import_current_core   SKILL/EFFECT/BUFF/BUFFBASE → skills/effects/buffs/...
  2. import_current_aux    BATTLE_GLOBAL/ATTR/BATTLE_TYPE/PET_EVOLUTION
  3. import_official_types TYPE_DICTIONARY → type_chart
  4. import_pet_elements   PETBASE.unit_type → pet_elements
  5. import_pet_skill_pools LEVEL_SKILL(+EXTRA) → pet_skill_pools
  6. import_official_battle_rules BATTLE_RULE_CONF → battle_rules_official
  7. import_player_magic     PLAYER_MAGIC + PVP_RANDOM_SKILL → player_magics / pvp_random_skills
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

STEPS = [
    ("import_current_core.py", "核心技能/特性/效果/Buff"),
    ("import_current_aux.py", "全局配置/常数/战斗类型/进化"),
    ("import_official_types.py", "系别克制"),
    ("import_pet_elements.py", "宠物系别"),
    ("import_pet_skill_pools.py", "技能池"),
    ("import_official_battle_rules.py", "首领战斗规则"),
    ("import_player_magic.py", "玩家魔法/随机技能池"),
]


def main() -> int:
    failed = []
    for script, label in STEPS:
        print(f"== {label} ({script})")
        proc = subprocess.run([sys.executable, str(ROOT / "data_import" / script)],
                              cwd=ROOT, capture_output=True, text=True)
        if proc.returncode != 0:
            failed.append(script)
            print(proc.stdout[-800:])
            print(proc.stderr[-1200:])
        else:
            tail = (proc.stdout.strip().splitlines() or [""])[-1]
            print(f"   ok  {tail}")
    if failed:
        print(f"FAILED: {failed}")
        return 1
    print("all official products rebuilt")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
