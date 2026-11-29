"""order 52 能量条件族：囤积（每能量双防+10%）/ 甜蜜陷阱（每能量威力+10）/ 星地善良（能量0替换）。

官方 desc（E0）：
  200091 囤积「每有1能量，获得双防+10%」（payload 20010054 = 物防/魔防 +10% 两条 order1）
  7030570 甜蜜陷阱「造成魔伤，自己每有1能量，本次技能威力+10」（payload 20011583）
  200166 星地善良「回合结束时，若场上的己方精灵能量等于0，自己立即替换此精灵」
  200297 莫比乌斯（模式 0，已由 energy_zero_effects 落地）
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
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


def _battle(data, a, b):
    st = BattleState(battle_id="t52", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_hoarding_scales_with_energy(data):
    """囤积：10 能量 → 双防各 +100%。"""
    a = _mk(data, "a", [FILLER], ability="200091", energy=10)
    b = _mk(data, "b", [FILLER])
    st, eng = _battle(data, a, b)
    assert bo.energy_scale_rule(data, a)["per_energy_bp"] == 1000
    eng._turn_end()
    assert abs(a.stages.get("defense", 0) - 1.0) < 1e-9
    assert abs(a.stages.get("spdef", 0) - 1.0) < 1e-9


def test_hoarding_delta_not_double(data):
    """能量下降后 stage 只减差额，不会重复累加。"""
    a = _mk(data, "a", [FILLER], ability="200091", energy=10)
    b = _mk(data, "b", [FILLER])
    st, eng = _battle(data, a, b)
    eng._turn_end()
    a.energy = 4
    eng._turn_end()
    assert abs(a.stages.get("defense", 0) - 0.4) < 1e-9


def test_sweet_trap_power_per_energy(data):
    """甜蜜陷阱：6 能量 → 本次威力 +60。"""
    a = _mk(data, "a", ["7030570"], energy=6)
    b = _mk(data, "b", [FILLER])
    st, eng = _battle(data, a, b)
    assert bo.energy_scale_move_power(data, a, data.moves["7030570"]) == 60


def test_kindhearted_swaps_in_on_zero_energy(data):
    """星地善良：场上能量=0 → 持有特性的场下精灵替换上场。"""
    a = _mk(data, "a", [FILLER], energy=0, ability=None)
    holder = _mk(data, "holder", [FILLER], ability="200166", energy=5)
    b = _mk(data, "b", [FILLER])
    st = BattleState(battle_id="t52b", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a, holder], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    eng._turn_end()
    assert st.sides["player"].active.instance_id == "holder"
    assert any(e.get("kind") == "order52_forced_switch" for e in st.events)
