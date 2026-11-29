#!/usr/bin/env python3
"""Audit every move in ``data/game/moves.json``.

This is a *triage* pass, not a claim that the effect is fully understood:

* classify the description by keyword groups;
* suggest effect primitives / formula plugins;
* mark anything that needs a special power formula (weight, speed, energy, stacks…);
* emit a machine-readable audit and a human-readable table.

The output is deliberately conservative: ``unparsed`` means "the community DB
description did not contain a recognizable effect"; it does **not** mean the
move has no effect in the game.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path

# (tag, keywords, suggested effect kinds)
RULES: list[tuple[str, tuple[str, ...], tuple[str, ...]]] = [
    ("damage", ("造成物伤", "造成魔伤", "造成物理伤害", "造成魔法伤害", "造成伤害"), ("damage",)),
    ("multi_hit", ("连击", "连击数"), ("damage.hit_count",)),
    ("drain", ("吸血",), ("drain",)),
    ("heal_hp", ("回复生命", "回复自身生命", "恢复生命", "回复体力"), ("heal_hp",)),
    ("heal_energy", ("回复能量", "回能", "获得能量", "回复1能量", "回复2能量"), ("heal_energy",)),
    ("status_poison", ("中毒",), ("apply_status:poison",)),
    ("status_burn", ("灼烧",), ("apply_status:burn",)),
    ("status_freeze", ("冻结",), ("apply_status:freeze",)),
    ("status_leech", ("寄生",), ("apply_status:leech",)),
    ("status_conduct", ("引电",), ("apply_status:conduct",)),
    ("status_lock", ("禁足",), ("apply_status:lock",)),
    ("status_cute", ("萌化",), ("apply_status:cute",)),
    ("status_stun", ("眩晕",), ("apply_status:stun",)),
    ("mark", ("印记",), ("apply_mark",)),
    ("weather", ("天气",), ("set_weather",)),
    ("buff", ("获得", "提升", "增加"), ("stat_change:up",)),
    ("debuff", ("降低", "减少"), ("stat_change:down",)),
    ("switch", ("脱离", "返场", "离场", "换人", "紧急脱离"), ("switch/escape/return",)),
    ("charging", ("蓄力",), ("charging",)),
    ("counter", ("应对",), ("counter",)),
    ("gearshift", ("传动",), ("gearshift",)),
    ("burst", ("迸发",), ("burst",)),
    ("interrupt", ("打断",), ("interrupt",)),
    ("dispel", ("驱散", "清除"), ("dispel",)),
    ("shield", ("护盾",), ("shield",)),
    ("damage_reduction", ("减伤",), ("damage_reduction",)),
    ("priority", ("先手",), ("priority_mod",)),
    ("choice", ("选择",), ("choice",)),
    ("morph", ("巧变",), ("morph_skill",)),
    ("cooldown", ("冷却",), ("cooldown",)),
    # --- special mechanisms found by manual review of unparsed moves ---
    ("steal_energy", ("偷取",), ("steal_energy",)),
    ("swap", ("交换",), ("swap_effect",)),
    ("copy_skill", ("变成",), ("copy_skill",)),
    ("next_action", ("下一次攻击", "下次使用", "下次攻击"), ("next_action_buff",)),
    ("team_support", ("场下", "队伍中"), ("team_support",)),
    ("cost_up", ("能耗+", "能耗增加"), ("cost_up",)),
    ("cost_down", ("能耗-", "能耗减少"), ("cost_down",)),
    ("per_type", ("每种系别",), ("per_type_power",)),
]

# Special power formulas: these cannot be represented by a constant `power`.
FORMULA_RULES: list[tuple[str, tuple[str, ...], str]] = [
    ("weight_diff", ("体重差",), "weight_diff_tiers"),
    ("weight_scaling", ("体重越高", "体重越低"), "weight_scaling"),
    ("height", ("身高",), "height_scaling"),
    ("speed", ("速度",), "speed_scaling"),
    ("hp", ("已损失生命", "生命越低", "生命越高"), "hp_scaling"),
    ("energy", ("总能耗", "能量耗尽", "当前能量", "能量越高", "能量越低"), "energy_scaling"),
    ("stacks", ("层数", "每层"), "stack_scaling"),
    ("per_use", ("每次使用后", "每次使用", "永久"), "per_use_growth"),
    ("last_turn", ("上回合",), "last_turn_condition"),
    ("counter_multiplier", ("应对状态", "应对成功", "应对攻击", "应对防御"), "counter_multiplier"),
    ("hit_multiplier", ("连击数翻倍", "连击数+"), "hit_multiplier"),
    ("power_multiplier", ("威力变为", "威力翻倍", "威力×", "威力*"), "power_multiplier"),
]


def classify(description: str) -> tuple[list[str], list[str], list[str]]:
    tags: list[str] = []
    effects: list[str] = []
    formulas: list[str] = []
    for tag, keywords, suggested in RULES:
        if any(k in description for k in keywords):
            tags.append(tag)
            effects.extend(suggested)
    # Percentage forms such as “回复30%生命” / “回复10能量” do not contain the
    # spaced-out keywords above; catch them with a small regex.
    if re.search(r"(回复|恢复)[^，。]{0,12}(生命|体力)", description):
        tags.append("heal_hp")
        effects.append("heal_hp")
    if re.search(r"(回复|恢复|获得)[^，。]{0,12}能量", description):
        tags.append("heal_energy")
        effects.append("heal_energy")
    for name, keywords, formula in FORMULA_RULES:
        if any(k in description for k in keywords):
            formulas.append(name)
            if formula not in effects:
                effects.append(f"formula:{formula}")
    # stable de-dup
    return list(dict.fromkeys(tags)), list(dict.fromkeys(effects)), list(dict.fromkeys(formulas))


def audit_status(move: dict, tags: list[str], formulas: list[str]) -> str:
    desc = move.get("description") or ""
    if formulas:
        return "formula_required"
    if any(t not in ("damage",) for t in tags):
        return "effects_required"
    if "damage" in tags:
        return "base_damage"
    if move.get("power", 0) > 0:
        return "damage_power_only"
    if not desc.strip():
        return "no_description"
    return "unparsed"


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--moves", type=Path, default=root / "data" / "game" / "moves.json")
    parser.add_argument("--out-json", type=Path, default=root / "data" / "game" / "move_audit.json")
    parser.add_argument("--out-md", type=Path, default=root / "docs" / "技能审计.md")
    args = parser.parse_args()

    payload = json.loads(args.moves.read_text(encoding="utf-8"))
    moves = payload["moves"]

    rows = []
    tag_counter: Counter[str] = Counter()
    status_counter: Counter[str] = Counter()
    formula_counter: Counter[str] = Counter()
    for move in moves:
        desc = move.get("description") or ""
        tags, effects, formulas = classify(desc)
        status = audit_status(move, tags, formulas)
        for t in tags:
            tag_counter[t] += 1
        for f in formulas:
            formula_counter[f] += 1
        status_counter[status] += 1
        rows.append({
            "id": move["id"],
            "name": move["name"],
            "element": move["element"],
            "category": move["category"],
            "power": move["power"],
            "energy_cost": move["energy_cost"],
            "tags": tags,
            "suggested_effects": effects,
            "formulas": formulas,
            "status": status,
            "description": desc,
            "evidence": "community_db",
            "verified": False,
        })

    out = {
        "schema_version": 1,
        "source": payload.get("source", {}),
        "counts": {
            "total": len(rows),
            "by_status": dict(status_counter),
            "by_tag": dict(tag_counter),
            "by_formula": dict(formula_counter),
        },
        "moves": rows,
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    args.out_md.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    lines.append("# 技能审计（自动初筛）\n")
    lines.append("**生成：`data_import/audit_moves.py` · 证据：社区 DB（E3），未逐条对 Wiki 原文复核**\n")
    lines.append("> `status` 含义：`base_damage` 固定威力伤害；`effects_required` 需要效果原语；")
    lines.append("> `formula_required` 需要特殊威力公式；`unparsed` 描述未识别，需人工复核。\n")
    lines.append("## 汇总\n")
    lines.append("| 状态 | 数量 |\n|---|---|")
    for k, v in status_counter.most_common():
        lines.append(f"| {k} | {v} |")
    lines.append("\n### 标签分布\n")
    lines.append("| 标签 | 数量 |\n|---|---|")
    for k, v in tag_counter.most_common():
        lines.append(f"| {k} | {v} |")
    lines.append("\n### 特殊公式分布\n")
    lines.append("| 公式 | 数量 |\n|---|---|")
    for k, v in formula_counter.most_common():
        lines.append(f"| {k} | {v} |")
    lines.append("\n## 特殊公式技能（优先人工审）\n")
    lines.append("| 技能 | 系 | 类别 | 威力 | 耗能 | 公式 | 描述 |")
    lines.append("|---|---|---|---|---|---|---|")
    for row in rows:
        if row["formulas"]:
            desc = row["description"].replace("|", "／").replace("\n", " ")
            lines.append(f"| {row['name']} | {row['element']} | {row['category']} | {row['power']} | {row['energy_cost']} | {', '.join(row['formulas'])} | {desc} |")
    lines.append("\n## 全部技能\n")
    lines.append("| # | 技能 | 系 | 类别 | 威力 | 耗能 | 标签 | 建议实现 | 状态 |")
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for i, row in enumerate(rows, 1):
        effects = ", ".join(row["suggested_effects"]) or "-"
        tags = ", ".join(row["tags"]) or "-"
        lines.append(f"| {i} | {row['name']} | {row['element']} | {row['category']} | {row['power']} | {row['energy_cost']} | {tags} | {effects} | {row['status']} |")
    args.out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"wrote {args.out_json}")
    print(f"wrote {args.out_md}")
    print("status:", dict(status_counter))
    print("formulas:", dict(formula_counter))
    print("tags:", dict(tag_counter.most_common(12)))


if __name__ == "__main__":
    main()
