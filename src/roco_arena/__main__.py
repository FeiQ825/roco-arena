"""CLI: setup / build-db / serve / summary / team generate."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from .config import ROOT
from .db import connect, display_path, ensure_db
from .services import BattleService, DataService, TeamService


def cmd_build_db(args) -> None:
    cmd = [sys.executable, str(ROOT / "data_import" / "build_db.py"), "--force"]
    if args.db:
        cmd += ["--db", args.db]
    raise SystemExit(subprocess.call(cmd))


def cmd_setup(args) -> None:
    """首次初始化：建库或校验 schema，并打印可用的下一步。"""
    db = ensure_db(Path(args.db) if args.db else None, force=args.force)
    conn = connect(db)
    try:
        health = DataService(conn).health()
    finally:
        conn.close()
    print(json.dumps({"database": display_path(db), **health},
                     ensure_ascii=False, indent=2))
    print("\n下一步: .venv/bin/python -m roco_arena serve --port 8765")


def cmd_serve(args) -> None:
    # 首次启动自动建库；Web 请求不会因为缺库而 500。
    ensure_db()
    import uvicorn
    uvicorn.run("roco_arena.app:app", host=args.host, port=args.port, reload=args.reload)


def cmd_summary(_args) -> None:
    conn = connect()
    try:
        print(json.dumps(DataService(conn).health(), ensure_ascii=False, indent=2))
    finally:
        conn.close()


def cmd_team_generate(args) -> None:
    conn = connect()
    try:
        team = TeamService(conn).generate(args.seed, args.size, args.name)
        print(json.dumps(team, ensure_ascii=False, indent=2))
    finally:
        conn.close()


def cmd_bench(args) -> None:
    """性能基准：N 场对局，输出 p50/p95 与吞吐。"""
    import time

    conn = connect()
    try:
        teams_svc = TeamService(conn)
        battle_svc = BattleService(conn)
        durations = []
        wins = {"player": 0, "opponent": 0, "none": 0}
        t0 = time.perf_counter()
        for i in range(args.battles):
            ta = teams_svc.generate(seed=args.seed + i * 2, size=args.size)
            tb = teams_svc.generate(seed=args.seed + i * 2 + 1, size=args.size)
            t1 = time.perf_counter()
            result = battle_svc.start({
                "team_a": ta["team_id"], "team_b": tb["team_id"],
                "seed": args.seed + i, "agent_player": args.agent,
                "agent_opponent": args.agent, "mode": "pvp_ranked",
            })
            durations.append((time.perf_counter() - t1) * 1000)
            wins[result["winner"] or "none"] += 1
        elapsed = time.perf_counter() - t0

        durations.sort()
        def pct(p):
            if not durations:
                return 0.0
            idx = max(0, min(len(durations) - 1, int(round(p / 100 * len(durations))) - 1))
            return durations[idx]

        print(json.dumps({
            "battles": args.battles,
            "agent": args.agent,
            "p50_ms": round(pct(50), 1),
            "p95_ms": round(pct(95), 1),
            "throughput_per_min": round(args.battles / elapsed * 60, 1),
            "elapsed_s": round(elapsed, 2),
            "wins": wins,
        }, ensure_ascii=False, indent=2))
    finally:
        conn.close()


def cmd_replay(args) -> None:
    from .pvp.replay import ReplayService
    conn = connect()
    try:
        svc = ReplayService(conn)
        if args.replay_command == "list":
            print(json.dumps(svc.list(), ensure_ascii=False, indent=2))
        elif args.replay_command == "export":
            print(json.dumps(svc.export_battles(args.battle_id, name=args.name),
                             ensure_ascii=False, indent=2))
        elif args.replay_command == "series":
            print(json.dumps(svc.create_series(
                team_a=args.team_a, team_b=args.team_b, mode=args.mode,
                seed=args.seed, count=args.count, config_id=args.config,
                name=args.name), ensure_ascii=False, indent=2))
        elif args.replay_command == "show":
            print(json.dumps(svc.battle_at(args.replay_id, args.index),
                             ensure_ascii=False, indent=2))
        elif args.replay_command == "export-one":
            print(svc.export_single(args.replay_id, args.index))
    finally:
        conn.close()


def cmd_config(args) -> None:
    from .pvp.config import delete_config, list_configs, load_config, save_config
    if args.config_command == "list":
        print(json.dumps([{"id": c.id, "name": c.name, "locked": c.locked}
                          for c in list_configs()], ensure_ascii=False, indent=2))
    elif args.config_command == "show":
        print(json.dumps(load_config(args.config_id).as_dict(),
                         ensure_ascii=False, indent=2))
    elif args.config_command == "save":
        doc = json.loads(Path(args.file).read_text(encoding="utf-8"))
        print(save_config(doc).id)
    elif args.config_command == "delete":
        delete_config(args.config_id)
        print(f"deleted {args.config_id}")


def cmd_capture(args) -> None:
    from .pvp.capture import CaptureService
    from .pvp.replay import ReplayService
    svc = CaptureService()
    doc = svc.load(args.path)
    if args.capture_command == "facts":
        print(json.dumps(svc.facts(doc), ensure_ascii=False, indent=2))
    elif args.capture_command == "to-replay":
        replay = svc.to_replay(args.path)
        conn = connect()
        try:
            print(json.dumps(ReplayService(conn).import_doc(replay),
                             ensure_ascii=False, indent=2))
        finally:
            conn.close()


def cmd_protocol_parse(args) -> None:
    from .protocol import decode_battle, read_tcp_streams

    streams = read_tcp_streams(args.pcap, port=args.port)
    key = bytes.fromhex(args.key) if args.key else None
    cap = decode_battle(streams, key=key)
    payload = {
        "pcap": str(args.pcap),
        "summary": cap.summary(),
        "events": cap.events,
    }
    text = json.dumps(payload, ensure_ascii=False, indent=1, default=str)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text + "\n", encoding="utf-8")
        print(f"wrote {args.out}")
    else:
        print(text[:4000])


def main() -> None:
    parser = argparse.ArgumentParser(prog="roco-arena")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("build-db", help="rebuild data/roco.db from data/game")
    p.add_argument("--db")
    p.set_defaults(func=cmd_build_db)

    p = sub.add_parser("setup", help="create/verify the local DB and print status")
    p.add_argument("--db")
    p.add_argument("--force", action="store_true", help="rebuild even if the DB is ready")
    p.set_defaults(func=cmd_setup)

    p = sub.add_parser("serve", help="start the local web app")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--reload", action="store_true")
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("summary", help="print DB counts")
    p.set_defaults(func=cmd_summary)

    p = sub.add_parser("team", help="team utilities")
    team_sub = p.add_subparsers(dest="team_command", required=True)
    g = team_sub.add_parser("generate", help="generate a legal team")
    g.add_argument("--seed", type=int, default=1)
    g.add_argument("--size", type=int, default=6)
    g.add_argument("--name")
    g.set_defaults(func=cmd_team_generate)

    b = sub.add_parser("bench", help="performance benchmark for battles")
    b.add_argument("--battles", type=int, default=10)
    b.add_argument("--seed", type=int, default=0)
    b.add_argument("--size", type=int, default=6)
    b.add_argument("--agent", default="random", choices=["random", "rule"])
    b.set_defaults(func=cmd_bench)

    p = sub.add_parser("protocol-parse", help="parse a battle pcap into structured events")
    p.add_argument("pcap")
    p.add_argument("--port", type=int, default=8195)
    p.add_argument("--key", help="session key hex; default auto from 0x1002 ACK")
    p.add_argument("--out", help="write JSON here instead of stdout")
    p.set_defaults(func=cmd_protocol_parse)

    p = sub.add_parser("replay", help="replay files: list/export/series/show")
    rs = p.add_subparsers(dest="replay_command", required=True)
    rs.add_parser("list").set_defaults(func=cmd_replay)
    e = rs.add_parser("export")
    e.add_argument("battle_id", nargs="+")
    e.add_argument("--name")
    e.set_defaults(func=cmd_replay)
    s = rs.add_parser("series")
    s.add_argument("--team-a", required=True)
    s.add_argument("--team-b", required=True)
    s.add_argument("--mode", default="6001")
    s.add_argument("--seed", type=int, default=1)
    s.add_argument("--count", type=int, default=3)
    s.add_argument("--config", default="config0_official")
    s.add_argument("--name")
    s.set_defaults(func=cmd_replay)
    sh = rs.add_parser("show")
    sh.add_argument("replay_id")
    sh.add_argument("--index", type=int, default=0)
    sh.set_defaults(func=cmd_replay)
    eo = rs.add_parser("export-one")
    eo.add_argument("replay_id")
    eo.add_argument("--index", type=int, default=0)
    eo.set_defaults(func=cmd_replay)

    p = sub.add_parser("config", help="PVP configs: list/show/save/delete")
    cs = p.add_subparsers(dest="config_command", required=True)
    cs.add_parser("list").set_defaults(func=cmd_config)
    csh = cs.add_parser("show")
    csh.add_argument("config_id")
    csh.set_defaults(func=cmd_config)
    csa = cs.add_parser("save")
    csa.add_argument("file")
    csa.set_defaults(func=cmd_config)
    cde = cs.add_parser("delete")
    cde.add_argument("config_id")
    cde.set_defaults(func=cmd_config)

    p = sub.add_parser("capture", help="capture facts / capture -> replay")
    cs2 = p.add_subparsers(dest="capture_command", required=True)
    cf = cs2.add_parser("facts")
    cf.add_argument("path")
    cf.set_defaults(func=cmd_capture)
    ct = cs2.add_parser("to-replay")
    ct.add_argument("path")
    ct.set_defaults(func=cmd_capture)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
