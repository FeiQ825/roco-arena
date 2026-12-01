"""FastAPI application: one process, one SQLite DB, one local web UI."""

from __future__ import annotations

import sqlite3
from typing import Any, Generator

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__
from . import repositories as repo
from .config import ROOT, WEB_DIR
from .core.stats import apply_nature, load_natures
from .db import connect
from .services import BattleService, DataService, MoveService, SpeciesService, TeamService, ValidationError

app = FastAPI(title="roco-arena", version=__version__)


def get_conn() -> Generator[sqlite3.Connection, None, None]:
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


@app.exception_handler(ValidationError)
async def validation_handler(_, exc: ValidationError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(NotImplementedError)
async def not_implemented_handler(_, exc: NotImplementedError):
    return JSONResponse(status_code=501, content={"detail": str(exc)})


class MoveIn(BaseModel):
    id: str | None = None
    name_zh: str
    element: str
    category: str
    power: int | None = None
    energy_cost: int = 0
    priority: int = 0
    hit_count: int = 1
    accuracy: float | None = None
    description: str = ""
    effects: list[dict[str, Any]] = Field(default_factory=list)
    power_formula: dict[str, Any] | None = None
    tags: list[str] = Field(default_factory=list)


class StatsIn(BaseModel):
    hp: int
    atk: int
    defense: int
    spatk: int
    spdef: int
    speed: int


class SpeciesIn(BaseModel):
    id: str | None = None
    name_zh: str
    elements: list[str]
    base_stats: StatsIn
    ability_id: str | None = None
    evolution_chain_id: str | None = None
    move_pool: list[str] = Field(default_factory=list)
    weight_kg: float | None = None
    height_m: float | None = None


class MemberIn(BaseModel):
    species_id: str
    moves: list[str] = Field(default_factory=list)
    name: str | None = None
    level: int = 60
    growth_level: int = 0
    star: int = 5
    talent_rank: str | None = None
    nature: str | None = None
    sub_nature: str | None = None
    bloodline_id: str | None = None
    ability_id: str | None = None
    aptitude: dict[str, int] = Field(default_factory=dict)
    weight_kg: float | None = None
    height_m: float | None = None


class TeamIn(BaseModel):
    name: str
    mode: str = "ranked"
    members: list[MemberIn]
    # 玩家魔法（SKILL_CONF 7010xxx）。官方是队伍级装备，不是逐精灵字段。
    magic_skill: str | None = None
    config_id: str | None = None


class GenerateIn(BaseModel):
    seed: int = 1
    size: int = 6
    name: str | None = None
    magic_skill: str | None = None
    config_id: str | None = None


class ReplaySeriesIn(BaseModel):
    team_a: str
    team_b: str
    mode: str = "6001"
    seed: int = 1
    count: int = Field(default=1, ge=1, le=20)
    config_id: str = "config0_official"
    name: str | None = None


@app.get("/api/health")
def health(conn: sqlite3.Connection = Depends(get_conn)):
    return DataService(conn).health()


@app.get("/api/species")
def species_list(q: str | None = None, element: str | None = None,
                 limit: int = Query(100, ge=1, le=1000),
                 conn: sqlite3.Connection = Depends(get_conn)):
    return DataService(conn).species(q, element, limit)


@app.get("/api/species/{species_id}")
def species_detail(species_id: str, conn: sqlite3.Connection = Depends(get_conn)):
    return DataService(conn).species_get(species_id)


@app.get("/api/species/{species_id}/natures")
def species_natures(species_id: str, pvp: bool = True, star: int = Query(5, ge=0, le=5),
                    conn: sqlite3.Connection = Depends(get_conn)):
    sp = DataService(conn).species_get(species_id)
    panel = {
        "hp": sp["base_hp"], "atk": sp["base_atk"], "defense": sp["base_defense"],
        "spatk": sp["base_spatk"], "spdef": sp["base_spdef"], "speed": sp["base_speed"],
    }
    natures, _ = load_natures()
    out = []
    for nid, nd in natures.items():
        adjusted = apply_nature(panel, nid, pvp=pvp, star=star)
        mods = {k: round(adjusted[k] / panel[k], 4) for k in panel}
        out.append({
            "id": nid, "name_zh": nd.name_zh, "up": nd.up, "down": nd.down,
            "modifiers": mods, "adjusted_base": {k: round(v, 2) for k, v in adjusted.items()},
        })
    return {
        "species": sp["name_zh"], "species_id": sp["id"], "base_stats": panel,
        "pvp": pvp, "star": star,
        "note": "性格不改变种族值；adjusted_base 只是 base×倍率的示意，最终面板需 StatModel 校准。",
        "natures": out,
    }


@app.post("/api/species", status_code=201)
def species_create(data: SpeciesIn, conn: sqlite3.Connection = Depends(get_conn)):
    payload = data.model_dump()
    payload["base_stats"] = {
        "hp": data.base_stats.hp, "atk": data.base_stats.atk, "def": data.base_stats.defense,
        "spatk": data.base_stats.spatk, "spdef": data.base_stats.spdef, "speed": data.base_stats.speed,
    }
    return SpeciesService(conn).create(payload)


@app.get("/api/moves")
def moves_list(q: str | None = None, element: str | None = None, category: str | None = None,
               limit: int = Query(200, ge=1, le=2000),
               conn: sqlite3.Connection = Depends(get_conn)):
    return DataService(conn).moves(q, element, category, limit)


@app.get("/api/moves/{move_id}")
def move_detail(move_id: str, conn: sqlite3.Connection = Depends(get_conn)):
    return DataService(conn).move_get(move_id)


@app.post("/api/moves", status_code=201)
def move_create(data: MoveIn, conn: sqlite3.Connection = Depends(get_conn)):
    return MoveService(conn).create(data.model_dump())


@app.get("/api/abilities")
def abilities(conn: sqlite3.Connection = Depends(get_conn)):
    return DataService(conn).abilities()


@app.get("/api/config/{kind}")
def config(kind: str, conn: sqlite3.Connection = Depends(get_conn)):
    return DataService(conn).config(kind)


@app.get("/api/audit/summary")
def audit(conn: sqlite3.Connection = Depends(get_conn)):
    return DataService(conn).audit()


@app.get("/api/teams")
def teams(conn: sqlite3.Connection = Depends(get_conn)):
    return TeamService(conn).list()


@app.get("/api/player-magics")
def player_magics():
    """官方玩家可选魔法（PLAYER_MAGIC_CONF 基础道具 + 目标限制）。"""
    from .engine.data import EngineData
    from .engine import player_magic as pm
    data = EngineData.load()
    return [{
        "id": row.get("id"), "skill_id": row.get("skill_id"),
        "name_zh": row.get("name_zh"), "desc": row.get("desc"),
        "target_rule": row.get("target_rule") or {"any": True},
        "requirement": pm.requirement_text(data, row.get("skill_id")),
    } for row in pm.selectable_options(data)]


def _public_path(path: Any) -> str | None:
    """API 只暴露仓库内相对路径，避免泄露本机绝对路径/用户名。"""
    if not path:
        return None
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return path.name


@app.get("/api/pvp-configs")
def pvp_configs():
    """列出 PVP 配置（config0_official 锁死 + 玩家自定义）。"""
    from .pvp.config import list_configs
    return [{"id": c.id, "name": c.name, "locked": c.locked,
             "schema_version": c.schema_version,
             "path": _public_path(c.path),
             "description": c.get("description", "")}
            for c in list_configs()]


@app.get("/api/pvp-configs/{config_id}")
def pvp_config_detail(config_id: str):
    from .pvp.config import load_config
    try:
        c = load_config(config_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"id": c.id, "name": c.name, "locked": c.locked,
            "data": c.as_dict()}


@app.post("/api/pvp-configs", status_code=201)
def pvp_config_create(payload: dict):
    from .pvp.config import save_config
    try:
        c = save_config(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"id": c.id, "name": c.name, "locked": c.locked}


@app.delete("/api/pvp-configs/{config_id}", status_code=204)
def pvp_config_delete(config_id: str):
    from .pvp.config import delete_config
    try:
        delete_config(config_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return None


@app.post("/api/teams", status_code=201)
def team_create(data: TeamIn, conn: sqlite3.Connection = Depends(get_conn)):
    return TeamService(conn).create(data.model_dump())


@app.post("/api/teams/generate", status_code=201)
def team_generate(data: GenerateIn, conn: sqlite3.Connection = Depends(get_conn)):
    return TeamService(conn).generate(data.seed, data.size, data.name,
                                      magic_skill=data.magic_skill,
                                      config_id=data.config_id)


@app.get("/api/teams/{team_id}")
def team_detail(team_id: str, conn: sqlite3.Connection = Depends(get_conn)):
    return TeamService(conn).get(team_id)


@app.delete("/api/teams/{team_id}", status_code=204)
def team_delete(team_id: str, conn: sqlite3.Connection = Depends(get_conn)):
    TeamService(conn).delete(team_id)
    return None


@app.get("/api/official/{kind}")
def official_list(kind: str, q: str | None = None,
                  limit: int = Query(200, ge=1, le=2000),
                  conn: sqlite3.Connection = Depends(get_conn)):
    return DataService(conn).official(kind, q, limit)


@app.get("/api/official/{kind}/{item_id}")
def official_detail(kind: str, item_id: str, conn: sqlite3.Connection = Depends(get_conn)):
    return DataService(conn).official_get(kind, item_id)


@app.post("/api/battles", status_code=201)
def battle_start(payload: dict, conn: sqlite3.Connection = Depends(get_conn)):
    return BattleService(conn).start(payload)


@app.get("/api/replays")
def replay_list(conn: sqlite3.Connection = Depends(get_conn)):
    from .pvp.replay import ReplayService
    return ReplayService(conn).list()


@app.post("/api/replays/series", status_code=201)
def replay_series(data: ReplaySeriesIn, conn: sqlite3.Connection = Depends(get_conn)):
    from .pvp.replay import ReplayService
    try:
        return ReplayService(conn).create_series(**data.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/replays/import", status_code=201)
def replay_import(payload: dict, conn: sqlite3.Connection = Depends(get_conn)):
    from .pvp.replay import ReplayService
    try:
        return ReplayService(conn).import_doc(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/replays/{replay_id}")
def replay_detail(replay_id: str, conn: sqlite3.Connection = Depends(get_conn)):
    from .pvp.replay import ReplayService
    try:
        return ReplayService(conn).load(replay_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/replays/{replay_id}/battles/{index}")
def replay_battle(replay_id: str, index: int,
                  conn: sqlite3.Connection = Depends(get_conn)):
    from .pvp.replay import ReplayService
    try:
        return ReplayService(conn).battle_at(replay_id, index)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/replays/{replay_id}/battles/{index}/export")
def replay_battle_export(replay_id: str, index: int,
                         conn: sqlite3.Connection = Depends(get_conn)):
    from .pvp.replay import ReplayService
    try:
        path = ReplayService(conn).export_single(replay_id, index)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return FileResponse(path, media_type="application/json",
                        filename=path.name)


@app.post("/api/battles/export", status_code=201)
def battle_export(payload: dict, conn: sqlite3.Connection = Depends(get_conn)):
    """把已结束的一场/多场 battle_id 导出成回放文件。"""
    from .pvp.replay import ReplayService
    ids = payload.get("battle_ids") or ([payload["battle_id"]]
                                       if payload.get("battle_id") else [])
    try:
        return ReplayService(conn).export_battles(ids, name=payload.get("name"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/battles")
def battles_list(limit: int = Query(100, ge=1, le=1000),
                 conn: sqlite3.Connection = Depends(get_conn)):
    return BattleService(conn).list(limit)


@app.get("/api/battles/{battle_id}")
def battle_detail(battle_id: str, conn: sqlite3.Connection = Depends(get_conn)):
    return BattleService(conn).get(battle_id)


@app.get("/api/battles/{battle_id}/events")
def battle_events(battle_id: str, conn: sqlite3.Connection = Depends(get_conn)):
    return BattleService(conn).events(battle_id)


@app.get("/api/battles/{battle_id}/events/stream")
def battle_events_stream(battle_id: str, conn: sqlite3.Connection = Depends(get_conn)):
    import json as _json
    events = BattleService(conn).events(battle_id)

    def gen():
        for e in events:
            yield f"data: {_json.dumps(e, ensure_ascii=False)}\n\n"
        yield "data: {\"kind\": \"stream_end\"}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")


if WEB_DIR.exists():
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
