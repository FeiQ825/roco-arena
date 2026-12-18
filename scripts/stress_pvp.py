#!/usr/bin/env python3
"""Deterministic PVP stress harness.

Builds a temporary SQLite DB from the current official tables, runs N random
1v1/3v3/6v6 battles per official PVP mode through TeamService/BattleService,
and fails on engine-defect events (effect_failed / unresolved / mismatch etc).

Example:
    .venv/bin/python scripts/stress_pvp.py --per-mode 30 --seed 90000
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

BAD_KINDS = {
    "effect_failed", "unknown_effect", "effect_unresolved",
    "schema_mismatch", "dsl_payload_missing", "dsl_ref_missing",
    "buff_failed", "agent_error", "unsupported_rule",
}

MODE_IDS = [
    "1001", "2001", "3001", "4001", "5001",
    "6001", "7001", "8001", "9001", "10001",
]


def main() -> int:
    ap = argparse.ArgumentParser(description="PVP random battle stress harness")
    ap.add_argument("--per-mode", type=int, default=30,
                    help="battles per official PVP mode")
    ap.add_argument("--seed", type=int, default=90000,
                    help="base seed (mode i uses seed + i*1000 + k)")
    ap.add_argument("--db", type=Path, default=None,
                    help="use an existing DB instead of building a temp DB")
    ap.add_argument("--keep-db", action="store_true",
                    help="keep the temporary DB directory")
    args = ap.parse_args()

    tmp: tempfile.TemporaryDirectory | None = None
    if args.db is None:
        tmp = tempfile.TemporaryDirectory(prefix="roco-stress-")
        db = Path(tmp.name) / "roco.db"
        subprocess.run(
            [sys.executable, str(ROOT / "data_import" / "build_db.py"),
             "--db", str(db), "--force"],
            check=True, capture_output=True, text=True,
        )
        custom = Path(tmp.name) / "custom"
    else:
        db = args.db.resolve()
        custom = db.parent / "custom"

    os.environ["ROCO_ARENA_DB"] = str(db)
    os.environ["ROCO_ARENA_CUSTOM_DIR"] = str(custom)

    from roco_arena.db import connect
    from roco_arena.services import BattleService, TeamService

    conn = connect()
    teams = TeamService(conn)
    battles = BattleService(conn)
    data = teams._engine_data()
    by_id = {str(m.get("pvp_mode_id")): m for m in data.battle_modes}

    bad: list[tuple] = []
    battles_n = 0
    events_n = 0
    for mi, mode_id in enumerate(MODE_IDS):
        mode = by_id.get(mode_id)
        if not mode:
            continue
        size = int(mode.get("team_num") or 6)
        for k in range(args.per_mode):
            seed = args.seed + mi * 1000 + k
            ta = teams.generate(seed, size=size, mode=mode_id)
            tb = teams.generate(seed + 500, size=size, mode=mode_id)
            try:
                res = battles.start({
                    "team_a": ta["team_id"], "team_b": tb["team_id"],
                    "mode": mode_id, "seed": seed,
                    "agent_player": "random", "agent_opponent": "random",
                })
            except Exception as exc:  # noqa: BLE001
                bad.append((mode_id, seed, "exception", repr(exc)))
                continue
            battles_n += 1
            rows = conn.execute(
                "SELECT kind, payload_json FROM battle_events "
                "WHERE battle_id=? ORDER BY seq",
                (res["battle_id"],),
            ).fetchall()
            events_n += len(rows)
            for kind, payload in rows:
                if kind in BAD_KINDS:
                    bad.append((mode_id, seed, kind, json.loads(payload)))

    print(f"stress_pvp: battles={battles_n} events={events_n} "
          f"bad={len(bad)} per_mode={args.per_mode} seed={args.seed}")
    for item in bad[:10]:
        print(" ", item)

    if tmp is not None and not args.keep_db:
        tmp.cleanup()
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
