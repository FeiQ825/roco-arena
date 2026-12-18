"""普通 1..18 血脉只能携带当前血脉对应的 blood_skill_*。

官方客户端 `PetUtils.GetSkillBloodData(blood_id, LevelSkillConf)` 按血脉 id
只返回一条 blood_skill_<系别>，`GetHelpPetEquipSkills` 也只自动加入这一条。
旧自动队从完整技能池随机抽，会把 18 个血脉技能当普通技能抽到任意血脉上。
"""

from __future__ import annotations

import sqlite3

import pytest

from roco_arena.engine import EngineData
from roco_arena.services import BattleService, TeamService, ValidationError, blood_skill_allowed


def _normal_moves(data: EngineData, pb: str, n: int = 3) -> list[str]:
    blood_ids = set((data.pet_blood_skills.get(pb) or {}).values())
    pool = [str(x) for x in (data.pet_skill_pools.get(pb) or [])
            if str(x) in data.moves and str(x) not in blood_ids]
    assert len(pool) >= n
    return pool[:n]


def test_blood_skill_mapping_matches_elemental_bloodline():
    data = EngineData.load()
    bmap = data.pet_blood_skills["3001"]
    assert blood_skill_allowed(data, "3001", 2, bmap["2"])
    assert not blood_skill_allowed(data, "3001", 2, bmap["4"])
    assert not blood_skill_allowed(data, "3001", 4, bmap["2"])
    # 首领/巨兽/黑魔法/异核无 18 系映射，不能从 blood_skill_* 池装配。
    assert not blood_skill_allowed(data, "3001", 19, bmap["4"])
    # 23/24 特殊血脉有独立规则，暂不误杀。
    assert blood_skill_allowed(data, "3001", 23, bmap["4"])
    assert blood_skill_allowed(data, "3001", 24, bmap["4"])


def test_manual_team_rejects_mismatched_elemental_blood_skill(client):
    data = EngineData.load()
    bmap = data.pet_blood_skills["3001"]
    normal = _normal_moves(data, "3001")
    bad = client.post("/api/teams", json={
        "name": "错血脉技能",
        "members": [{
            "species_id": "NO.002",          # 喵喵 → PETBASE 3001
            "bloodline_id": "2",              # 草系血脉
            "moves": [bmap["4"], *normal],    # 4=水系血脉技能
        }],
    })
    assert bad.status_code == 400, bad.text
    assert "不匹配" in bad.text

    ok = client.post("/api/teams", json={
        "name": "对血脉技能",
        "members": [{
            "species_id": "NO.002",
            "bloodline_id": "2",
            "moves": [bmap["2"], *normal],
        }],
    })
    assert ok.status_code == 201, ok.text


def test_generated_teams_never_equip_foreign_elemental_blood_skills(db_file):
    data = EngineData.load()
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    svc = TeamService(conn)
    checked = 0
    for seed in range(1, 16):
        team = svc.generate(seed, size=6, mode="1001")
        for m in team["members"]:
            pb = str((data.species_petbase_map.get(str(m["species_id"])) or {})
                     .get("petbase_id") or "")
            bloodline = int(m.get("bloodline_id") or 0)
            bmap = data.pet_blood_skills.get(pb) or {}
            allowed = bmap.get(str(bloodline))
            blood_ids = set(bmap.values())
            for mid in m["moves"]:
                row = conn.execute("SELECT name_zh FROM moves WHERE id=?",
                                   (mid,)).fetchone()
                if not row:
                    continue
                name = row["name_zh"]
                matched = [
                    sid for sid in (data.pet_skill_pools.get(pb) or [])
                    if str(sid) in blood_ids
                    and (data.moves.get(str(sid)) is not None)
                    and data.moves[str(sid)].name_zh == name
                ]
                if matched:
                    checked += 1
                    assert allowed in matched, (
                        seed, pb, bloodline, name, matched, allowed)
    assert checked > 0


def test_generated_team_with_evolution_magic_keeps_blood_skill_legal(db_file):
    """进化之力需首位改首领血脉 19 时，不能留下改血脉前的旧血脉技能。"""
    data = EngineData.load()
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    svc = TeamService(conn)
    for seed in range(1, 41):
        team = svc.generate(seed, size=6, mode="1001", magic_skill="7010070")
        assert int(team["members"][0]["bloodline_id"]) == 19
        for m in team["members"]:
            pb = str((data.species_petbase_map.get(str(m["species_id"])) or {})
                     .get("petbase_id") or "")
            blood = int(m.get("bloodline_id") or 0)
            for mid in m["moves"]:
                row = conn.execute("SELECT name_zh FROM moves WHERE id=?",
                                   (mid,)).fetchone()
                if not row:
                    continue
                for sid in (data.pet_skill_pools.get(pb) or []):
                    mv = data.moves.get(str(sid))
                    if mv and mv.name_zh == row["name_zh"]:
                        assert blood_skill_allowed(data, pb, blood, str(sid)), (
                            seed, pb, blood, mv.name_zh)


def test_battle_start_rejects_legacy_mismatched_blood_skill(db_file):
    """绕过 create 的旧库非法队也必须在 start 兜底拒绝。"""
    import roco_arena.repositories as repo

    data = EngineData.load()
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    svc = TeamService(conn)
    valid = svc.generate(11, size=6, mode="1001")
    members = [dict(m) for m in valid["members"]]
    for i, m in enumerate(members):
        m["instance_id"] = f"legacy-bad-{i}"
    first = dict(members[0])
    pb = str((data.species_petbase_map.get(str(first["species_id"])) or {})
             .get("petbase_id") or "")
    bmap = data.pet_blood_skills.get(pb) or {}
    assert bmap
    wrong = str(next(iter(bmap.values())))
    normal = [str(x) for x in (data.pet_skill_pools.get(pb) or [])
              if str(x) in data.moves and str(x) not in set(bmap.values())][:3]
    first.update({"bloodline_id": "19", "moves": [wrong, *normal]})
    members[0] = first
    repo.team_create(conn, "t-legacy-bad-blood-skill", "legacy bad blood skill",
                     {}, members)
    battles = BattleService(conn)
    with pytest.raises(ValidationError, match="血脉技能不匹配"):
        battles.start({
            "team_a": "t-legacy-bad-blood-skill",
            "team_b": valid["team_id"],
            "mode": "1001",
            "seed": 1,
            "agent_player": "random",
            "agent_opponent": "random",
        })
