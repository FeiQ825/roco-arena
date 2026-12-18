"""BattleService.start 对旧库/外部队伍的入口不变量兜底。"""

from __future__ import annotations

import sqlite3

import pytest

from roco_arena.services import BattleService, TeamService, ValidationError


def test_start_rejects_duplicate_evolution_chain_in_stored_team(db_file):
    import roco_arena.repositories as repo

    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    svc = TeamService(conn)
    valid = svc.generate(21, size=6, mode="1001")
    members = [dict(m) for m in valid["members"]]
    members[1] = {**members[0]}
    for i, m in enumerate(members):
        m["instance_id"] = f"dup-chain-{i}"
    repo.team_create(conn, "t-dup-chain", "duplicate chain", {}, members)

    battles = BattleService(conn)
    with pytest.raises(ValidationError, match="duplicate evolution chain"):
        battles.start({
            "team_a": "t-dup-chain",
            "team_b": valid["team_id"],
            "mode": "1001",
            "seed": 1,
            "agent_player": "random",
            "agent_opponent": "random",
        })
