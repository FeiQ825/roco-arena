"""order40 天气条件与 order1 平加属性回归（E0 desc）。

- 流沙统治者 200298：沙暴时速度+50（平加点，不是 0.5%）
- 冰雪魂魄 200311：暴风雪时冰系技能威力+100%
- 滴眼液 200144：雨天水系攻击吸血100%
- order1 平加属性：物攻+30 / 速度+10 与百分比 buff（10%）分离
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from roco_arena.engine import (
    BattleEngine, BattleState, CombatantState, EngineData, FieldState,
    MoveSlot, SideState, StatBlock,
)
from roco_arena.engine.effects import EffectContext, EffectResolver
from roco_arena.engine.state import Action


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _pet(data, uid, ability="none", move="7020360"):
    return CombatantState(
        instance_id=uid, species_id="3001", name=uid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=1000, atk=100, defense=100,
                             spatk=100, spdef=100, speed=100),
        hp=1000, max_hp=1000, energy=10, max_energy=10,
        move_slots=[MoveSlot(data.moves[move], 0)],
    )


def _battle(data, a, b, weather=None):
    st = BattleState(battle_id="o40w", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "攻", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "守", [b], 0, 4)
    st.field = FieldState(weather=weather, weather_turns=5 if weather else 0)
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_flat_order1_attrs_are_points_not_percent(data):
    p = _pet(data, "p")
    ctx = EffectContext(
        user=p, target=p, move=data.moves["7020360"], slot=None,
        field=FieldState(), data=data, rng=None, log=lambda e: None,
    )
    res = EffectResolver()
    res.resolve(ctx, [{"effect_id": "28810008"}], moment=None)  # 物攻+30
    assert p.atk_stat() == pytest.approx(130.0)
    res.resolve(ctx, [{"effect_id": "20010010"}], moment=None)  # 物攻+10%
    assert p.atk_stat() == pytest.approx(140.0)   # 100 * 1.1 + 30


def test_sandstorm_ruler_flat_speed_50_and_cleanup(data):
    a = _pet(data, "a", "200298")
    b = _pet(data, "b")
    st, eng = _battle(data, a, b, "sandstorm")
    eng.step(Action("gather"), Action("gather"))
    assert a.effective_speed() == pytest.approx(150.0)
    assert [e for e in st.events if e["kind"] == "order40_weather_applied"]

    st.field.weather = None
    eng._apply_weather_buffs()
    assert a.effective_speed() == pytest.approx(100.0)
    assert [e for e in st.events if e["kind"] == "order40_weather_removed"]


def test_snowstorm_soul_ice_power_100(data):
    a = _pet(data, "a", "200311", "7090100")   # 风吹雪 15? 实际 30
    b = _pet(data, "b")
    st, eng = _battle(data, a, b, "snowstorm")
    eng.step(Action("move", move_slot=0), Action("gather"))
    dmg = [e for e in st.events if e["kind"] == "damage_dealt"][0]
    base = float(a.move_slots[0].move.base_power())
    assert dmg["power"] == pytest.approx(base * 2.0)


def test_rain_eye_drops_water_lifesteal(data):
    a = _pet(data, "a", "200144", "7050380")   # 激流（水）
    b = _pet(data, "b")
    st, eng = _battle(data, a, b, "rain")
    a.hp = 500
    eng.step(Action("move", move_slot=0), Action("gather"))
    dmg = [e for e in st.events if e["kind"] == "damage_dealt"][0]
    heal = [e for e in st.events if e["kind"] == "heal"
            and e.get("effect_id") == "1011001"]
    assert heal and heal[0]["amount"] == dmg["amount"]
    assert heal[0]["fraction"] == pytest.approx(1.0)
