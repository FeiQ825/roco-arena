"""order 93 kind=4：双联脉冲 7110350 迸发「本技能使用次数+1」。

E0 数据链：
  7110350 → 20930100(base 2093010 order93 [7110350],[kind=4],[21080090])
  21080090 → base 2108009 order108 [属性码 5=使用次数],[mode 1],[1],[1]
  order101（连续负荷 200219）延长 burst_left 1 次。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import EngineData
from roco_arena.engine.state import Action
from tests.helpers import make_battle, make_pet

SPECIES_NO_FEATURE = "3097"
SKILL = "7110350"
PLAIN = "7020360"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _battle(data: EngineData, ability_id: str | None = None):
    a = make_pet(data, SPECIES_NO_FEATURE, "a", [SKILL], hp=5000, energy=10,
                 ability_id=ability_id)
    b = make_pet(data, SPECIES_NO_FEATURE, "b", [PLAIN], hp=5000, energy=10)
    st, eng = make_battle(data, a, b)
    return st, eng, a


def test_burst_use_count_plus_one_even_without_feature(data):
    """无特性精灵也初始化 burst_left；首次使用 7110350 use_count=2，之后不再迸发。"""
    st, eng, a = _battle(data)
    assert a.ability_state.get("burst_left") == 1

    eng.step(Action("move", move_slot=0), Action("gather"))
    assert a.move_slots[0].use_count == 2
    assert a.ability_state.get("burst_left") == 0
    assert any(e.get("kind") == "order93_use_count"
               and e.get("skill") == SKILL and e.get("delta") == 1
               for e in st.events)

    eng.step(Action("move", move_slot=0), Action("gather"))
    assert a.move_slots[0].use_count == 3


def test_burst_use_count_with_continuous_load_extends_twice(data):
    """连续负荷 200219：burst_left 从 1 延到 2，前两次使用都 +1 次。"""
    st, eng, a = _battle(data, ability_id="200219")
    assert a.ability_state.get("burst_left") == 2

    eng.step(Action("move", move_slot=0), Action("gather"))
    assert a.move_slots[0].use_count == 2
    assert a.ability_state.get("burst_left") == 1

    eng.step(Action("move", move_slot=0), Action("gather"))
    assert a.move_slots[0].use_count == 4
    assert a.ability_state.get("burst_left") == 0


def test_overload_200278_burst_gives_enemy_cost_up_only_once(data):
    """超负荷 200278：攻击技能迸发使敌方全技能能耗+1（order93 kind4 payload）。"""
    import roco_arena.engine.buffs as bm
    a = make_pet(data, SPECIES_NO_FEATURE, "a", ["7130100"], hp=5000,
                 energy=10, ability_id="200278")
    b = make_pet(data, SPECIES_NO_FEATURE, "b", [PLAIN], hp=50000, energy=10)
    st, eng = make_battle(data, a, b)
    assert a.ability_state.get("burst_left") == 1
    assert eng._energy_cost(b, data.moves[PLAIN], b.move_slots[0]) == 0

    eng.step(Action("move", move_slot=0), Action("gather"))
    inst = bm.get_buff(b, "20320240")
    assert inst is not None and inst.stacks == 1
    assert eng._energy_cost(b, data.moves[PLAIN], b.move_slots[0]) == 1
    assert any(e.get("kind") == "order93_burst_payload"
               and e.get("buff_id") == "20320240" for e in st.events)

    # 迸发已消耗，第二次使用不再叠加
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert bm.get_buff(b, "20320240").stacks == 1


def test_focus_200149_burst_effect_purges_attack_buff(data):
    """专注力 200149：首次行动触发 order93 kind4 effect 1004021 清除 20010014。"""
    import roco_arena.engine.buffs as bm
    a = make_pet(data, SPECIES_NO_FEATURE, "a", ["7130100"], hp=5000,
                 energy=10, ability_id="200149")
    b = make_pet(data, SPECIES_NO_FEATURE, "b", [PLAIN], hp=50000, energy=10)
    st, eng = make_battle(data, a, b)
    assert bm.get_buff(a, "20010014") is not None
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert bm.get_buff(a, "20010014") is None
    assert any(e.get("kind") == "order93_burst_effect"
               and e.get("effect_id") == "1004021" for e in st.events)
