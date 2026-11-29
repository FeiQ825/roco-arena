"""从 skills.json 抽取特性（Feature）行 → data/game/official/features.json

官方结构：特性 = SKILL_CONF 中的被动技能行（energy_cost=0, type=2, target_type=9），
精灵侧由 PETBASE_CONF.pet_feature / pet_chaos_feature / pet_glass_feature 引用。

官方 id 段（E0，来自解包表）：
- pet:       200000~200293   292 行（普通精灵特性，图标 FeatureIcon）
- boss:      280001~280030    30 行（首领特性，如"深层氧循环"）
- worldboss: 7800010~7800599 121 行（世界 Boss 被动，如"风起""聚焰"）
- hidden:    299001~299002     2 行（隐藏占位："看不出特性"）

效果链与主动技能同构：skill_result[] → effect_id → BUFF_CONF / EFFECT_CONF。
本脚本不做语义翻译，只分类归档，保留官方字段与 kind 标注。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "data" / "game" / "official" / "skills.json"
DST = ROOT / "data" / "game" / "official" / "features.json"

# (category, lo, hi) 左闭右闭
RANGES = [
    ("pet", 200000, 200293),
    ("boss", 280001, 280030),
    ("worldboss", 7800010, 7800599),
    ("hidden", 299001, 299002),
]

KEEP_FIELDS = [
    "skill_id", "name_zh", "description", "element_code", "element",
    "category", "category_code", "power_params", "energy_cost",
    "priority_raw", "priority", "accuracy_bp", "target_code",
    "target_count", "cooldown_rounds", "damage_rule", "effects",
    "evidence", "raw",
]


def classify(fid: int) -> str | None:
    for cat, lo, hi in RANGES:
        if lo <= fid <= hi:
            return cat
    return None


def main() -> None:
    skills = json.loads(SRC.read_text(encoding="utf-8"))["skills"]
    features = []
    counts: dict[str, int] = {}
    for s in skills:
        cat = classify(int(s["skill_id"]))
        if cat is None:
            continue
        entry = {k: s.get(k) for k in KEEP_FIELDS if k in s}
        entry["feature_id"] = entry.pop("skill_id")
        entry["category_official"] = cat
        features.append(entry)
        counts[cat] = counts.get(cat, 0) + 1

    doc = {
        "schema_version": 1,
        "source": "aoe BinData SKILL_CONF（经 skills.json 归一化）",
        "evidence": "E0",
        "note": (
            "特性=官方 SKILL_CONF 被动行，效果链与主动技能同构"
            "（skill_result[].effect_id → BUFF_CONF/EFFECT_CONF）。"
            "kind=buff/effect/unknown 表示 effect_id 落表情况；"
            "cast_moment/result_target_type 官方枚举尚未解码，语义勿猜。"
        ),
        "id_ranges": {cat: [lo, hi] for cat, lo, hi in RANGES},
        "counts": counts,
        "features": features,
    }
    DST.write_text(
        json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    total = len(features)
    print(f"features.json: {total} 行 {counts} → {DST}")


if __name__ == "__main__":
    sys.exit(main())
