#!/usr/bin/env python3
"""Classify EFFECT_CONF.is_special codes and BUFF_CONF semantics.

Outputs *proposals* with evidence, not final rules:

* ``data/game/official/effect_kinds.yaml``  -- is_special code → proposed kind
* ``data/game/official/buff_kinds.yaml``    -- BUFF_CONF name/add_des → kind
* ``data/game/official/buff_codes.yaml``    -- reduce_type / client_trigger_type 分布

Every proposal keeps the keyword hits and sample rows that justify it.
Nothing here is wired into the engine until it is confirmed by pcap/实测.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "data" / "raw" / "aoe" / "BinData"
OUT = ROOT / "data" / "game" / "official"

SKILL_KEYWORDS = [
    "物伤", "魔伤", "回复", "能量", "中毒", "灼烧", "冻结", "寄生", "引电",
    "眩晕", "禁足", "萌化", "印记", "天气", "脱离", "返场", "换人", "护盾",
    "减伤", "先手", "威力", "物攻", "魔攻", "物防", "魔防", "速度", "暴击",
    "命中", "应对", "聚能", "体重", "连击", "蓄力", "传动", "驱散", "偷取",
    "反弹", "地表", "进化", "交换", "传送", "绩点", "演唱",
]

BUFF_RULES = [
    ("stat_up", r"(物攻|魔攻|物防|魔防|速度|双攻|双防|全属性|命中|暴击).{0,6}(提升|增|＋|\+|↑)"),
    ("stat_down", r"(物攻|魔攻|物防|魔防|速度|双攻|双防|全属性|命中|暴击).{0,6}(降低|减|－|-|↓)"),
    ("energy", r"能量"),
    ("status_poison", r"中毒"),
    ("status_burn", r"灼烧"),
    ("status_freeze", r"冻结"),
    ("status_leech", r"寄生"),
    ("status_conduct", r"引电"),
    ("status_lock", r"禁足"),
    ("status_cute", r"萌化"),
    ("status_stun", r"眩晕|催眠"),
    ("mark", r"印记"),
    ("shield", r"护盾"),
    ("damage_reduction", r"减伤"),
    ("heal", r"回复生命|治疗|恢复生命"),
    ("priority", r"先手"),
    ("combo", r"连击"),
    ("weather", r"天气"),
    ("switch", r"脱离|返场|换人|离场"),
    ("dispel", r"驱散|消除|清除"),
]


def rows(name: str) -> dict:
    return json.loads((BIN / name).read_text(encoding="utf-8")).get("RocoDataRows", {})


def classify_buff(b: dict) -> tuple[str | None, str | None]:
    text = f"{b.get('name') or ''}{b.get('add_des') or ''}{b.get('desc') or ''}"
    for kind, pattern in BUFF_RULES:
        m = re.search(pattern, text)
        if m:
            return kind, m.group(0)
    return None, None


def main() -> None:
    skills = json.loads((ROOT / "data" / "game" / "official" / "skills.json").read_text(encoding="utf-8"))["skills"]
    effects = rows("EFFECT_CONF.json")
    buffs = rows("BUFF_CONF.json")
    buff_bases = rows("BUFFBASE_CONF.json")

    by_effect = defaultdict(list)
    for s in skills:
        for e in s["effects"]:
            by_effect[str(e["effect_id"])].append(s)

    # ---- is_special -> proposed kind ----
    groups: dict[int, dict] = defaultdict(lambda: {
        "count": 0, "effect_ids": [], "trigger_des": Counter(), "keywords": Counter(),
        "buff_names": Counter(), "examples": [],
    })
    for eid, e in effects.items():
        code = e.get("is_special")
        g = groups[code]
        g["count"] += 1
        g["effect_ids"].append(eid)
        if e.get("trigger_des"):
            g["trigger_des"][e["trigger_des"]] += 1
        for s in by_effect.get(eid, [])[:200]:
            d = s.get("description") or ""
            for kw in SKILL_KEYWORDS:
                if kw in d:
                    g["keywords"][kw] += 1
            if len(g["examples"]) < 3 and d:
                g["examples"].append(f"{s['name_zh']}:{d[:40]}")
            for ref in s["effects"]:
                if str(ref["effect_id"]) == eid and ref["kind"] == "buff":
                    b = buffs.get(eid) or {}
                    if b.get("name"):
                        g["buff_names"][b["name"]] += 1

    PROPOSALS = {
        5: ("heal_or_energy", "medium"),
        8: ("counter_attack_damage", "medium"),
        11: ("damage_with_drain", "medium"),
        15: ("escape", "high"),
        18: ("energy_steal", "medium"),
        19: ("damage_with_on_hit", "medium"),
        22: ("team_stat_buff", "medium"),
        25: ("field_ground", "medium"),
        27: ("boss_evolve", "medium"),
        28: ("weather_set", "high"),
        29: ("weather_reset", "high"),
        30: ("ground_reset", "high"),
        31: ("counter_defense_boss", "medium"),
        32: ("combo_modifier", "medium"),
        36: ("evolve", "medium"),
        37: ("defense_generic", "high"),
        42: ("dispel_or_convert", "medium"),
        43: ("combo_conditional", "medium"),
        44: ("swap_hp_or_skill", "medium"),
        50: ("dispel_or_mark_transfer", "medium"),
        51: ("swift_damage", "medium"),
        52: ("counter_freeze", "medium"),
        53: ("poison_mark_synergy", "medium"),
        57: ("swap_move_slots", "high"),
        59: ("combo_conditional", "medium"),
        61: ("entry_permanent_stat", "medium"),
        66: ("turn_start_reorder", "medium"),
        67: ("flee_battle", "high"),
        77: ("mp_conditional_entry_buff", "medium"),
        79: ("fixed_cost_damage", "medium"),
        81: ("off_field_energy", "medium"),
        83: ("fixed_slot_damage", "medium"),
        84: ("charge_defense", "medium"),
        19: ("damage_with_on_hit", "medium"),
        3: ("counter_status", "medium"),
        1: ("effect_grant", "low"),
        4: ("boss_attribute_change", "low"),
    }
    kind_rows = []
    for code, g in sorted(groups.items(), key=lambda kv: (kv[0] is None, kv[0])):
        proposed, confidence = PROPOSALS.get(code, (None, None))
        kind_rows.append({
            "is_special": code,
            "effect_count": g["count"],
            "proposed_kind": proposed,
            "confidence": confidence,
            "trigger_des_samples": [k for k, _ in g["trigger_des"].most_common(3)],
            "keyword_hits": dict(g["keywords"].most_common(8)),
            "buff_name_samples": [k for k, _ in g["buff_names"].most_common(3)],
            "examples": g["examples"],
            "effect_id_sample": g["effect_ids"][:10],
        })
    dump("effect_kinds.yaml", {
        "schema_version": 1,
        "source": "aoe BinData EFFECT_CONF.is_special + 关联技能描述",
        "status": "proposal（未接入引擎；需 pcap/实测确认）",
        "codes": kind_rows,
    })

    # ---- BUFF semantics ----
    buff_rows = []
    kind_counter: Counter[str] = Counter()
    reduce_types: Counter[int] = Counter()
    trigger_types: Counter[int] = Counter()
    for bid, b in sorted(buffs.items(), key=lambda kv: int(kv[0])):
        kind, hit = classify_buff(b)
        kind_counter[kind or "unknown"] += 1
        for r in b.get("buff_group_reduce") or []:
            if isinstance(r, dict) and r.get("reduce_type") is not None:
                reduce_types[r["reduce_type"]] += 1
        buff_rows.append({
            "buff_id": bid,
            "name_zh": b.get("name"),
            "add_des": b.get("add_des"),
            "buff_base_ids": b.get("buff_base_ids"),
            "type_id": b.get("type_id"),
            "type": b.get("type"),
            "add_max": b.get("add_max"),
            "proposed_kind": kind,
            "keyword_hit": hit,
        })
    for b in buff_bases.values():
        for t in b.get("client_trigger_type") or []:
            if t is not None and t != -1:
                trigger_types[t] += 1
    dump("buff_kinds.yaml", {
        "schema_version": 1,
        "source": "aoe BinData BUFF_CONF",
        "status": "proposal（关键词分类；参数语义待 BUFFBASE/协议）",
        "kind_counts": dict(kind_counter),
        "reduce_type_distribution": {str(k): v for k, v in reduce_types.most_common()},
        "client_trigger_type_distribution": {str(k): v for k, v in trigger_types.most_common()},
        "buffs": buff_rows,
    })

    # ---- BUFFBASE param shapes ----
    shapes: Counter[str] = Counter()
    for b in buff_bases.values():
        params = b.get("buffbase_param") or []
        shapes[len(params)] += 1
    dump("buff_base_shapes.yaml", {
        "schema_version": 1,
        "source": "aoe BinData BUFFBASE_CONF",
        "param_count_distribution": {str(k): v for k, v in shapes.most_common()},
        "note": "参数含义待协议/实测；这里只记录形状",
    })

    print({
        "effect_codes": len(kind_rows),
        "buffs": len(buff_rows),
        "buff_kind_counts": dict(kind_counter),
        "reduce_types": dict(reduce_types.most_common(10)),
    })


def dump(name: str, payload: Any) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / name
    path.write_text(yaml.safe_dump(payload, allow_unicode=True, sort_keys=False, width=1000), encoding="utf-8")
    print(f"wrote {path.relative_to(ROOT)} ({path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
