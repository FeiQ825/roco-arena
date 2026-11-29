"""面板公式（官方常量反推，E2 → 协议 36/36 精确）。

来源：ATTR_GLOBAL_CONFIG 常量 + 25 回合真实 PVP 协议面板样本（36 个六维值）反推。

公式（level=60 样本全量拟合，含 round-half-down 取整）：
  HP    = rhd( (race×200 + talent×100) × (level+25)/10000 + effort_add×0.7 )
  其他  = rhd( (race×100 + talent×50) × (level+50)/10000 + effort_add×0.2 )

常量对照（ATTR_GLOBAL_CONFIG）：
  hp_max_race_constant=200 / hp_max_talent_constant=100 / hp_max_race_add_level=25
  phy_attack_race_constant=100 / phy_attack_talent_constant=50 / phy_attack_race_add_level=50
  （六维共用同一组 100/50/50，HP 用 200/100/25）

effort 系数 0.7 / 0.2 由 60 级样本反推（effort_add=100 → HP+70；=50 → 其他+10）；
不同等级下的 effort 权重无样本，标 E2 待跨等级验证。
"""

from __future__ import annotations

import math

# 官方常量（ATTR_GLOBAL_CONFIG，E0）
HP_RACE_C, HP_TALENT_C, HP_LV_ADD = 200, 100, 25
ST_RACE_C, ST_TALENT_C, ST_LV_ADD = 100, 50, 50
# effort 权重（协议反推，E2）
HP_EFFORT_W = 0.7
ST_EFFORT_W = 0.2

STAT_KEYS = ("hp", "attack", "defense", "special_attack",
             "special_defense", "speed")


def rhd(x: float) -> int:
    """round-half-down：x.5 向零取整（协议样本 pet404 speed 125.5→125 需此口径）。"""
    return math.floor(x + 0.5 - 1e-9)


def stat_value(race: int, talent: int, level: int, effort_add: int,
               stat: str) -> int:
    """单维面板值。stat ∈ STAT_KEYS（hp 走 HP 常量组，其余走 100/50/50）。"""
    if stat == "hp":
        raw = (race * HP_RACE_C + talent * HP_TALENT_C) * (level + HP_LV_ADD) / 10000.0
        raw += effort_add * HP_EFFORT_W
    else:
        raw = (race * ST_RACE_C + talent * ST_TALENT_C) * (level + ST_LV_ADD) / 10000.0
        raw += effort_add * ST_EFFORT_W
    return rhd(raw)


def panel_from_petbase(row: dict, level: int = 60,
                       talent: dict[str, int] | None = None,
                       effort: dict[str, int] | None = None) -> dict[str, int]:
    """PETBASE 种族值行 → 六维面板。

    row 字段：hp_max_race / phy_attack_race / phy_defence_race /
              spe_attack_race / spe_defence_race / speed_race
    talent/effort 缺省 0（标准对局口径；协议样本 talent 来自个体天赋）。
    """
    talent = talent or {}
    effort = effort or {}
    race_map = {
        "hp": "hp_max_race", "attack": "phy_attack_race",
        "defense": "phy_defence_race", "special_attack": "spe_attack_race",
        "special_defense": "spe_defence_race", "speed": "speed_race",
    }
    out: dict[str, int] = {}
    for stat, key in race_map.items():
        race = int(row.get(key) or 0)
        out[stat] = stat_value(race, int(talent.get(stat, 0)), level,
                               int(effort.get(stat, 0)), stat)
    return out
