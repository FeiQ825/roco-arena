"""order 87 回能附带回血（腐植循环）+ order 154 敌方状态受伤自己回血（仁心/耐活王）。"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, pid, iid, ability=None, hp=500, energy=10):
    return CombatantState(
        instance_id=iid, species_id=pid, name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=hp, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=hp, max_hp=hp, energy=energy,
        move_slots=[MoveSlot(data.moves["7020360"], 0)],
    )


def _battle(data, a, b):
    st = BattleState(battle_id="t", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


# ---------------- order 87 ----------------

def test_hui_zhi_xun_huan_heals_on_energy(data):
    """腐植循环 200083：每回复 1 能量回 5% 生命（500 血 → 25/点）。"""
    a = _mk(data, "3001", "a", ability="200083", hp=500, energy=0)
    st, eng = _battle(data, a, _mk(data, "3002", "b"))
    assert bo.heal_bp_per_energy(data, a) == 500
    a.hp = 300
    a.gain_energy(3)
    assert a.energy == 3
    assert a.hp == 300 + 25 * 3


def test_without_rule_no_heal(data):
    a = _mk(data, "3001", "a", hp=500, energy=0)
    st, eng = _battle(data, a, _mk(data, "3002", "b"))
    a.hp = 300
    a.gain_energy(3)
    assert a.hp == 300


# ---------------- order 154 ----------------

def test_ren_xin_heals_when_enemy_burns(data):
    """仁心 200152：敌方受灼烧伤害 → 自己回等量生命。"""
    attacker = _mk(data, "3001", "a")
    watcher = _mk(data, "3002", "b", ability="200152")
    st, eng = _battle(data, attacker, watcher)
    assert bo.heal_on_enemy_status_buffs(data, watcher) == {"20070020"}

    watcher.hp = 400
    attacker.apply_status("burn", 3)
    eng._turn_end()
    healed = [e for e in st.events if e.get("kind") == "heal_on_enemy_status"]
    assert healed and healed[-1]["amount"] > 0
    assert watcher.hp > 400


def test_ren_xin_ignores_poison(data):
    """仁心只认灼烧：敌方中毒不触发。"""
    attacker = _mk(data, "3001", "a")
    watcher = _mk(data, "3002", "b", ability="200152")
    st, eng = _battle(data, attacker, watcher)
    watcher.hp = 400
    attacker.apply_status("poison", 3)
    eng._turn_end()
    assert not any(e.get("kind") == "heal_on_enemy_status" for e in st.events)
    assert watcher.hp == 400


def test_nai_huo_wang_poison(data):
    """耐活王 200240：中毒三个变体都覆盖。"""
    attacker = _mk(data, "3001", "a")
    watcher = _mk(data, "3002", "b", ability="200240")
    st, eng = _battle(data, attacker, watcher)
    watched = bo.heal_on_enemy_status_buffs(data, watcher)
    assert {"20070010", "20070011", "20070012"} <= watched
    watcher.hp = 400
    attacker.apply_status("poison", 3)
    eng._turn_end()
    assert watcher.hp > 400
