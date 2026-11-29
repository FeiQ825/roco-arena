#!/usr/bin/env python3
"""Build the local SQLite database from ``data/game`` and ``data/raw``.

This is the "no manual number entry" entry point:

* species / moves / abilities / type chart / weather / status / marks come from
  the checked-in data files (which themselves were generated from Wiki/NRC);
* weight/height ranges come from the community CSV snapshot;
* audit results come from ``data/game/move_audit.json``;
* every row keeps its evidence level and source.

Run it after changing any data file:

    python -m roco_arena build-db
    # or
    python data_import/build_db.py --force

It is a generated database: the script recreates the schema. Player teams are
also wiped, so keep the DB under version control out of the repo and re-import
teams if you need them.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sqlite3
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
# 允许直接 `python data_import/build_db.py`（未安装包时也能拿到 schema 版本）
sys.path.insert(0, str(ROOT / "src"))
from roco_arena.schema import SCHEMA_VERSION  # noqa: E402

DEFAULT_DB = ROOT / "data" / "roco.db"
SCHEMA = ROOT / "data" / "schema" / "schema.sql"

# 构建实际读取的输入文件；写入 meta.data_inputs，供 connect() 判断 DB 是否过期。
INPUTS: set[Path] = set()


def record_input(path: Path) -> None:
    INPUTS.add(path)


def read_json(path: Path) -> dict:
    record_input(path)
    return json.loads(path.read_text(encoding="utf-8"))


def read_yaml(path: Path) -> dict:
    record_input(path)
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def parse_range(text: str, unit: str) -> tuple[float | None, float | None]:
    if not text:
        return None, None
    nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", str(text))]
    if not nums:
        return None, None
    if len(nums) == 1:
        return nums[0], nums[0]
    return min(nums[0], nums[1]), max(nums[0], nums[1])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--force", action="store_true", help="delete an existing DB first")
    args = parser.parse_args()

    if args.db.exists() and not args.force:
        raise SystemExit(f"{args.db} exists; pass --force to rebuild")
    if args.db.exists():
        args.db.unlink()
    args.db.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(args.db)
    record_input(SCHEMA)
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc).isoformat()

    # ---- sources ---------------------------------------------------------
    sources = read_json(ROOT / "data" / "game" / "sources.json")
    for s in sources.get("sources", []):
        conn.execute(
            "INSERT OR REPLACE INTO data_sources(id,title,url,license,evidence,used_for,notes,retrieved_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (s["id"], s.get("title"), s.get("url"), s.get("license"), s.get("evidence"),
             json.dumps(s.get("used_for", []), ensure_ascii=False), s.get("notes"), sources.get("retrieved")),
        )

    # ---- species ---------------------------------------------------------
    spirits = read_json(ROOT / "data" / "game" / "spirits.json")
    weight_rows: dict[str, tuple[float | None, float | None, float | None, float | None]] = {}
    csv_path = ROOT / "data" / "raw" / "spirit_evolution.csv"
    if csv_path.exists():
        record_input(csv_path)
        with csv_path.open(encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                name = (row.get("名字") or "").strip()
                if not name or name in weight_rows:
                    continue
                hmin, hmax = parse_range(row.get("身高范围", ""), "M")
                wmin, wmax = parse_range(row.get("体重范围", ""), "KG")
                weight_rows[name] = (wmin, wmax, hmin, hmax)

    by_name: dict[str, str] = {}
    for sp in spirits["spirits"]:
        sid = sp["id"]
        by_name[sp["name"]] = sid
        stats = sp["base_stats"]
        evo = sp.get("evolution") or {}
        chain = evo.get("chain") or sp["name"]
        conn.execute(
            "INSERT INTO species(id,name_zh,base_hp,base_atk,base_defense,base_spatk,base_spdef,base_speed,"
            "base_total,evolution_chain_id,evidence,verified,source_id,raw_json) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (sid, sp["name"], stats["hp"], stats["atk"], stats["def"], stats["spatk"], stats["spdef"],
             stats["speed"], sp.get("base_total"), chain, sp.get("evidence"), int(bool(sp.get("verified"))),
             "nrc_ai_db", json.dumps(sp, ensure_ascii=False)),
        )
        for slot, element in enumerate(sp.get("elements", [])):
            conn.execute("INSERT INTO species_elements(species_id,element,slot) VALUES (?,?,?)",
                         (sid, element, slot))
        wmin, wmax, hmin, hmax = weight_rows.get(sp["name"], (None, None, None, None))
        conn.execute(
            "INSERT INTO forms(id,species_id,name_zh,is_default,weight_min,weight_max,height_min,height_max,source_id) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (f"{sid}:default", sid, "本来的样子", 1, wmin, wmax, hmin, hmax, "nrc_ai_db"),
        )

    for sp in spirits["spirits"]:
        to_name = (sp.get("evolution") or {}).get("to")
        if not to_name or to_name not in by_name:
            continue
        evo = sp["evolution"]
        conn.execute(
            "INSERT OR REPLACE INTO evolution_edges(from_species_id,to_species_id,level,condition,chain_text) "
            "VALUES (?,?,?,?,?)",
            (sp["id"], by_name[to_name], evo.get("level"), evo.get("condition"), evo.get("chain")),
        )

    # ---- moves + audit ---------------------------------------------------
    moves = read_json(ROOT / "data" / "game" / "moves.json")
    for m in moves["moves"]:
        conn.execute(
            "INSERT INTO moves(id,name_zh,element,category,power,energy_cost,priority,hit_count,accuracy,target,"
            "description,effect_evidence,evidence,verified,source_id,raw_json) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (m["id"], m["name"], m["element"], m["category"], m.get("power"), m.get("energy_cost", 0),
             m.get("priority", 0), m.get("hit_count", 1), m.get("accuracy"), m.get("target"),
             m.get("description"), m.get("effect_evidence"), m.get("evidence"), int(bool(m.get("verified"))),
             "nrc_ai_db", json.dumps(m, ensure_ascii=False)),
        )

    audit_path = ROOT / "data" / "game" / "move_audit.json"
    if audit_path.exists():
        audit = read_json(audit_path)
        for a in audit.get("moves", []):
            conn.execute(
                "INSERT OR REPLACE INTO move_audit(move_id,status,tags_json,suggestions_json,formulas_json,verified) "
                "VALUES (?,?,?,?,?,0)",
                (a["id"], a["status"], json.dumps(a.get("tags", []), ensure_ascii=False),
                 json.dumps(a.get("suggested_effects", []), ensure_ascii=False),
                 json.dumps(a.get("formulas", []), ensure_ascii=False)),
            )
            for tag in a.get("tags", []):
                conn.execute("INSERT OR IGNORE INTO move_tags(move_id,tag) VALUES (?,?)", (a["id"], tag))

    # learnsets need both species and moves to exist first
    for sp in spirits["spirits"]:
        for move_id in sp.get("move_pool", []):
            conn.execute("INSERT OR IGNORE INTO learnsets(species_id,move_id,source,level) VALUES (?,?,?,?)",
                         (sp["id"], move_id, "community_db", None))

    # ---- abilities -------------------------------------------------------
    abilities = read_yaml(ROOT / "data" / "game" / "abilities.yaml")
    for aid, data in (abilities.get("abilities") or {}).items():
        conn.execute("INSERT OR REPLACE INTO abilities(id,name_zh,evidence,notes,data_json) VALUES (?,?,?,?,?)",
                     (aid, data.get("name_zh"), data.get("evidence"), data.get("notes"),
                      json.dumps(data, ensure_ascii=False)))

    # ---- type chart（官方数据包派生 + BATTLE_GLOBAL_CONFIG 倍率）----------
    chart = read_json(ROOT / "data" / "game" / "official" / "type_chart.json")
    for defender, attackers in (chart.get("single") or {}).items():
        for attacker, mult in attackers.items():
            conn.execute("INSERT OR REPLACE INTO type_effectiveness(defender,attacker,multiplier,combo) VALUES (?,?,?,?)",
                         (defender, attacker, mult, "single"))

    # ---- config entries --------------------------------------------------
    # 系别表来自官方 type_chart.json；其余是 desc/规则锚定 YAML
    for item in chart.get("elements") or []:
        eid = str(item.get("en") or item.get("zh") or "").lower()
        conn.execute("INSERT OR REPLACE INTO config_entries(kind,id,data_json,evidence) VALUES (?,?,?,?)",
                     ("elements", eid, json.dumps(item, ensure_ascii=False), chart.get("evidence")))
    for filename, kind, plural in (
        ("weathers.yaml", "weather", "weathers"),
        ("statuses.yaml", "status", "statuses"),
        ("marks.yaml", "mark", "marks"),
        ("natures.yaml", "nature", "natures"),
    ):
        doc = read_yaml(ROOT / "data" / "game" / filename)
        for cid, item in (doc.get(plural) or {}).items():
            conn.execute("INSERT OR REPLACE INTO config_entries(kind,id,data_json,evidence) VALUES (?,?,?,?)",
                         (kind, cid, json.dumps(item, ensure_ascii=False), doc.get("evidence")))
    for path, rid in ((ROOT / "configs" / "pvp_rules.yaml", "pvp"),
                      (ROOT / "configs" / "battle_rules.yaml", "battle")):
        if path.exists():
            doc = read_yaml(path)
            conn.execute("INSERT OR REPLACE INTO config_entries(kind,id,data_json,evidence) VALUES (?,?,?,?)",
                         ("rules", rid, json.dumps(doc, ensure_ascii=False), doc.get("evidence")))

    # ---- user-added data (survives rebuild) ------------------------------
    custom_dir = Path(os.environ.get("ROCO_ARENA_CUSTOM_DIR", str(ROOT / "data" / "custom")))
    custom_moves = read_json(custom_dir / "moves.json") if (custom_dir / "moves.json").exists() else []
    custom_species = read_json(custom_dir / "species.json") if (custom_dir / "species.json").exists() else []
    for m in custom_moves if isinstance(custom_moves, list) else []:
        conn.execute(
            "INSERT OR IGNORE INTO moves(id,name_zh,element,category,power,energy_cost,priority,hit_count,accuracy,target,"
            "description,effect_evidence,evidence,verified,source_id,is_custom,updated_at,raw_json) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (m["id"], m["name_zh"], m["element"], m["category"], m.get("power"),
             m.get("energy_cost", 0), m.get("priority", 0), m.get("hit_count", 1),
             m.get("accuracy"), m.get("target", "opponent"), m.get("description", ""),
             "custom", "E4", 0, "user", 1, now, json.dumps(m, ensure_ascii=False)),
        )
        for tag in m.get("tags", []):
            conn.execute("INSERT OR IGNORE INTO move_tags(move_id,tag) VALUES (?,?)", (m["id"], tag))
    for sp in custom_species if isinstance(custom_species, list) else []:
        stats = sp["base_stats"]
        conn.execute(
            "INSERT OR IGNORE INTO species(id,name_zh,base_hp,base_atk,base_defense,base_spatk,base_spdef,base_speed,"
            "base_total,evolution_chain_id,evidence,verified,source_id,is_custom,updated_at,raw_json) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (sp["id"], sp["name_zh"], stats["hp"], stats["atk"], stats["def"], stats["spatk"], stats["spdef"],
             stats["speed"], sum(stats.values()), sp.get("evolution_chain_id") or sp["id"],
             "E4", 0, "user", 1, now, json.dumps(sp, ensure_ascii=False)),
        )
        for slot, element in enumerate(sp.get("elements", [])):
            conn.execute("INSERT OR IGNORE INTO species_elements(species_id,element,slot) VALUES (?,?,?)",
                         (sp["id"], element, slot))
        conn.execute(
            "INSERT OR IGNORE INTO forms(id,species_id,name_zh,is_default,weight_min,weight_max,height_min,height_max,source_id) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (f"{sp['id']}:default", sp["id"], "自定义形态", 1, sp.get("weight_kg"), sp.get("weight_kg"),
             sp.get("height_m"), sp.get("height_m"), "user"),
        )
        for move_id in sp.get("move_pool", []):
            conn.execute("INSERT OR IGNORE INTO learnsets(species_id,move_id,source,level) VALUES (?,?,?,?)",
                         (sp["id"], move_id, "user", None))

    # ---- official BinData canonical tables ------------------------------
    official_dir = ROOT / "data" / "game" / "official"

    def load_official(name: str):
        p = official_dir / name
        if not p.exists():
            print(f"  (skip missing {p})")
            return None
        record_input(p)
        if p.suffix == ".yaml":
            return yaml.safe_load(p.read_text(encoding="utf-8"))
        return read_json(p)

    official = {
        "skills": load_official("skills.json"),
        "effects": load_official("effects.json"),
        "buffs": load_official("buffs.json"),
        "buff_bases": load_official("buff_bases.json"),
        "natures": load_official("natures.json"),
        "battle_modes": load_official("battle_modes.json"),
        "global": load_official("global_config.json"),
        "growth": load_official("growth.json"),
        "petbase": load_official("petbase.json"),
        "evolution": load_official("evolution.json"),
    }
    if official["skills"]:
        kind_counts = Counter()
        for s in official["skills"]["skills"]:
            kinds = Counter()
            for e in s.get("effects") or []:
                kinds[e.get("kind") or "unknown"] += 1
            kind_counts.update(kinds)
            conn.execute(
                "INSERT OR REPLACE INTO official_skills(skill_id,name_zh,element,category,energy_cost,priority,"
                "accuracy_bp,damage_rule,power_params,effects,raw) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (s["skill_id"], s.get("name_zh"), s.get("element"), s.get("category"),
                 s.get("energy_cost"), s.get("priority"), s.get("accuracy_bp"), s.get("damage_rule"),
                 json.dumps(s.get("power_params"), ensure_ascii=False),
                 json.dumps(s.get("effects"), ensure_ascii=False),
                 json.dumps(s.get("raw"), ensure_ascii=False)),
            )
        print(f"  official_skills: {len(official['skills']['skills'])} rows; effect kinds {dict(kind_counts)}")
    if official["effects"]:
        for eid, e in official["effects"]["effects"].items():
            conn.execute(
                "INSERT OR REPLACE INTO official_effects(effect_id,is_special,trigger_des,immune_group,raw) "
                "VALUES (?,?,?,?,?)",
                (str(eid), e.get("is_special"), e.get("trigger_des"), e.get("immune_effect_group"),
                 json.dumps(e, ensure_ascii=False)),
            )
    if official["buffs"]:
        buff_kind_by_id = {}
        for row in (load_official("buff_kinds.yaml") or {}).get("buffs") or []:
            buff_kind_by_id[str(row.get("buff_id"))] = row.get("proposed_kind")
        for bid, b in official["buffs"]["buffs"].items():
            conn.execute(
                "INSERT OR REPLACE INTO official_buffs(buff_id,name_zh,add_des,buff_base_ids,type_id,add_max,"
                "proposed_kind,raw) VALUES (?,?,?,?,?,?,?,?)",
                (str(bid), b.get("name"), b.get("add_des"),
                 json.dumps(b.get("buff_base_ids"), ensure_ascii=False), b.get("type_id"),
                 b.get("add_max"), buff_kind_by_id.get(str(bid)),
                 json.dumps(b, ensure_ascii=False)),
            )
    if official["buff_bases"]:
        for bid, b in official["buff_bases"]["buff_bases"].items():
            conn.execute(
                "INSERT OR REPLACE INTO official_buff_bases(buff_base_id,client_trigger_type,buffbase_param,raw) "
                "VALUES (?,?,?,?)",
                (str(bid), json.dumps(b.get("client_trigger_type"), ensure_ascii=False),
                 json.dumps(b.get("buffbase_param"), ensure_ascii=False),
                 json.dumps(b, ensure_ascii=False)),
            )
    if official["natures"]:
        for n in official["natures"]["natures"]:
            conn.execute(
                "INSERT OR REPLACE INTO official_natures(nature_id,bin_name_zh,main_name_zh,positive_stat,"
                "positive_base_bp,positive_grow_per_star,negative_stat,negative_base_bp,raw) VALUES (?,?,?,?,?,?,?,?,?)",
                (n["nature_id"], n.get("bin_name_zh"), n.get("main_name_zh"), n.get("positive_stat"),
                 n.get("positive_base_bp"), n.get("positive_grow_per_star"), n.get("negative_stat"),
                 n.get("negative_base_bp"), json.dumps(n.get("raw"), ensure_ascii=False)),
            )
    if official["battle_modes"]:
        for m in official["battle_modes"]["modes"]:
            conn.execute(
                "INSERT OR REPLACE INTO official_battle_modes(pvp_mode_id,name_zh,team_num,battle_config_id,"
                "battle,raw) VALUES (?,?,?,?,?,?)",
                (str(m["pvp_mode_id"]), m.get("name_zh"), m.get("team_num"), m.get("battle_config_id"),
                 json.dumps(m.get("battle"), ensure_ascii=False), json.dumps(m.get("raw"), ensure_ascii=False)),
            )
    if official["global"]:
        for key, v in official["global"]["all"].items():
            conn.execute(
                "INSERT OR REPLACE INTO official_global_config(key,num,num_list,raw) VALUES (?,?,?,?)",
                (key, v.get("num"), json.dumps(v.get("numList"), ensure_ascii=False),
                 json.dumps(v, ensure_ascii=False)),
            )
    if official["growth"]:
        for g in official["growth"]["levels"]:
            conn.execute(
                "INSERT OR REPLACE INTO official_growth(level,required_level,attrs,raw) VALUES (?,?,?,?)",
                (g["growth_level"], g.get("required_level"),
                 json.dumps(g.get("attrs"), ensure_ascii=False), json.dumps(g, ensure_ascii=False)),
            )
    if official["petbase"]:
        for pid, p in official["petbase"]["rows"].items():
            conn.execute(
                "INSERT OR REPLACE INTO official_petbase(pet_id,name_zh,available_time,mimic_target,"
                "substitute_character,max_energy,consume_role_hp,raw) VALUES (?,?,?,?,?,?,?,?)",
                (str(pid), p.get("name"), p.get("available_time"), p.get("mimic_target"),
                 p.get("substitute_character"), p.get("max_energy"), p.get("consume_role_hp"),
                 json.dumps(p, ensure_ascii=False)),
            )
    if official["evolution"]:
        for cid, c in official["evolution"]["rows"].items():
            conn.execute(
                "INSERT OR REPLACE INTO official_evolution(chain_id,raw) VALUES (?,?)",
                (str(cid), json.dumps(c, ensure_ascii=False)),
            )

    # ---- meta ------------------------------------------------------------
    # 记录所有输入的 mtime_ns + size；connect() 用 stat 快速判断 DB 是否过期。
    input_stats: dict[str, list[int]] = {}
    for p in sorted(INPUTS, key=lambda x: str(x)):
        try:
            st = p.stat()
        except OSError:
            continue
        try:
            name = str(p.relative_to(ROOT))
        except ValueError:
            name = str(p)
        input_stats[name] = [st.st_mtime_ns, st.st_size]

    for key, value in {
        "schema_version": SCHEMA_VERSION,
        "built_at": now,
        "game_data_version": "community-2026-11-27",
        "data_inputs": json.dumps(input_stats, sort_keys=True, ensure_ascii=False),
        "species_count": str(conn.execute("SELECT count(*) FROM species").fetchone()[0]),
        "move_count": str(conn.execute("SELECT count(*) FROM moves").fetchone()[0]),
    }.items():
        conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES (?,?)", (key, value))

    conn.commit()
    counts = {t: conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
              for t in ("species", "forms", "moves", "move_tags", "abilities", "learnsets",
                        "evolution_edges", "type_effectiveness", "config_entries", "data_sources",
                        "official_skills", "official_effects", "official_buffs", "official_buff_bases",
                        "official_natures", "official_battle_modes", "official_global_config",
                        "official_growth", "official_petbase", "official_evolution")}
    conn.close()
    print(f"built {args.db}")
    print(json.dumps(counts, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
