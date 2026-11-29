"""对手面板：协议真值优先，缺项用官方公式确定性补齐。

协议（观战 Enter / perform / finish）只下发对手的 HP、速度、防御；
攻击 / 特攻 / 特防不下发。这里不做统计拟合、不取平均值：

* HP / 速度 / 防御：直接用协议真值（已含性格/天赋/努力）；
* 攻击 / 特攻 / 特防：``panel_from_petbase`` 官方公式，talent=0（官方个体
  下限），effort 用 PVP 固定值，最后乘协议 nature 的 PVP +20%；
* 输出 ``panel_source`` 标记每一项是 ``protocol`` 还是 ``formula``。

talent=0 是确定性的下限，不是平均值。等以后找到对手 talent 字段再替换。
"""

from __future__ import annotations

from ..engine.panel import panel_from_petbase, rhd
from .stats import nature_by_name, resolve_nature_name

PVP_EFFORT = {
    "hp": 100,
    "attack": 50,
    "defense": 50,
    "special_attack": 50,
    "special_defense": 50,
    "speed": 50,
}

FORMULA_STATS = ("attack", "special_attack", "special_defense")

# NRC 性格方向键 → 引擎六维键（atk/spatk/... vs attack/special_attack/...）
NATURE_STAT_KEY = {
    "hp": "hp",
    "atk": "attack",
    "def": "defense",
    "spatk": "special_attack",
    "spdef": "special_defense",
    "speed": "speed",
}


def opponent_panel(row: dict, level: int, nature: int | str | None,
                   *, max_hp: int | None = None,
                   speed: int | None = None,
                   defense: int | None = None) -> tuple[dict[str, int], dict[str, str]]:
    """PETBASE 行 + 协议真值 → (六维面板, 每项来源)。

    ``row`` 为 ``EngineData.petbase`` 的一行；``nature`` 是协议数字 id。
    """
    panel = panel_from_petbase(row, int(level or 60), talent={},
                               effort=PVP_EFFORT)
    source = {k: "formula" for k in panel}
    for key, value in (("hp", max_hp), ("speed", speed), ("defense", defense)):
        if value:
            panel[key] = int(value)
            source[key] = "protocol"

    nd = nature_by_name(resolve_nature_name(nature) or "")
    if nd is not None:
        # 正向 +20%、负向 -10%（NATURE_CONF：positive 1000+200*star，negative 1000）。
        # 协议真值（HP/速度/防御）已含性格，不能二次乘算。
        for key, mult in ((nd.up, 1.2), (nd.down, 0.9)):
            stat = NATURE_STAT_KEY.get(key, key)
            if stat in FORMULA_STATS and source.get(stat) != "protocol":
                panel[stat] = rhd(panel[stat] * mult)

    return panel, source
