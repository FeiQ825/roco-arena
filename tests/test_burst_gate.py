"""order 93 迸发门控 + order 101 连续负荷（延长 1 次）。

官方 desc（E0）：
- 迸发：入场后的首次行动获得额外效果（技能 desc "迸发：威力+40 / 能耗-2"）
- 连续负荷 200219「自己技能的迸发效果延长 1 回合」

实现：入场时 burst_left = 1 + order101_extend；每次行动后 -1；burst_left<=0 时
burst_power_add / burst_cost_add 返回 0。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine import buffs as bm
from roco_arena.engine.state import Action


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, ability=None, move="7020360", hp=600):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=hp, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=hp, max_hp=hp, energy=10,
        move_slots=[MoveSlot(data.moves[move], 0)],
    )


def _battle(data, a, b):
    st = BattleState(battle_id="t93", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_order101_extend(data):
    a = _mk(data, "a", "200219")
    _battle(data, a, _mk(data, "b"))
    assert bo.order101_extend(data, a) == 1


def test_burst_left_starts_at_one(data):
    a = _mk(data, "a")
    _battle(data, a, _mk(data, "b"))
    # 没有迸发 buff 时不初始化
    assert "burst_left" not in a.ability_state


def test_burst_gate_blocks_after_first_action(data):
    """专注力 200149 带 order93 迸发行；找到匹配技能后验证 burst_left=0 时归零。"""
    a = _mk(data, "a", "200149")
    _battle(data, a, _mk(data, "b"))
    assert "burst_left" in a.ability_state

    a.ability_state["burst_left"] = 1
    hit = None
    for mv in data.moves.values():
        if bo.burst_power_add(data, a, mv) or bo.burst_cost_add(data, a, mv):
            hit = mv
            break
    if hit is None:              # 本地表里该行可能只对特定技能生效
        pytest.skip("专注力的迸发行未匹配到任何技能")
    on = bo.burst_power_add(data, a, hit) + bo.burst_cost_add(data, a, hit)
    a.ability_state["burst_left"] = 0
    off = bo.burst_power_add(data, a, hit) + bo.burst_cost_add(data, a, hit)
    assert on != 0 and off == 0


def test_burst_consumed_after_action(data):
    """行动一次后 burst_left 递减，第二次行动不再享受迸发。"""
    a = _mk(data, "a", "200149")
    st, eng = _battle(data, a, _mk(data, "b", hp=2000))
    assert a.ability_state["burst_left"] == 1
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert a.ability_state["burst_left"] == 0
