#!/usr/bin/env python3
"""官方玩家魔法 + PVP 随机技能池 → data/game/official/。

来源（E0）：
- `PLAYER_MAGIC_CONF`：官方玩家魔法 33 行（100001–100033）；100001–100010 是
  玩家基础道具（BAG_ITEM_CONF.type=7，104001–104010），100011+ 是 NPC 变体。
- `PVP_RANDOM_SKILL_LIST_CONF`：官方 PVP 随机技能池（61 组，按系别），
  供 order56「同系别同类型随机技能」（噩梦纠缠 2056012）使用。
- `data/game/player_magic_rules.yaml`：从 SKILL_CONF.desc 整理的目标限制。

产出：
- `player_magics.json`：全部 33 行 + selectable/target_rule；
- `pvp_random_skills.json`：去重后的官方随机技能 id 列表。
"""

from __future__ import annotations

import sys

import yaml

from _common import ROOT, load_table, dump_official

RULES = ROOT / "data" / "game" / "player_magic_rules.yaml"


def main() -> int:
    magics = load_table("PLAYER_MAGIC_CONF")
    skills = load_table("SKILL_CONF")
    random_lists = load_table("PVP_RANDOM_SKILL_LIST_CONF")
    rules = yaml.safe_load(RULES.read_text(encoding="utf-8")) or {}
    selectable = {str(x) for x in rules.get("selectable_ids") or []}
    released = {str(x) for x in rules.get("released_ids") or []}
    story = {str(x) for x in rules.get("story_ids") or []}
    excluded = {str(x) for x in rules.get("excluded_ids") or []}
    target_rules = rules.get("magic_target_rules") or {}
    uses_by_name = rules.get("magic_uses") or {}
    cooldown_by_name = rules.get("magic_cooldowns") or {}

    rows = {}
    for mid, row in magics.items():
        sid = str(row.get("skill_id") or "")
        skill = skills.get(sid) or {}
        name = str(skill.get("name") or "")
        rows[str(mid)] = {
            **row,
            "skill_id": sid,
            "name_zh": name,
            "desc": skill.get("desc") or "",
            "uses": int(uses_by_name.get(name, 1) or 1),
            "cooldown": int(cooldown_by_name.get(name)
                            or row.get("round") or 0),
            "released": str(mid) in released,
            "story": str(mid) in story,
            "selectable": str(mid) in selectable and str(mid) not in excluded,
            "target_rule": target_rules.get(name) or {"any": True},
        }
    dump_official("player_magics.json", {
        "schema_version": 1,
        "source": "PLAYER_MAGIC_CONF + SKILL_CONF + player_magic_rules.yaml（E0）",
        "note": "selectable=官方已发布的 PVP 共鸣魔法（BAG_ITEM_CONF.is_release=true"
                " 且非剧情召唤）：光合治愈/愿力强化/进化之力。闪焰/节流/遁逃/"
                "噩梦/测试未发布；唤名/召唤亚瑟是剧情召唤。100011+ 是 NPC 变体。",
        "counts": {"rows": len(rows),
                   "selectable": sum(1 for r in rows.values() if r["selectable"])},
        "player_magics": rows,
    })

    ids: set[str] = set()
    for row in random_lists.values():
        for item in row.get("skills") or []:
            sid = str(item.get("skill") or "")
            if sid in skills:
                ids.add(sid)
    dump_official("pvp_random_skills.json", {
        "schema_version": 1,
        "source": "PVP_RANDOM_SKILL_LIST_CONF（E0）",
        "note": "官方 PVP 随机技能池；order56 按同系别+同类别过滤后随机。",
        "counts": {"skills": len(ids)},
        "skills": sorted(ids),
    })
    print(f"player_magics={len(rows)} selectable={sum(1 for r in rows.values() if r['selectable'])} "
          f"random_skills={len(ids)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
