"""伤害模拟器：与引擎 DamageModel 同源的行为回归。"""

from __future__ import annotations

import pytest

from roco_arena import dex, simulator

BASE = {
    "attacker": {"pet_id": "3001", "level": 60, "nature": "固执", "feature_id": "200076"},
    "defender": {"pet_id": "3002", "level": 60},
    "move_id": "7020360",
    "environment": {},
    "options": {"random": False},
}
WATER = "7050380"   # 激流（水系攻击技，玩家池）


def test_meta_counts():
    m = simulator.meta()
    assert len(m["pets"]) == 629
    assert len(m["moves"]) == 608
    assert len(m["features"]) == 251
    assert len(m["natures"]) == 30
    assert len(m["weathers"]) == 5
    assert len(m["environments"]) == 273


def test_basic_damage_matches_panel():
    r = simulator.simulate(BASE)
    assert r["is_attack"] is True
    assert r["damage"] > 0
    assert r["min"] == r["max"] == r["damage"]      # 默认确定性
    assert r["remaining"] == r["defender"]["hp"] - r["total"]
    assert 0 <= r["hp_percent"] <= 100
    assert r["move"]["name"] == "抓挠"


def test_rain_boosts_water_move():
    clear = simulator.simulate({**BASE, "move_id": WATER})
    rain = simulator.simulate({**BASE, "move_id": WATER,
                               "environment": {"weather": "rain"}})
    assert clear["weather_mult"] == 1.0
    assert rain["weather_mult"] == 1.75
    assert rain["damage"] > clear["damage"]


def test_attack_stage_is_linear():
    base = simulator.simulate(BASE)
    up = simulator.simulate({**BASE, "attacker": {
        **BASE["attacker"], "stages": {"atk": 100}}})
    down = simulator.simulate({**BASE, "attacker": {
        **BASE["attacker"], "stages": {"atk": -50}}})
    assert up["damage"] == pytest.approx(base["damage"] * 2, abs=2)
    assert down["damage"] == pytest.approx(base["damage"] * 0.5, abs=2)


def test_random_rolls_form_a_range():
    r = simulator.simulate({**BASE, "options": {"random": True}})
    assert r["min"] <= r["damage"] <= r["max"]
    assert r["min"] < r["max"]
    assert r["total_min"] == r["min"] and r["total_max"] == r["max"]


def test_hits_multiply_linearly():
    one = simulator.simulate(BASE)
    three = simulator.simulate({**BASE, "options": {"hits": 3}})
    assert three["total"] == one["damage"] * 3


def test_feature_override_changes_damage_when_feature_affects_it():
    """换特性走 feature_override；200076 氧循环不在伤害公式内，换成无特性应不变。"""
    with_feature = simulator.simulate(BASE)
    without = simulator.simulate({**BASE, "attacker": {
        **BASE["attacker"], "feature_id": "200149"}})
    assert with_feature["damage"] > 0 and without["damage"] > 0
    # 两个特性都不改抓挠的伤害公式 → 数值相同（证明覆盖路径与默认路径一致）
    assert with_feature["damage"] == without["damage"]


def test_status_move_returns_zero():
    r = simulator.simulate({**BASE, "move_id": "7020640"})   # 休息回复
    assert r["is_attack"] is False and r["total"] == 0


@pytest.mark.parametrize("patch", [
    {"attacker": {"pet_id": "no-such-pet"}},
    {"move_id": "no-such-move"},
    {"attacker": {"pet_id": "3001", "feature_id": "no-such-feature"}},
    {"environment": {"weather": "no-such-weather"}},
])
def test_unknown_ids_raise(patch):
    with pytest.raises(ValueError):
        simulator.simulate({**BASE, **patch})


def test_api_endpoints(client):
    meta = client.get("/api/damage/meta")
    assert meta.status_code == 200
    assert len(meta.json()["pets"]) == 629

    r = client.post("/api/damage/simulate", json=BASE)
    assert r.status_code == 200, r.text
    assert r.json()["damage"] > 0

    bad = client.post("/api/damage/simulate", json={**BASE, "move_id": "nope"})
    assert bad.status_code == 400
