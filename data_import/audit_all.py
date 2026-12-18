"""一条命令跑全部审计/生成器（自动化流水线）。

    python data_import/audit_all.py                 # 全量重新生成（写盘）
    python data_import/audit_all.py --check         # CI：产物与当前表不一致 → 非 0
    python data_import/audit_all.py --fast          # 跳过两个重审计（约 16s → 2s）
    python data_import/audit_all.py --with-tests    # 末尾跑 pytest
    python data_import/audit_all.py --families      # 追加族解码工具链（草案，实验性）

依赖顺序固定：desc 抽取 → 族一致性 → 缺口/孤儿 → 台账 → 覆盖率/施放 → 状态快照。
--check 原理：跑前记录所有产物的 sha256，跑后比对；有任何变化 = 产物过期（忘记重跑/手改）。
"""

from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OFFICIAL = ROOT / "data" / "game" / "official"


@dataclass(frozen=True)
class Step:
    name: str
    script: str
    artifacts: tuple[Path, ...]
    fast: bool = True


def _p(rel: str) -> Path:
    return ROOT / rel


STEPS: list[Step] = [
    Step("核心官方表规范化", "data_import/import_current_core.py",
         (OFFICIAL / "skills.json",
          OFFICIAL / "features.json",
          OFFICIAL / "effects.json",
          OFFICIAL / "buffs.json",
          OFFICIAL / "buff_bases.json",
          OFFICIAL / "skill_meta.json",
          OFFICIAL / "battle_modes.json",
          OFFICIAL / "pvp_random_pets.json",
          OFFICIAL / "pvp_skill_bans.json")),
    Step("精灵技能池/血脉", "data_import/import_pet_skill_pools.py",
         (OFFICIAL / "pet_skill_pools.json",)),
    Step("desc→表（传动/巧变）", "data_import/extract_desc_tables.py",
         (OFFICIAL / "gearshift.yaml", OFFICIAL / "qiaobian.yaml")),
    Step("玩家魔法/随机技能", "data_import/import_player_magic.py",
         (OFFICIAL / "player_magics.json", OFFICIAL / "pvp_random_skills.json")),
    Step("硬编码扫描", "data_import/audit_hardcoded.py",
         (OFFICIAL / "hardcoded_scan.json",)),
    Step("Buff 族一致性", "data_import/audit_schema_conformance.py",
         (_p("data/schema_conformance.json"),)),
    Step("孤儿引用图", "data_import/audit_orphans.py",
         (OFFICIAL / "orphan_report.json", _p("docs/孤儿数据报告.md"))),
    Step("effect 台账", "data_import/link_effect_kinds.py",
         (OFFICIAL / "effect_kinds.yaml",)),
    Step("形态覆盖", "data_import/audit_coverage.py",
         (_p("data/coverage_audit.json"), _p("docs/覆盖率审计.md"))),
    Step("特性语义核对", "data_import/audit_feature_semantics.py",
         (OFFICIAL / "feature_semantics.json", _p("docs/特性语义核对.md"))),
    Step("全表覆盖（重）", "data_import/audit_full_coverage.py",
         (_p("data/full_coverage.json"),), fast=False),
    # 玩家口径依赖 full_coverage 的 per_skill.unresolved，必须排在全表覆盖之后
    Step("玩家口径缺口", "data_import/audit_player_gaps.py",
         (OFFICIAL / "player_gaps.json", _p("docs/机制缺口明细.md"))),
    Step("施放审计（重）", "data_import/run_execution_audit.py",
         (_p("data/execution_audit.json"),), fast=False),
    Step("特性运行时冒烟（重）", "data_import/smoke_feature_runtime.py",
         (OFFICIAL / "feature_smoke.json",), fast=False),
    Step("状态快照", "data_import/generate_status_snapshot.py",
         (_p("docs/状态快照.md"),), fast=False),
]

FAMILY_STEPS: list[Step] = [
    Step("族参数位解码", "data_import/auto_decode_families.py",
         (_p("data/family_auto_decode.json"),)),
    Step("族参数类型", "data_import/auto_identify_param_types.py",
         (_p("data/family_param_types.json"),)),
    Step("族 schema 草案", "data_import/draft_family_schemas.py",
         (OFFICIAL / "draft_family_schemas.yaml",)),
]


def digest(path: Path) -> str:
    if not path.exists():
        return "-"
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_step(step: Step) -> bool:
    t0 = time.time()
    proc = subprocess.run([sys.executable, step.script], cwd=ROOT,
                          capture_output=True, text=True)
    cost = time.time() - t0
    ok = proc.returncode == 0
    mark = "✔" if ok else "✘"
    print(f"  {mark} {step.name:<22} {cost:5.1f}s  ({Path(step.script).name})")
    if not ok:
        print(proc.stdout[-800:])
        print(proc.stderr[-1200:])
    return ok


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="产物必须与当前表一致")
    ap.add_argument("--fast", action="store_true", help="跳过全表覆盖/施放审计/状态快照")
    ap.add_argument("--with-tests", action="store_true", help="末尾跑 pytest")
    ap.add_argument("--families", action="store_true", help="追加族解码工具链（实验）")
    args = ap.parse_args()

    steps = [s for s in STEPS if (s.fast or not args.fast)]
    if args.families:
        steps = FAMILY_STEPS + steps

    artifacts = [a for s in steps for a in s.artifacts]
    before = {a: digest(a) for a in artifacts}

    print(f"流水线：{len(steps)} 步" + ("（fast）" if args.fast else "") + "\n")
    failed = [s.name for s in steps if not run_step(s)]

    changed = [a for a in artifacts if digest(a) != before[a]]
    stale = [a for a in changed if a.exists()]

    if failed:
        print(f"\nFAIL: {len(failed)} 步执行失败: {', '.join(failed)}")
        return 1

    if args.check:
        if stale:
            print("\nFAIL: 以下产物与当前表不同步（已重新生成，请提交）:")
            for a in stale:
                print(f"  - {a.relative_to(ROOT)}")
            return 2
        print(f"\nOK: {len(artifacts)} 个产物全部同步")
    else:
        print(f"\nOK: 已生成/刷新 {len(artifacts)} 个产物")
        if stale:
            print("（有变化的产物：" + ", ".join(a.name for a in stale) + "）")

    if args.with_tests:
        print("\n== pytest ==")
        proc = subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=ROOT)
        if proc.returncode != 0:
            return proc.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
