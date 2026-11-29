"""天气系统：免疫、重置、霞光先手、天光系别随天气。"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine.effects import EffectContext, EffectResolver


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, elements, moves=("7020360",), speed=50):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60,
        elements=list(elements), ability_id=None,
        base_stats=StatBlock(hp=500, atk=100, defense=100, spatk=100,
                             spdef=100, speed=speed),
        hp=500, max_hp=500, energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def _battle(data, a, b):
    st = BattleState(battle_id="t", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def _resolve(data, st, user, target, skill_id, moment=11):
    mv = data.moves[skill_id]
    slot = next((s for s in user.move_slots if s.move.skill_id == skill_id),
                user.move_slots[0])
    ctx = EffectContext(
        user=user, target=target, move=mv, slot=slot, field=st.field,
        data=data, rng=None, log=lambda e: st.events.append(e),
        state=st, user_side="player",
    )
    EffectResolver().resolve(ctx, mv.effects, moment=moment)
    return ctx


def test_snowstorm_immune_ice(data):
    """暴风雪：冰系免疫冻结，其他系每回合末 2 层。"""
    ice = _mk(data, "ice", ["冰"])
    fire = _mk(data, "fire", ["火"])
    st, eng = _battle(data, ice, fire)
    st.field.weather = "snowstorm"
    st.field.weather_turns = 8
    eng._weather_end_turn()
    assert ice.statuses.get("freeze") is None
    assert fire.statuses.get("freeze") == 2


def test_thunder_immune_electric(data):
    """雷鸣：电系免疫引电，其他系每回合末 1 层。"""
    elec = _mk(data, "elec", ["电"])
    water = _mk(data, "water", ["水"])
    st, eng = _battle(data, elec, water)
    st.field.weather = "thunder"
    st.field.weather_turns = 8
    eng._weather_end_turn()
    assert elec.statuses.get("charge") is None
    assert water.statuses.get("charge") == 1


def test_weather_reset_1029001(data):
    """1029001 重置战场天气（旧代码放在 1028 分支内，永不命中）。"""
    a = _mk(data, "a", ["水"])
    b = _mk(data, "b", ["火"])
    st, _eng = _battle(data, a, b)
    st.field.weather = "rain"
    st.field.weather_turns = 8
    st.field.order_rule = "normal"
    _resolve(data, st, a, b, "7990050")
    assert st.field.weather is None
    assert st.field.weather_turns == 0
    assert any(e.get("kind") == "weather_reset" for e in st.events)


def test_aurora_dream_sets_slower_first_and_new_weather_clears_it(data):
    """霞光梦境：速度慢的先行动；被新天气覆盖时恢复 normal。"""
    a = _mk(data, "a", ["水"])
    b = _mk(data, "b", ["火"])
    st, _eng = _battle(data, a, b)
    _resolve(data, st, a, b, "7160430")
    assert st.field.weather == "aurora_dream"
    assert st.field.order_rule == "slower_first"

    _resolve(data, st, a, b, "7050250")
    assert st.field.weather == "rain"
    assert st.field.order_rule == "normal"


def test_tianguang_follows_rain(data):
    """天光：雨天变成水系。"""
    a = _mk(data, "a", ["光"], moves=("7060220",))
    b = _mk(data, "b", ["火"])
    st, _eng = _battle(data, a, b)
    st.field.weather = "rain"
    st.field.weather_turns = 8
    _resolve(data, st, a, b, "7060220", moment=24)
    assert a.move_slots[0].move.element == "水"
    assert any(e.get("kind") == "skill_element_rewritten"
               and e.get("skill") == "7060220" for e in st.events)


def test_tianguang_follows_sandstorm_and_snowstorm(data):
    """天光：沙暴→地，暴风雪→冰。"""
    a = _mk(data, "a", ["光"], moves=("7060220",))
    b = _mk(data, "b", ["火"])
    st, _eng = _battle(data, a, b)
    st.field.weather = "sandstorm"
    _resolve(data, st, a, b, "7060220", moment=24)
    assert a.move_slots[0].move.element == "地"

    a.move_slots[0].move = MoveSlot(data.moves["7060220"], 0).move
    st.field.weather = "snowstorm"
    _resolve(data, st, a, b, "7060220", moment=24)
    assert a.move_slots[0].move.element == "冰"


def test_tianguang_pre_damage_rewrite(data):
    """实战路径：伤害计算前按天气改写天光系别。"""
    a = _mk(data, "a", ["光"], moves=("7060220",))
    b = _mk(data, "b", ["火"])
    st, eng = _battle(data, a, b)
    for weather, element in (("rain", "水"), ("sandstorm", "地"),
                             ("snowstorm", "冰"), (None, "光")):
        st.field.weather = weather
        out = eng._weather_element_rewrite(data.moves["7060220"])
        assert out.element == element


def test_tianguang_stays_light_without_weather_and_on_thunder(data):
    """无天气保持光；雷鸣缺 element_code，保持光并记候选跳过。"""
    a = _mk(data, "a", ["光"], moves=("7060220",))
    b = _mk(data, "b", ["火"])
    st, _eng = _battle(data, a, b)
    _resolve(data, st, a, b, "7060220", moment=24)
    assert a.move_slots[0].move.element == "光"

    a.move_slots[0].move = MoveSlot(data.moves["7060220"], 0).move
    st.field.weather = "thunder"
    _resolve(data, st, a, b, "7060220", moment=24)
    assert a.move_slots[0].move.element == "光"
    assert any(e.get("kind") == "skill_element_candidate_skipped"
               for e in st.events)
