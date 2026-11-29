"""玩家实际可遇口径的机制缺口审计（可复现，替代手工清单）。

口径（写死在这里，改动即 diff 可见）：
- 可用精灵：PETBASE.legal_petbase=1 且 PetSkillIndex 有条目（技能池非空），
  **外加其首领形态**（bosspetbase_id_arry：PVP 用首领血脉+首领信物变身，属于玩家可获得）
- 可用技能：这些精灵技能池（move_pool_ids + move_stone_ids）的并集
- 玩家特性：这些精灵的 pet_feature（去重）
- 「完整」：该技能/特性引用的全部 Buff 族都在 buff_family_schemas.yaml 里声明
  （声明可以是 external：指向引擎里已实现的模块，见各 schema 的 external_module）

输出：
    data/game/official/player_gaps.json   明细（skills/features 全量，含族与 desc）
    docs/机制缺口明细.md                  人读版全量表格（按族聚合）
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CV = ROOT / "data" / "raw" / "current_version"
AOE = ROOT / "data" / "raw" / "aoe"
SCHEMAS = ROOT / "data" / "game" / "official" / "buff_family_schemas.yaml"
OUT_JSON = ROOT / "data" / "game" / "official" / "player_gaps.json"
OUT_MD = ROOT / "docs" / "机制缺口明细.md"


def load(name: str, base: Path = CV) -> dict:
    payload = json.loads((base / f"{name}.json").read_text(encoding="utf-8"))
    rows = payload.get("RocoDataRows", payload)
    if isinstance(rows, list):
        return {str(r.get("id")): r for r in rows}
    return {str(k): v for k, v in rows.items()}


def main() -> int:
    pb = load("PETBASE_CONF")
    sk = load("SKILL_CONF")
    bf = load("BUFF_CONF")
    bb = load("BUFFBASE_CONF")
    pools = json.loads((ROOT / "data" / "game" / "official" / "pet_skill_pools.json")
                       .read_text(encoding="utf-8")).get("pools") or {}
    schemas = yaml.safe_load(SCHEMAS.read_text(encoding="utf-8"))["families"]
    # partial=true 的族只实现了一部分语义 → 不算"完整"，单独计入 partial 桶
    partial_fams = {str(k) for k, v in schemas.items() if isinstance(v, dict) and v.get("partial")}
    enum = yaml.safe_load((ROOT / "data/game/official/buffbase_order_enum.yaml")
                          .read_text(encoding="utf-8"))["orders"]

    legal = {str(v["id"]) for v in pb.values() if int(v.get("legal_petbase") or 0) == 1}
    pool: dict[str, set[str]] = defaultdict(set)
    for pid, ids in pools.items():
        pool[str(pid)].update(str(mid) for mid in ids)
    # 首领化：玩家可用「首领血脉 + 首领信物」在 PVP 变成首领形态
    # （用户确认 + PETBASE.bosspetbase_id_arry 字段）。首领形态同样是玩家可获得口径，
    # 它们的 pet_feature（如 280019 御驾亲征）也算玩家特性。
    boss_forms = {str(b) for p in legal if pool.get(p)
                  for b in ((pb.get(p) or {}).get("bosspetbase_id_arry") or [])}
    # 首领形态即使自己没有 PetSkillIndex 条目也可变身（技能沿用本体），
    # 因此特征/形态口径把全部首领形态计入；技能池仍按「有池的形态」并集。
    pets = sorted({p for p in legal if pool.get(p)} | boss_forms)
    skills = sorted({s for p in pets for s in pool[p] if s in sk})
    feats = sorted({str(pb[p].get("pet_feature")) for p in pets
                    if str(pb[p].get("pet_feature") or "0") != "0"} & set(sk))

    def families(sid: str) -> list[str]:
        out: list[str] = []
        for sr in sk[sid].get("skill_result") or []:
            bid = str(sr.get("effect_id") or "")
            bdef = bf.get(bid)
            if not bdef:
                continue
            for base_id in bdef.get("buff_base_ids") or []:
                row = bb.get(str(base_id))
                if row:
                    out.append(str(row.get("buffbase_order")))
        return sorted(set(out))

    # 运行时审计（audit_full_coverage.py）会把「有 handler 但语义未解析」的技能
    # 标 partial（damage_rule / effect id 级）。player_gaps 必须把它并进来，
    # 否则会出现「族都声明了 → 玩家 100%」但实际 unsupported_rule 的情况
    # （坟场搏击 rule 27 就是这样漏掉的，2026-11-28 用户指出）。
    runtime_partial: dict[str, list[dict]] = {}
    fc_path = ROOT / "data" / "full_coverage.json"
    if fc_path.exists():
        try:
            fc = json.loads(fc_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            fc = {}
        for kind, key in (("skill", "per_skill"), ("feature", "per_feature")):
            for sid, row in (fc.get(key) or {}).items():
                if "partial" in (row.get("marks") or {}):
                    runtime_partial.setdefault(sid, [])
                    runtime_partial[sid].extend(row.get("unresolved") or [])

    def gaps(ids: list[str]) -> list[dict]:
        out = []
        for sid in ids:
            fam = families(sid)
            missing = [f for f in fam if f not in schemas]
            partial = [f for f in fam if f in partial_fams]
            runtime = runtime_partial.get(sid) or []
            if missing or partial or runtime:
                out.append({
                    "id": sid,
                    "name": sk[sid].get("name"),
                    "desc": (sk[sid].get("desc") or "")[:120],
                    "families": fam,
                    "missing": missing,
                    "partial": partial,
                    "runtime_partial": runtime[:5],
                })
        return out

    skill_gaps = gaps(skills)
    feature_gaps = gaps(feats)

    fam_counter = Counter()
    for row in skill_gaps:
        for f in row["missing"]:
            fam_counter[("skill", f)] += 1
    for row in feature_gaps:
        for f in row["missing"]:
            fam_counter[("feature", f)] += 1

    report = {
        "schema_version": 1,
        "evidence": "E0 表结构 + buff_family_schemas.yaml 声明（口径见脚本 docstring）",
        "summary": {
            "pets": len(pets),
            "skills": len(skills),
            "skills_complete": len(skills) - len(skill_gaps),
            "skill_gaps": len(skill_gaps),
            "skill_rate": round((len(skills) - len(skill_gaps)) / max(1, len(skills)), 4),
            "skills_partial": sum(1 for r in skill_gaps if r["partial"]),
            "skills_runtime_partial": sum(1 for r in skill_gaps if r.get("runtime_partial")),
            "features": len(feats),
            "features_complete": len(feats) - len(feature_gaps),
            "feature_gaps": len(feature_gaps),
            "feature_rate": round((len(feats) - len(feature_gaps)) / max(1, len(feats)), 4),
            "features_partial": sum(1 for r in feature_gaps if r["partial"]),
            "features_runtime_partial": sum(1 for r in feature_gaps if r.get("runtime_partial")),
            "declared_families": len(schemas),
            "partial_families": len(partial_fams),
        },
        "family_ranking": [
            {"layer": layer, "order": int(order), "name": enum.get(int(order)),
             "affected": count}
            for (layer, order), count in fam_counter.most_common()
        ],
        "skill_gaps": skill_gaps,
        "feature_gaps": feature_gaps,
    }
    json_text = json.dumps(report, ensure_ascii=False, indent=1) + "\n"

    s = report["summary"]
    lines = [
        "# 机制缺口明细（自动生成）",
        "",
        "> 生成：`python data_import/audit_player_gaps.py`。口径：legal_petbase=1 且有技能池的精灵 →",
        "> 技能池并集 / 特性去重；「完整」= 引用的 Buff 族全部在 `buff_family_schemas.yaml` 声明，",
        "> 且该族不是 `partial: true`（部分实现只算缺口，不算完整）。",
        "",
        "## 汇总",
        "",
        f"- 可用精灵 **{s['pets']}**（技能池并集 {s['skills']} 个技能，特性 {s['features']} 个）",
        f"- 技能完整 **{s['skills_complete']}/{s['skills']}（{s['skill_rate']:.1%}）**，缺口 {s['skill_gaps']}"
        f"（其中族已声明但 partial：{s['skills_partial']}）",
        f"- 特性完整 **{s['features_complete']}/{s['features']}（{s['feature_rate']:.1%}）**，缺口 {s['feature_gaps']}"
        f"（其中族已声明但 partial：{s['features_partial']}）",
        "",
        "## 缺口族排名",
        "",
        "| 层 | order | 族名 | 受影响 |",
        "|---|---|---|---|",
    ]
    for row in report["family_ranking"][:25]:
        lines.append(f"| {row['layer']} | {row['order']} | {row['name'] or '-'} | {row['affected']} |")
    for title, key in (("技能缺口全量", "skill_gaps"), ("特性缺口全量", "feature_gaps")):
        lines += ["", f"## {title}", "", "| id | 名称 | 缺族 | 部分实现族 | desc |",
                  "|---|---|---|---|---|"]
        for row in report[key]:
            desc = row["desc"].replace("|", "／")
            lines.append(f"| {row['id']} | {row['name']} | {','.join(row['missing']) or '—'} "
                         f"| {','.join(row['partial']) or '—'} | {desc} |")
    md_text = "\n".join(lines) + "\n"

    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="CI：校验产物与当前表一致")
    args = ap.parse_args()
    if args.check:
        ok = (OUT_JSON.exists() and OUT_JSON.read_text(encoding="utf-8") == json_text
              and OUT_MD.exists() and OUT_MD.read_text(encoding="utf-8") == md_text)
        print(("OK: 缺口产物已同步" if ok else
               "FAIL: 缺口产物过期，重跑 python data_import/audit_player_gaps.py"))
        return 0 if ok else 2
    OUT_JSON.write_text(json_text, encoding="utf-8")
    OUT_MD.write_text(md_text, encoding="utf-8")
    print(json.dumps(s, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
