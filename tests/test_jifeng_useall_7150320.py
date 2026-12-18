"""order33 / ER_USEALL：疾风连袭 7150320 释放已用迅捷技能与动态能耗。"""

from __future__ import annotations

import pytest

from roco_arena.engine import EngineData
from roco_arena.engine.state import Action
from tests.helpers import make_battle, make_pet

SPECIES = "3097"          # 灵蔓草王：无特性干扰
JIFENG = "7150320"        # 疾风连袭：能耗 0，释放自己释放过的迅捷技能
SWIFT_ATK = "7150080"     # 翼击：魔攻，能耗 3，迅捷
SWIFT_BUFF = "7150300"    # 羽化加速：变化，能耗 2，迅捷
SWIFT_UNUSED = "7150260"  # 飞羽：能耗 1，迅捷（测试中不释放）
PLAIN = "7020360"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _setup(data: EngineData):
    a = make_pet(data, SPECIES, "a", [SWIFT_ATK, SWIFT_BUFF, JIFENG, SWIFT_UNUSED],
                 hp=5000, energy=20)
    b = make_pet(data, SPECIES, "b", [PLAIN], hp=50000, energy=10)
    b.base_stats.speed = 1
    a.base_stats.speed = 200
    return make_battle(data, a, b)


def test_jifeng_releases_used_swift_skills_and_costs_half_sum(data):
    """已释放过 翼击(3)+羽化加速(2) → 疾风连袭能耗 floor(5/2)=2 并依次释放两者。"""
    st, eng = _setup(data)
    a = st.sides["player"].active
    eng.step(Action("move", move_slot=0), Action("gather"))
    eng.step(Action("move", move_slot=1), Action("gather"))
    assert a.move_slots[0].use_count == 1
    assert a.move_slots[1].use_count == 1

    energy_before = a.energy
    n0 = len(st.events)
    eng.step(Action("move", move_slot=2), Action("gather"))

    # 能耗 = 二分之一之和 = floor((3+2)/2)=2；额外释放不重复扣能量
    assert a.energy == energy_before - 2
    released = [e["skill_id"] for e in st.events[n0:]
                if e.get("kind") == "force_cast_release"]
    assert released == [SWIFT_ATK, SWIFT_BUFF]   # 按技能栏位顺序
    assert SWIFT_UNUSED not in released           # 没释放过的不放
    assert a.move_slots[0].use_count == 2
    assert a.move_slots[1].use_count == 2
    assert not any(e.get("kind") == "effect_unresolved"
                   and e.get("effect_id") == "1033003" for e in st.events[n0:])

    # 每次使用后能耗 +1（20640870 order64 2064087）：下一次能耗 = 2 + 1
    slot = a.move_slots[2]
    assert eng._energy_cost(a, slot.move, slot) == 3


def test_jifeng_rounds_half_down_and_only_used_swift(data):
    """只释放过翼击(3)：耗时 floor(3/2)=1，只释放翼击。"""
    st, eng = _setup(data)
    a = st.sides["player"].active
    eng.step(Action("move", move_slot=0), Action("gather"))
    energy_before = a.energy
    eng.step(Action("move", move_slot=2), Action("gather"))
    assert a.energy == energy_before - 1
    released = [e["skill_id"] for e in st.events
                if e.get("kind") == "force_cast_release"]
    assert released == [SWIFT_ATK]
    assert a.move_slots[0].use_count == 2


def test_jifeng_without_used_swift_is_zero_cost_and_not_unresolved(data):
    """没释放过迅捷技能：能耗 0、不额外释放，且不能再记 effect_unresolved。"""
    st, eng = _setup(data)
    a = st.sides["player"].active
    energy_before = a.energy
    eng.step(Action("move", move_slot=2), Action("gather"))
    assert a.energy == energy_before
    assert not any(e.get("kind") == "force_cast_release" for e in st.events)
    assert not any(e.get("kind") == "effect_unresolved"
                   and e.get("effect_id") == "1033003" for e in st.events)


def test_useall_spec_matches_official_anchor_data(data):
    """energy_cost 与 order33 两组参数自洽：疾风连袭 (0,2,-5000) / 荟萃 (2,0,10000)。"""
    from roco_arena.engine.energy_rules import useall_spec
    assert useall_spec(data, data.moves[JIFENG]) == (0, 2, -5000)
    assert useall_spec(data, data.moves["7020750"]) == (2, 0, 10000)
