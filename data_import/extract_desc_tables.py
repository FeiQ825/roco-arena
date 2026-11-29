"""官方 desc → 表：模式驱动抽取器（加机制只改 desc_patterns.yaml）。

现在覆盖：
- 传动（desc_id=1033）→ gearshift.yaml
- 巧变（desc_id=3011）→ qiaobian.yaml

设计：
- 模式（正则/输出/handler）写在 data/game/official/desc_patterns.yaml
- 语义处理（池解析、类别判定）放在 HANDLERS；新机制若复用已有 handler，只加 yaml
- --check 门禁：产物与当前表不一致 → 非 0（避免手改/忘记重跑）

用法：
    python data_import/extract_desc_tables.py           # 重新生成
    python data_import/extract_desc_tables.py --check   # CI
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CV = ROOT / "data" / "raw" / "current_version"
OFFICIAL = ROOT / "data" / "game" / "official"

ELEMENTS = ["普通", "草", "火", "水", "光", "地", "冰", "龙", "电", "毒",
            "虫", "武", "翼", "萌", "幽", "恶", "机械", "幻"]
TAG_KEYWORDS = {"吸血": "吸血", "冻结": "冻结", "印记": "印记", "中毒": "中毒",
                "灼烧": "灼烧", "寄生": "寄生", "星陨": "星陨"}
CATEGORY_BY_WORD = {"魔攻": "magic", "物攻": "physical", "攻击": "attack",
                    "状态": "status", "防御": "defense"}


def load(name: str) -> dict:
    payload = json.loads((CV / f"{name}.json").read_text(encoding="utf-8"))
    rows = payload.get("RocoDataRows", payload)
    if isinstance(rows, list):
        return {str(r.get("id")): r for r in rows}
    return {str(k): v for k, v in rows.items()}


def strip_tags(text: str) -> str:
    return re.sub(r"<[^>]*>", "", text)


def _off_moves() -> dict:
    doc = json.loads((OFFICIAL / "skills.json").read_text(encoding="utf-8"))
    return {s["skill_id"]: s for s in doc["skills"]}


def make_pool(skills: dict, moves: dict, element, category, tag, exclude=None) -> list[str]:
    pool = []
    for sid, mv in moves.items():
        if sid == exclude:
            continue
        if element and mv.get("element") != element:
            continue
        if category == "attack" and mv.get("category") not in ("physical", "magic"):
            continue
        if category in ("physical", "magic", "status", "defense") and mv.get("category") != category:
            continue
        if tag and tag not in strip_tags(skills.get(sid, {}).get("desc") or ""):
            continue
        pool.append(sid)
    return sorted(pool)


# ---------------- handlers ----------------

def handle_gearshift(skills: dict, matched: dict[str, re.Match]) -> dict:
    out = {}
    for sid, m in matched.items():
        desc = skills[sid].get("desc") or ""
        out[sid] = {
            "name": skills[sid].get("name"),
            "amount": int(m.group(1)),
            "desc": strip_tags(desc)[:120],
        }
    return {"definitions": len(out), "skills": out}


def handle_qiaobian(skills: dict, matched: dict[str, re.Match]) -> dict:
    moves = _off_moves()
    # buff -> (pool_id, kind) 来自 BUFFBASE order 146
    base_params = {}
    for row in load("BUFFBASE_CONF").values():
        if row.get("buffbase_order") != 146:
            continue
        groups = [p.get("params") or [] for p in row.get("buffbase_param") or []]
        if groups and groups[0]:
            base_params[str(row["id"])] = (groups[0][0],
                                          groups[1][0] if len(groups) > 1 and groups[1] else 0)
    buff_pool = {}
    for bid, bdef in load("BUFF_CONF").items():
        for base_id in bdef.get("buff_base_ids") or []:
            if str(base_id) in base_params:
                buff_pool[bid] = base_params[str(base_id)]

    out = {}
    for sid, m in matched.items():
        clause = strip_tags(m.group(1)).strip("，。 ")
        element = next((e for e in ELEMENTS if e in clause), None)
        m_cat = re.search(r"(魔攻|物攻|攻击|状态|防御)技能", clause)
        category = CATEGORY_BY_WORD.get(m_cat.group(1)) if m_cat else None
        tag = None
        if "相关技能" in clause:
            tag = next((k for k in TAG_KEYWORDS if k in clause), None)
        pool_id, kind_code = 0, 0
        for ref in skills[sid].get("skill_result") or []:
            eid = str(ref.get("effect_id") or "")
            if eid in buff_pool:
                pool_id, kind_code = buff_pool[eid]
                break
        if not pool_id:
            continue      # 非 order 146 成员的文本次类（魔术帽/换碟/齐鸣）不混入
        out[sid] = {
            "name": skills[sid].get("name"),
            "clause": clause,
            "element": element,
            "category": category,
            "tag": tag,
            "pool_id": pool_id,
            "kind_code": kind_code,
            "pool": make_pool(skills, moves, element, category, tag, exclude=sid),
        }
    return {"definitions": len(out), "skills": out}


HANDLERS = {"gearshift": handle_gearshift, "qiaobian": handle_qiaobian}


def render(name: str, spec: dict, skills: dict) -> str:
    regex = re.compile(spec["regex"])
    matched = {}
    for sid, row in skills.items():
        m = regex.search(row.get("desc") or "")
        if m:
            matched[sid] = m
    handler = HANDLERS.get(spec["kind"])
    if handler is None:
        raise SystemExit(f"未注册 handler: {spec['kind']}")
    payload = handler(skills, matched)
    header = (f"# {spec['name_zh']}（desc_id={spec['desc_id']}）：由 desc 抽取，勿手改\n"
              f"# 生成：python data_import/extract_desc_tables.py（模式见 desc_patterns.yaml）\n"
              f"# 口径：{spec.get('note', '')}\n"
              f"schema_version: 1\nevidence: E0\n")
    return header + yaml.safe_dump(payload, allow_unicode=True, sort_keys=False)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    patterns = (yaml.safe_load((OFFICIAL / "desc_patterns.yaml").read_text(encoding="utf-8"))
                or {}).get("patterns") or {}
    skills = load("SKILL_CONF")
    stale = []
    for name, spec in patterns.items():
        text = render(name, spec, skills)
        out = OFFICIAL / spec["output"]
        if args.check:
            if not out.exists() or out.read_text(encoding="utf-8") != text:
                stale.append(spec["output"])
        else:
            out.write_text(text, encoding="utf-8")
            print(f"{name}: {spec['output']} 已生成")
    if args.check:
        if stale:
            print("FAIL: 产物过期（重跑 extract_desc_tables.py）: " + ", ".join(stale))
            return 2
        print("OK: desc 抽取产物已同步")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
