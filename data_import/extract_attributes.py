"""从 ATTRIBUTE_CONF 抽取属性码表 → data/game/official/attribute_codes.yaml

关键结论（用法反推验证 9/9）：
- ATTRIBUTE_CONF 的 name 列与 icon 列错位，icon 列才是权威属性名。
  验证样本：物攻等级提升 buff param[0]=29 → icon(29)=物理攻击力加成 ✓；
  物攻/魔攻/物防/魔防 等级降低 param[0]=33/34/35/36 → icon 同列 ✓；速度提升 param[0]=6 → icon(6)=速度 ✓。
- 等级换算（E0，7 个技能样例全对）：效果强度 = buff_group_level × buffbase_param[2] / 10000（万分比/级）。
  样例：怒火 物攻 12级×1000=120%✓；骑士领域 魔防 15×1000=150%✓；石肤术 16×1000=160%✓。
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "data" / "raw" / "aoe" / "BinData" / "ATTRIBUTE_CONF.json"
DST = ROOT / "data" / "game" / "official" / "attribute_codes.yaml"

# 等级 buff 家族实际使用的属性码 → 引擎 stat 键与方向（由官方 icon 名"加成/削弱"定符号）
STAT_ATTRS = {
    6:  {"zh": "速度", "stat": "speed", "sign": 1},
    29: {"zh": "物理攻击力加成", "stat": "atk", "sign": 1},
    30: {"zh": "魔法攻击力加成", "stat": "spatk", "sign": 1},
    31: {"zh": "物理防御力加成", "stat": "defense", "sign": 1},
    32: {"zh": "魔法防御力加成", "stat": "spdef", "sign": 1},
    33: {"zh": "物理攻击力削弱", "stat": "atk", "sign": -1},
    34: {"zh": "魔法攻击力削弱", "stat": "spatk", "sign": -1},
    35: {"zh": "物理防御力削弱", "stat": "defense", "sign": -1},
    36: {"zh": "魔法防御力削弱", "stat": "spdef", "sign": -1},
}


def main() -> None:
    rows = json.loads(SRC.read_text(encoding="utf-8"))["RocoDataRows"]
    lines = [
        "# 官方属性码表（ATTRIBUTE_CONF，E0）",
        "#",
        "# 重要：该表 name 列与 icon 列错位，以 icon 列为权威属性名。",
        "# 验证：等级 buff 家族 param[0] 用法反推 9/9 命中（29=物理攻击力加成、33=物理攻击力削弱、6=速度等）。",
        "# 等级换算（E0）：强度 = buff_group_level × buffbase_param[2] / 10000（万分比/级）。",
        "schema_version: 1",
        "evidence: E0",
        "stat_attrs:  # 等级 buff 家族使用的属性码 → 引擎属性与方向",
    ]
    for code, m in sorted(STAT_ATTRS.items()):
        lines.append(f'  "{code}": {{zh: "{m["zh"]}", stat: {m["stat"]}, sign: {m["sign"]}}}')
    lines.append("attributes:  # 全量属性码（zh = icon 列权威名）")
    for k in sorted(rows, key=int):
        zh = (rows[k].get("attribute_icon") or "").strip()
        name_raw = (rows[k].get("attribute_name") or "").strip()
        lines.append(f'  "{k}": {{zh: "{zh}", name_raw: "{name_raw}"}}')
    DST.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"attribute_codes.yaml: {len(rows)} 行 → {DST}")


if __name__ == "__main__":
    main()
