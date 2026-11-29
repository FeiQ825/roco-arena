"""对手面板：协议真值优先，公式只补缺项，不取平均。"""

from __future__ import annotations

import pytest

from roco_arena.core.opponent_panel import PVP_EFFORT, opponent_panel
from roco_arena.engine import EngineData
from roco_arena.engine.panel import panel_from_petbase, rhd


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def test_protocol_values_override_formula(data):
    row = data.petbase["3013"]
    panel, src = opponent_panel(row, 60, 29, max_hp=514, speed=134, defense=201)
    assert panel["hp"] == 514
    assert panel["speed"] == 134
    assert panel["defense"] == 201
    for key in ("hp", "speed", "defense"):
        assert src[key] == "protocol"
    for key in ("attack", "special_attack", "special_defense"):
        assert src[key] == "formula"


def test_formula_is_deterministic_not_average(data):
    row = data.petbase["3013"]
    panel, _ = opponent_panel(row, 60, None)
    expect = panel_from_petbase(row, 60, talent={}, effort=PVP_EFFORT)
    assert panel == expect


def test_nature_only_applies_to_formula_stats(data):
    row = data.petbase["3013"]
    base, _ = opponent_panel(row, 60, None)

    # 27 号（忧郁）：官方方向 hp+/def−，都不在公式三项 → 公式值不变
    p27, _ = opponent_panel(row, 60, 27, max_hp=514, speed=134, defense=201)
    assert p27["hp"] == 514
    assert p27["speed"] == 134
    assert p27["defense"] == 201
    for key in ("attack", "special_attack", "special_defense"):
        assert p27[key] == base[key]

    # 11 号（聪明）：spatk+ / atk− → 特攻 ×1.2、物攻 ×0.9；真值三项不再乘
    p11, _ = opponent_panel(row, 60, 11, max_hp=514, speed=134, defense=201)
    assert p11["special_attack"] == rhd(base["special_attack"] * 1.2)
    assert p11["attack"] == rhd(base["attack"] * 0.9)
    assert p11["special_defense"] == base["special_defense"]
    assert p11["speed"] == 134
