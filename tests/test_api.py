from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_custom_move_survives_rebuild(client, db_file, monkeypatch):
    move = {
        "name_zh": "测试重建",
        "element": "normal",
        "category": "physical",
        "power": 40,
        "energy_cost": 1,
        "description": "测试自定义数据在 rebuild 后仍然存在。",
        "effects": [{"kind": "damage"}],
        "tags": ["damage"],
    }
    r = client.post("/api/moves", json=move)
    assert r.status_code == 201, r.text
    env = {**os.environ, "ROCO_ARENA_CUSTOM_DIR": str(db_file.parent / "custom")}
    subprocess.run(
        [sys.executable, str(ROOT / "data_import" / "build_db.py"), "--db", str(db_file), "--force"],
        check=True, capture_output=True, text=True, env=env,
    )
    r = client.get("/api/moves", params={"q": "测试重建"})
    assert r.status_code == 200
    assert r.json(), "custom move should be re-imported after rebuild"


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "ok"
    assert data["counts"]["species"] >= 461
    assert data["counts"]["moves"] >= 491


def test_species_search_and_detail(client):
    r = client.get("/api/species", params={"q": "迪莫", "limit": 20})
    assert r.status_code == 200
    rows = r.json()
    assert rows
    sid = next(row["id"] for row in rows if row["id"] == "NO.001")
    r = client.get(f"/api/species/{sid}")
    assert r.status_code == 200
    sp = r.json()
    assert sp["elements"]
    assert sp["moves"]


def test_species_natures_are_offsets_not_base_changes(client):
    r = client.get("/api/species/NO.001/natures", params={"pvp": True, "star": 5})
    assert r.status_code == 200, r.text
    data = r.json()
    assert len(data["natures"]) == 30
    by_name = {n["name_zh"]: n for n in data["natures"]}
    # 固执: atk +20%, spatk -10%（NATURE_CONF 负向同样生效）
    assert by_name["固执"]["adjusted_base"]["atk"] == round(data["base_stats"]["atk"] * 1.2, 2)
    assert by_name["固执"]["adjusted_base"]["spatk"] == round(data["base_stats"]["spatk"] * 0.9, 2)
    # 胆小: speed +20%, atk -10%
    assert by_name["胆小"]["adjusted_base"]["speed"] == round(data["base_stats"]["speed"] * 1.2, 2)
    assert by_name["胆小"]["adjusted_base"]["atk"] == round(data["base_stats"]["atk"] * 0.9, 2)
    # 稳重: 物防 +20%, 物攻 -10%
    assert by_name["稳重"]["adjusted_base"]["defense"] == round(data["base_stats"]["defense"] * 1.2, 2)
    assert by_name["稳重"]["adjusted_base"]["atk"] == round(data["base_stats"]["atk"] * 0.9, 2)
    # normal 5-star: 固执 spatk -10%
    r2 = client.get("/api/species/NO.001/natures", params={"pvp": False, "star": 5})
    norm = {n["name_zh"]: n for n in r2.json()["natures"]}
    assert norm["固执"]["adjusted_base"]["spatk"] == round(data["base_stats"]["spatk"] * 0.9, 2)


def test_create_move_and_species(client):
    move = {
        "name_zh": "测试重压",
        "element": "stone",
        "category": "physical",
        "power": 80,
        "energy_cost": 3,
        "description": "双方体重差越大，威力越高。",
        "effects": [{"kind": "damage"}],
        "power_formula": {"id": "weight_diff_tiers", "params": {"tiers": [[0, 4, 20]]}},
        "tags": ["damage", "weight_diff"],
    }
    r = client.post("/api/moves", json=move)
    assert r.status_code == 201, r.text
    mid = r.json()["id"]
    r = client.get(f"/api/moves/{mid}")
    assert r.status_code == 200
    assert r.json()["raw"]["power_formula"]["id"] == "weight_diff_tiers"

    species = {
        "name_zh": "测试巨兽",
        "elements": ["stone"],
        "base_stats": {"hp": 100, "atk": 100, "defense": 90, "spatk": 50, "spdef": 80, "speed": 40},
        "move_pool": [mid],
    }
    r = client.post("/api/species", json=species)
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    r = client.get(f"/api/species/{sid}")
    assert r.status_code == 200
    assert r.json()["moves"][0]["name_zh"] == "测试重压"


def test_invalid_species_rejected(client):
    r = client.post("/api/species", json={
        "name_zh": "坏精灵",
        "elements": ["not_a_type"],
        "base_stats": {"hp": 1, "atk": 1, "defense": 1, "spatk": 1, "spdef": 1, "speed": 1},
    })
    assert r.status_code == 400


def test_generate_team_is_deterministic(client):
    r1 = client.post("/api/teams/generate", json={"seed": 123, "size": 3})
    assert r1.status_code == 201, r1.text
    t1 = r1.json()
    assert len(t1["members"]) == 3
    assert len({m["evolution_chain_id"] for m in t1["members"]}) == 3
    for m in t1["members"]:
        assert len(m["moves"]) == 4

    r2 = client.post("/api/teams/generate", json={"seed": 123, "size": 3})
    t2 = r2.json()
    assert [m["species_id"] for m in t1["members"]] == [m["species_id"] for m in t2["members"]]


def test_team_validation_duplicate_chain(client):
    r = client.post("/api/teams/generate", json={"seed": 5, "size": 2})
    members = r.json()["members"]
    payload = {
        "name": "非法队伍",
        "members": [
            {"species_id": members[0]["species_id"], "moves": members[0]["moves"]},
            {"species_id": members[0]["species_id"], "moves": members[0]["moves"]},
        ],
    }
    r = client.post("/api/teams", json=payload)
    assert r.status_code == 400


def test_official_endpoints(client):
    r = client.get("/api/official/skills", params={"q": "抓挠"})
    assert r.status_code == 200
    rows = r.json()
    assert rows and rows[0]["skill_id"] == "7020360"
    assert rows[0]["priority"] == 0

    r = client.get("/api/official/battle_modes")
    assert r.status_code == 200
    assert len(r.json()) == 6

    r = client.get("/api/official/natures")
    assert r.status_code == 200
    assert len(r.json()) == 31

    r = client.get("/api/official/effects", params={"limit": 2000})
    assert r.status_code == 200
    assert len(r.json()) == 1395  # 当前版 EFFECT_CONF

    r = client.get("/api/official/skills/7020360")
    assert r.status_code == 200
    assert r.json()["name_zh"] == "抓挠"

    r = client.get("/api/official/not_a_kind")
    assert r.status_code == 400


def test_start_battle_and_retrieve(client):
    ta = client.post("/api/teams/generate", json={"seed": 11, "size": 6}).json()
    tb = client.post("/api/teams/generate", json={"seed": 12, "size": 6}).json()
    r = client.post("/api/battles", json={
        "team_a": ta["team_id"], "team_b": tb["team_id"],
        "seed": 99, "agent_player": "random", "agent_opponent": "random",
    })
    assert r.status_code == 201, r.text
    result = r.json()
    assert result["winner"] in ("player", "opponent", None)
    assert result["events_count"] > 0

    r = client.get(f"/api/battles/{result['battle_id']}")
    assert r.status_code == 200
    assert r.json()["status"] == "finished"

    r = client.get(f"/api/battles/{result['battle_id']}/events")
    assert r.status_code == 200
    events = r.json()
    kinds = {e["kind"] for e in events}
    assert {"move_used", "damage_dealt", "faint", "battle_end"} <= kinds


def test_battle_requires_teams(client):
    r = client.post("/api/battles", json={})
    assert r.status_code == 400


def test_team_num_enforced(client):
    """BATTLE_CONF/PVP_CONF team_num：6001=3，1001=6。"""
    ta = client.post("/api/teams/generate", json={"seed": 31, "size": 3}).json()
    tb = client.post("/api/teams/generate", json={"seed": 32, "size": 3}).json()
    r = client.post("/api/battles", json={
        "team_a": ta["team_id"], "team_b": tb["team_id"], "mode": "1001",
        "seed": 1, "agent_player": "random", "agent_opponent": "random"})
    assert r.status_code == 400
    r = client.post("/api/battles", json={
        "team_a": ta["team_id"], "team_b": tb["team_id"], "mode": "6001",
        "seed": 1, "agent_player": "random", "agent_opponent": "random"})
    assert r.status_code == 201, r.text


def test_rule_agent_battle(client):
    ta = client.post("/api/teams/generate", json={"seed": 21, "size": 6}).json()
    tb = client.post("/api/teams/generate", json={"seed": 22, "size": 6}).json()
    r = client.post("/api/battles", json={
        "team_a": ta["team_id"], "team_b": tb["team_id"],
        "seed": 5, "agent_player": "rule", "agent_opponent": "random",
    })
    assert r.status_code == 201, r.text
    result = r.json()
    assert result["winner"] in ("player", "opponent", None)
    # Rule Agent 不应产生非法动作事件；智能体异常由 runner 降级为兜底动作，
    # 但会记 agent_error——出现即说明规则智能体没在正常决策。
    events = client.get(f"/api/battles/{result['battle_id']}/events").json()
    assert not any(e["kind"] == "invalid_action" for e in events)
    assert not any(e["kind"] == "agent_error" for e in events), [
        e for e in events if e["kind"] == "agent_error"][:3]


def test_create_team_rejects_nonlegal_form(client):
    """手动建队不允许 non-legal 形态（首领/剧情形态必须战斗内变身）。"""
    payload = {"name": "nonlegal-test", "members": [
        {"species_id": "NO.084-0150",
         "moves": ["mv0001", "mv0002", "mv0003", "mv0004"]},
    ]}
    r = client.post("/api/teams", json=payload)
    assert r.status_code == 400, r.text
    assert "legal" in r.text


def test_audit_summary(client):
    r = client.get("/api/audit/summary")
    assert r.status_code == 200
    data = r.json()
    assert data["total"] >= 491
    assert data["audited"] >= 491
    assert data["by_status"]
