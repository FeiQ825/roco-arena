"""Web/API 集成测试：队伍、对战、图鉴（官方 PETBASE 口径）。

旧的 NRC 只读接口（/api/species、/api/moves、/api/abilities、/api/official、
/api/config、/api/audit）已删除，读数据统一走 /api/dex 与 /api/skills。
"""

from __future__ import annotations


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "ok"
    # SQLite 静态/个体库仍在（队伍与对战用），官方表另外有产物
    assert data["counts"]["species"] >= 461
    assert data["counts"]["moves"] >= 491
    assert data["counts"]["official_petbase"] == 1321


def test_legacy_read_endpoints_are_gone(client):
    """旧读接口必须保持 404：防止 Web 又回到 NRC 461 只的口径。"""
    for path in ("/api/species", "/api/moves", "/api/abilities",
                 "/api/official/skills", "/api/config/elements", "/api/audit/summary"):
        assert client.get(path).status_code == 404, path


def test_dex_meta(client):
    d = client.get("/api/dex/meta").json()
    assert d["pets_all"] == 1321
    assert d["pets_player"] == 629
    assert d["skills_all"] == 2094
    assert d["skills_player"] == 609
    assert d["features_all"] == 598
    assert len(d["elements"]) == 18
    assert {e["name"] for e in d["elements"]} >= {"草", "火", "水", "光", "恶"}


def test_dex_list_scopes_and_filters(client):
    p = client.get("/api/dex", params={"scope": "player", "limit": 5}).json()
    assert p["total"] == 629 and len(p["items"]) == 5
    assert all(item["player"] for item in p["items"])

    a = client.get("/api/dex", params={"scope": "all", "limit": 5}).json()
    assert a["total"] == 1321

    q = client.get("/api/dex", params={"q": "迪莫", "limit": 10}).json()
    assert q["total"] > 0
    assert all("迪莫" in i["name"] for i in q["items"])

    e = client.get("/api/dex", params={"element": 3, "limit": 10}).json()
    assert e["total"] > 0
    assert all(any(x["code"] == 3 for x in i["elements"]) for i in e["items"])

    none = client.get("/api/dex", params={"q": "不存在的精灵zzz"}).json()
    assert none["total"] == 0 and none["items"] == []


def test_dex_detail(client):
    d = client.get("/api/dex/3001").json()
    assert d["name"] == "喵喵"
    assert d["elements"] == [{"code": 3, "name": "草"}]
    assert d["panel"]["hp"] > 0
    assert len(d["panel"]) == 6
    assert d["feature"]["name"] == "氧循环"
    assert d["moves"] and len(d["moves"]) > 4
    assert d["evolution"] and len(d["evolution"]["members"]) >= 2
    assert client.get("/api/dex/not-a-pet").status_code == 404


def test_skills_endpoints(client):
    p = client.get("/api/skills", params={"limit": 5}).json()
    assert p["total"] == 609 and len(p["items"]) == 5
    assert all(i["player"] for i in p["items"])

    a = client.get("/api/skills", params={"scope": "all", "limit": 5}).json()
    assert a["total"] == 2094

    s = client.get("/api/skills/7020360").json()
    assert s["name"] == "抓挠"
    assert s["category"] == "physical" and s["power"] > 0
    assert client.get("/api/skills/not-a-skill").status_code == 404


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


def test_battle_modes_endpoint_lists_official_modes(client):
    """/api/battle-modes：官方 PVP_CONF 全部 10 个模式（含 2026-12-18 新增 4 个 3v3）。"""
    r = client.get("/api/battle-modes")
    assert r.status_code == 200
    modes = r.json()["modes"]
    assert len(modes) == 10
    by_id = {m["pvp_mode_id"]: m for m in modes}
    assert {"7001", "8001", "9001", "10001"} <= set(by_id)
    assert by_id["1001"]["team_num"] == 6 and by_id["1001"]["available_hp"] == 4
    for mid in ("7001", "8001", "9001", "10001"):
        assert by_id[mid]["team_num"] == 3
        assert by_id[mid]["available_hp"] == 2
    assert by_id["7001"]["desc"]


def test_new_3v3_mode_battle_via_api(client):
    """新 3v3 模式（7001 极速对决）可正常开打并出结果。"""
    ta = client.post("/api/teams/generate",
                     json={"seed": 31, "size": 3, "mode": "7001"}).json()
    tb = client.post("/api/teams/generate",
                     json={"seed": 32, "size": 3, "mode": "7001"}).json()
    r = client.post("/api/battles", json={
        "team_a": ta["team_id"], "team_b": tb["team_id"],
        "seed": 3, "mode": "7001",
        "agent_player": "random", "agent_opponent": "random",
    })
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["mode"] == "7001"
    assert body["winner"] in ("player", "opponent", None)


def test_generated_team_roundtrips_through_manual_create(client):
    """自动队成员的 NRC 技能 id 应能原样回传 /api/teams（create 兼容 NRC/官方 id）。"""
    gen = client.post("/api/teams/generate", json={"seed": 31, "size": 6})
    assert gen.status_code == 201, gen.text
    team = gen.json()
    r = client.post("/api/teams", json={"name": "回传队", "members": team["members"]})
    assert r.status_code == 201, r.text
    created = r.json()
    assert [m["species_id"] for m in created["members"]] == \
           [m["species_id"] for m in team["members"]]


def test_generate_rejects_magic_without_valid_target_under_mode_bloodlines(client):
    """10001 只允许 23/24 血脉，显式选择需 19 血脉的 7010070 应 400。"""
    r = client.post("/api/teams/generate", json={
        "seed": 1, "size": 3, "mode": "10001", "magic_skill": "7010070",
    })
    assert r.status_code == 400, r.text
    assert "7010070" in r.text
    # 普通模式仍可自动把首位设为 19 血脉并正常开战
    ta = client.post("/api/teams/generate", json={
        "seed": 1, "size": 6, "magic_skill": "7010070",
    })
    assert ta.status_code == 201, ta.text
    assert any(int(m.get("bloodline_id") or 0) == 19 for m in ta.json()["members"])
