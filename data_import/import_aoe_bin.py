#!/usr/bin/env python3
"""Import aoe-top BinData tables into an **isolated legacy** directory.

⚠️ 历史对照脚本：aoe 快照是旧版数据，**不要**再写 `data/game/official/`
（那里是当前版本官方表）。默认输出到 `data/game/official_aoe_legacy/`，
只用于 diff/回填核对；主链重建用 `import_all_official.py`。

This is a *mapping* step, not a guessing step:

* every output keeps the raw BinData fields it came from;
* fields we have not resolved stay as raw codes with ``null`` semantics;
* conflicts are recorded, not silently resolved.

Inputs (already downloaded to ``data/raw/aoe/BinData``):
  SKILL_CONF / EFFECT_CONF / BUFF_CONF / BUFFBASE_CONF / NATURE_CONF /
  ATTRIBUTE_CONF / ATTR_GLOBAL_CONFIG / GROW_LEVEL_CONF / PVP_CONF /
  BATTLE_CONF / BATTLE_GLOBAL_CONFIG / TYPE_DICTIONARY / PETBASE_CONF /
  PET_EVOLUTION_CONF

Plus ``public/data/personalities.json`` snapshot for the 30 main-nature names.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "data" / "raw" / "aoe" / "BinData"
PUBLIC = ROOT / "data" / "raw" / "aoe"
OUT = ROOT / "data" / "game" / "official_aoe_legacy"

# NATURE_CONF.attribute_id -> canonical stat
# E0：直接取同目录 ATTRIBUTE_CONF.attribute_name：
#   79=生命 80=物攻 81=魔攻 82=物防 83=魔防 84=速度。
ATTR_ID_TO_STAT = {
    79: "hp",
    80: "atk",
    81: "spatk",
    82: "def",
    83: "spdef",
    84: "speed",
}
GROW_ATTR_TYPE_TO_STAT = {
    1: "hp",
    2: "atk",
    3: "spatk",
    4: "def",
    5: "spdef",
    6: "speed",
}
DAMAGE_CATEGORY = {
    1: "status",
    2: "physical",
    3: "magic",
    4: "defense",   # 待核对：38 条
}
PRIORITY_BASE = 5  # SKILL_CONF.skill_priority: 5=0, 6=+1, 4=-1

# SKILL_CONF.skill_dam_type -> 系别
# 由 PetSkillIndex 530 个玩家技能反推，全部一一对应。
SKILL_DAM_TYPE_MAP = {
    1: None,        # 无系别/状态类
    2: "普通",
    3: "草",
    4: "火",
    5: "水",
    6: "光",
    7: None,        # 待核对（3 条）
    8: "地",
    9: "冰",
    10: "龙",
    11: "电",
    12: "毒",
    13: "虫",
    14: "武",
    15: "翼",
    16: "萌",
    17: "幽",
    18: "恶",
    19: "机械",
    20: "幻",
    21: None,       # 待核对（59 条，多为 NPC/GM）
}


def rows(name: str) -> dict[str, Any]:
    data = json.loads((BIN / name).read_text(encoding="utf-8"))
    return data.get("RocoDataRows", data)


def dump(name: str, payload: Any) -> None:
    from _common import dump_json, dump_yaml
    path = OUT / name
    if name.endswith(".yaml"):
        dump_yaml(path, payload)
    else:
        dump_json(path, payload)
    try:
        shown = path.relative_to(ROOT)
    except ValueError:
        shown = path
    print(f"wrote {shown} ({path.stat().st_size} bytes)")


def main() -> None:
    global BIN, OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin-dir", type=Path, default=BIN)
    parser.add_argument("--out-dir", type=Path, default=OUT)
    args = parser.parse_args()
    BIN = args.bin_dir
    OUT = args.out_dir

    skills = rows("SKILL_CONF.json")
    effects = rows("EFFECT_CONF.json")
    buffs = rows("BUFF_CONF.json")
    buff_bases = rows("BUFFBASE_CONF.json")
    # 当前版本的 NATURE_CONF 名称/顺序与 aoe 快照不同（如 id2：旧调皮、新固执），
    # 有当前版本时优先用它；aoe 快照只作为回退。
    _cv_nature = ROOT / "data" / "raw" / "current_version" / "NATURE_CONF.json"
    if _cv_nature.exists():
        _cv_doc = json.loads(_cv_nature.read_text(encoding="utf-8"))
        natures = _cv_doc.get("RocoDataRows", _cv_doc)
    else:
        natures = rows("NATURE_CONF.json")
    battle = rows("BATTLE_CONF.json")
    battle_global = rows("BATTLE_GLOBAL_CONFIG.json")
    pvp = rows("PVP_CONF.json")
    growth = rows("GROW_LEVEL_CONF.json")
    attr_global = rows("ATTR_GLOBAL_CONFIG.json")
    petbase = rows("PETBASE_CONF.json")
    evolution = rows("PET_EVOLUTION_CONF.json")
    battle_types = rows("BATTLE_TYPE_CONF.json")

    # ---- element code map ----
    # 1) PetSkillIndex.skills: skill_id -> type_label（权威，来自游戏数据包）
    # 2) public/data/moves.json：按中文名回填（可能有同名冲突，仅兜底）
    skill_index = json.loads((PUBLIC / "PetSkillIndex.json").read_text(encoding="utf-8"))
    id_to_element = {}
    for s in skill_index.get("skills") or []:
        if s.get("id") is not None and s.get("type_label"):
            id_to_element[str(s["id"])] = s["type_label"]

    moves_public = json.loads((PUBLIC / "moves.json").read_text(encoding="utf-8"))
    name_to_element: dict[str, str] = {}
    for m in moves_public:
        z = m.get("localized", {}).get("zh")
        if not isinstance(z, dict):
            continue
        name = z.get("name")
        mt = m.get("move_type") or {}
        element = (mt.get("localized") or {}).get("zh")
        if name and element:
            name_to_element[name] = element

    # ---- skills ----
    skill_out = []
    effect_ref_stats: Counter[str] = Counter()
    for sid, s in sorted(skills.items(), key=lambda kv: int(kv[0])):
        effect_refs = []
        for r in s.get("skill_result") or []:
            eid = r.get("effect_id")
            if not eid:
                continue
            if str(eid) in effects:
                kind = "effect"
            elif str(eid) in buffs:
                kind = "buff"
            elif str(eid) in buff_bases:
                kind = "buff_base"
            else:
                kind = "unknown"
            effect_ref_stats[kind] += 1
            effect_refs.append({
                "effect_id": eid,
                "kind": kind,
                "cast_moment": r.get("cast_moment"),
                "target": r.get("result_target_type"),
                "success_rate_bp": r.get("success_rate"),
                "level": r.get("buff_group_level"),
            })
        element = id_to_element.get(str(sid)) or name_to_element.get(s.get("name"))
        if element is None:
            element = SKILL_DAM_TYPE_MAP.get(s.get("skill_dam_type"))
        if element is None:
            element_source = None
        elif str(sid) in id_to_element:
            element_source = "pet_skill_index"
        elif s.get("name") in name_to_element:
            element_source = "moves_name"
        else:
            element_source = "skill_dam_type_map"
        priority_raw = s.get("skill_priority")
        skill_out.append({
            "skill_id": str(sid),
            "name_zh": s.get("name"),
            "description": s.get("desc"),
            "element_code": s.get("skill_dam_type"),
            "element": element,
            "element_source": element_source,
            "category_code": s.get("damage_type"),
            "category": DAMAGE_CATEGORY.get(s.get("damage_type")),
            "power_params": s.get("dam_para"),
            "energy_cost": (s.get("energy_cost") or [None])[0],
            "priority_raw": priority_raw,
            "priority": None if priority_raw is None else priority_raw - PRIORITY_BASE,
            "accuracy_bp": s.get("hit_para"),
            "target_code": s.get("target_type"),
            "target_count": s.get("target_count"),
            "cooldown_rounds": s.get("cd_round"),
            "damage_rule": s.get("damage_rule"),
            "effects": effect_refs,
            "can_change": s.get("can_changed"),
            "evidence": "E2",
            "raw": s,
        })
    dump("skills.json", {
        "schema_version": 1,
        "source": "aoe BinData SKILL_CONF",
        "counts": {"total": len(skill_out)},
        "priority_encoding": {"base": PRIORITY_BASE, "note": "raw 5 = 0 先手"},
        "skills": skill_out,
    })

    # ---- effects / buffs / buff bases ----
    dump("effects.json", {
        "schema_version": 1,
        "source": "aoe BinData EFFECT_CONF",
        "note": "effect_id -> 语义标签；数值在 dam_para 或 BUFF 表",
        "effects": effects,
    })
    dump("buffs.json", {
        "schema_version": 1,
        "source": "aoe BinData BUFF_CONF",
        "buffs": buffs,
    })
    dump("buff_bases.json", {
        "schema_version": 1,
        "source": "aoe BinData BUFFBASE_CONF",
        "buff_bases": buff_bases,
    })

    # ---- damage rules ----
    by_rule: dict[int, dict] = {}
    for s in skill_out:
        dr = s.get("damage_rule")
        if dr is None:
            continue
        entry = by_rule.setdefault(int(dr), {
            "rule_id": int(dr),
            "skills": [],
            "dam_para_examples": [],
            "descriptions": [],
        })
        entry["skills"].append({"skill_id": s["skill_id"], "name_zh": s["name_zh"]})
        if s.get("power_params") and s["power_params"] not in entry["dam_para_examples"]:
            entry["dam_para_examples"].append(s["power_params"])
        if s.get("description") and s["description"] not in entry["descriptions"]:
            entry["descriptions"].append(s["description"])
    damage_rules = sorted(by_rule.values(), key=lambda x: x["rule_id"])
    dump("damage_rules.yaml", {
        "schema_version": 1,
        "source": "aoe BinData SKILL_CONF.damage_rule",
        "note": "公式语义由技能描述反推；参数含义待协议/实测确认",
        "rules": damage_rules,
    })

    # ---- natures ----
    personalities = json.loads((PUBLIC / "personalities.json").read_text(encoding="utf-8"))
    nature_out = []
    unresolved_names = []
    for nid, n in sorted(natures.items(), key=lambda kv: int(kv[0])):
        idx = int(nid)
        pers = next((p for p in personalities if p.get("id") == idx), None)
        pos_attr = n.get("positive_effect")
        neg_attr = n.get("negative_effect")
        row = {
            "nature_id": idx,
            "bin_name_zh": n.get("name"),
            # 游戏内性格名以 NATURE_CONF 为准；aoe personalities 的名称是另一套
            # （页游 id 顺序），保留在 aoe_personality_name_zh 里仅作对照。
            "main_name_zh": n.get("name"),
            "aoe_personality_name_zh": (pers or {}).get("localized", {}).get("zh"),
            "positive_stat": ATTR_ID_TO_STAT.get(pos_attr),
            "positive_base_bp": n.get("positive_effect_proportion"),
            "positive_grow_per_star": n.get("positive_effect_grow"),
            "negative_stat": ATTR_ID_TO_STAT.get(neg_attr),
            "negative_base_bp": n.get("negative_effect_proportion"),
            "negative_grow_per_star": n.get("negative_effect_grow") or 0,
            "personality_mods": {k: v for k, v in (pers or {}).items() if k.endswith("_mod_pct")},
            "is_player_pet_nature": n.get("is_player_pet_nature"),
            "raw": n,
        }
        if row["main_name_zh"] is None:
            unresolved_names.append(idx)
        nature_out.append(row)
    dump("natures.json", {
        "schema_version": 2,
        "source": "aoe BinData NATURE_CONF + personalities.json（名称对照）",
        "attribute_id_map": ATTR_ID_TO_STAT,
        "attribute_map_status": "E0：ATTRIBUTE_CONF.attribute_name 79=生命 80=物攻 81=魔攻 82=物防 83=魔防 84=速度",
        "table_status": "NATURE_CONF 是 30 主性格表（名称即游戏内性格名）",
        "star_formula": "positive_bp + grow_per_star * star；5 星 = 1000+5*200 = 2000 = 20%；negative_bp 1000 = -10%",
        "conflicts": {
            "bin_names_vs_aoe_personalities": "aoe personalities 的 id 顺序/名称与 NATURE_CONF 不同；游戏内名称以 NATURE_CONF 为准",
            "unresolved_main_name_ids": unresolved_names,
        },
        "natures": nature_out,
    })

    # ---- battle modes ----
    modes = []
    for pid, p in sorted(pvp.items(), key=lambda kv: int(kv[0])):
        bc = battle.get(str(p.get("battle_config")), {})
        modes.append({
            "pvp_mode_id": pid,
            "name_zh": p.get("name"),
            "team_num": p.get("team_num"),
            "battle_config_id": p.get("battle_config"),
            "battle": {
                "max_round": bc.get("max_round"),
                "player_available_hp": bc.get("role_available_HP"),
                "enemy_available_hp": bc.get("rival_available_HP"),
                "can_switch": bc.get("can_changepet"),
                "can_escape": bc.get("can_escape"),
                "can_use_item": bc.get("can_useitem_or_not"),
                "round_select_timeout": bc.get("round_select_timeout"),
                "is_mark_close": bc.get("is_mark_close"),
            },
            "raw": p,
        })
    dump("battle_modes.json", {
        "schema_version": 1,
        "source": "aoe BinData PVP_CONF + BATTLE_CONF",
        "modes": modes,
    })

    # ---- global config / stat constants / growth ----
    global_out = {}
    for k, v in battle_global.items():
        global_out[v.get("key") or k] = {"num": v.get("num"), "numList": v.get("numList"), "id": v.get("id")}
    dump("global_config.json", {
        "schema_version": 1,
        "source": "aoe BinData BATTLE_GLOBAL_CONFIG",
        "selected": {
            k: global_out[k] for k in (
                "battle_pvp_level", "pvp_balance_effort_grow_level", "character_max_energy",
                "random_value", "damage_percent_limit", "level_modify", "pvp_open",
            ) if k in global_out
        },
        "all": global_out,
    })
    dump("stat_constants.json", {
        "schema_version": 1,
        "source": "aoe BinData ATTR_GLOBAL_CONFIG",
        "constants": attr_global,
    })
    growth_out = []
    for gid, g in sorted(growth.items(), key=lambda kv: int(kv[0])):
        attrs = []
        for a in g.get("attr") or []:
            stat = GROW_ATTR_TYPE_TO_STAT.get(a.get("attr_type"))
            attrs.append({"attr_type": a.get("attr_type"), "stat": stat, "value": a.get("attr_data")})
        growth_out.append({
            "growth_level": int(gid),
            "required_level": g.get("require_pet_level"),
            "items": g.get("require_item"),
            "attrs": attrs,
        })
    dump("growth.json", {
        "schema_version": 1,
        "source": "aoe BinData GROW_LEVEL_CONF",
        "attr_type_map": GROW_ATTR_TYPE_TO_STAT,
        "levels": growth_out,
    })

    # ---- battle types / PVE distribution ----
    type_names = {tid: t.get("name") for tid, t in battle_types.items()}
    type_counts = Counter(b.get("type") for b in battle.values())
    type_summary = []
    for tcode, count in sorted(type_counts.items(), key=lambda kv: (kv[0] is None, kv[0])):
        key = str(tcode) if tcode is not None else "null"
        samples = [{"battle_id": bid, "name": b.get("name"), "max_round": b.get("max_round")}
                   for bid, b in sorted(battle.items(), key=lambda kv: int(kv[0]))
                   if b.get("type") == tcode][:5]
        type_summary.append({
            "type_code": tcode,
            "type_name": type_names.get(key) or type_names.get(tcode),
            "count": count,
            "samples": samples,
        })
    dump("battle_types.json", {
        "schema_version": 1,
        "source": "aoe BinData BATTLE_TYPE_CONF + BATTLE_CONF",
        "types": [{"type_code": k, "name_zh": v} for k, v in sorted(type_names.items(), key=lambda kv: int(kv[0]))],
        "distribution": type_summary,
    })

    # ---- pets / evolution (raw pass-through, canonical later) ----
    dump("petbase.json", {"schema_version": 1, "source": "aoe BinData PETBASE_CONF", "rows": petbase})
    dump("evolution.json", {"schema_version": 1, "source": "aoe BinData PET_EVOLUTION_CONF", "rows": evolution})

    # ---- delta report ----
    missing_element = sum(1 for s in skill_out if not s.get("element"))
    unknown_effect_refs = effect_ref_stats.get("unknown", 0)
    doc = [
        "# 数据差异清单（aoe BinData → canonical）",
        "",
        "**生成：`data_import/import_aoe_bin.py`**",
        "",
        "## 规模",
        "",
        f"- SKILL_CONF：{len(skills)} 条；元素缺失 {missing_element} 条（依赖 moves.json 名称映射）",
        f"- EFFECT_CONF：{len(effects)} 条；BUFF_CONF：{len(buffs)} 条；BUFFBASE_CONF：{len(buff_bases)} 条",
        f"- skill_result 引用分类：{dict(effect_ref_stats)}；unknown={unknown_effect_refs}",
        f"- NATURE_CONF：{len(natures)} 条；主性格名缺失 id：{unresolved_names}",
        f"- BATTLE_CONF：{len(battle)} 条；PVP_CONF：{len(pvp)} 条；BATTLE_GLOBAL_CONFIG：{len(battle_global)} 条",
        "",
        "## 已映射",
        "",
        "- `SKILL_CONF` → SkillDef（含 effects 引用分类 effect/buff/buff_base/unknown）",
        "- `NATURE_CONF` → NatureDef（属性 id 79/80/81/82/83/84 → hp/atk/spatk/def/spdef/speed）",
        "- `BATTLE_CONF` + `PVP_CONF` → BattleMode（可用生命格/回合上限/队伍数）",
        "- `ATTR_GLOBAL_CONFIG` / `GROW_LEVEL_CONF` → 面板常量与成长表",
        "- `damage_rule` → 24 组特殊公式（语义由技能描述反推；参数槽位见 damage_rule_params.yaml）",
        "- `BATTLE_TYPE_CONF` + `BATTLE_CONF` → battle_types.json（PVE/PVP 类型分布与样例）",
        "",
        "## 仍缺",
        "",
        "- `EFFECT_CONF.is_special` 代码表（is_special → kind）",
        "- `BUFF_CONF.buff_group_reduce` / `BUFFBASE.buffbase_param` 的参数语义",
        "- `SKILL_CONF.cast_moment` / `target_type` / `target_count` 代码表",
        "- `damage_rule` 每个公式的参数含义（见 damage_rule_params.yaml 提案，需 pcap/实测）",
        "- 元素 code → 18 系的权威映射（已用 PetSkillIndex 反推，待当前版本复核）",
        "- `character_max_energy=9` vs `PETBASE.max_energy=10` 冲突",
        "- PVE：battle_types.json 已给出类型分布；每种 PVE 的队伍/等级/NPC 规则仍需逐表核对",
        "",
        "## 处理原则",
        "",
        "- 未映射字段保留原始 code，不猜语义。",
        "- unknown effect 引用保留 effect_id，等 `EFFECT_CONF.is_special` 代码表或协议补齐。",
        "- 冲突记录在 `official_mapping.yaml`，不静默选边。",
    ]
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "data_diff.md").write_text("\n".join(doc) + "\n", encoding="utf-8")
    try:
        shown = (OUT / "data_diff.md").relative_to(ROOT)
    except ValueError:
        shown = OUT / "data_diff.md"
    print(f"wrote {shown}")
    print({
        "skills": len(skill_out),
        "effects": len(effects),
        "buffs": len(buffs),
        "buff_bases": len(buff_bases),
        "natures": len(nature_out),
        "damage_rules": len(damage_rules),
        "unknown_effect_refs": unknown_effect_refs,
    })


if __name__ == "__main__":
    main()
