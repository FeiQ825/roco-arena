#!/usr/bin/env python3
"""Compare the rocom.aoe.top official-derived snapshot with the local DB.

Outputs ``data/game/official/data_source_compare.md`` so the data decision is reproducible, not a vibe.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
AOE = ROOT / "data" / "raw" / "aoe"
DB = ROOT / "data" / "roco.db"
NATURES = ROOT / "data" / "game" / "natures.yaml"


def zh_name(pet: dict) -> str:
    z = pet.get("localized", {}).get("zh")
    if isinstance(z, dict):
        return z.get("name") or pet.get("form") or pet.get("name")
    return pet.get("form") or pet.get("name")


def main() -> None:
    pets = json.loads((AOE / "Pets.json").read_text(encoding="utf-8"))
    moves = json.loads((AOE / "moves.json").read_text(encoding="utf-8"))
    pers = json.loads((AOE / "personalities.json").read_text(encoding="utf-8"))
    ours = yaml.safe_load(NATURES.read_text(encoding="utf-8"))["natures"]
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    db_sp = {r["name_zh"]: dict(r) for r in conn.execute("SELECT * FROM species")}
    db_mv = {r["name_zh"]: dict(r) for r in conn.execute("SELECT * FROM moves")}

    impl = [p for p in pets if p.get("implemented")]
    off = {zh_name(p): p for p in impl}
    common = sorted(set(off) & set(db_sp))
    stat_keys = [("base_hp", "base_hp"), ("base_atk", "base_phy_atk"),
                 ("base_defense", "base_phy_def"), ("base_spatk", "base_mag_atk"),
                 ("base_spdef", "base_mag_def"), ("base_speed", "base_spd")]
    stat_bad = []
    for name in common:
        o, n = off[name], db_sp[name]
        if any(o[ok] != n[nk] for nk, ok in stat_keys):
            stat_bad.append((name, {nk: (n[nk], o[ok]) for nk, ok in stat_keys}))

    off_moves = {}
    for m in moves:
        z = m.get("localized", {}).get("zh")
        if isinstance(z, dict) and z.get("name"):
            off_moves[z["name"]] = m
    move_common = sorted(set(off_moves) & set(db_mv))
    move_bad = []
    for name in move_common:
        o, n = off_moves[name], db_mv[name]
        op, np = o.get("power") or 0, n["power"] or 0
        oc, nc = o.get("energy_cost") or 0, n["energy_cost"] or 0
        if op != np or oc != nc:
            move_bad.append((name, np, op, nc, oc))

    # natures: official directions vs local
    stat_map = {"hp_mod_pct": "hp", "phy_atk_mod_pct": "atk", "mag_atk_mod_pct": "spatk",
                "phy_def_mod_pct": "defense", "mag_def_mod_pct": "spdef", "spd_mod_pct": "speed"}
    off_nat = {}
    for p in pers:
        mods = {stat_map[k]: p[k] for k in stat_map}
        up = next((s for s, v in mods.items() if v > 0), None)
        down = next((s for s, v in mods.items() if v < 0), None)
        off_nat[p["localized"]["zh"]] = (up, down)
    nat_bad = []
    for name, (up, down) in off_nat.items():
        mine = next((v for v in ours.values() if v["name_zh"] == name), None)
        if not mine or mine["up"] != up or mine["down"] != down:
            nat_bad.append((name, up, down, mine["up"] if mine else None, mine["down"] if mine else None))

    lines = []
    lines.append("# 数据源对比：rocom.aoe.top vs 本地 NRC\n")
    lines.append("**生成：`data_import/compare_aoe.py` · 官方包派生数据（MIT）vs NRC 社区 DB（MIT）**\n")
    lines.append("## 规模\n")
    lines.append("| 数据 | rocom.aoe.top | 本地 NRC DB |")
    lines.append("|---|---|---|")
    lines.append(f"| 形态 | {len(pets)}（implemented {len(impl)}） | - |")
    lines.append(f"| species_id | {len({p['species_id'] for p in pets})} | 461 |")
    lines.append(f"| 技能 | {len(moves)} | 491 |")
    lines.append(f"| 性格 | {len(pers)} | 30（旧 Wiki 名称） |")
    lines.append("")
    lines.append("## 精灵对比（按中文名）\n")
    lines.append(f"- 官方 implemented 唯一名：{len(off)}")
    lines.append(f"- 本地：{len(db_sp)}")
    lines.append(f"- 交集：{len(common)}")
    lines.append(f"- 官方独有：{len(set(off) - set(db_sp))}")
    lines.append(f"- 本地独有：{len(set(db_sp) - set(off))}")
    lines.append(f"- 六维不一致：{len(stat_bad)} / {len(common)}")
    lines.append("")
    if stat_bad:
        lines.append("| 精灵 | 字段（本地 vs 官方） |")
        lines.append("|---|---|")
        for name, diff in stat_bad[:15]:
            detail = ", ".join(f"{k}: {v[0]}→{v[1]}" for k, v in diff.items() if v[0] != v[1])
            lines.append(f"| {name} | {detail} |")
        lines.append("")
    lines.append("## 技能对比（按中文名）\n")
    lines.append(f"- 官方：{len(off_moves)}；本地：{len(db_mv)}；交集：{len(move_common)}")
    lines.append(f"- 官方独有：{len(set(off_moves) - set(db_mv))}；本地独有：{len(set(db_mv) - set(off_moves))}")
    lines.append(f"- 威力/耗能不一致：{len(move_bad)} / {len(move_common)}")
    lines.append("")
    if move_bad:
        lines.append("| 技能 | 威力（本地→官方） | 耗能（本地→官方） |")
        lines.append("|---|---|---|")
        for name, np, op, nc, oc in move_bad[:15]:
            lines.append(f"| {name} | {np}→{op} | {nc}→{oc} |")
        lines.append("")
    lines.append("## 性格对比\n")
    lines.append(f"- 官方 30 种；本地方向不一致：{len(nat_bad)}")
    if nat_bad:
        for row in nat_bad:
            lines.append(f"  - {row}")
    else:
        lines.append("- 本地 `natures.yaml` 已按官方 30 种修正，方向一致。")
    lines.append("")
    lines.append("## 结论\n")
    lines.append("- 官方包派生数据在精灵六维/技能威力/性格名称上明显优于 NRC；应作为**主数据源候选**。")
    lines.append("- NRC 仍有 145 个本地独有名字，可作为补充/对照，不能直接当权威。")
    lines.append("- `types.json` 与 Wiki 单系表冲突，属性克制仍以 Wiki 表为准，待协议/实测裁决。")
    lines.append("- `SKILL_CONF.json` 含效果 id/优先级/命中参数，下一步应作为技能插件的数据源。")

    out = ROOT / "data" / "game" / "official" / "data_source_compare.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {out}")
    print({"official_impl": len(impl), "official_names": len(off), "db_species": len(db_sp),
           "common": len(common), "stat_bad": len(stat_bad), "move_bad": len(move_bad),
           "nature_bad": len(nat_bad)})


if __name__ == "__main__":
    main()
