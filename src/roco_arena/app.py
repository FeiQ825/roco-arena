"""FastAPI application: one process, one SQLite DB, one local web UI."""

from __future__ import annotations

import sqlite3
from typing import Any, Generator

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__
from .config import ROOT, WEB_DIR
from .db import connect
from .services import BattleService, DataService, TeamService, ValidationError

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
    size: int | None = None       # None：按 mode.team_num（缺省 6）自动决定
    name: str | None = None
    magic_skill: str | None = None
    config_id: str | None = None
    mode: str | None = None       # PVP_CONF 模式（7001/8001/10001 有 rule_list 限制）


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


# 旧的 NRC 只读接口（/api/species、/api/moves、/api/abilities、/api/official、
# /api/config、/api/audit）已删除：Web 与 API 统一走官方 PETBASE（见下方 /api/dex）。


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
                                      config_id=data.config_id,
                                      mode=data.mode)


@app.get("/api/teams/{team_id}")
def team_detail(team_id: str, conn: sqlite3.Connection = Depends(get_conn)):
    return TeamService(conn).get(team_id)


@app.delete("/api/teams/{team_id}", status_code=204)
def team_delete(team_id: str, conn: sqlite3.Connection = Depends(get_conn)):
    TeamService(conn).delete(team_id)
    return None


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


# ---- 图鉴（官方 PETBASE 口径）----
# 旧 Web 读 NRC species（461）；这里以官方表为准：玩家口径 629 / 全表 1315。

@app.get("/api/battle-modes")
def battle_modes():
    from . import dex
    return {"modes": dex.battle_modes()}


@app.get("/api/dex/meta")
def dex_meta():
    from . import dex
    return dex.meta()


@app.get("/api/dex")
def dex_list(q: str | None = None, element: int | None = None,
             scope: str = "player",
             limit: int = Query(60, ge=1, le=200), offset: int = Query(0, ge=0)):
    from . import dex
    return dex.list_pets(q or "", element, scope, limit, offset)


@app.get("/api/dex/{pet_id}")
def dex_detail(pet_id: str):
    from . import dex
    out = dex.get_pet(pet_id)
    if out is None:
        raise HTTPException(status_code=404, detail=f"unknown petbase: {pet_id}")
    return out


@app.get("/api/skills")
def skills_list(q: str | None = None, element: str | None = None,
                category: str | None = None, scope: str = "player",
                limit: int = Query(80, ge=1, le=200), offset: int = Query(0, ge=0)):
    from . import dex
    return dex.list_skills(q or "", element, category, scope, limit, offset)


@app.get("/api/skills/{skill_id}")
def skills_detail(skill_id: str):
    from . import dex
    out = dex.get_skill(skill_id)
    if out is None:
        raise HTTPException(status_code=404, detail=f"unknown skill: {skill_id}")
    return out


# ---- 伤害模拟器：同一套 DamageModel.compute，供 Web 试算 ----

@app.get("/api/damage/meta")
def damage_meta():
    from . import simulator
    return simulator.meta()


@app.post("/api/damage/simulate")
def damage_simulate(payload: dict):
    from . import simulator
    try:
        return simulator.simulate(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


if WEB_DIR.exists():
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
