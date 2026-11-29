"""土办法扫描：找出引擎里「硬编码了官方常量值」的位置，供人工确认/接线。

原理：把官方配置表（ATTR_GLOBAL_CONFIG / BATTLE_GLOBAL_CONFIG / stat_constants）
的数值做成索引，然后 AST 扫引擎源码里的数字字面量；同一行没有配置引用痕迹
（self.rules / ac.get / attr_constants / cfg / data.xxx）且数值命中官方常量的，
判为「疑似硬编码官方常量」。

输出：data/game/official/hardcoded_scan.json + 控制台摘要

用法：
    python data_import/audit_hardcoded.py
"""

from __future__ import annotations

import ast
import json
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CV = ROOT / "data" / "raw" / "current_version"
ENGINE = ROOT / "src" / "roco_arena" / "engine"
OUT = ROOT / "data" / "game" / "official" / "hardcoded_scan.json"

CONFIG_HINTS = ("ac.get", "attr_constants", "self.rules", "rules.get", "cfg", "data.",
                "global_config", "battle_conf", "profile", "stat_model")
# 结构性子（索引/长度/进制），不算常量
STRUCTURAL = {0, 1, 3}

# 只追踪「引擎会用到」的关键官方常量（值 → 官方键），避免 BATTLE_GLOBAL 里几千个杂项数值把报告淹没
CURATED = {
    41: "ATTR_GLOBAL_CONFIG:phy_dam_param / spe_dam_param",
    45: "ATTR_GLOBAL_CONFIG:phy_dam_level_mag / spe_dam_level_mag",
    10: "ATTR_GLOBAL_CONFIG:*_level_add / BATTLE_GLOBAL:character_max_energy",
    50: "BATTLE_CONF:max_round(50)",
    10000: "ATTR_GLOBAL_CONFIG:restraint_percent / 万分比基数",
    20000: "ATTR_GLOBAL_CONFIG:double_restraint / PETBASE:critical_dam",
    7500: "ATTR_GLOBAL_CONFIG:double_restrained",
    5000: "ATTR_GLOBAL_CONFIG:restrained",
    9900: "ATTR_GLOBAL_CONFIG:triple_restrained",
    30000: "ATTR_GLOBAL_CONFIG:triple_restraint",
    3000: "BATTLE_GLOBAL:random_value=[3000,3000]",
    3: "BATTLE_GLOBAL:battle_Random_speed=[3,2] 权重",
}


def load(name: str) -> dict:
    payload = json.loads((CV / f"{name}.json").read_text(encoding="utf-8"))
    rows = payload.get("RocoDataRows", payload)
    if isinstance(rows, list):
        return {str(r.get("id")): r for r in rows}
    return {str(k): v for k, v in rows.items()}


def official_values() -> dict[int | float, list[str]]:
    return {v: [tag] for v, tag in CURATED.items()}


def main() -> int:
    idx = official_values()
    hits: dict[str, list[dict]] = defaultdict(list)
    for path in sorted(ENGINE.glob("*.py")):
        lines = path.read_text(encoding="utf-8").splitlines()
        tree = ast.parse("\n".join(lines))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Constant):
                continue
            val = node.value
            if not isinstance(val, (int, float)) or isinstance(val, bool):
                continue
            if val in STRUCTURAL:
                continue
            key = str(val)
            if key not in {str(k) for k in idx}:
                continue
            line = lines[node.lineno - 1].strip()
            if any(h in line for h in CONFIG_HINTS):
                continue
            # 参数下标 / 字典键 / 规则号不是常量
            if re.search(r"(params|grp|groups|groups\[)\s*\[\s*\d+\s*\]|\b\d+:\s*_|\[\s*\d+\s*\]", line):
                continue
            # order/etype 官方枚举比较是规则号（order 41 = 战斗内进化），
            # 不是把 dam_param 之类数值常数写死。
            if re.search(r"\b(order|etype|effect_order|buffbase_order)\s*[=!]=\s*\d+", line):
                continue
            hits[key].append({
                "file": path.name, "line": node.lineno, "code": line[:120],
                "official": idx[val][:3],
            })

    report = {
        "schema_version": 1,
        "note": "疑似硬编码官方常量（同一行无配置引用痕迹）；人工确认后再改代码或写入土办法对照",
        "values": {
            v: {"official": rows[0]["official"], "hits": rows}
            for v, rows in sorted(hits.items(), key=lambda kv: -len(kv[1]))
        },
    }
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"疑似硬编码值 {len(report['values'])} 个，命中 {sum(len(v['hits']) for v in report['values'].values())} 处")
    for v, row in list(report["values"].items())[:10]:
        print(f"  {v}: {len(row['hits'])} 处，官方={row['official'][:2]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
