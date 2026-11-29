"""order 37 层数变化族：营养液泡（任意增益+2）/ 萌芽印记（每层+1）/ 贮藏（0能耗技能放大）。

官方 desc（E0）：
  200084 营养液泡「获得增益时，额外获得层数+2」→ base 2037010 [0](watch空),[0],[2]
  20370200 萌芽印记「获得的增益层数+1」→ base 2037020 [0],[0],[1]（层数可叠）
  200122 加个雪球「使敌方获得冻结时，也会使其获得2层冻结」→ 已落地（watch 非空）
  7130210 贮藏「双攻+50%，每携带1个0能耗技能额外+50%」→ mode 3
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine import buffs as bm
from roco_arena.engine.state import Action

FILLER = "7020360"
ZERO_COST = "298043"      # 修长（能耗 0）


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, moves, ability=None):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=600, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=600, max_hp=600, energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def _battle(data, a, b):
    st = BattleState(battle_id="t37", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_nutrition_extra_on_positive_only(data):
    a = _mk(data, "a", [FILLER], ability="200084")
    assert bo.gain_extra_layers(data, a, "20010010", data.buffs["20010010"]) == 2
    assert bo.gain_extra_layers(data, a, "20070010", data.buffs["20070010"]) == 0


def test_sprout_mark_scales_with_stacks(data):
    a = _mk(data, "a", [FILLER])
    bm.apply_buff(a, data.buffs["20370200"], data.buff_bases["2037020"], stacks=2)
    assert bo.gain_extra_layers(data, a, "20010010", data.buffs["20010010"]) == 2
    # 印记自身不触发自己的 +1
    assert bo.gain_extra_layers(data, a, "20370200", data.buffs["20370200"]) == 0


def test_snowball_watch_list_unchanged(data):
    a = _mk(data, "a", [FILLER], ability="200122")
    assert bo.gain_extra_layers(data, a, "20580010", data.buffs["20580010"]) == 2
    assert bo.gain_extra_layers(data, a, "20070010", data.buffs["20070010"]) == 0


def test_storage_scales_with_zero_cost_moves(data):
    a = _mk(data, "a", ["7130210", ZERO_COST, ZERO_COST, ZERO_COST])
    rule = bo.order37_carry_scale(data, a, data.moves["7130210"])
    assert rule is not None and rule["times"] == 4
    # 10 条 payload = 双攻各 5×10%
    assert rule["payloads"].count("20010010") == 5


def test_storage_applies_dual_attack(data):
    """贮藏 + 3 个 0 能耗技能 → 物攻/魔攻各 +200%（5×10%×4）。"""
    a = _mk(data, "a", ["7130210", ZERO_COST, ZERO_COST, ZERO_COST])
    b = _mk(data, "b", [FILLER])
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert abs(a.stages.get("atk", 0) - 2.0) < 1e-6
    assert abs(a.stages.get("spatk", 0) - 2.0) < 1e-6
