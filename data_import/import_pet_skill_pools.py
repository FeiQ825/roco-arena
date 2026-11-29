#!/usr/bin/env python3
"""技能池产物：全部来自当前版本官方表（E0）。

数据源：`data/raw/current_version/LEVEL_SKILL_CONF.json`
  * level[]：升级学习技能（level_point / stage / param）
  * machine_skill_group[]：技能石技能（machine_skill_id）
  * blood_skill_<系别>：血脉技能（每系 1 个；blood_skill_level_point 为解锁等级）
  * LEVEL_SKILL_EXTRA_CONF.json：额外技能（petbase_id → machine_skill_id，296 条）

输出 `data/game/official/pet_skill_pools.json`：
    pools:   {petbase_id: [skill_id, ...]}
    sources: {petbase_id: {level: n, machine: n, blood: n, extra: n}}
"""

from __future__ import annotations

import json
from pathlib import Path

from _common import ROOT, CV, OFF, load_table, dump_official  # noqa: E402


def main() -> int:
    lv = load_table("LEVEL_SKILL_CONF")
    extra_rows = load_table("LEVEL_SKILL_EXTRA_CONF")

    extra: dict[str, list[str]] = {}
    for row in extra_rows.values():
        pid = str(row.get("petbase_id"))
        sid = row.get("machine_skill_id")
        if pid and sid:
            extra.setdefault(pid, []).append(str(sid))

    pools: dict[str, list[str]] = {}
    sources: dict[str, dict[str, int]] = {}
    for pid, row in lv.items():
        level = [str(x.get("param")) for x in (row.get("level") or []) if x.get("param")]
        machine = [str(x.get("machine_skill_id"))
                   for x in (row.get("machine_skill_group") or [])
                   if x.get("machine_skill_id")]
        blood = [str(v) for k, v in row.items()
                 if k.startswith("blood_skill_") and k != "blood_skill_level_point"
                 and isinstance(v, int) and v > 0]
        ex = extra.get(str(pid), [])
        ids = list(dict.fromkeys(level + machine + blood + ex))
        if ids:
            pools[str(pid)] = ids
            sources[str(pid)] = {
                "level": len(level), "machine": len(machine),
                "blood": len(blood), "extra": len(ex),
            }

    payload = {
        "schema_version": 2,
        "source": "current_version LEVEL_SKILL_CONF（level + machine_skill_group + blood_skill_*）"
                  " + LEVEL_SKILL_EXTRA_CONF（E0）",
        "counts": {"pets": len(pools), "skills": sum(len(v) for v in pools.values())},
        "pools": pools,
        "sources": sources,
    }
    dump_official("pet_skill_pools.json", payload)
    print(f"pets: {len(pools)}, entries: {payload['counts']['skills']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
