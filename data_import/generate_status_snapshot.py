"""状态快照：把所有审计产物汇总成一份人读文档（自动生成，勿手改）。

输入（由 audit_all.py 先跑）：
    data/game/official/player_gaps.json     玩家口径技能/特性缺口
    data/full_coverage.json                 全表技能/特性 marks
    data/execution_audit.json               全量施放审计
    data/schema_conformance.json            Buff 族 schema 一致性
    data/game/official/orphan_report.json   引用图孤儿
    data/game/official/hardcoded_scan.json  土办法扫描

输出：docs/状态快照.md
"""

from __future__ import annotations

import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "状态快照.md"


def load(path: Path) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    gaps = load(ROOT / "data/game/official/player_gaps.json")
    full = load(ROOT / "data/full_coverage.json")
    execa = load(ROOT / "data/execution_audit.json")
    conf = load(ROOT / "data/schema_conformance.json")
    orphan = load(ROOT / "data/game/official/orphan_report.json")
    hard = load(ROOT / "data/game/official/hardcoded_scan.json")
    schemas = (yaml.safe_load((ROOT / "data/game/official/buff_family_schemas.yaml")
                              .read_text(encoding="utf-8")) or {}).get("families") or {}

    gs = gaps.get("summary") or {}
    fs = full.get("summary") or full
    es = (execa.get("summary") or {})
    lines = [
        "# 状态快照（自动生成）",
        "",
        "> 生成：`python data_import/audit_all.py`。**勿手改**。口径与明细见各专项文档。",
        "",
        "## 玩家口径覆盖",
        "",
        "| 层 | 完整 | 总量 | 完整率 | 缺口 |",
        "|---|---|---|---|---|",
    ]
    if gs:
        lines.append(f"| 技能 | {gs.get('skills_complete')} | {gs.get('skills')} | "
                     f"{gs.get('skill_rate', 0):.1%} | {gs.get('skill_gaps')} |")
        lines.append(f"| 特性 | {gs.get('features_complete')} | {gs.get('features')} | "
                     f"{gs.get('feature_rate', 0):.1%} | {gs.get('feature_gaps')} |")
    lines += ["", "## 全表引擎覆盖", "",
              "> `ok` 只代表引擎跑该技能时没有未解析事件，**不证明语义与 desc 一致**；",
              "> 语义回归见 `tests/test_damage_rule_semantics.py`（伤害插件族逐条对照 desc）。", ""]
    marks = (fs.get("skill_marks") or {}) if isinstance(fs, dict) else {}
    fmarks = (fs.get("feature_marks") or {}) if isinstance(fs, dict) else {}
    if marks:
        lines.append(f"- 技能：ok {marks.get('ok')} / partial {marks.get('partial')}（共 {fs.get('skills')}）")
    if fmarks:
        lines.append(f"- 特性：ok {fmarks.get('ok')} / partial {fmarks.get('partial', 0)}（共 {fs.get('features')}）")
    pmarks = (fs.get("player_skill_marks") or {}) if isinstance(fs, dict) else {}
    if pmarks:
        lines.append(f"- 玩家技能子集：ok {pmarks.get('ok')} / partial {pmarks.get('partial', 0)}"
                     f"（共 {fs.get('player_skills')}）")
    if es:
        verdicts = es.get("verdicts") or {}
        lines.append(f"- 施放审计：run_ok {verdicts.get('run_ok')} / partial {verdicts.get('run_partial')}"
                     f" / error {es.get('error_count')}")

    lines += ["", "## Buff 族", "",
              f"- 已声明族：**{len(schemas)}**（`buff_family_schemas.yaml`）",
              f"- 已声明行：{conf.get('declared_rows', '-')} / {conf.get('total_rows', '-')}"
              f"（{100.0 * (conf.get('declared_rows') or 0) / max(1, conf.get('total_rows') or 1):.1f}%）",
              f"- arity 不符：{len(conf.get('arity_mismatch') or [])} 行"]

    os_ = orphan.get("summary") or {}
    if os_:
        lines += ["", "## 引用图 / 孤儿数据", "",
                  f"- is_special 代码：{os_.get('codes')}（dead {os_.get('codes_dead_payload')}）",
                  f"- 表内零引用：effect {os_.get('effect_unreferenced')} / "
                  f"buff {os_.get('buff_unreferenced')} / extra {os_.get('base_unreferenced')}"]

    if hard.get("values"):
        hits = sum(len(v.get("hits") or []) for v in hard["values"].values())
        lines += ["", "## 土办法扫描", "",
                  f"- 疑似硬编码官方常量：{len(hard['values'])} 个值 / {hits} 处（明细见 `data/game/official/hardcoded_scan.json`）"]

    ranking = gaps.get("family_ranking") or []
    lines += ["", "## 缺口族 Top 10", ""]
    if ranking:
        lines += ["| 层 | order | 名称 | 受影响 |", "|---|---|---|---|"]
        for row in ranking[:10]:
            lines.append(f"| {row['layer']} | {row['order']} | {row['name'] or '-'} | {row['affected']} |")
    else:
        lines.append("无缺口族（仅剩显式 partial 的已知限制族，见缺口明细）。")

    lines += ["", "## 门禁", "",
              "```bash",
              "python data_import/audit_all.py --check          # 全部产物同步校验",
              "python data_import/audit_all.py --with-tests    # 再加 pytest",
              "```"]
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("状态快照已生成 → docs/状态快照.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
