"""排位 5001 奇异技能限制（PVP_CONF.pvp_rank_is_open_limit_fantastic=1）。

官方客户端口径（2026-12-18 反编译源码）：
  - BattleUtils.IsBanFantasticSkillInRankPvp：仅 PTT_PVP_BATTLE_4（排位）且
    PVP_CONF.pvp_rank_is_open_limit_fantastic == 1 时启用；
  - PetUtils.IsAnyPetInfoEquippedFantasticSkill：只检查 blood_id 为
    PBT_NIGHTMARE(23) / PBT_FANTASTIC(24) 的精灵，若 4 个装备技能中带
    PetNewSkillSrc.PNSS_PET_BLOOD（血脉技能）则拒绝匹配；
  - 匹配入口错误码 ERR_ZONE_PVP_RANK_LIMIT_FANTASTIC(2631)，
    BATTLE_GLOBAL_CONFIG.pvp_rank_character19 =
    「队伍中有精灵携带奇异技能，将无法进行匹配」。
"""

from __future__ import annotations

from roco_arena.engine import EngineData


def _legal_moves(data: EngineData, pb: str, *, with_blood: bool) -> list[str]:
    pool = [str(x) for x in (data.pet_skill_pools.get(pb) or [])
            if str(x) in data.moves]
    bans = {str(x) for x in ((data.pvp_skill_bans.get("1") or {}).get(pb) or [])}
    pool = [x for x in pool if x not in bans]
    blood = {str(v) for v in (data.pet_blood_skills.get(pb) or {}).values()}
    normal = [x for x in pool if x not in blood]
    blood_pool = [x for x in pool if x in blood]
    assert len(normal) >= 3
    if with_blood:
        assert blood_pool, pb
        return [blood_pool[0], *normal[:3]]
    return normal[:4]


def _manual_team(client, data: EngineData, generated: list[dict],
                 *, first_blood: str, first_with_blood: bool,
                 name: str) -> str:
    members = []
    for i, src in enumerate(generated):
        pb = str((data.species_petbase_map.get(str(src["species_id"])) or {})
                 .get("petbase_id") or "")
        assert pb, src
        members.append({
            "species_id": src["species_id"],
            "bloodline_id": first_blood if i == 0 else str(src.get("bloodline_id") or "1"),
            "moves": _legal_moves(
                data, pb, with_blood=(i == 0 and first_with_blood)),
        })
    r = client.post("/api/teams", json={"name": name, "members": members})
    assert r.status_code == 201, r.text
    return r.json()["team_id"]


def test_pet_blood_skill_mapping_is_loaded():
    data = EngineData.load()
    m = data.pet_blood_skills["3001"]
    assert m["1"] == "7020910"    # 普通血脉 → blood_skill_COMMON
    assert m["2"] == "7030170"    # 草系血脉 → blood_skill_GRASS
    assert len(m) == 18


def test_rank_rejects_blood_skill_on_nightmare_and_fantastic(client):
    data = EngineData.load()
    valid = client.post("/api/teams/generate",
                        json={"seed": 51, "size": 6, "mode": "5001"}).json()
    assert len(valid["members"]) == 6
    valid_id = valid["team_id"]

    fantastic = _manual_team(
        client, data, valid["members"], first_blood="24",
        first_with_blood=True, name="5001 奇异血脉带奇异技能")
    nightmare = _manual_team(
        client, data, valid["members"], first_blood="23",
        first_with_blood=True, name="5001 污染血脉带血脉技能")
    clean_fantastic = _manual_team(
        client, data, valid["members"], first_blood="24",
        first_with_blood=False, name="5001 奇异血脉不带奇异技能")

    for bad_id, label in ((fantastic, "24"), (nightmare, "23")):
        r = client.post("/api/battles", json={
            "team_a": bad_id, "team_b": valid_id, "seed": 2, "mode": "5001",
            "agent_player": "random", "agent_opponent": "random",
        })
        assert r.status_code == 400, (label, r.text)
        assert "队伍中有精灵携带奇异技能" in r.text

    # 血脉 24 但未携带血脉技能：客户端 anySkillIsFantastic=false，允许匹配。
    r = client.post("/api/battles", json={
        "team_a": clean_fantastic, "team_b": valid_id, "seed": 2, "mode": "5001",
        "agent_player": "random", "agent_opponent": "random",
    })
    assert r.status_code == 201, r.text

    # 非排位模式 1001 不启用该 flag。
    r = client.post("/api/battles", json={
        "team_a": fantastic, "team_b": valid_id, "seed": 2, "mode": "1001",
        "agent_player": "random", "agent_opponent": "random",
    })
    assert r.status_code == 201, r.text
