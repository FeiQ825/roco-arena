"""槽位级 buff（order 120 授予 / order 108 code1-2 / order 106 位次变化）。

官方 desc（E0）：
- 轴承支撑 7070060「本技能被动永久额外 -1 能耗；两侧技能能耗 -1；传动1」
- 减压阀 7070250「本技能被动永久额外 +20 威力；两侧技能威力 +10；传动1」
- 齿轮扭矩 7070020「每回合位置变化时，本技能威力永久 +15」
- 机械变式 200197「回合内技能位置变化，该技能能耗永久 -1」
结构：payload buff 的 base 是 order108（code1=威力 / code2=能耗），order120 负责"授予某个技能位"。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine.state import Action

BEARING = "7070060"     # 轴承支撑（能耗）
VALVE = "7070250"       # 减压阀（威力）
GEAR_TORQUE = "7070020"  # 齿轮扭矩


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, moves, spd=50, ability=None):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=600, atk=100, defense=100, spatk=100, spdef=100, speed=spd),
        hp=600, max_hp=600, energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def _battle(data, a, b):
    st = BattleState(battle_id="tslot", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_bearing_grants_self_and_adjacent(data, monkeypatch):
    """轴承支撑：自己与两侧技能位各获得 21080041（能耗 -1）。"""
    monkeypatch.delitem(data.gearshift, BEARING, raising=False)  # 本测试只测 order120
    a = _mk(data, "a", ["7020360", BEARING, "7030440"], spd=200)
    b = _mk(data, "b", ["7020360"], spd=10)
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=1), Action("move", move_slot=0))
    for slot in a.move_slots:
        assert slot.slot_buffs.get("21080041") == 1
    # 三个技能的能耗都降 1
    for slot in a.move_slots:
        base = data.moves[slot.move.skill_id].energy_cost
        assert eng._energy_cost(a, slot.move, slot) == max(0, base - 1)


def test_valve_grants_power(data, monkeypatch):
    """减压阀：自己 +20 威力（payload 两次），两侧各 +10。"""
    monkeypatch.delitem(data.gearshift, VALVE, raising=False)  # 本测试只测 order120
    a = _mk(data, "a", ["7020360", VALVE, "7030440"], spd=200)
    b = _mk(data, "b", ["7020360"], spd=10)
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=1), Action("move", move_slot=0))
    center = a.move_slots[1]
    assert center.slot_buffs.get("21080011", 0) >= 2
    power, _ = bo.slot_mods(data, center)
    assert power >= 20


def test_gear_torque_gains_power_on_shift(data):
    """齿轮扭矩：位次变化后自身槽位累计 +15 威力（payload ×3）。"""
    gear_move = next(k for k in (data.gearshift or {}) if k != GEAR_TORQUE)
    # 齿轮扭矩放末位：让带传动的技能把它换位，它自己的位置才会变
    a = _mk(data, "a", ["7020360", gear_move, GEAR_TORQUE], spd=200)
    b = _mk(data, "b", ["7020360"], spd=10)
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=2), Action("move", move_slot=0))
    holders = [s for s in a.move_slots if s.move.skill_id == GEAR_TORQUE]
    assert holders and holders[0].slot_buffs.get("21080281") == 3
    power, _ = bo.slot_mods(data, holders[0])
    assert power == 15


def test_slot_buffs_survive_clone(data):
    """槽位 buff 必须随 clone 复制（否则重放/快照会丢）。"""
    a = _mk(data, "a", ["7020360"], spd=200)
    a.move_slots[0].slot_buffs["21080041"] = 2
    c = a.clone()
    assert c.move_slots[0].slot_buffs.get("21080041") == 2


def test_gan_dian_use_count_on_exit(data):
    """感电 7110380：每离场 1 次，本技能使用次数永久 +1。"""
    a = _mk(data, "a", ["7110380"], spd=200)
    bench = _mk(data, "bench", ["7020360"], spd=50)
    b = _mk(data, "b", ["7020360"], spd=10)
    st = BattleState(battle_id="tgandian", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a, bench], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()

    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    assert a.move_slots[0].use_count == 1

    eng.step(Action("switch", switch_slot=1), Action("gather"))
    assert a.move_slots[0].use_count == 2          # 离场 +1 永久
    assert any(e.get("kind") == "slot_use_count_changed" for e in st.events)
