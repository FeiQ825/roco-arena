"""PVP 回放：多局文件、跳转、单局导出、系列赛。"""

from __future__ import annotations

import sqlite3

from roco_arena.pvp.replay import ReplayService


def _battle(db_file, seed=1):
    from roco_arena.services import BattleService, TeamService
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    try:
        ts = TeamService(conn)
        a = ts.generate(seed, 3, "A")
        b = ts.generate(seed + 100, 3, "B")
        svc = BattleService(conn)
        out = svc.start({"team_a": a["team_id"], "team_b": b["team_id"],
                         "mode": "6001", "seed": seed})
        return conn, a, b, out
    except Exception:
        conn.close()
        raise


def test_replay_export_jump_and_single(db_file, tmp_path):
    conn, a, b, s1 = _battle(db_file, 1)
    try:
        svc = ReplayService(conn, replay_dir=tmp_path)
        # 再打一局，组成 2 局系列
        s2 = __import__("roco_arena.services", fromlist=["BattleService"]).BattleService(conn).start(
            {"team_a": a["team_id"], "team_b": b["team_id"],
             "mode": "6001", "seed": 2})
        summary = svc.export_battles([s1["battle_id"], s2["battle_id"]],
                                     name="两局")
        assert summary["battle_count"] == 2
        rid = summary["replay_id"]
        assert any(x["replay_id"] == rid for x in svc.list())
        doc = svc.load(rid)
        assert doc["format"] == "roco-arena-replay"
        assert len(doc["battles"]) == 2
        b1 = svc.battle_at(rid, 1)
        assert b1["index"] == 1 and b1["events"]
        assert b1["state_hash"]
        path = svc.export_single(rid, 1)
        assert path.exists()
        one = ReplayService(conn, replay_dir=tmp_path).load(path.stem)
        assert one["battles"][0]["battle_id"] == b1["battle_id"]
    finally:
        conn.close()


def test_replay_series_uses_engine(db_file, tmp_path):
    conn, a, b, _ = _battle(db_file, 3)
    try:
        svc = ReplayService(conn, replay_dir=tmp_path)
        out = svc.create_series(team_a=a["team_id"], team_b=b["team_id"],
                                mode="6001", seed=10, count=2)
        assert out["battle_count"] == 2
        doc = svc.load(out["replay_id"])
        assert [x["seed"] for x in doc["battles"]] == [10, 11]
        assert all(x["config_id"] == "config0_official" for x in doc["battles"])
    finally:
        conn.close()


def test_replay_api_series_jump_export(client):
    a = client.post("/api/teams/generate", json={"seed": 51, "size": 3}).json()
    b = client.post("/api/teams/generate", json={"seed": 52, "size": 3}).json()
    r = client.post("/api/replays/series", json={
        "team_a": a["team_id"], "team_b": b["team_id"],
        "mode": "6001", "seed": 7, "count": 2,
        "config_id": "config0_official", "name": "API 两局"})
    assert r.status_code == 201, r.text
    rid = r.json()["replay_id"]
    assert r.json()["battle_count"] == 2
    assert client.get(f"/api/replays/{rid}").status_code == 200
    b1 = client.get(f"/api/replays/{rid}/battles/1")
    assert b1.status_code == 200 and b1.json()["index"] == 1
    exp = client.get(f"/api/replays/{rid}/battles/1/export")
    assert exp.status_code == 200
    assert exp.headers["content-type"].startswith("application/json")
    assert any(x["replay_id"] == rid for x in client.get("/api/replays").json())
