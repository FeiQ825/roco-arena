"""把 orphan_report.json 的引用图证据合并进 effect_kinds.yaml（自动，不手工逐条改）。

用法：
    python data_import/audit_orphans.py        # 1) 先产证据
    python data_import/link_effect_kinds.py    # 2) 再把证据写进台账

规则：
- 每个 is_special 代码都写入：reachable / live_rows / dead_rows / dead_type /
  consumer_families / root_skills / root_desc / intent_refs / resolution。
- 有根技能 desc 且命中 AUTO_KINDS 规则 → 写入 proposed_kind + evidence（中等置信）。
- 无任何引用 → resolution=dead_payload（证明当前版本不可达，不是"未解"）。
- 仅被不可达 base/buff 引用 → resolution=unreachable_chain。
- 已有人工 proposed_kind 不覆盖；只补证据字段。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
KINDS = ROOT / "data" / "game" / "official" / "effect_kinds.yaml"
REPORT = ROOT / "data" / "game" / "official" / "orphan_report.json"

# 有官方 desc 锚点、语义清晰的代码 → 提案（evidence 里带根技能与原文）
AUTO_KINDS: dict[int, dict] = {
    10: {"proposed_kind": "energy_overflow_convert", "confidence": "medium",
         "anchor": "养分回收（200004）：“溢出能量改为恢复10%生命。”"},
    63: {"proposed_kind": "on_enter_energy_counter", "confidence": "medium",
         "anchor": "地脉/结晶水/散热/慢热型/盗魂铃：“初始能量为0，入场前每…回复N能量。”"},
    65: {"proposed_kind": "revive_payload", "confidence": "medium",
         "anchor": "不朽（200230）：“力竭4回合后复活。”"},
    72: {"proposed_kind": "self_leave", "confidence": "medium",
         "anchor": "叛逆（7000061）：“叛逆地出走了。”"},
    85: {"proposed_kind": "skill_element_follow_weather", "confidence": "medium",
         "anchor": "天光（7060220）：“造成魔伤，本技能系别和天气系别相同。”"},
}

HEADER = """# EFFECT_CONF.is_special 代码台账（自动生成，勿手工逐条改）
#
# 生成链：python data_import/audit_orphans.py → python data_import/link_effect_kinds.py
# 数据源：aoe 快照 EFFECT_CONF.is_special（当前版本 EFFECT 已重构为 type/effect_param）
# 口径：is_special 是 aoe 旧字段；75 个代码里 live/dead 由「引用图可达性」判定：
#   live     = 能沿 skill_result / buff_base_ids / buffbase_param / pet_feature 追到可学技能或特性
#   dead     = 追不到任何根 → dead_payload（零引用）或 unreachable_chain（只被不可达链引用）
# dead ≠ 未解：它证明当前版本不可达，属遗留/占位/内部数据；intent_refs 记录它指向的已知 id。
#
"""


def render(report_path: Path) -> str:
    payload = yaml.safe_load(KINDS.read_text(encoding="utf-8"))
    report = json.loads(report_path.read_text(encoding="utf-8"))
    codes = payload["codes"]
    by_code = {int(k): v for k, v in report["codes"].items()}

    live = dead = 0
    for row in codes:
        code = int(row["is_special"])
        ev = by_code.get(code, {})
        roots = ev.get("root_descs") or {}
        root_skills = [f"{k.split('|')[0]}:{k.split('|')[1]}" for k in roots]
        root_desc = next(iter(roots.values()), None)
        row["reachable"] = bool(ev.get("live"))
        row["live_rows"] = ev.get("live", 0)
        row["dead_rows"] = ev.get("dead", 0)
        row["dead_type"] = ev.get("dead_type")
        row["consumer_families"] = ev.get("families") or []
        row["root_skills"] = root_skills
        row["root_desc"] = root_desc
        row["intent_refs"] = ev.get("intent_refs") or []
        if row["reachable"]:
            live += 1
            row["resolution"] = "live_semantics"
            gen_ev = (f"引用图根：{', '.join(root_skills[:3])}"
                      + (f"｜desc：{root_desc[:70]}" if root_desc else ""))
            if not row.get("proposed_kind") and code in AUTO_KINDS:
                auto = AUTO_KINDS[code]
                row["proposed_kind"] = auto["proposed_kind"]
                row["confidence"] = auto["confidence"]
                gen_ev = f"{auto['anchor']}｜{gen_ev}"
            old_ev = str(row.get("evidence") or "")
            if not old_ev or "孤儿" in old_ev or "unknown" in old_ev:
                row["evidence"] = gen_ev
            row["status"] = "resolved" if row.get("proposed_kind") else "needs_review"
        else:
            dead += 1
            # 死代码不应保留"提案"（会让人以为可用）：降级为 aoe 时代的遗留提案
            if row.get("proposed_kind"):
                row["legacy_proposed_kind"] = row.pop("proposed_kind")
                row["confidence"] = "legacy"
            row["resolution"] = ("unreachable_chain" if row.get("dead_type") == "unreachable_chain"
                                 else "dead_payload")
            untouched = [m for m in (ev.get("members") or []) if not m.get("referenced")]
            new_ev = (f"引用图 BFS 无根：{len(untouched)}/{ev.get('effect_count', 0)} 行零引用；"
                      + (f"指向 {', '.join(row['intent_refs'][:4])}" if row["intent_refs"] else "无任何 id 指向"))
            old_ev = str(row.get("evidence") or "")
            if old_ev and old_ev != new_ev:
                row["legacy_evidence"] = old_ev
            row["evidence"] = new_ev
            row["status"] = "resolved_dead"
        row.pop("proposed_kind_auto", None)

    payload["status"] = (
        f"75 代码：live {live}（含提案 {sum(1 for r in codes if r.get('proposed_kind'))}）+ "
        f"dead {dead}（dead_payload/unreachable_chain，已证明不可达）；"
        "字段由 audit_orphans.py + link_effect_kinds.py 自动生成")
    payload["generated_by"] = "data_import/link_effect_kinds.py"
    text = HEADER + yaml.safe_dump(payload, allow_unicode=True, sort_keys=False)
    print(f"live={live} dead={dead} kinds={sum(1 for r in codes if r.get('proposed_kind'))}")
    return text


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", default=str(REPORT))
    ap.add_argument("--check", action="store_true", help="校验台账与证据是否同步（CI 用）")
    args = ap.parse_args()
    text = render(Path(args.report))
    if args.check:
        current = KINDS.read_text(encoding="utf-8")
        if current != text:
            print("FAIL: effect_kinds.yaml 与证据不同步，请重跑 link_effect_kinds.py")
            return 2
        print("OK: effect_kinds.yaml 已同步")
        return 0
    KINDS.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
