"""图鉴数据服务：以官方 PETBASE 为主数据源。

Web 早期版本读的是 NRC 社区 `species` 表（461 只），会让人误以为精灵变少了。
这里统一走官方表：

- 全表：PETBASE 1315 个形态；
- 玩家口径：`legal_petbase=1` 且有技能池 + 首领形态（与
  `data_import/audit_player_gaps.py` 完全同口径，629 只）；
- 技能：SKILL_CONF 2091 行，其中玩家池 608 个；
- 系别：`PETBASE.unit_type`（官方 SkillDamType），不是旧 Wiki 表。

只读；不做任何写操作。
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from typing import Any

from .config import ROOT
from .engine.data import EngineData
from .engine.panel import panel_from_petbase

OFFICIAL = ROOT / "data" / "game" / "official"
PVP_EFFORT = {"hp": 100, "attack": 50, "defense": 50,
              "special_attack": 50, "special_defense": 50, "speed": 50}
CATEGORY_ZH = {"physical": "物攻", "magic": "魔攻", "status": "变化", "defense": "防御"}
# 官方 desc 带 <desc_id=3019>选择</> / <span color=…> 这类富文本标记；API 只给纯文字。
TAG_RE = re.compile(r"<[^>]+>")


def clean_text(text: Any) -> str:
    return TAG_RE.sub("", str(text or "")).strip()


@lru_cache(maxsize=1)
def engine() -> EngineData:
    return EngineData.load()


def clear_cache() -> None:
    """测试/导入数据后调用；生产进程内数据视为只读。"""
    engine.cache_clear()
    for fn in (element_names, player_pets, player_skills, _chains, _pet_chain, _skills_meta):
        fn.cache_clear()


@lru_cache(maxsize=1)
def element_names() -> dict[int, str]:
    """系别码 → 中文（官方 SkillDamType；7 是遗留码，实际地系用 8）。"""
    data = engine()
    return {int(code): zh for zh, code in (data.element_zh2code or {}).items()}


@lru_cache(maxsize=1)
def player_pets() -> frozenset[str]:
    """玩家可达精灵：legal_petbase=1 且有技能池，外加首领形态。"""
    data = engine()
    pb, pools = data.petbase, data.pet_skill_pools or {}
    legal = {pid for pid, row in pb.items() if int(row.get("legal_petbase") or 0) == 1}
    boss = {str(b) for pid in legal if pools.get(pid)
            for b in (pb[pid].get("bosspetbase_id_arry") or [])}
    return frozenset({pid for pid in legal if pools.get(pid)} | boss)


@lru_cache(maxsize=1)
def player_skills() -> frozenset[str]:
    data = engine()
    pools = data.pet_skill_pools or {}
    return frozenset({str(s) for pid in player_pets()
                      for s in (pools.get(pid) or []) if str(s) in data.moves})


@lru_cache(maxsize=1)
def _chains() -> dict[str, dict[str, Any]]:
    payload = json.loads((OFFICIAL / "evolution.json").read_text(encoding="utf-8"))
    return {str(k): v for k, v in (payload.get("rows") or {}).items()}


@lru_cache(maxsize=1)
def _pet_chain() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for cid, chain in _chains().items():
        members = chain.get("evolution_chain") or []
        for m in members:
            out[str(m.get("petbase_id"))] = {
                "chain_id": cid, "chain_name": chain.get("name"),
                "members": [{
                    "id": str(x.get("petbase_id")), "name": x.get("pet_name"),
                    "stage": x.get("stage"), "level": x.get("level"),
                } for x in members],
            }
    return out


@lru_cache(maxsize=1)
def _skills_meta() -> dict[str, dict[str, Any]]:
    """技能原始表补充字段（DamageRule / 应对类型等 MoveDef 未保留的部分）。"""
    payload = json.loads((OFFICIAL / "skills.json").read_text(encoding="utf-8"))
    return {str(r["skill_id"]): r for r in payload.get("skills") or []}


def _elements(row: dict) -> list[int]:
    ut = row.get("unit_type")
    vals = ut if isinstance(ut, list) else [ut]
    out = []
    for v in vals:
        s = str(v)
        if s.isdigit():
            out.append(int(s))
    return out


def _element_tags(codes: list[int]) -> list[dict[str, Any]]:
    names = element_names()
    return [{"code": c, "name": names.get(c, f"系别{c}")} for c in codes]


def _panel(row: dict) -> dict[str, int]:
    return panel_from_petbase(row, 60, talent={}, effort=PVP_EFFORT)


def _feature(data: EngineData, row: dict) -> dict[str, Any] | None:
    fid = str(row.get("pet_feature") or "")
    feat = data.features.get(fid)
    if not feat:
        return None
    return {"id": fid, "name": feat.name_zh, "desc": feat.desc}


def _summary(pid: str, row: dict, data: EngineData, *, with_panel: bool = True) -> dict:
    item = {
        "id": pid,
        "name": row.get("name") or pid,
        "book_id": row.get("pictorial_book_id"),
        "stage": row.get("stage"),
        "elements": _element_tags(_elements(row)),
        "feature": _feature(data, row),
        "player": pid in player_pets(),
    }
    if with_panel:
        item["panel"] = _panel(row)
        item["sum_race"] = row.get("SUM_race")
    return item


def battle_modes() -> list[dict[str, Any]]:
    """官方 PVP_CONF 模式列表（10 个：6v6 + 3v3），供 Web 对局页按数据渲染。"""
    out: list[dict[str, Any]] = []
    for m in engine().battle_modes:
        b = m.get("battle") or {}
        out.append({
            "pvp_mode_id": str(m.get("pvp_mode_id")),
            "name_zh": m.get("name_zh") or "",
            "team_num": int(m.get("team_num") or 6),
            "available_hp": b.get("player_available_hp") or 4,
            "max_round": b.get("max_round") or 50,
            "desc": clean_text((m.get("raw") or {}).get("des")),
        })
    return out


def meta() -> dict[str, Any]:
    data = engine()
    all_ids = list(data.petbase)
    player = player_pets()
    # 系别计数按玩家口径，前端 chips 直接可用
    counts: dict[int, int] = {}
    for pid in player:
        for code in _elements(data.petbase[pid]):
            counts[code] = counts.get(code, 0) + 1
    elements = [{"code": c, "name": element_names().get(c, f"系别{c}"), "count": n}
                for c, n in sorted(counts.items())]
    return {
        "pets_all": len(all_ids),
        "pets_player": len(player),
        "skills_all": len(data.moves),
        "skills_player": len(player_skills()),
        "features_all": len(data.features),
        "elements": elements,
    }


def _sort_key(pid_row: tuple[str, dict]) -> tuple:
    pid, row = pid_row
    book = row.get("pictorial_book_id")
    return (0 if book else 1, int(book or 0), str(row.get("name") or pid), pid)


def list_pets(q: str = "", element: int | None = None, scope: str = "player",
              limit: int = 60, offset: int = 0) -> dict[str, Any]:
    data = engine()
    allowed = player_pets() if scope == "player" else None
    needle = (q or "").strip().lower()
    rows: list[tuple[str, dict]] = []
    for pid, row in data.petbase.items():
        if allowed is not None and pid not in allowed:
            continue
        if needle and needle not in f"{row.get('name') or ''} {pid}".lower():
            continue
        if element is not None and element not in _elements(row):
            continue
        rows.append((pid, row))
    rows.sort(key=_sort_key)
    limit = max(1, min(int(limit), 200))
    offset = max(0, int(offset))
    page = rows[offset:offset + limit]
    return {
        "total": len(rows),
        "offset": offset,
        "limit": limit,
        "items": [_summary(pid, row, data) for pid, row in page],
    }


def get_pet(pid: str) -> dict[str, Any] | None:
    data = engine()
    row = data.petbase.get(str(pid))
    if not row:
        return None
    item = _summary(str(pid), row, data)
    pools = data.pet_skill_pools or {}
    moves = []
    for mid in pools.get(str(pid)) or []:
        mv = data.moves.get(str(mid))
        if not mv:
            continue
        moves.append({
            "id": mv.skill_id, "name": mv.name_zh, "element": mv.element,
            "category": mv.category, "category_zh": CATEGORY_ZH.get(mv.category or "", ""),
            "power": mv.base_power(), "energy_cost": mv.energy_cost,
            "priority": mv.priority,
        })
    item.update({
        "description": clean_text(row.get("description")),
        "form": row.get("form"),
        "max_energy": row.get("max_energy"),
        "consume_role_hp": row.get("consume_role_hp"),
        "legal": int(row.get("legal_petbase") or 0) == 1,
        "boss_forms": [str(x) for x in (row.get("bosspetbase_id_arry") or [])],
        "moves": moves,
        "evolution": _pet_chain().get(str(pid)),
    })
    return item


def list_skills(q: str = "", element: str | None = None, category: str | None = None,
                scope: str = "player", limit: int = 80, offset: int = 0) -> dict[str, Any]:
    data = engine()
    allowed = player_skills() if scope == "player" else None
    needle = (q or "").strip().lower()
    rows = []
    for sid, mv in data.moves.items():
        if allowed is not None and sid not in allowed:
            continue
        if needle and needle not in f"{mv.name_zh} {sid}".lower():
            continue
        if element and mv.element != element:
            continue
        if category and mv.category != category:
            continue
        rows.append(mv)
    rows.sort(key=lambda m: (0 if str(m.skill_id) in player_skills() else 1,
                             str(m.element or ""), m.name_zh))
    limit = max(1, min(int(limit), 200))
    offset = max(0, int(offset))
    return {
        "total": len(rows),
        "offset": offset,
        "limit": limit,
        "items": [{
            "id": m.skill_id, "name": m.name_zh, "element": m.element,
            "category": m.category, "category_zh": CATEGORY_ZH.get(m.category or "", ""),
            "power": m.base_power(), "energy_cost": m.energy_cost,
            "priority": m.priority,
            "player": str(m.skill_id) in player_skills(),
        } for m in rows[offset:offset + limit]],
    }


def get_skill(sid: str) -> dict[str, Any] | None:
    data = engine()
    mv = data.moves.get(str(sid))
    if not mv:
        return None
    raw = _skills_meta().get(str(sid)) or {}
    return {
        "id": mv.skill_id, "name": mv.name_zh, "element": mv.element,
        "category": mv.category, "category_zh": CATEGORY_ZH.get(mv.category or "", ""),
        "power": mv.base_power(), "energy_cost": mv.energy_cost,
        "priority": mv.priority, "desc": clean_text(mv.desc),
        "player": str(mv.skill_id) in player_skills(),
        "skill_type": mv.skill_type, "counter_types": mv.counter_types,
        "damage_rule": mv.damage_rule,
        "effects": mv.effects,
        "cooldown_rounds": raw.get("cooldown_rounds"),
        "target_code": mv.target_code,
    }
