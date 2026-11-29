"""order 104 力竭少扣魔力（诈死）+ order 114 能量突破上限（多人宿舍/盗魂铃）。"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine.state import Action


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, pid, iid, ability=None, energy=10, max_energy=10, hp=500):
    return CombatantState(
        instance_id=iid, species_id=pid, name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=hp, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=hp, max_hp=hp, energy=energy, max_energy=max_energy,
        move_slots=[MoveSlot(data.moves["7020360"], 0)],
    )


def _battle(data, a, b=None):
    b = b or _mk(data, "3002", "b")
    st = BattleState(battle_id="t", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


# ---------------- order 104 ----------------

def test_zhasi_saves_one_mp(data):
    """诈死 200081：力竭时少损失 1 点魔力（1 → 0）。"""
    a = _mk(data, "3040", "a", ability="200081")
    st, eng = _battle(data, a)
    assert bo.role_hp_save(data, a) == 1
    a.hp = 1
    a.take_damage(9999)
    st.sides["player"].available_hp = 3
    eng._check_side_faints("player")
    assert st.sides["player"].available_hp == 3       # 1 点被免掉
    assert any(e.get("kind") == "role_hp_saved" for e in st.events)


def test_without_zhasi_normal_loss(data):
    a = _mk(data, "3002", "a")
    st, eng = _battle(data, a)
    a.hp = 1
    a.take_damage(9999)
    st.sides["player"].available_hp = 3
    eng._check_side_faints("player")
    assert st.sides["player"].available_hp == 2


# ---------------- order 114 ----------------

def test_uncapped_energy(data):
    """多人宿舍 200215：能量可以超过上限（10 + 5 → 15）。"""
    a = _mk(data, "3378", "a", ability="200215")
    st, eng = _battle(data, a)
    assert bo.energy_uncapped(data, a) is True
    assert a.ability_state.get("energy_uncapped") is True
    a.energy = 10
    a.gain_energy(5)
    assert a.energy == 15


def test_capped_by_default(data):
    a = _mk(data, "3002", "a")
    st, eng = _battle(data, a)
    a.energy = 10
    gained = a.gain_energy(5)
    assert a.energy == 10 and gained == 0


# ---------------- order 104 负数：御驾亲征（多扣） ----------------

def test_yujia_qinzheng_loses_four_mp(data):
    """御驾亲征 280019：「力竭时扣除4魔力」= 默认 1 + 额外 3（buff 21040012 的 2104001×3）。

    棋契陛下（species 5023）不在玩家口径池（legal_petbase 为空），但引擎必须支持。
    """
    a = _mk(data, "5023", "a", ability="280019")     # 棋契陛下 + 御驾亲征
    st, eng = _battle(data, a)
    assert bo.role_hp_save(data, a) == -3
    a.hp = 1
    a.take_damage(9999)
    st.sides["player"].available_hp = 4
    eng._check_side_faints("player")
    assert st.sides["player"].available_hp == 0
    lost = [e for e in st.events if e.get("kind") == "mp_lost"]
    assert lost and lost[-1]["amount"] == 4


def test_yujia_species_route(data):
    """不传 ability_id 时走 PETBASE.pet_feature=280019 同样生效。"""
    a = _mk(data, "5023", "a", ability=None)
    assert bo.role_hp_save(data, a) == -3
