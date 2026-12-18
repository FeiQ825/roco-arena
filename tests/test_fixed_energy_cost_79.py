"""order 79 技能能耗固定（岩脉崩毁 7080340）。

E0 desc：岩脉崩毁「造成物伤，本技能能耗固定为4」。
effect 1079002 为 effect_order=79、type=3、params=[[3],[0]]，旧运行时按
cast_moment=24 记 effect_deferred，能耗修正仍会叠加；本回归锁定固定语义。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import EngineData
from roco_arena.engine import buff_orders as bo
from roco_arena.engine import buffs as bm
from roco_arena.engine.state import Action
from tests.helpers import make_battle, make_pet

SPECIES = "3097"
PLAIN = "7020360"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def test_rock_rifting_7080340_fixed_cost_ignores_reduction(data):
    """盐水浴全技能能耗-2 不应改变岩脉崩毁的固定能耗 4。"""
    a = make_pet(data, SPECIES, "a", ["7050410", "7080340"], hp=5000, energy=10)
    b = make_pet(data, SPECIES, "b", [PLAIN], hp=50000, energy=10)
    st, eng = make_battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert bm.get_buff(a, "20320220") is not None
    assert a.energy == 8
    eng.step(Action("move", move_slot=1), Action("gather"))
    assert a.energy == 4                      # 固定 4，而非 4-2=2
    assert bo.order79_fixed_cost(data, data.moves["7080340"]) == 4
    assert not any(e.get("kind") == "effect_deferred"
                   and e.get("effect_id") == "1079002" for e in st.events)


def test_order79_fixed_cost_only_for_mode_3_0(data):
    """只有 [[3],[0]] 形态按基础值固定；无该效果的技能返回 None。"""
    assert bo.order79_fixed_cost(data, data.moves[PLAIN]) is None
    assert bo.order79_fixed_cost(data, data.moves["7080340"]) == 4
