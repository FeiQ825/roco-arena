#!/usr/bin/env python3
"""Convert the community NRC SQLite snapshot into engine JSON.

Provenance
----------
``data/raw/nrc.db`` is the SQLite database published by the MIT-licensed
`ColinHong10/NRC_AI <https://github.com/ColinHong10/NRC_AI>`_ project.  It was
assembled by that project from the BiliGame Wiki and manual entry.  It is a
*community dataset*, not an official game export: every record is emitted with
``evidence = "community_db"`` and ``verified = false`` until it is checked
against protocol captures or the game's own config tables.

What this script does **not** do: it does not invent effect scripts for the
491 moves.  The community DB only has a human-readable description, so
``effects`` stays empty and ``effect_evidence`` is ``unparsed``.  The engine
can run with the base damage/energy numbers; special effects must be filled in
from asset extraction or frame-by-frame experiments.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

ELEMENT_MAP = {
    "普通": "normal", "草": "grass", "火": "fire", "水": "water",
    "光": "light", "地": "ground", "冰": "ice", "龙": "dragon",
    "电": "electric", "毒": "poison", "虫": "bug", "武": "fighting",
    "翼": "flying", "萌": "fairy", "幽": "ghost", "恶": "dark",
    "机械": "steel", "幻": "psychic",
}
CATEGORY_MAP = {
    "物攻": "physical",
    "魔攻": "magic",
    "防御": "defense",
    "变化": "status",
    "状态": "status",
}


def split_elements(raw: str) -> list[str]:
    parts = [p.strip() for p in raw.replace("/", ",").replace("、", ",").split(",") if p.strip()]
    out = []
    for part in parts:
        key = part[:-1] if part.endswith("系") else part
        if key not in ELEMENT_MAP:
            raise SystemExit(f"unknown element {part!r}")
        out.append(ELEMENT_MAP[key])
    return out or ["normal"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    root = Path(__file__).resolve().parents[1]
    parser.add_argument("--db", type=Path, default=root / "data" / "raw" / "nrc.db")
    parser.add_argument("--out-dir", type=Path, default=root / "data" / "game")
    args = parser.parse_args()

    if not args.db.exists():
        raise SystemExit(
            f"missing {args.db}\n"
            "Download it first:\n"
            "  curl -L -o data/raw/nrc.db "
            "https://raw.githubusercontent.com/ColinHong10/NRC_AI/main/data/nrc.db"
        )

    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row

    moves: list[dict] = []
    move_id_by_db_id: dict[int, str] = {}
    for row in conn.execute(
        "SELECT id, name, element, category, energy_cost, power, description, source FROM skill ORDER BY id"
    ):
        move_id = f"mv{row['id']:04d}"
        move_id_by_db_id[row["id"]] = move_id
        category = CATEGORY_MAP.get(row["category"])
        if category is None:
            raise SystemExit(f"unknown skill category {row['category']!r} for {row['name']!r}")
        moves.append({
            "id": move_id,
            "name": row["name"],
            "element": split_elements(row["element"])[0],
            "category": category,
            "power": int(row["power"] or 0),
            "energy_cost": int(row["energy_cost"] or 0),
            "accuracy": None,
            "priority": 0,
            "target": "opponent",
            "effects": [],
            "effect_evidence": "unparsed",
            "description": row["description"] or "",
            "source": row["source"] or "wiki",
            "evidence": "community_db",
            "verified": False,
        })

    move_pool: dict[int, list[str]] = {}
    for row in conn.execute("SELECT pokemon_id, skill_id FROM pokemon_skill ORDER BY skill_id"):
        move_pool.setdefault(int(row["pokemon_id"]), []).append(move_id_by_db_id[int(row["skill_id"])])

    evolutions: dict[str, dict] = {}
    for row in conn.execute(
        "SELECT from_name, to_name, evo_level, condition, chain_text FROM evolution ORDER BY id"
    ):
        evolutions.setdefault(row["from_name"], {
            "to": row["to_name"],
            "level": row["evo_level"],
            "condition": row["condition"],
            "chain": row["chain_text"],
        })

    spirits: list[dict] = []
    # The community DB reuses a dex number for different forms/branches
    # (e.g. 魔力猫 / 叶冕魔力猫 both NO.004). Disambiguate only those rows.
    no_counts: dict[str, int] = {}
    for row in conn.execute("SELECT spirit_no FROM pokemon WHERE spirit_no IS NOT NULL AND spirit_no != ''"):
        key = row["spirit_no"].strip()
        no_counts[key] = no_counts.get(key, 0) + 1
    for row in conn.execute(
        "SELECT id, spirit_no, name, element, ability, base_hp, base_atk, base_spatk, "
        "base_def, base_spdef, base_speed, base_total FROM pokemon ORDER BY id"
    ):
        no = (row["spirit_no"] or "").strip()
        sid = no or f"sp-{row['id']:04d}"
        if no and no_counts.get(no, 0) > 1:
            sid = f"{no}-{int(row['id']):04d}"
        spirits.append({
            "id": sid,
            "name": row["name"],
            "elements": split_elements(row["element"]),
            "ability": row["ability"] or "",
            "base_stats": {
                "hp": int(row["base_hp"] or 0),
                "atk": int(row["base_atk"] or 0),
                "def": int(row["base_def"] or 0),
                "spatk": int(row["base_spatk"] or 0),
                "spdef": int(row["base_spdef"] or 0),
                "speed": int(row["base_speed"] or 0),
            },
            "base_total": int(row["base_total"] or 0),
            "move_pool": sorted(set(move_pool.get(int(row["id"]), []))),
            "evolution": evolutions.get(row["name"]),
            "evidence": "community_db",
            "verified": False,
            "notes": "Base stats copied from NRC_AI (MIT); not yet checked against Bin tables.",
        })

    meta = {
        "schema_version": 1,
        "source": {
            "id": "NRC_AI/data/nrc.db",
            "url": "https://github.com/ColinHong10/NRC_AI",
            "license": "MIT",
            "retrieved": "2026-11-27",
            "evidence": "community_db",
            "notes": (
                "Community-maintained DB (461 spirits / 491 moves) assembled from the "
                "BiliGame Wiki and manual entry. Treat all values as unverified until "
                "cross-checked with protocol captures or game Bin tables."
            ),
        },
        "counts": {"spirits": len(spirits), "moves": len(moves)},
    }

    args.out_dir.mkdir(parents=True, exist_ok=True)
    for name, payload in (("spirits.json", {**meta, "spirits": spirits}),
                          ("moves.json", {**meta, "moves": moves})):
        path = args.out_dir / name
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"wrote {path} ({path.stat().st_size} bytes)")

    no_moves = [s["name"] for s in spirits if not s["move_pool"]]
    empty_power = sum(1 for m in moves if m["power"] == 0)
    print(f"spirits without moves: {len(no_moves)}")
    print(f"moves with power=0: {empty_power} (status/defense or variable-power skills)")


if __name__ == "__main__":
    main()
