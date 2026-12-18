"""1019xxx 负值能量效果必须落到敌方，而非反向扣自己。"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine.state import Action

FILLER = "7020360"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid: str, moves, energy: int = 10):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        base_stats=StatBlock(hp=600, atk=100, defense=100, spatk=100,
                             spdef=100, speed=50),
        hp=600, max_hp=600, energy=energy, max_energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def _battle(data, team_a, team_b):
    st = BattleState(battle_id="t1019", mode_id="1001")
    st.sides["player"] = SideState("player", "A", team_a, 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", team_b, 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_petty_robbery_7170330_drains_enemy_team_once(data):
    """小型打劫：敌方全队（含场下）各失去 1 能量，自己只支付技能能耗。"""
    a = _mk(data, "a", ["7170330"], energy=10)
    b1 = _mk(data, "b1", [FILLER], energy=10)
    b2 = _mk(data, "b2", [FILLER], energy=5)
    st, eng = _battle(data, [a], [b1, b2])
    eng.step(Action("move", move_slot=0), Action("wait"))
    assert a.energy == 8                     # 仅支付技能自身 2 能耗
    assert b1.energy == 9 and b2.energy == 4
    lost = [e for e in st.events if e.get("kind") == "energy_lost"]
    assert {e["target"] for e in lost} == {"b1", "b2"}


@pytest.mark.parametrize("move_id,effect_id,drain", [
    ("7170130", "1019013", 3),       # 恶作剧：敌方失去3
    ("7170370", "1019015", 5),       # 冥暗诅咒：敌方失去5
])
def test_enemy_single_energy_loss_targets_enemy(data, move_id, effect_id, drain):
    a = _mk(data, "a", [move_id], energy=10)
    b = _mk(data, "b", [FILLER], energy=10)
    st, eng = _battle(data, [a], [b])
    eng.step(Action("move", move_slot=0), Action("wait"))
    # 玩家侧只支付技能基础能耗，不再额外扣自己 3/5 点。
    assert a.energy == 10 - data.moves[move_id].energy_cost
    lost = [e for e in st.events if e.get("kind") == "energy_lost"
            and e.get("effect_id") == effect_id]
    assert lost and all(e["target"] == "b" and e["amount"] == drain for e in lost)
    assert not any(e.get("kind") == "energy_lost" and e.get("target") == "a"
                   for e in st.events)


def test_you1_7170270_both_sides_lose_eight(data):
    """幽1：普通形态双方各失去 8 能量。"""
    a = _mk(data, "a", ["7170270"], energy=10)
    b = _mk(data, "b", [FILLER], energy=10)
    st, eng = _battle(data, [a], [b])
    eng.step(Action("move", move_slot=0), Action("wait"))
    # 技能自身能耗 1 → 自己 9，再失去 8 → 1；敌方 10→2。
    assert a.energy == 1
    assert b.energy == 2
    targets = {e["target"] for e in st.events if e.get("kind") == "energy_lost"}
    assert targets == {"a", "b"}
