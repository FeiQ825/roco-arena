"""抓包系统：读取已解码 module JSON → facts / replay。"""

from roco_arena.pvp.capture import CaptureService


def test_capture_facts_and_replay():
    svc = CaptureService()
    doc = svc.load("battle_1128_module.json")   # data/protocol 下
    facts = svc.facts(doc)
    assert facts["summary"]["rounds_observed"] >= 1
    assert facts["event_counts"]
    assert facts["damage_samples"]
    # 官方中毒 tick 抓包证据：dam_type=0（状态伤害无系别）
    poison = [d for d in facts["damage_samples"] if d.get("source_id") == 20070010]
    assert poison and all(d["dam_type"] == 0 for d in poison)

    replay = svc.to_replay("battle_1128_module.json")
    assert replay["format"] == "roco-arena-replay"
    assert replay["config_id"] == "capture"
    assert replay["battles"][0]["events"]


def test_capture_calls_pvp_engine(db_file):
    import sqlite3
    from roco_arena.services import TeamService
    from roco_arena.pvp.capture import CaptureService
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    try:
        ts = TeamService(conn)
        a = ts.generate(81, 3, "A")
        b = ts.generate(82, 3, "B")
        out = CaptureService().run_engine(
            conn, "battle_1128_module.json",
            team_a=a["team_id"], team_b=b["team_id"], mode="6001")
        assert out["config_id"] == "config0_official"
        assert isinstance(out["seed"], int)
        assert out["events_count"] > 0
    finally:
        conn.close()
