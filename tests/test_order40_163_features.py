"""护犊 200332 / 风速仪 200319 回归。"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buffs as bm
from roco_arena.engine.panel import panel_from_petbase


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, pid, iid, moves=("7020360",)):
    row = data.petbase[pid]
    panel = panel_from_petbase(row, 60)
    return CombatantState(
        instance_id=iid, species_id=pid, name=row.get("name") or pid, level=60,
        elements=[], ability_id=str(row.get("pet_feature") or "") or None,
        base_stats=StatBlock(hp=panel["hp"], atk=panel["attack"],
                             defense=panel["defense"],
                             spatk=panel["special_attack"],
                             spdef=panel["special_defense"],
                             speed=panel["speed"]),
        hp=panel["hp"], max_hp=panel["hp"], energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def test_scion_guard_gets_defense_when_ally_is_scion(data):
    """护犊 200332：队伍中存在被萌化的精灵时，自己获得双防+50%。"""
    a = _mk(data, "3808", "a")
    ally = _mk(data, "3002", "ally")
    bm.apply_buff(ally, data.buffs["21020040"], data.buff_bases["2102004"],
                  stacks=1, source_uid=ally.instance_id)
    b = _mk(data, "3002", "b")
    st = BattleState(battle_id="tsg", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a, ally], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    assert bm.get_buff(a, "23033220") is not None
    assert any(e.get("kind") == "order40_team_scion_guard" for e in st.events)


def test_wind_vane_grants_wind_mark_at_eight_gearshift(data):
    """风速仪 200319：携带技能每累计传动 8，获得 1 层风起印记。"""
    a = _mk(data, "3663", "a", moves=("7070010", "7020360"))
    b = _mk(data, "3002", "b")
    st = BattleState(battle_id="twv", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    a.ability_state["gearshift_total"] = 7
    eng._apply_gearshift()
    # desc 奖励是风起印记（20210040）；20011608 只是官方计数 buff
    assert bm.get_buff(a, "20210040") is not None
    assert any(e.get("kind") == "order163_wind_vane" for e in st.events)


def test_high_snow_sets_weather_at_ten_freeze(data):
    """高吹雪 200335：敌方 10 层冻结 → 暴风雪 5 回合（最多 1 次）。"""
    a = _mk(data, "3814", "a")
    b = _mk(data, "3002", "b")
    st = BattleState(battle_id="ths", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    bm.apply_buff(b, data.buffs["20580010"], data.buff_bases["2058001"],
                  stacks=10, source_uid=a.instance_id)
    eng._apply_high_snow("player", b, a)
    assert st.field.weather == "snowstorm"
    assert st.field.weather_turns == 5
    assert a.ability_state.get("high_snow_used") is True


def test_clock_restore_at_twelve_energy(data):
    """整点报时 200246：回合末累计消耗恰好 12 → 回满生命和能量（每场 1 次）。"""
    a = _mk(data, "3616", "a")
    b = _mk(data, "3002", "b")
    st = BattleState(battle_id="tcr", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    a.hp = 1
    a.energy = 0
    a.ability_state["energy_spent_total"] = 12
    eng._turn_end()
    assert a.hp == a.max_hp
    assert a.energy == a.max_energy
    assert a.ability_state.get("clock_restore_used") is True
    assert any(e.get("kind") == "clock_restore" for e in st.events)


def test_tooth_change_only_once_after_dispel(data):
    """换牙 200331：驱散自己减益后物攻永久+50%，最多 1 次。"""
    a = _mk(data, "3805", "a")
    b = _mk(data, "3002", "b")
    st = BattleState(battle_id="ttc", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    a.ability_state["dispelled_own_debuff"] = True
    eng._apply_tooth_change("player", a)
    inst = bm.get_buff(a, "23033120")
    assert inst is not None and inst.stacks == 1
    # 再驱散一次也不重复触发
    a.ability_state["dispelled_own_debuff"] = True
    eng._apply_tooth_change("player", a)
    assert bm.get_buff(a, "23033120").stacks == 1
