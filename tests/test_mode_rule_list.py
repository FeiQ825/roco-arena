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
    r8001 = mr.parse(_mode("8001"))
    assert r8001["bloodlines"] is None and len(r8001["pool"]) == 13
    r10001 = mr.parse(_mode("10001"))
    assert r10001["bloodlines"] == {23, 24}
    assert mr.parse(_mode("9001")) == {"pool": None, "bloodlines": None, "elements": None}
    assert mr.parse(_mode("1001")) == {"pool": None, "bloodlines": None, "elements": None}
    assert mr.parse(_mode("3001"))["elements"] == {"水"}
    assert mr.parse(_mode("4001"))["elements"] == {"虫"}


def test_generation_satisfies_mode_rules(client):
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
            pool = {"焰火", "魔力猫", "水蓝蓝", "喵喵", "火花", "水灵", "火神",
                    "喵呜", "叶冕魔力猫", "圣水守护", "烈火战神", "武斗酷猫", "波波拉"}
            assert {m["name"] for m in members} <= pool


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
