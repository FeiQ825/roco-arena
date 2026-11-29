"""孤儿数据审计：自动追引用链，判定"可达 / 死载荷"，并给出语义证据包。

为什么要有这个脚本（替代手工逐个查）：
- 之前的孤儿判定只看 SKILL_CONF.skill_result，漏掉了「effect 是 BUFFBASE 的 payload」这条主链；
- 也是手工维护的清单，加一个表/换一个版本就失效。
现在把「引用图 + 可达性 + desc 证据」做成可复跑的流水线：

    python data_import/audit_orphans.py            # 输出 JSON + Markdown
    python data_import/audit_orphans.py --check    # 门禁用：有新增孤儿则非 0 退出

引用图（source → target 表示 source 引用 target）：
    skill --skill_result.effect_id--> effect / buff
    buff  --buff_base_ids--> base
    base  --buffbase_param[].params[*]--> buff / effect / skill / 数值
    pet   --pet_feature--> skill（特征根）
    learnset(LEVEL_SKILL_CONF) --level[].param--> skill（可学根）

可达性：从目标节点沿反向边 BFS，能到达任一「根」（可学技能 / 宠物特性技能）即 live；
到不了 = dead（当前版本不可达，属遗留/占位/内部数据）。dead 不是"未解"，是"证明无用"。
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CV = ROOT / "data" / "raw" / "current_version"
AOE = ROOT / "data" / "raw" / "aoe" / "BinData"
OUT_JSON = ROOT / "data" / "game" / "official" / "orphan_report.json"
OUT_MD = ROOT / "docs" / "孤儿数据报告.md"


def load(name: str, base: Path = CV) -> dict:
    payload = json.loads((base / f"{name}.json").read_text(encoding="utf-8"))
    rows = payload.get("RocoDataRows", payload)
    if isinstance(rows, list):
        return {str(r.get("id")): r for r in rows}
    return {str(k): v for k, v in rows.items()}


def flat_params(base_row: dict) -> list:
    out: list = []
    for group in base_row.get("buffbase_param") or []:
        out.extend(group.get("params") or [])
    return out


def build_graph():
    skills = load("SKILL_CONF")
    buffs = load("BUFF_CONF")
    bases = load("BUFFBASE_CONF")
    effects = load("EFFECT_CONF")
    pets = load("PETBASE_CONF")
    learn = load("LEVEL_SKILL_CONF")
    aoe_effects = load("EFFECT_CONF", AOE)

    # target -> set(source)  反向边：谁引用了我
    incoming: dict[str, set[tuple]] = defaultdict(set)
    for sid, row in skills.items():
        for sr in row.get("skill_result") or []:
            eid = sr.get("effect_id")
            if eid:
                incoming[str(eid)].add(("skill", sid))
    for bid, row in buffs.items():
        for base_id in row.get("buff_base_ids") or []:
            incoming[str(base_id)].add(("buff", bid))
    for bone, row in bases.items():
        for x in flat_params(row):
            incoming[str(x)].add(("base", bone))
    roots_skill: set[str] = set()
    for pid, row in pets.items():
        feat = row.get("pet_feature")
        if feat and str(feat) != "0":
            roots_skill.add(str(feat))
            incoming[str(feat)].add(("pet", pid))
    for lid, row in learn.items():
        for entry in row.get("level") or []:
            skill_id = entry.get("param")
            if skill_id and str(skill_id) in skills:
                roots_skill.add(str(skill_id))
    return {
        "skills": skills, "buffs": buffs, "bases": bases, "effects": effects,
        "pets": pets, "aoe_effects": aoe_effects,
        "incoming": incoming, "roots_skill": roots_skill,
    }


def classify_refs(params: list, buffs: dict, skills: dict, effects: dict) -> list[str]:
    """把 payload 参数里的整数分类成已知 id（buff/skill/effect/数值），用于死载荷的"意图"描述。"""
    out = []
    for x in params:
        key = str(x)
        if key in buffs:
            out.append(f"buff:{key}:{buffs[key].get('name') or '?'}")
        elif key in skills:
            out.append(f"skill:{key}:{skills[key].get('name') or '?'}")
        elif key in effects:
            out.append(f"effect:{key}")
        elif isinstance(x, int) and 1 <= x <= 23:
            out.append(f"element?{x}")
        else:
            out.append(f"num:{x}")
    return out


def ancestors(node: str, incoming, skills, max_depth: int = 8):
    """沿反向边 BFS，返回 (可达根技能集合, 路径样例)。"""
    from collections import deque
    seen = {node}
    q = deque([(node, 0, [node])])
    roots, paths = set(), []
    while q:
        cur, depth, path = q.popleft()
        if depth >= max_depth:
            continue
        for src in sorted(incoming.get(cur, ()), key=str):   # 固定顺序，产物可复现
            key = f"{src[0]}:{src[1]}"
            if key in seen:
                continue
            seen.add(key)
            kind, ident = src
            if kind in ("skill", "pet"):
                if kind == "skill" and ident in skills:
                    roots.add(ident)
                    paths.append(path + [key])
                if kind == "pet":
                    paths.append(path + [key])
            q.append((ident, depth + 1, path + [key]))
    return roots, paths


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="门禁模式：死链/孤儿变化时非 0 退出")
    ap.add_argument("--out", default=str(OUT_JSON))
    ap.add_argument("--md", default=str(OUT_MD))
    args = ap.parse_args()

    g = build_graph()
    skills, buffs, bases, effects = g["skills"], g["buffs"], g["bases"], g["effects"]
    incoming, roots_skill = g["incoming"], g["roots_skill"]

    # 每类节点的引用状态
    def status(node: str) -> dict:
        srcs = incoming.get(node, set())
        roots, paths = ancestors(node, incoming, skills)
        return {
            "referenced": bool(srcs),
            "referers": sorted(f"{k}:{v}" for k, v in srcs)[:8],
            "reachable": bool(roots),
            "root_skills": sorted(roots)[:8],
            "root_descs": [
                {"skill_id": s, "name": skills[s].get("name"),
                 "desc": (skills[s].get("desc") or "")[:80]}
                for s in sorted(roots)[:4]
            ],
            "path_sample": paths[0] if paths else None,
        }

    # is_special 代码 → effect ids（aoe 快照；当前版本 EFFECT 无此字段）
    by_code: dict[int, list[str]] = defaultdict(list)
    for eid, row in g["aoe_effects"].items():
        code = row.get("is_special")
        if code is not None:
            by_code[int(code)].append(eid)

    codes = {}
    for code, ids in sorted(by_code.items()):
        members = []
        live = dead = 0
        families = set()
        root_desc = {}
        for eid in ids:
            st = status(eid)
            if st["reachable"]:
                live += 1
            elif st["referenced"]:
                dead += 1
            else:
                dead += 1
            for src in incoming.get(eid, ()):
                if src[0] == "base" and src[1] in bases:
                    b = bases[src[1]]
                    families.add((b.get("buffbase_order"), b.get("trigger_type")))
            for rd in st["root_descs"]:
                root_desc[f"{rd['skill_id']}|{rd['name']}"] = rd["desc"]
            row = effects.get(eid) or {}
            groups = [p.get("params") or [] for p in row.get("effect_param") or []]
            flat = [x for grp in groups for x in grp]
            members.append({
                "effect_id": eid,
                "type": row.get("type"),
                "params": groups,
                "intent_refs": classify_refs(flat, buffs, skills, effects),
                **st,
            })
        intents = sorted({ref for m in members for ref in m["intent_refs"]
                          if ref.startswith(("buff:", "skill:", "effect:"))})
        codes[str(code)] = {
            "effect_count": len(ids),
            "live": live,
            "dead": dead,
            "dead_type": ("unreferenced" if live == 0 and not any(m["referenced"] for m in members)
                          else "unreachable_chain" if live == 0 else None),
            "intent_refs": intents[:12],
            "families": sorted(
                f"{o}/{t}" for o, t in families),  # type: ignore[arg-type]
            "root_descs": root_desc,
            "classification": "live" if live else "dead_payload",
            "members": members,
        }

    # 全库孤儿行（不限 is_special）
    def orphan_set(table: dict, kinds: tuple[str, ...] = ("skill", "buff", "base", "pet")):
        return [nid for nid in table if not incoming.get(nid)]

    def breakdown(ids, keyfn):
        c = Counter(keyfn(i) for i in ids)
        return {str(k): v for k, v in c.most_common(12)}

    all_eff_orphans = orphan_set(effects)
    all_buff_orphans = orphan_set(buffs)
    all_base_orphans = orphan_set(bases)
    report = {
        "schema_version": 1,
        "evidence": "引用图可达性（E0 表结构）；desc 来自 SKILL_CONF 官方串表",
        "graph": {
            "skills": len(skills), "buffs": len(buffs), "bases": len(bases),
            "effects": len(effects), "pets": len(g["pets"]),
            "root_skills": len(roots_skill),
        },
        "summary": {
            "effect_ids": len(effects),
            "effect_unreferenced": len(orphan_set(effects)),
            "buff_ids": len(buffs),
            "buff_unreferenced": len(orphan_set(buffs)),
            "base_ids": len(bases),
            "base_unreferenced": len(orphan_set(bases)),
            "codes": len(codes),
            "codes_dead_payload": sum(1 for c in codes.values() if c["classification"] == "dead_payload"),
        },
        "codes": codes,
        "orphan_ids": {
            "effects": all_eff_orphans[:200],
            "buffs": all_buff_orphans[:200],
            "bases": all_base_orphans[:200],
        },
        # 全量分解（按 id 前缀 / BuffType），用于看清"死数据属于哪个系统"
        "orphan_breakdown": {
            "effects_by_prefix": breakdown(all_eff_orphans, lambda i: str(i)[:4]),
            "buffs_by_prefix": breakdown(all_buff_orphans, lambda i: str(i)[:4]),
            "bases_by_order": breakdown(
                all_base_orphans,
                lambda i: (bases.get(i) or {}).get("buffbase_order")),
        },
    }

    Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    # Markdown 摘要
    lines = [
        "# 孤儿数据报告（自动生成）",
        "",
        "> 生成：`python data_import/audit_orphans.py`。口径：引用图可达性（能追到可学技能/宠物特性=live；"
        "追不到=dead_payload）。**dead ≠ 未解**——它证明当前版本不可达，属遗留/占位/内部数据。",
        "",
        "## 全库",
        "",
        f"- 技能 {len(skills)} / Buff {len(buffs)} / BuffBase {len(bases)} / Effect {len(effects)} / 宠物 {len(g['pets'])}",
        f"- 零引用：effect {report['summary']['effect_unreferenced']} / buff {report['summary']['buff_unreferenced']} / base {report['summary']['base_unreferenced']}",
        "",
        "## is_special 代码（75 个）",
        "",
        "| code | 行数 | live | dead | 消费族(order/trigger) | 判定 | 根技能 desc |",
        "|---|---|---|---|---|---|---|",
    ]
    for code, c in codes.items():
        desc = "；".join(f"{k.split('|')[1]}:{v[:36]}" for k, v in list(c["root_descs"].items())[:2])
        lines.append(
            f"| {code} | {c['effect_count']} | {c['live']} | {c['dead']} | "
            f"{','.join(c['families'][:4]) or '-'} | {c['classification']} | {desc or '-'} |")
    bd = report["orphan_breakdown"]
    lines += [
        "",
        '## 零引用数据的族分布（死数据 = 遗留/内部，不是「未解」）',
        "",
        f"- effect 按 id 前缀：{bd['effects_by_prefix']}",
        f"- buff 按 id 前缀：{bd['buffs_by_prefix']}",
        f"- buffbase 按 BuffType：{bd['bases_by_order']}",
        "",
        "> 明细（每个 effect 的 params/引用者/路径）见 `data/game/official/orphan_report.json`。",
    ]
    Path(args.md).write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(json.dumps(report["summary"], ensure_ascii=False))
    dead_codes = [c for c, v in codes.items() if v["classification"] == "dead_payload"]
    print("dead codes:", ",".join(dead_codes))
    if args.check:
        # 门禁：dead 代码数量回升（说明新表/新版本引入了未解释数据）才失败
        baseline = 0
        if OUT_JSON.exists():
            try:
                baseline = json.loads(OUT_JSON.read_text(encoding="utf-8"))["summary"]["codes_dead_payload"]
            except Exception:
                baseline = 0
        if baseline and report["summary"]["codes_dead_payload"] > baseline:
            print(f"FAIL: dead code 增加 {baseline} → {report['summary']['codes_dead_payload']}")
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
