"""生产路径随机对局冒烟：10 个 PVP 模式各 1 场，禁止引擎缺陷事件。

这不是数值断言，而是回归守门：随机队 + RandomAgent 走完
TeamService.generate → BattleService.start → run_battle → DB 落库，
任何 effect_unresolved / schema_mismatch / dsl_payload_missing 等都应让测试变红。
"""

from __future__ import annotations

import json

import pytest

BAD_KINDS = {
    "effect_failed", "unknown_effect", "effect_unresolved",
    "schema_mismatch", "dsl_payload_missing", "dsl_ref_missing",
    "buff_failed", "agent_error", "unsupported_rule",
}

MODE_IDS = ["1001", "2001", "3001", "4001", "5001",
            "6001", "7001", "8001", "9001", "10001"]


def test_one_random_battle_per_mode_has_no_engine_defects(db_file, monkeypatch):
    monkeypatch.setenv("ROCO_ARENA_DB", str(db_file))
    from roco_arena.db import connect
    from roco_arena.services import BattleService, TeamService

    conn = connect()
    teams = TeamService(conn)
    battles = BattleService(conn)
    data = teams._engine_data()
    by_id = {str(m.get("pvp_mode_id")): m for m in data.battle_modes}
    for i, mode_id in enumerate(MODE_IDS):
        mode = by_id[mode_id]
        size = int(mode.get("team_num") or 6)
        seed = 7000 + i
        ta = teams.generate(seed, size=size, mode=mode_id)
        tb = teams.generate(seed + 500, size=size, mode=mode_id)
        res = battles.start({
            "team_a": ta["team_id"], "team_b": tb["team_id"],
            "mode": mode_id, "seed": seed,
            "agent_player": "random", "agent_opponent": "random",
        })
        rows = conn.execute(
            "SELECT kind, payload_json FROM battle_events "
            "WHERE battle_id=? ORDER BY seq", (res["battle_id"],)).fetchall()
        bad = []
        for kind, payload in rows:
            if kind in BAD_KINDS:
                bad.append(json.loads(payload))
        assert not bad, f"mode {mode_id} seed {seed}: {bad[:3]}"
