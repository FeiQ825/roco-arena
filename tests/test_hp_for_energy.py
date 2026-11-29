"""order 24 能量不足抵押生命族（石头大餐 / 骗局 / 虚假破产）。

官方 desc（E0）：「能量不足时，消耗 5% 生命，代替 1 能量」。
参数 `[0],[0],[0],[500],…`：params[3]=500 = 每 1 点不足能量的最大生命万分比。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine.state import Action

COST3 = "7030440"      # 棘突 能耗 3


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, ability, energy=0, hp=600):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=hp, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=hp, max_hp=hp, energy=energy,
        move_slots=[MoveSlot(data.moves[COST3], 0)],
    )


def _battle(data, ability, energy=0, hp=600):
    a = _mk(data, "a", ability, energy, hp)
    b = _mk(data, "b", None, 10)
    st = BattleState(battle_id="t24", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return a, st, eng


def test_rule_bp(data):
    a, st, eng = _battle(data, "200100")
    assert bo.hp_for_energy_bp(data, a) == 500


def test_move_offered_even_without_energy(data):
    """有抵押能力时，能量 0 也能选到 3 能耗技能。"""
    a, st, eng = _battle(data, "200100")
    assert any(x.is_move for x in eng.legal_actions("player"))


def test_pays_hp_for_missing_energy(data):
    """能量 0、能耗 3 → 支付 3×5% = 90 生命，能量清零，技能照常使用。"""
    a, st, eng = _battle(data, "200100")
    eng.step(Action("move", move_slot=0), Action("gather"))
    paid = [e for e in st.events if e.get("kind") == "hp_paid_for_energy"]
    assert paid and paid[0]["energy_missing"] == 3 and paid[0]["hp_paid"] == 90
    assert a.energy == 0
    assert any(e.get("kind") == "move_used" and e["side"] == "player" for e in st.events)


def test_without_rule_move_not_offered(data):
    """没有该特性：能量不足时技能不可选，只能聚能。"""
    a, st, eng = _battle(data, None)
    assert not any(x.is_move for x in eng.legal_actions("player"))
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert not any(e.get("kind") == "hp_paid_for_energy" for e in st.events)


def test_hp_never_drops_to_zero(data):
    """生命抵押不会把自己付死：最多扣到 1 点。"""
    a, st, eng = _battle(data, "200100", hp=40)     # 5%×3 = 6，够付
    a.hp = 2
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert a.hp >= 1
