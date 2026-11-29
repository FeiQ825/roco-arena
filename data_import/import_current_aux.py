#!/usr/bin/env python3
"""当前版本辅助表 → data/game/official/：
global_config / stat_constants / battle_types / evolution。

这四张产物过去由 `import_aoe_bin.py` 从 aoe 快照生成；当前版本有同名官方表，
改为直接读 `data/raw/current_version/`（E0），字段结构与旧产物保持一致。
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from _common import ROOT, CV, OFF, load_table, dump_official  # noqa: E402
SELECTED = (
    "battle_pvp_level", "pvp_balance_effort_grow_level", "character_max_energy",
    "random_value", "damage_percent_limit", "level_modify", "pvp_open",
)


def load(name: str) -> dict:
    return load_table(name)


def dump(name: str, payload: dict) -> None:
    dump_official(name, payload)


def main() -> int:
    # ---- global config ----
    battle_global = load("BATTLE_GLOBAL_CONFIG")
    global_out = {}
    for k, v in battle_global.items():
        global_out[v.get("key") or k] = {
            "num": v.get("num"), "numList": v.get("numList"), "id": v.get("id")}
    dump("global_config.json", {
        "schema_version": 1,
        "source": "当前版本 BATTLE_GLOBAL_CONFIG（E0）",
        "selected": {k: global_out[k] for k in SELECTED if k in global_out},
        "all": global_out,
    })

    # ---- stat constants ----
    attr_global = load("ATTR_GLOBAL_CONFIG")
    dump("stat_constants.json", {
        "schema_version": 1,
        "source": "当前版本 ATTR_GLOBAL_CONFIG（E0）",
        "constants": attr_global,
    })

    # ---- battle types ----
    battle_types = load("BATTLE_TYPE_CONF")
    battle = load("BATTLE_CONF")
    type_names = {str(t.get("battle_type")): t.get("name") for t in battle_types.values()}
    type_counts = Counter(b.get("type") for b in battle.values())
    summary = []
    for tcode, count in sorted(type_counts.items(), key=lambda kv: (kv[0] is None, kv[0])):
        key = str(tcode) if tcode is not None else "null"
        samples = [{"battle_id": bid, "name": b.get("name"), "max_round": b.get("max_round")}
                   for bid, b in sorted(battle.items(), key=lambda kv: int(kv[0]))
                   if b.get("type") == tcode][:5]
        summary.append({"type_code": tcode,
                        "type_name": type_names.get(key) or type_names.get(str(tcode)),
                        "count": count, "samples": samples})
    dump("battle_types.json", {
        "schema_version": 1,
        "source": "当前版本 BATTLE_TYPE_CONF + BATTLE_CONF（E0）",
        "types": [{"type_code": str(t.get("battle_type")), "name_zh": t.get("name")}
                  for _, t in sorted(battle_types.items(), key=lambda kv: int(kv[0]))],
        "distribution": summary,
    })

    # ---- evolution ----
    evolution = load("PET_EVOLUTION_CONF")
    dump("evolution.json", {
        "schema_version": 1,
        "source": "当前版本 PET_EVOLUTION_CONF（E0）",
        "rows": evolution,
    })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
