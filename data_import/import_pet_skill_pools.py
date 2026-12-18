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
    blood_skills: {petbase_id: {blood_id: skill_id}}
        LEVEL_SKILL_CONF 的 18 个 blood_skill_<系别> 字段，键为 PBT_* 血脉 id
        （客户端 PetUtils.GetSkillBloodData 的同名映射；E0）。
"""

from __future__ import annotations

import json
from pathlib import Path

from _common import ROOT, CV, OFF, load_table, dump_official  # noqa: E402


BLOOD_FIELDS: dict[str, int] = {
    "COMMON": 1,
    "GRASS": 2,
    "FIRE": 3,
    "WATER": 4,
    "LIGHT": 5,
    "STONE": 6,
    "ICE": 7,
    "DRAGON": 8,
    "ELECTRIC": 9,
    "TOXIC": 10,
    "INSECT": 11,
    "FIGHT": 12,
    "WING": 13,
    "MOE": 14,
    "GHOST": 15,
    "DEMON": 16,
    "MECHANIC": 17,
    "PHANTOM": 18,
}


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
    blood_skills: dict[str, dict[str, str]] = {}
    for pid, row in lv.items():
        level = [str(x.get("param")) for x in (row.get("level") or []) if x.get("param")]
        machine = [str(x.get("machine_skill_id"))
                   for x in (row.get("machine_skill_group") or [])
                   if x.get("machine_skill_id")]
        blood = [str(v) for k, v in row.items()
                 if k.startswith("blood_skill_") and k != "blood_skill_level_point"
                 and isinstance(v, int) and v > 0]
        blood_map: dict[str, str] = {}
        for suffix, blood_id in BLOOD_FIELDS.items():
            sid = row.get(f"blood_skill_{suffix}")
            if isinstance(sid, int) and sid > 0:
                blood_map[str(blood_id)] = str(sid)
        if blood_map:
            blood_skills[str(pid)] = blood_map
        ex = extra.get(str(pid), [])
        ids = list(dict.fromkeys(level + machine + blood + ex))
        if ids:
            pools[str(pid)] = ids
            sources[str(pid)] = {
                "level": len(level), "machine": len(machine),
                "blood": len(blood), "extra": len(ex),
            }

    payload = {
        "schema_version": 3,
        "source": "current_version LEVEL_SKILL_CONF（level + machine_skill_group + blood_skill_*）"
                  " + LEVEL_SKILL_EXTRA_CONF（E0）",
        "counts": {
            "pets": len(pools),
            "skills": sum(len(v) for v in pools.values()),
            "blood_maps": len(blood_skills),
            "blood_entries": sum(len(v) for v in blood_skills.values()),
        },
        "pools": pools,
        "sources": sources,
        "blood_skills": blood_skills,
    }
    dump_official("pet_skill_pools.json", payload)
    print(f"pets: {len(pools)}, entries: {payload['counts']['skills']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
