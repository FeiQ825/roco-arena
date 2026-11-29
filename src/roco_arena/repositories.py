"""Repository layer: SQL only, no business rules."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

from .db import one, rows, scalar


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def species_list(conn: sqlite3.Connection, q: str | None = None,
                 element: str | None = None, limit: int = 100) -> list[dict]:
    where = []
    params: list[Any] = []
    if q:
        where.append("(s.name_zh LIKE ? OR s.id LIKE ?)")
        params += [f"%{q}%", f"%{q}%"]
    if element:
        where.append("EXISTS (SELECT 1 FROM species_elements e WHERE e.species_id=s.id AND e.element=?)")
        params.append(element)
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    sql = f"""
        SELECT s.*, group_concat(se.element) AS elements
        FROM species s
        LEFT JOIN species_elements se ON se.species_id = s.id
        {clause}
        GROUP BY s.id
        ORDER BY s.name_zh
        LIMIT ?
    """
    params.append(max(1, min(limit, 1000)))
    out = rows(conn, sql, params)
    for r in out:
        r["elements"] = r["elements"].split(",") if r["elements"] else []
    return out


def species_get(conn: sqlite3.Connection, species_id: str) -> dict | None:
    sp = one(conn, "SELECT * FROM species WHERE id=? OR name_zh=?", (species_id, species_id))
    if not sp:
        return None
    sp["elements"] = [r["element"] for r in rows(
        conn, "SELECT element FROM species_elements WHERE species_id=? ORDER BY slot", (sp["id"],))]
    sp["forms"] = rows(conn, "SELECT * FROM forms WHERE species_id=? ORDER BY is_default DESC", (sp["id"],))
    sp["moves"] = rows(conn, """
        SELECT m.id, m.name_zh, m.element, m.category, m.power, m.energy_cost, m.priority, m.hit_count
        FROM learnsets l JOIN moves m ON m.id = l.move_id
        WHERE l.species_id=? ORDER BY m.element, m.name_zh
    """, (sp["id"],))
    sp["evolution"] = rows(conn, """
        SELECT e.*, s.name_zh AS to_name FROM evolution_edges e
        LEFT JOIN species s ON s.id=e.to_species_id
        WHERE e.from_species_id=?
    """, (sp["id"],))
    return sp


def species_create(conn: sqlite3.Connection, data: dict) -> dict:
    sid = data["id"]
    stats = data["base_stats"]
    total = sum(int(stats[k]) for k in ("hp", "atk", "def", "spatk", "spdef", "speed"))
    conn.execute(
        "INSERT INTO species(id,name_zh,base_hp,base_atk,base_defense,base_spatk,base_spdef,base_speed,"
        "base_total,evolution_chain_id,evidence,verified,source_id,is_custom,updated_at,raw_json) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (sid, data["name_zh"], stats["hp"], stats["atk"], stats["def"], stats["spatk"], stats["spdef"],
         stats["speed"], total, data.get("evolution_chain_id") or sid, "E4", 0, "user", 1, _now(),
         json.dumps(data, ensure_ascii=False)),
    )
    for slot, element in enumerate(data["elements"]):
        conn.execute("INSERT INTO species_elements(species_id,element,slot) VALUES (?,?,?)",
                     (sid, element, slot))
    conn.execute(
        "INSERT INTO forms(id,species_id,name_zh,is_default,weight_min,weight_max,height_min,height_max,source_id) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (f"{sid}:default", sid, "自定义形态", 1, data.get("weight_kg"), data.get("weight_kg"),
         data.get("height_m"), data.get("height_m"), "user"),
    )
    for move_id in data.get("move_pool", []):
        if one(conn, "SELECT 1 FROM moves WHERE id=?", (move_id,)):
            conn.execute("INSERT OR IGNORE INTO learnsets(species_id,move_id,source,level) VALUES (?,?,?,?)",
                         (sid, move_id, "user", None))
    conn.commit()
    return species_get(conn, sid) or {}


def moves_list(conn: sqlite3.Connection, q: str | None = None, element: str | None = None,
               category: str | None = None, limit: int = 200) -> list[dict]:
    where, params = [], []
    if q:
        where.append("(name_zh LIKE ? OR id LIKE ?)")
        params += [f"%{q}%", f"%{q}%"]
    if element:
        where.append("element=?")
        params.append(element)
    if category:
        where.append("category=?")
        params.append(category)
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    params.append(max(1, min(limit, 2000)))
    out = rows(conn, f"SELECT * FROM moves {clause} ORDER BY name_zh LIMIT ?", params)
    for m in out:
        m["tags"] = [r["tag"] for r in rows(conn, "SELECT tag FROM move_tags WHERE move_id=?", (m["id"],))]
    return out


def move_get(conn: sqlite3.Connection, move_id: str) -> dict | None:
    m = one(conn, "SELECT * FROM moves WHERE id=? OR name_zh=?", (move_id, move_id))
    if not m:
        return None
    m["tags"] = [r["tag"] for r in rows(conn, "SELECT tag FROM move_tags WHERE move_id=?", (m["id"],))]
    m["audit"] = one(conn, "SELECT * FROM move_audit WHERE move_id=?", (m["id"],))
    m["raw"] = json.loads(m["raw_json"]) if m.get("raw_json") else None
    return m


def move_create(conn: sqlite3.Connection, data: dict) -> dict:
    mid = data["id"]
    conn.execute(
        "INSERT INTO moves(id,name_zh,element,category,power,energy_cost,priority,hit_count,accuracy,target,"
        "description,effect_evidence,evidence,verified,source_id,is_custom,updated_at,raw_json) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (mid, data["name_zh"], data["element"], data["category"], data.get("power"),
         data.get("energy_cost", 0), data.get("priority", 0), data.get("hit_count", 1),
         data.get("accuracy"), data.get("target", "opponent"), data.get("description", ""),
         "custom", "E4", 0, "user", 1, _now(), json.dumps(data, ensure_ascii=False)),
    )
    for tag in data.get("tags", []):
        conn.execute("INSERT OR IGNORE INTO move_tags(move_id,tag) VALUES (?,?)", (mid, tag))
    conn.commit()
    return move_get(conn, mid) or {}


def audit_summary(conn: sqlite3.Connection) -> dict:
    status = {r["status"]: r["c"] for r in rows(
        conn, "SELECT status,count(*) c FROM move_audit GROUP BY status ORDER BY c DESC")}
    tags = {r["tag"]: r["c"] for r in rows(
        conn, "SELECT tag,count(*) c FROM move_tags GROUP BY tag ORDER BY c DESC")}
    return {"total": scalar(conn, "SELECT count(*) FROM moves"),
            "audited": scalar(conn, "SELECT count(*) FROM move_audit"),
            "by_status": status, "by_tag": tags}


def teams_list(conn: sqlite3.Connection) -> list[dict]:
    return rows(conn, """
        SELECT t.*, (SELECT count(*) FROM team_members m WHERE m.team_id=t.team_id) AS size
        FROM teams t ORDER BY t.created_at DESC
    """)


def team_get(conn: sqlite3.Connection, team_id: str) -> dict | None:
    t = one(conn, "SELECT * FROM teams WHERE team_id=?", (team_id,))
    if not t:
        return None
    t["members"] = rows(conn, """
        SELECT m.slot, i.*, s.name_zh AS species_name, s.evolution_chain_id,
               s.base_hp,s.base_atk,s.base_defense,s.base_spatk,s.base_spdef,s.base_speed
        FROM team_members m
        JOIN spirit_instances i ON i.instance_id=m.instance_id
        JOIN species s ON s.id=i.species_id
        WHERE m.team_id=? ORDER BY m.slot
    """, (team_id,))
    for m in t["members"]:
        m["moves"] = json.loads(m["moves_json"]) if m.get("moves_json") else []
        m["talent"] = json.loads(m["talent_json"]) if m.get("talent_json") else {}
        m["effort"] = json.loads(m["effort_json"]) if m.get("effort_json") else {}
    return t


def team_create(conn: sqlite3.Connection, team_id: str, name: str, rules: dict,
                members: list[dict]) -> dict:
    now = _now()
    conn.execute("INSERT INTO teams(team_id,name,rules_json,created_at,updated_at) VALUES (?,?,?,?,?)",
                 (team_id, name, json.dumps(rules, ensure_ascii=False), now, now))
    for slot, m in enumerate(members):
        instance_id = m.get("instance_id") or f"{team_id}-{slot + 1}"
        conn.execute(
            "INSERT INTO spirit_instances(instance_id,species_id,form_id,name,level,growth_level,star,talent_rank,"
            "nature,sub_nature,bloodline_id,ability_id,aptitude_json,talent_json,effort_json,"
            "moves_json,weight_kg,height_m,source,evidence,created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (instance_id, m["species_id"], m.get("form_id"), m.get("name"), m.get("level", 60),
             m.get("growth_level", 0), m.get("star", 5), m.get("talent_rank"), m.get("nature"),
             m.get("sub_nature"), m.get("bloodline_id"), m.get("ability_id"),
             json.dumps(m.get("aptitude", {}), ensure_ascii=False),
             json.dumps(m.get("talent", {}), ensure_ascii=False),
             json.dumps(m.get("effort", {}), ensure_ascii=False),
             json.dumps(m.get("moves", []), ensure_ascii=False),
             m.get("weight_kg"), m.get("height_m"), m.get("source", "user"), m.get("evidence", "E3"), now),
        )
        conn.execute("INSERT INTO team_members(team_id,slot,instance_id) VALUES (?,?,?)",
                     (team_id, slot, instance_id))
    conn.commit()
    return team_get(conn, team_id) or {}


def team_delete(conn: sqlite3.Connection, team_id: str) -> bool:
    if not one(conn, "SELECT 1 FROM teams WHERE team_id=?", (team_id,)):
        return False
    conn.execute("DELETE FROM team_members WHERE team_id=?", (team_id,))
    conn.execute("DELETE FROM spirit_instances WHERE instance_id LIKE ?", (f"{team_id}-%",))
    conn.execute("DELETE FROM teams WHERE team_id=?", (team_id,))
    conn.commit()
    return True


# ---------------- battles ----------------
def battle_create(conn: sqlite3.Connection, battle_id: str, mode: str, seed: int,
                  team_a: str, team_b: str) -> None:
    now = _now()
    conn.execute(
        "INSERT INTO battles(battle_id,mode,seed,team_a,team_b,status,created_at) "
        "VALUES (?,?,?,?,?, 'running', ?)",
        (battle_id, mode, seed, team_a, team_b, now),
    )
    conn.commit()


def battle_finish(conn: sqlite3.Connection, battle_id: str, winner: str | None,
                  turns: int, result_json: str) -> None:
    conn.execute(
        "UPDATE battles SET status='finished', winner=?, turns=?, finished_at=?, result_json=? "
        "WHERE battle_id=?",
        (winner, turns, _now(), result_json, battle_id),
    )
    conn.commit()


def battle_save_events(conn: sqlite3.Connection, battle_id: str,
                       events: list[dict]) -> None:
    conn.executemany(
        "INSERT OR REPLACE INTO battle_events(battle_id,seq,turn,kind,payload_json,created_at) "
        "VALUES (?,?,?,?,?,?)",
        [
            (battle_id, e.get("seq", i), e.get("turn"), e.get("kind"),
             json.dumps(e, ensure_ascii=False), _now())
            for i, e in enumerate(events)
        ],
    )
    conn.commit()


def battle_get(conn: sqlite3.Connection, battle_id: str) -> dict | None:
    b = one(conn, "SELECT * FROM battles WHERE battle_id=?", (battle_id,))
    if not b:
        return None
    if b.get("result_json"):
        try:
            b["result"] = json.loads(b["result_json"])
        except json.JSONDecodeError:
            pass
    return b


def battle_events_get(conn: sqlite3.Connection, battle_id: str) -> list[dict]:
    out = rows(conn, "SELECT * FROM battle_events WHERE battle_id=? ORDER BY seq", (battle_id,))
    for r in out:
        try:
            r["payload"] = json.loads(r.get("payload_json") or "{}")
        except json.JSONDecodeError:
            r["payload"] = {}
        r.pop("payload_json", None)
    return out


def battle_list(conn: sqlite3.Connection, limit: int = 100) -> list[dict]:
    return rows(conn, "SELECT * FROM battles ORDER BY created_at DESC LIMIT ?", (limit,))


def config_get(conn: sqlite3.Connection, kind: str) -> list[dict]:
    out = rows(conn, "SELECT * FROM config_entries WHERE kind=? ORDER BY id", (kind,))
    for r in out:
        r["data"] = json.loads(r["data_json"])
        r.pop("data_json", None)
    return out


def abilities_list(conn: sqlite3.Connection) -> list[dict]:
    out = rows(conn, "SELECT * FROM abilities ORDER BY name_zh")
    for r in out:
        r["data"] = json.loads(r["data_json"])
        r.pop("data_json", None)
    return out


def health(conn: sqlite3.Connection) -> dict:
    meta = {r["key"]: r["value"] for r in rows(conn, "SELECT * FROM meta")}
    counts = {t: scalar(conn, f"SELECT count(*) FROM {t}")
              for t in ("species", "moves", "abilities", "learnsets", "teams", "spirit_instances",
                        "official_skills", "official_effects", "official_buffs", "official_buff_bases",
                        "official_natures", "official_battle_modes", "official_global_config",
                        "official_growth", "official_petbase", "official_evolution")}
    return {"status": "ok", "meta": meta, "counts": counts}


OFFICIAL_KINDS = {
    "skills": ("official_skills", "skill_id", ["name_zh"]),
    "effects": ("official_effects", "effect_id", ["trigger_des"]),
    "buffs": ("official_buffs", "buff_id", ["name_zh", "add_des"]),
    "buff_bases": ("official_buff_bases", "buff_base_id", []),
    "natures": ("official_natures", "nature_id", ["bin_name_zh", "main_name_zh"]),
    "battle_modes": ("official_battle_modes", "pvp_mode_id", ["name_zh"]),
    "global_config": ("official_global_config", "key", []),
    "growth": ("official_growth", "level", []),
    "petbase": ("official_petbase", "pet_id", ["name_zh"]),
    "evolution": ("official_evolution", "chain_id", []),
}


def official_list(conn: sqlite3.Connection, kind: str, q: str | None = None,
                  limit: int = 200) -> list[dict]:
    if kind not in OFFICIAL_KINDS:
        raise ValueError(f"unknown official kind: {kind}")
    table, id_col, text_cols = OFFICIAL_KINDS[kind]
    where, params = [], []
    if q:
        if text_cols:
            where.append("(" + " OR ".join(f"{c} LIKE ?" for c in text_cols) + " OR " + f"{id_col} LIKE ?)")
            params += [f"%{q}%"] * (len(text_cols) + 1)
        else:
            where.append(f"{id_col} LIKE ?")
            params.append(f"%{q}%")
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    params.append(max(1, min(limit, 2000)))
    out = rows(conn, f"SELECT * FROM {table} {clause} ORDER BY {id_col} LIMIT ?", params)
    for r in out:
        for key in ("power_params", "effects", "buff_base_ids", "client_trigger_type",
                    "buffbase_param", "battle", "num_list", "attrs", "raw"):
            if key in r and isinstance(r[key], str):
                try:
                    r[key] = json.loads(r[key])
                except json.JSONDecodeError:
                    pass
    return out


def official_get(conn: sqlite3.Connection, kind: str, item_id: str) -> dict | None:
    if kind not in OFFICIAL_KINDS:
        raise ValueError(f"unknown official kind: {kind}")
    table, id_col, _ = OFFICIAL_KINDS[kind]
    r = one(conn, f"SELECT * FROM {table} WHERE {id_col}=?", (item_id,))
    if r:
        for key in ("power_params", "effects", "buff_base_ids", "client_trigger_type",
                    "buffbase_param", "battle", "num_list", "attrs", "raw"):
            if key in r and isinstance(r[key], str):
                try:
                    r[key] = json.loads(r[key])
                except json.JSONDecodeError:
                    pass
    return r
