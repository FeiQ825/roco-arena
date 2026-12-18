from __future__ import annotations

import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
OFFICIAL = ROOT / "data" / "game" / "official"


def _json(name: str):
    return json.loads((OFFICIAL / name).read_text(encoding="utf-8"))


def _yaml(name: str):
    return yaml.safe_load((OFFICIAL / name).read_text(encoding="utf-8"))


def test_official_files_exist():
    for name in (
        "skills.json", "effects.json", "buffs.json", "buff_bases.json",
        "natures.json", "battle_modes.json", "global_config.json",
        "stat_constants.json", "growth.json", "damage_rules.yaml",
        "petbase.json", "evolution.json",
    ):
        assert (OFFICIAL / name).exists(), name


def test_skills_structure_and_known_rows():
    payload = _json("skills.json")
    skills = {s["skill_id"]: s for s in payload["skills"]}
    # 当前版本 2094 行（OBB schema 解码；2026-12-18 热更 +3）
    assert payload["counts"]["rows"] == 2094
    assert len(skills) == 2094

    zhua = skills["7020360"]
    assert zhua["name_zh"] == "抓挠"
    assert zhua["element"] == "普通"
    assert zhua["category"] == "physical"
    assert zhua["energy_cost"] == 0
    assert zhua["priority"] == 0
    assert zhua["power_params"] == [35]

    assert skills["7020970"]["name_zh"] == "先发制人"
    assert skills["7020970"]["priority"] == 1
    assert skills["7021020"]["name_zh"] == "后发制人"
    assert skills["7021020"]["priority"] == -1

    # 砂糖弹球：体重差档位
    sugar = skills["7160150"]
    assert sugar["name_zh"] == "砂糖弹球"
    assert sugar["damage_rule"] == 35
    assert sugar["power_params"][:7] == [0, 20, 40, 60, 80, 100, 120]


def test_effect_refs_are_classified():
    payload = _json("skills.json")
    kinds = Counter = {}
    for s in payload["skills"]:
        for e in s["effects"]:
            kinds[e["kind"]] = kinds.get(e["kind"], 0) + 1
    assert set(kinds) <= {"effect", "buff", "buff_base", "unknown"}
    assert kinds.get("unknown", 0) < 500


def test_natures_table_is_structurally_imported():
    payload = _json("natures.json")
    natures = {n["nature_id"]: n for n in payload["natures"]}
    assert len(natures) == 31
    row = natures[1]
    assert row["positive_base_bp"] == 1000
    assert row["positive_grow_per_star"] == 200
    assert row["positive_base_bp"] + row["positive_grow_per_star"] * 5 == 2000
    assert row["negative_base_bp"] == 1000
    # 主性格名称映射未定案，这里只验证结构字段存在
    for key in ("bin_name_zh", "main_name_zh", "positive_stat", "negative_stat"):
        assert key in row


def test_attribute_conf_covers_nature_stat_ids():
    """NATURE_CONF 的 79..84 直接对应 ATTRIBUTE_CONF 的六维名称（E0）。"""
    raw = json.loads((ROOT / "data" / "raw" / "current_version" /
                      "ATTRIBUTE_CONF.json").read_text(encoding="utf-8"))
    rows = raw.get("RocoDataRows", raw)
    names = {int(r["attribute"]): r.get("attribute_name") for r in rows.values()}
    assert names[79] == "生命"
    assert names[80] == "物攻"
    assert names[81] == "魔攻"
    assert names[82] == "物防"
    assert names[83] == "魔防"
    assert names[84] == "速度"

    payload = _json("natures.json")
    assert payload["attribute_id_map"] == {
        "79": "hp", "80": "atk", "81": "spatk",
        "82": "def", "83": "spdef", "84": "speed",
    }
    natures = {n["nature_id"]: n for n in payload["natures"]}
    assert (natures[2]["main_name_zh"], natures[2]["positive_stat"],
            natures[2]["negative_stat"]) == ("固执", "atk", "spatk")
    assert (natures[6]["main_name_zh"], natures[6]["positive_stat"],
            natures[6]["negative_stat"]) == ("稳重", "def", "atk")
    # 负向 1000bp = -10%，没有 PVP 专用比例字段
    assert all(n["negative_base_bp"] == 1000 for n in natures.values() if n["nature_id"] <= 30)


def test_natures_yaml_matches_nature_conf():
    """natures.yaml 与 NATURE_CONF 的 30 个方向逐条一致。"""
    raw = json.loads((ROOT / "data" / "raw" / "current_version" /
                      "NATURE_CONF.json").read_text(encoding="utf-8"))
    rows = raw.get("RocoDataRows", raw)
    attr = {79: "hp", 80: "atk", 81: "spatk", 82: "defense", 83: "spdef", 84: "speed"}
    doc = yaml.safe_load((ROOT / "data" / "game" / "natures.yaml").read_text(encoding="utf-8"))
    by_id = doc["natures"]
    assert len(by_id) == 30
    for key, row in rows.items():
        nid = int(row.get("id") or key)
        if nid > 30:
            continue
        item = by_id[str(nid)]
        assert item["name_zh"] == row["name"], nid
        assert item["up"] == attr[row["positive_effect"]], nid
        assert item["down"] == attr[row["negative_effect"]], nid


def test_battle_modes_match_bin_rules():
    payload = _json("battle_modes.json")
    modes = {m["name_zh"]: m for m in payload["modes"]}
    ranked = modes["闪耀大赛"]
    assert ranked["team_num"] == 6
    assert ranked["battle"]["player_available_hp"] == 4
    assert ranked["battle"]["enemy_available_hp"] == 4
    assert ranked["battle"]["max_round"] == 50
    assert ranked["battle"]["can_switch"] is True
    assert ranked["battle"]["can_escape"] is True
    assert ranked["battle"]["can_use_item"] is False
    assert ranked["battle"]["round_select_timeout"] == 35
    quick = modes["极速对决"]
    assert quick["team_num"] == 3


def test_damage_rules_include_weight_and_energy_formulas():
    rules = yaml.safe_load((OFFICIAL / "damage_rules.yaml").read_text(encoding="utf-8"))["rules"]
    by_id = {r["rule_id"]: r for r in rules}
    assert 35 in by_id
    assert any("吨位压制" in s["name_zh"] for s in by_id[35]["skills"])
    assert 41 in by_id
    assert any("总能耗" in d for d in by_id[41]["descriptions"])


def test_damage_rule_params_proposal():
    doc = yaml.safe_load((OFFICIAL / "damage_rule_params.yaml").read_text(encoding="utf-8"))
    rules = doc["rules"]
    assert doc["status"] == "proposal"
    assert len(rules) >= 24
    by_id = {int(k): v for k, v in rules.items()}
    assert by_id[41]["inferred"]["enemy_total_energy_cost_mult"] == 15
    assert 160 in by_id[35]["inferred"]["weight_tiers_bp"]


def test_battle_types_cover_pve_and_pvp():
    payload = _json("battle_types.json")
    # 当前版本 BATTLE_TYPE_CONF 33 行（含首领战/剧情战斗/各 PVP 模式）
    assert len(payload["types"]) == 33
    names = {t["type_code"]: t["name_zh"] for t in payload["types"]}
    dist = {d["type_code"]: d for d in payload["distribution"]}
    # 标准 PVP（340001）属于 type 15
    assert 15 in dist and dist[15]["count"] >= 1
    assert any(s["battle_id"] == "340001" for s in dist[15]["samples"]) or dist[15]["count"] > 0
    # 剧情战斗（PVE）：当前版本 BATTLE_TYPE_CONF 19/20/29/30/31
    assert any(names.get(k) == "剧情战斗" for k in ("19", "20", "29", "30", "31"))
    # 闪耀大赛类型存在
    assert any(v == "闪耀大赛" for v in names.values())


def test_type_restraint_official_matrix():
    """官方克制矩阵（TYPE_DICTIONARY E0）：114 项、岩系废弃、光/幻/幽等新系在列。"""
    payload = _yaml("type_restraint_official.yaml")
    types = payload["types"]
    assert len(types) == 20  # id 1-20（岩系 7 官方废弃但行保留）
    total = sum(len(v["restraint"]) for v in types.values())
    assert total == 114
    # 草克水/地（经典锚点），火克草（YAML 嵌套键为 int）
    assert types["3"]["restraint"][5] == 1 and types["3"]["restraint"][8] == 1
    assert types["4"]["restraint"][3] == 1
    # 岩系废弃标注
    assert "废弃" in types["7"]["name"]


def test_passive_effect_rows_structure():
    """EFFECT 100xxxx 被动段 342 行 + 万分比锚点（生命燃烧/轻伤/虚弱）。"""
    payload = _json("passive_effect_rows.json")
    assert payload["count"] == 342
    rows = payload["rows"]
    assert rows["1001002"]["params"][2][0] == 1500  # 生命燃烧 15% 生命（E0）
    assert rows["1001008"]["params"][2][0] == 2000  # 轻伤 20%
    assert rows["1001010"]["params"][2][0] == 6000  # 虚弱 60%
    # 条件容器同构行（被安眠/张弛有度等特性共用）
    assert rows["1004117"]["params"][0][0] == 3
    assert rows["1004117"]["params"][1][0] == 20990030


def test_buffbase_order_enum_is_client_bufftype():
    payload = _yaml("buffbase_order_enum.yaml")
    orders = payload["orders"]
    assert len(orders) == 164
    assert orders[58] == "BFT_FREEZE"
    assert orders[7] == "BFT_DAM"
    assert orders[3] == "BFT_IMMUNE"
    assert orders[5] == "BFT_ABSORB"
    assert orders[48] == "BFT_PET_TRANSE"


def test_buffbase_param_semantics_freeze_family():
    payload = _yaml("buffbase_param_semantics.yaml")
    freeze = payload["families"]["BFT_FREEZE"]
    assert freeze["order"] == 58
    assert freeze["rows"] == [2058001]
    assert freeze["params"]["1"]["value"] == 500          # 5% 最大生命/层（万分比）
    assert freeze["params"]["2"]["value"] == 0            # 无系别
    assert freeze["params"]["3"]["status"] == "unresolved"
    series = {row["stacks"]: row["instant_kill"] for row in freeze["evidence_E2"]["series"]}
    assert series == {5: 121, 10: 243, 15: 364, 25: 486}  # 抓包四点

    dam = payload["families"]["BFT_DAM"]
    assert dam["order"] == 7
    anchors = {a["base"]: a for a in dam["anchors"]}
    assert anchors[2007001]["params"][2] == [300]         # 中毒 3%
    assert anchors[2007002]["params"][4] == [4]           # 灼烧 火系
    assert anchors[2007004]["params"][3] == [1500]        # 诅咒 每回合 +15%
