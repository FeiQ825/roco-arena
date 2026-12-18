"""PVP_CONF.rule_list 模式阵容限制（2026-12-18 新增 3v3 模式）。

E0 数据锚点（PVP_CONF.rule_list + rule_tips）：
  7001  极速对决「每只精灵必须为首领血脉」→ rule3 [19] + rule1（181 精灵池）
  8001  极速对决「至少携带一只魔力猫，水灵，火神」→ rule1（13 精灵池）
  10001 奇异对决「每只精灵必须为奇异血脉或者污染血脉」→ rule3 [23, 24]
  9001  命运对决「使用 3 只随机精灵」→ 无 rule_list（不限制）
  1001–5001 / 6001 无 rule_list
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _modes():
    return json.loads((ROOT / "data" / "game" / "official" / "battle_modes.json")
                      .read_text(encoding="utf-8"))["modes"]


def _mode(mid):
    return next(m for m in _modes() if str(m["pvp_mode_id"]) == mid)


def test_mode_rules_parsed():
    from roco_arena.pvp import mode_rules as mr
    r7001 = mr.parse(_mode("7001"))
    assert r7001["bloodlines"] == {19} and r7001["pool"] and len(r7001["pool"]) == 181
    assert r7001["required"] == 3
    r8001 = mr.parse(_mode("8001"))
    assert r8001["bloodlines"] is None and len(r8001["pool"]) == 13
    assert r8001["required"] == 1
    r10001 = mr.parse(_mode("10001"))
    assert r10001["bloodlines"] == {23, 24}
    assert r10001["required"] == 3
    assert mr.parse(_mode("9001")) == {
        "pool": None, "bloodlines": None, "elements": None, "required": 0}
    assert mr.parse(_mode("1001")) == {
        "pool": None, "bloodlines": None, "elements": None, "required": 0}
    assert mr.parse(_mode("3001"))["elements"] == {"水"}
    assert mr.parse(_mode("4001"))["elements"] == {"虫"}


def test_generation_satisfies_mode_rules(client):
    from roco_arena.engine import EngineData
    data = EngineData.load()
    mapping = data.species_petbase_map
    pool_8001 = mr_pool("8001")
    for mid in ("7001", "8001", "9001", "10001"):
        r = client.post("/api/teams/generate",
                        json={"seed": 77, "size": 3, "mode": mid})
        assert r.status_code == 201, (mid, r.text)
        members = r.json()["members"]
        assert len(members) == 3
        if mid == "7001":
            assert all(int(m["bloodline_id"]) == 19 for m in members)
        if mid == "10001":
            assert all(int(m["bloodline_id"]) in (23, 24) for m in members)
        if mid == "8001":
            pbs = [
                str((mapping.get(m["species_id"]) or {}).get("petbase_id") or "")
                for m in members
            ]
            assert sum(pb in pool_8001 for pb in pbs) >= 1


def mr_pool(mid):
    """返回某模式 rule1 精灵池（测试用，避免重复读 JSON）。"""
    raw = _mode(mid)["raw"]
    return {str(x) for r in raw.get("rule_list") or []
            if r.get("rule") == 1 for x in r.get("para") or []}


def _manual_team(client, data, petbases, name):
    species_by_pb = {}
    for sid, row in data.species_petbase_map.items():
        species_by_pb.setdefault(str(row.get("petbase_id") or ""), sid)
    members = []
    for pb in petbases:
        sid = species_by_pb[pb]
        moves = list((data.pet_skill_pools or {}).get(pb) or [])[:4]
        assert len(moves) == 4, (pb, moves)
        members.append({"species_id": sid, "moves": moves})
    r = client.post("/api/teams", json={"name": name, "members": members})
    assert r.status_code == 201, r.text
    return r.json()["team_id"]


def test_8001_requires_at_least_one_starter_pool_member_not_whole_team(client):
    """8001 rule_num=1：只需 1 只御三家池精灵，其余 2 只可为任意合法精灵。"""
    from roco_arena.engine import EngineData
    data = EngineData.load()
    ok = _manual_team(client, data, ["3001", "3004", "3008"], "8001-ok")
    ok2 = _manual_team(client, data, ["3002", "3010", "3014"], "8001-ok2")
    bad = _manual_team(client, data, ["3004", "3008", "3010"], "8001-bad")

    r = client.post("/api/battles", json={
        "team_a": ok, "team_b": ok2, "seed": 2, "mode": "8001",
        "agent_player": "random", "agent_opponent": "random",
    })
    assert r.status_code == 201, r.text

    # bad 队 0 只匹配；即使对手 ok 队有 1 只匹配，也不能合并两队计数放行。
    r = client.post("/api/battles", json={
        "team_a": bad, "team_b": ok, "seed": 2, "mode": "8001",
        "agent_player": "random", "agent_opponent": "random",
    })
    assert r.status_code == 400, r.text
    assert "至少需要 1 只" in r.text


def test_8001_generation_can_fill_non_pool_slots(client):
    """自动队只保证至少 1 只来自 13 池，不应把其余 2 个位置也锁死在该池。"""
    from roco_arena.engine import EngineData
    data = EngineData.load()
    mapping = data.species_petbase_map
    pool = mr_pool("8001")
    saw_outside = False
    for seed in range(1, 21):
        r = client.post("/api/teams/generate",
                        json={"seed": seed, "size": 3, "mode": "8001"})
        assert r.status_code == 201, (seed, r.text)
        pbs = [
            str((mapping.get(m["species_id"]) or {}).get("petbase_id") or "")
            for m in r.json()["members"]
        ]
        assert sum(pb in pool for pb in pbs) >= 1, (seed, pbs)
        saw_outside = saw_outside or any(pb not in pool for pb in pbs)
    assert saw_outside


def test_battle_accepts_mode_generated_team(client):
    for mid in ("7001", "8001", "9001", "10001"):
        ta = client.post("/api/teams/generate",
                         json={"seed": 81, "size": 3, "mode": mid}).json()
        tb = client.post("/api/teams/generate",
                         json={"seed": 82, "size": 3, "mode": mid}).json()
        r = client.post("/api/battles", json={
            "team_a": ta["team_id"], "team_b": tb["team_id"], "seed": 2,
            "mode": mid, "agent_player": "random", "agent_opponent": "random",
        })
        assert r.status_code == 201, (mid, r.text)


def test_battle_rejects_team_outside_mode_rules(client):
    """普通随机队（无模式限制生成）打 7001 → 400（不在池 / 非首领血脉）。"""
    ta = client.post("/api/teams/generate", json={"seed": 11, "size": 3}).json()
    tb = client.post("/api/teams/generate", json={"seed": 12, "size": 3}).json()
    r = client.post("/api/battles", json={
        "team_a": ta["team_id"], "team_b": tb["team_id"], "seed": 2,
        "mode": "7001", "agent_player": "random", "agent_opponent": "random",
    })
    assert r.status_code == 400, r.text
    assert "极速对决" in r.text


def test_water_and_bug_modes_generate_and_validate_elements(client):
    """3001 激流对决只出水系；4001 虫虫对决只出虫系；错系别队伍被 400 拦截。"""
    mapping = json.loads((ROOT / "data" / "game" / "official" / "species_petbase_map.json")
                         .read_text(encoding="utf-8"))["mapping"]
    elements = json.loads((ROOT / "data" / "game" / "official" / "pet_elements.json")
                          .read_text(encoding="utf-8"))["elements"]
    for mid, want in (("3001", "水"), ("4001", "虫")):
        r = client.post("/api/teams/generate", json={"seed": 77, "size": 6, "mode": mid})
        assert r.status_code == 201, (mid, r.text)
        members = r.json()["members"]
        assert len(members) == 6
        for m in members:
            pb = str((mapping.get(m["species_id"]) or {}).get("petbase_id") or m["species_id"])
            assert want in (elements.get(pb) or []), (mid, m["name"], pb)
    # 普通队伍打 3001 → 400
    ta = client.post("/api/teams/generate", json={"seed": 11, "size": 6}).json()
    tb = client.post("/api/teams/generate", json={"seed": 12, "size": 6}).json()
    r = client.post("/api/battles", json={
        "team_a": ta["team_id"], "team_b": tb["team_id"], "seed": 2,
        "mode": "3001", "agent_player": "random", "agent_opponent": "random",
    })
    assert r.status_code == 400, r.text
    assert "激流对决" in r.text


def test_ranked_skill_ban_table_and_battle_rejection(client):
    """排位 5001 启用 PVP_RANK_SKILL_BAN_CONF：水蓝蓝不能携带润泽 7050220。"""
    from roco_arena.engine import EngineData
    from roco_arena.pvp import mode_rules as mr
    data = EngineData.load()
    bans = mr.pet_skill_bans(_mode("5001"), data)
    assert "3002" in bans and "7050220" in bans["3002"]
    assert mr.pet_skill_bans(_mode("1001"), data) == {}

    # 用一次普通生成拿到 6 个不同进化链的合法物种，再改造成 6 人手动队；
    # 其中 1 只换成水蓝蓝 NO.008 并携带禁用技能 7050220。
    gen = client.post("/api/teams/generate", json={"seed": 11, "size": 6}).json()
    mapping = data.species_petbase_map
    keep = []
    for m in gen["members"]:
        pb = str((mapping.get(m["species_id"]) or {}).get("petbase_id") or "")
        if pb in ("3002", "3033", "3005") or m["name"] in ("水蓝蓝", "波波拉", "水灵"):
            continue
        pool = list((data.pet_skill_pools or {}).get(pb) or [])[:4]
        keep.append({"species_id": m["species_id"], "moves": pool})
    assert len(keep) >= 5
    members = keep[:5] + [{
        "species_id": "NO.008",
        "moves": ["7050220", "7050160", "7020780", "7020880"],
    }]
    bad = client.post("/api/teams", json={"name": "禁用技能测试", "members": members})
    assert bad.status_code == 201, bad.text
    ok = client.post("/api/teams/generate",
                     json={"seed": 11, "size": 6, "mode": "5001"}).json()
    r = client.post("/api/battles", json={
        "team_a": bad.json()["team_id"], "team_b": ok["team_id"],
        "seed": 2, "mode": "5001",
        "agent_player": "random", "agent_opponent": "random",
    })
    assert r.status_code == 400, r.text
    assert "排位赛禁用技能" in r.text


def test_ranked_generation_avoids_banned_pet_skill(client):
    """排位 5001 自动队生成的队伍可正常开战（不携带禁用组合）。"""
    for seed in (21, 22):
        ta = client.post("/api/teams/generate",
                         json={"seed": seed, "size": 6, "mode": "5001"}).json()
        tb = client.post("/api/teams/generate",
                         json={"seed": seed + 100, "size": 6, "mode": "5001"}).json()
        r = client.post("/api/battles", json={
            "team_a": ta["team_id"], "team_b": tb["team_id"],
            "seed": 3, "mode": "5001",
            "agent_player": "random", "agent_opponent": "random",
        })
        assert r.status_code == 201, (seed, r.text)


def test_all_ten_pvp_modes_generate_and_start(client):
    """10 个官方模式全链路：按 team_num 生成 → 对战校验 → 开战 201。"""
    sizes = {"1001": 6, "2001": 6, "3001": 6, "4001": 6, "5001": 6,
             "6001": 3, "7001": 3, "8001": 3, "9001": 3, "10001": 3}
    for mid, size in sizes.items():
        ta = client.post("/api/teams/generate",
                         json={"seed": 31, "size": size, "mode": mid})
        tb = client.post("/api/teams/generate",
                         json={"seed": 32, "size": size, "mode": mid})
        assert ta.status_code == 201, (mid, ta.text)
        assert tb.status_code == 201, (mid, tb.text)
        r = client.post("/api/battles", json={
            "team_a": ta.json()["team_id"], "team_b": tb.json()["team_id"],
            "seed": 5, "mode": mid,
            "agent_player": "random", "agent_opponent": "random",
        })
        assert r.status_code == 201, (mid, r.text)


def test_generate_size_defaults_to_mode_team_num(client):
    """不传 size 时按模式人数生成；显式传错人数直接 400。"""
    for mid, want in (("1001", 6), ("6001", 3), ("7001", 3), ("10001", 3)):
        r = client.post("/api/teams/generate", json={"seed": 33, "mode": mid})
        assert r.status_code == 201, (mid, r.text)
        assert len(r.json()["members"]) == want
    bad = client.post("/api/teams/generate",
                      json={"seed": 33, "size": 6, "mode": "6001"})
    assert bad.status_code == 400 and "requires 3 members" in bad.text


def test_generate_rejects_unknown_mode(client):
    """拼错 mode 时不能静默按默认模式生成队伍，否则开战才 400。"""
    r = client.post("/api/teams/generate",
                    json={"seed": 1, "size": 3, "mode": "9999"})
    assert r.status_code == 400, r.text
    assert "unknown battle mode" in r.text


def test_ambiguous_mode_name_is_rejected(client):
    """中文名重名（极速对决 6001/7001/8001）时必须用 pvp_mode_id，不能静默取首条。"""
    ta = client.post("/api/teams/generate", json={"seed": 11, "size": 3}).json()
    tb = client.post("/api/teams/generate", json={"seed": 12, "size": 3}).json()
    r = client.post("/api/battles", json={
        "team_a": ta["team_id"], "team_b": tb["team_id"], "seed": 2,
        "mode": "极速对决", "agent_player": "random", "agent_opponent": "random",
    })
    assert r.status_code == 400, r.text
    assert "ambiguous battle mode" in r.text
    assert "6001" in r.text and "7001" in r.text and "8001" in r.text

    g = client.post("/api/teams/generate",
                    json={"seed": 7, "mode": "极速对决"})
    assert g.status_code == 400, g.text
    assert "ambiguous battle mode" in g.text


def test_generated_team_members_roundtrip_direct_service(db_file):
    """Service 层：team_get 成员带 instance_id，重新 create 必须分配新实例而非主键冲突。"""
    import sqlite3
    from roco_arena.services import TeamService

    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    svc = TeamService(conn)
    modes = ("1001", "2001", "3001", "4001", "5001",
             "6001", "7001", "8001", "9001", "10001")
    for mid in modes:
        team = svc.generate(seed=7, mode=mid)
        old_ids = {m["instance_id"] for m in team["members"]}
        created = svc.create({"name": f"direct-rt-{mid}",
                              "members": team["members"]})
        assert [m["species_id"] for m in created["members"]] == \
               [m["species_id"] for m in team["members"]]
        assert {m["instance_id"] for m in created["members"]}.isdisjoint(old_ids)


def test_random_modes_use_official_random_pet_library(client):
    """命运对决 2001 / 9001 只能从 PVP_RANDOM_PET_LIBRARY_CONF 抽精灵。"""
    from roco_arena.engine import EngineData
    data = EngineData.load()
    pool = set(data.pvp_random_pets)
    assert len(pool) == 176
    mapping = data.species_petbase_map
    for mid, size in (("2001", 6), ("9001", 3)):
        r = client.post("/api/teams/generate",
                        json={"seed": 77, "size": size, "mode": mid})
        assert r.status_code == 201, (mid, r.text)
        for m in r.json()["members"]:
            pb = str((mapping.get(m["species_id"]) or {}).get("petbase_id") or "")
            assert pb in pool, (mid, m["name"], pb)


def test_random_mode_rejects_manual_team_outside_pet_pool(client):
    """命运对决 9001 手动队伍若含随机池外的精灵 → 开战 400。"""
    from roco_arena.engine import EngineData
    data = EngineData.load()
    mapping = data.species_petbase_map
    gen = client.post("/api/teams/generate",
                      json={"seed": 77, "size": 3, "mode": "9001"}).json()
    members = []
    for m in gen["members"]:
        pb = str((mapping.get(m["species_id"]) or {}).get("petbase_id") or "")
        moves = list(data.pet_skill_pools.get(pb) or [])[:4]
        members.append({"species_id": m["species_id"], "moves": moves})
    # NO.001 迪莫(3004) 不在 pvp_random_pets 池内
    members[0] = {"species_id": "NO.001",
                  "moves": list(data.pet_skill_pools["3004"])[:4]}
    bad = client.post("/api/teams", json={"name": "随机池外", "members": members})
    assert bad.status_code == 201, bad.text
    ok = client.post("/api/teams/generate",
                     json={"seed": 78, "size": 3, "mode": "9001"}).json()
    r = client.post("/api/battles", json={
        "team_a": bad.json()["team_id"], "team_b": ok["team_id"],
        "seed": 2, "mode": "9001",
        "agent_player": "random", "agent_opponent": "random",
    })
    assert r.status_code == 400, r.text
    assert "随机精灵池" in r.text
