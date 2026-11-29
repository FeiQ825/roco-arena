"""全量覆盖审计：每只精灵的特性与技能逐一对照引擎实现状态。

分类口径（如实反映引擎当前行为，不虚报）：
- 特性：immediate 容器（base 全无 trigger_type 且无条件码）=已生效；
  条件容器（有条件码/多分支）=gated（payload 不施加）；
  base tt=12=技能后触发（已实现）；tt=7=回合末（已实现）；
  仅含未解码引用=unknown；无特性=none
- 技能：damage_rule ∈ 已实现插件 {9,10,13,32,35,41}=ok；
  无 damage_rule=ok（基础伤害路径）；其余=missing_rule_N
输出：data/coverage_audit.json（明细）+ docs/覆盖率审计.md（摘要）
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CV = ROOT / "data" / "raw" / "current_version"
sys.path.insert(0, str(ROOT / "src"))
from roco_arena.engine.damage import DAMAGE_RULE_HANDLERS  # noqa: E402

# 以引擎真实注册表为准（历史上这里硬编码 6 个规则，与 damage.py 脱节导致虚报缺口）
IMPLEMENTED_RULES = set(DAMAGE_RULE_HANDLERS)


def main() -> int:
    def load(name):
        return json.loads((CV / f"{name}.json").read_text(encoding="utf-8"))["RocoDataRows"]

    pb = load("PETBASE_CONF")
    sk = load("SKILL_CONF")
    buf = load("BUFF_CONF")
    bb = load("BUFFBASE_CONF")
    eff = load("EFFECT_CONF")
    # 技能池产物（LEVEL_SKILL_CONF + 技能石补充），不再运行时读 raw aoe
    pools = json.loads((ROOT / "data" / "game" / "official" / "pet_skill_pools.json")
                       .read_text(encoding="utf-8")).get("pools", {})

    def flat_params(r):
        return [x for p in (r.get("buffbase_param") or []) for x in p.get("params", [])]

    def feature_status(fid: str) -> tuple[str, dict]:
        s = sk.get(str(fid))
        if not s:
            return "unknown", {"reason": "特性行缺失"}
        statuses = set()
        detail = {}
        for sr in s.get("skill_result") or []:
            eid = sr.get("effect_id")
            if not eid:
                continue
            e = str(eid)
            if e in buf:
                bdef = buf[e]
                bases = bdef.get("buff_base_ids") or []
                if not bases:
                    statuses.add("unknown"); continue
                tts = [(bb.get(str(b)) or {}).get("trigger_type") for b in bases]
                if any(t == 12 for t in tts):
                    statuses.add("active_skill_use"); detail["trigger"] = 12
                elif any(t == 7 for t in tts):
                    statuses.add("active_turn_end"); detail["trigger"] = 7
                elif all(t is None for t in tts):
                    base = bb.get(str(bases[0]))
                    ps = flat_params(base) if base else []
                    payloads = [x for x in ps if str(x) in buf]
                    conds = [x for x in ps if isinstance(x, int) and str(x) not in buf
                             and str(x) not in eff and x != 0]
                    if conds:
                        statuses.add("gated_condition"); detail["condition_code"] = conds[0]
                        detail["payloads"] = payloads
                    elif len(bases) > 1:
                        statuses.add("gated_branch"); detail["branches"] = len(bases)
                    else:
                        for pld in payloads:
                            pb2 = buf[str(pld)]
                            for b2 in pb2.get("buff_base_ids") or []:
                                t2 = (bb.get(str(b2)) or {}).get("trigger_type")
                                if t2 == 7: statuses.add("active_turn_end")
                                elif t2 == 12: statuses.add("active_skill_use")
                            if pb2.get("buff_base_ids"):
                                statuses.add("active_passive")
                        if not payloads:
                            statuses.add("active_passive")
                else:
                    statuses.add("unknown")
            elif e in eff:
                erow = eff[e]
                ps = [p.get("params", [None])[0] for p in (erow.get("effect_param") or []) if p.get("params")]
                if erow.get("type") == 1 and ps and ps[0] == 2:
                    statuses.add("active_effect_heal")
                elif erow.get("type") == 3 and erow.get("add_des") == "获得能量":
                    statuses.add("active_effect_energy")
                else:
                    statuses.add("unknown_effect")
            else:
                statuses.add("unknown")
        if any(x.startswith("active") for x in statuses):
            return "active", {"statuses": sorted(statuses), **detail}
        if any(x.startswith("gated") for x in statuses):
            return "gated", {"statuses": sorted(statuses), **detail}
        return "unknown", {"statuses": sorted(statuses)}

    def skill_status(sid: str) -> str:
        s = sk.get(str(sid))
        if not s:
            return "missing_row"
        dr = s.get("damage_rule")
        if dr is None:
            return "ok"
        if dr in IMPLEMENTED_RULES:
            return "ok_rule"
        return f"missing_rule_{dr}"

    # ---- 逐精灵 ----
    audit = {}
    feat_status_count = Counter()
    skill_status_count = Counter()
    rule_impact = defaultdict(set)      # missing_rule → set(pet_id)
    gated_features = defaultdict(set)   # condition_code → set(pet_id)
    for pid, row in pb.items():
        fid = row.get("pet_feature")
        fstatus, fdetail = ("none", {}) if not fid else feature_status(str(fid))
        feat_status_count[fstatus] += 1
        pet_skills = pools.get(pid) or []
        sk_statuses = [skill_status(str(x)) for x in pet_skills]
        for x in sk_statuses:
            skill_status_count[x] += 1
            if x.startswith("missing_rule_"):
                rule_impact[x].add(pid)
        if fstatus == "gated":
            gated_features[fdetail.get("condition_code")].add(pid)
        missing = [x for x in sk_statuses if x != "ok" and x != "ok_rule"]
        verdict = ("full" if (fstatus in ("active", "none") and not missing)
                   else "partial" if (fstatus in ("active", "none", "gated") or missing)
                   else "unknown")
        audit[pid] = {
            "name": row.get("name"), "pet_feature": fid,
            "feature_status": fstatus, "feature_detail": fdetail,
            "skills": {"count": len(pet_skills), "statuses": dict(Counter(sk_statuses))},
            "missing": missing[:12], "verdict": verdict,
        }

    total = len(audit)
    verdicts = Counter(v["verdict"] for v in audit.values())
    full_pets = [k for k, v in audit.items() if v["verdict"] == "full"]

    doc = {
        "schema_version": 1,
        "source": "当前版本核心表 × 引擎实现状态（如实分类，不虚报）",
        "counts": {
            "pets": total,
            "verdicts": dict(verdicts),
            "feature_status": dict(feat_status_count),
            "skill_status": dict(skill_status_count),
            "implemented_rules": sorted(IMPLEMENTED_RULES),
        },
        "top_gaps": {
            "missing_rules_by_rows": dict(Counter({k: len(v) for k, v in rule_impact.items()})),
            "missing_rules_by_pets": {k: len(v) for k, v in sorted(rule_impact.items(), key=lambda x: -len(x[1]))},
            "gated_condition_codes": {str(k): len(v) for k, v in gated_features.items()},
        },
        "pets": audit,
    }
    out = ROOT / "data" / "coverage_audit.json"
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")

    # ---- 人读摘要 ----
    # 玩家口径数字从产物读取，避免审计脚本里再手抄一份（历史曾出现 561/495/223 过期）。
    pg_summary = json.loads(
        (ROOT / "data" / "game" / "official" / "player_gaps.json").read_text(encoding="utf-8")
    ).get("summary", {})
    lines = [
        "# 覆盖率审计（每只精灵的特性与技能 × 引擎实现状态）", "",
        "> 口径：全部官方形态（含 boss/NPC/测试/剧情），**不是玩家口径**；",
        f"> 玩家可获得的 {pg_summary.get('pets', '?')} 精灵/"
        f"{pg_summary.get('skills', '?')} 技能/"
        f"{pg_summary.get('features', '?')} 特性以 `player_gaps.json` 为准。", "",
        f"- 精灵形态：{total}",
        f"- 判定：full={verdicts.get('full', 0)} partial={verdicts.get('partial', 0)} "
        f"unknown={verdicts.get('unknown', 0)}",
        f"- 特性状态分布：{dict(feat_status_count)}",
        "", "## 特性状态口径", "",
        "- active_*：已在引擎生效（入场容器/技能后触发/回合末/即时效果/被动标记）",
        "- gated_condition：条件码语义未解码，payload 不施加（如安眠 condition_code=3）",
        "- gated_branch：多分支条件容器，分支选择待解码（如张弛有度）",
        "- unknown：仅含未解码引用（如标记 effect 1004117/常驻监听 26）",
        "- none：无特性（野生/NPC 形态）",
        "", "## 技能缺口（damage_rule 插件未覆盖）", "",
        f"已实现规则：{sorted(IMPLEMENTED_RULES)}；未覆盖按受影响精灵数排序：",
    ]
    for rule, pets in sorted(rule_impact.items(), key=lambda x: -len(x[1])):
        names = sorted({audit[p]["name"] for p in sorted(pets)[:6]})
        lines.append(f"- {rule}：影响 {len(pets)} 只，样例 {names}")
    lines += ["", "## 条件门控特性（待条件码解码）", ""]
    for code, pets in sorted(gated_features.items(), key=lambda x: -len(x[1])):
        names = sorted({audit[p]["name"] for p in sorted(pets)[:8]})
        lines.append(f"- condition_code={code}：{len(pets)} 只，样例 {names}")
    lines += ["", "## full 判定的精灵（抽样 20）", ""]
    lines += [f"- {audit[k]['name']}（{k}）" for k in full_pets[:20]]
    (ROOT / "docs" / "覆盖率审计.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"审计完成: {total} 形态 {dict(verdicts)} → {out} + docs/覆盖率审计.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
