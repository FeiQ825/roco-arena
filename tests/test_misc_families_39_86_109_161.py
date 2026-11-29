"""order 86 扫拖一体 / order 161 翻垃圾桶 / order 109 系统发育·戏耍 / order 39 得寸进尺。

官方 desc（E0）：
  200255 扫拖一体「回合结束时驱散敌方1层印记，且驱散后己方队伍获得1次随机奉献」
          → base 2086004 [20171540],[1016005],[5]；1016005 随机池 5 个奉献 buff
  200320 翻垃圾桶「入场时自己未携带的技能位置会变为敌方最近使用过的技能，且能耗-2」
          → base 2161001 [-2]
  200085 系统发育「获得能量或生命时，会把等量的能量或生命随机分配给场下精灵」
  200289 戏耍「自己无法回复生命，而是将回复生命变为敌方扣除等量生命」
  200213 得寸进尺「天气为雨天，或处于其他水系环境中时，获得双攻+100%」
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buffs as bm
from roco_arena.engine.state import Action

FILLER = "7020360"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, moves, ability=None, energy=10):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=600, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=600, max_hp=600, energy=energy,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def _battle(data, a, b, team_a=None):
    st = BattleState(battle_id="t", mode_id="1001")
    st.sides["player"] = SideState("player", "A", team_a or [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


# ---------------- order 86 ----------------

def test_sweep_dispels_mark_and_grants_gift(data):
    a = _mk(data, "a", [FILLER], ability="200255")
    b = _mk(data, "b", [FILLER])
    st, eng = _battle(data, a, b)
    # 给敌方挂 2 层风起印记（type_id=4）
    bm.apply_buff(b, data.buffs["20210040"], data.buff_bases["2021004"], stacks=2)
    eng._turn_end()
    mark = bm.get_buff(b, "20210040")
    assert mark is not None and mark.stacks == 1          # 驱散 1 层
    gifts = [x for x in a.active_buffs if x.source_uid is not None]
    assert any(e.get("kind") == "order86_gift" for e in st.events)
    pool = {"20172450", "20172460", "20172470", "20172480", "20172490"}
    assert any(x.buff_id in pool for x in a.active_buffs)


def test_sweep_no_mark_no_gift(data):
    a = _mk(data, "a", [FILLER], ability="200255")
    b = _mk(data, "b", [FILLER])
    st, eng = _battle(data, a, b)
    eng._turn_end()
    assert not any(e.get("kind") == "order86_gift" for e in st.events)


# ---------------- order 161 ----------------

def test_trash_dive_fills_empty_slots(data):
    """敌方先手使用技能后，我方入场：空槽被填成该技能且能耗-2。"""
    a = _mk(data, "a", [FILLER], ability="200320")
    b = _mk(data, "b", ["7040400"])     # 烈焰风暴 能耗 4
    st, eng = _battle(data, a, b)
    eng.step(Action("gather"), Action("move", move_slot=0))
    # 手动再入场触发 on_enter
    eng.features.on_enter("player")
    assert len(a.move_slots) == 2
    assert a.move_slots[-1].move.skill_id == "7040400"
    assert a.move_slots[-1].move.energy_cost == 2       # 4 - 2
    assert any(e.get("kind") == "order161_fill_slot" for e in st.events)


# ---------------- order 109 ----------------

def test_system_development_shares_energy(data):
    a = _mk(data, "a", [FILLER], ability="200085", energy=5)
    bench = _mk(data, "bench", [FILLER], energy=0)
    b = _mk(data, "b", [FILLER])
    st, eng = _battle(data, a, b, team_a=[a, bench])
    a.gain_energy(3)
    eng._turn_end()
    assert bench.energy == 3


def test_prank_heal_becomes_enemy_damage(data):
    a = _mk(data, "a", [FILLER], ability="200289")
    b = _mk(data, "b", [FILLER])
    st, eng = _battle(data, a, b)
    a.hp = 300
    a.heal(50)
    assert a.hp == 300                     # 自己无法回复
    eng._turn_end()
    assert b.hp == 550                     # 敌方扣等量


# ---------------- order 39 ----------------

def test_advantage_in_rain_and_water_env(data):
    a = _mk(data, "a", [FILLER], ability="200213")
    b = _mk(data, "b", [FILLER])
    st, eng = _battle(data, a, b)
    assert a.stages.get("atk", 0) == 0
    st.field.weather = "rain"
    eng._apply_weather_buffs()
    assert abs(a.stages["atk"] - 1.0) < 1e-9
    assert abs(a.stages["spatk"] - 1.0) < 1e-9
    st.field.weather = None
    st.field.environments = {"水"}
    eng._apply_weather_buffs()
    assert abs(a.stages["atk"] - 1.0) < 1e-9
    st.field.environments = set()
    eng._apply_weather_buffs()
    assert abs(a.stages["atk"]) < 1e-9
