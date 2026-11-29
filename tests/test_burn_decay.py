"""order 111 灼烧衰减改写：煤渣草（增长）/ 焰色反应（转中毒）。

官方 desc（E0）：
- 煤渣草 200203「在场时，所有灼烧的衰减变为增长」
- 焰色反应 200273「在场时，衰减的灼烧变为相同层数的中毒」
灼烧基础规则（E0 desc）：回合末结算后层数减半（向下取整，至少 1）。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, pid, iid, ability=None):
    return CombatantState(
        instance_id=iid, species_id=pid, name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=500, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=500, max_hp=500, energy=10,
        move_slots=[MoveSlot(data.moves["7020360"], 0)],
    )


def _battle(data, victim_pid="3001", watcher_pid="3002", watcher_ability=None):
    victim = _mk(data, victim_pid, "v")
    watcher = _mk(data, watcher_pid, "w", watcher_ability)
    st = BattleState(battle_id="t111", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [victim], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [watcher], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return victim, watcher, st, eng


def test_baseline_burn_halves(data):
    v, w, st, eng = _battle(data)
    v.apply_status("burn", 4)
    eng._turn_end()
    assert v.statuses["burn"] == 2


def test_cinder_grass_grows_burn(data):
    """煤渣草：4 层 → 衰减 2 层改为增长 → 6 层。"""
    v, w, st, eng = _battle(data, watcher_pid="3002", watcher_ability="200203")
    assert bo.burn_decay_rule(data, w)["mode"] == -1
    v.apply_status("burn", 4)
    eng._turn_end()
    assert v.statuses["burn"] == 6


def test_flame_reaction_converts_to_poison(data):
    """焰色反应：灼烧仍减半，损失 2 层转成中毒 2 层。"""
    v, w, st, eng = _battle(data, watcher_pid="3002", watcher_ability="200273")
    assert bo.burn_decay_rule(data, w)["convert_to"] == "20070010"
    v.apply_status("burn", 4)
    eng._turn_end()
    assert v.statuses["burn"] == 2
    assert v.statuses.get("poison", 0) == 2


def test_no_rule_no_change(data):
    v, w, st, eng = _battle(data)
    assert bo.burn_decay_rule(data, w) is None
    v.apply_status("burn", 4)
    eng._turn_end()
    assert v.statuses["burn"] == 2 and v.statuses.get("poison", 0) == 0
