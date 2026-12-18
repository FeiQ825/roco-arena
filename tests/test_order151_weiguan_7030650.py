"""order 151 累计回复类：维管束重构 7030650（E0 desc / 参数链）。

数据链：
    7030650（能耗 4）带 20401210(order40) + 21510040(order151)
    21510040 → 2151004 [99],[21510050],[1],[2],[1]
    实际累计回复每 1% 最大生命 → 21510050 +1 层（add_max=40）
    20401210(order40) 监视 21510050 满 40 层 → 20642090
    20642090 → 2064209(order64 [7],[7030650],[3],[0],[20642091],[12])
    使用 7030650 时挂 20642091 → 2017543(order17) → 1019003（+3 能量）
    20642091 的 buff_group_reduce reduce_type=2 [1,999] = BRT_ROUND 1 回合
"""

from __future__ import annotations

import pytest

from roco_arena.engine import EngineData
from roco_arena.engine import buffs as bm
from roco_arena.engine.state import Action
from tests.helpers import make_battle, make_pet

SPECIES_NO_FEATURE = "3097"   # 灵蔓草王：PETBASE 无特性，避免其它效果干扰
SKILL = "7030650"
PLAIN = "7020360"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _battle(data: EngineData, energy: int = 10):
    a = make_pet(data, SPECIES_NO_FEATURE, "a", [SKILL], hp=5000, energy=energy)
    b = make_pet(data, SPECIES_NO_FEATURE, "b", [PLAIN], hp=5000, energy=10)
    st, eng = make_battle(data, a, b)
    return st, eng, a, b


def _recover(a, dealt: int) -> None:
    """让 a 实际少血再回复 dealt（使 heal 的实际回复量精确可控）。"""
    a.hp = max(1, a.max_hp - dealt)
    assert a.heal(dealt) == dealt


def test_carriers_mounted_but_under_34_percent_no_recovery(data):
    st, eng, a, _b = _battle(data)
    assert bm.get_buff(a, "21510040") is not None      # order151 技能状态载体
    assert bm.get_buff(a, "20401210") is not None      # order40 监视载体

    _recover(a, 1700)                                  # 34% max_hp
    eng._flush_order151()
    eng._refresh_order40_watch("player")
    cnt = bm.get_buff(a, "21510050")
    assert cnt is not None and cnt.stacks == 34
    assert bm.get_buff(a, "20642090") is None

    # 未达 40%：使用技能只扣 4 能量，不获得 3 能量
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert a.energy == 6
    assert not any(e.get("kind") == "energy_gained"
                   and e.get("effect_id") == "1019003" for e in st.events)


def test_40_percent_enables_3_energy_each_use_and_buff_expires(data):
    st, eng, a, _b = _battle(data)
    _recover(a, 2000)                                  # 40% max_hp
    eng._flush_order151()
    eng._refresh_order40_watch("player")

    cnt = bm.get_buff(a, "21510050")
    assert cnt is not None and cnt.stacks == 40
    assert bm.get_buff(a, "20642090") is not None      # 满 40 层 → 常驻条件

    # 每次使用：-4 +3 = 净 -1；20642091 为 1 回合载体（当回合不计时）
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert a.energy == 9
    assert any(e.get("kind") == "prelude_payload"
               and "1019003" in (e.get("effects") or []) for e in st.events)
    inst = bm.get_buff(a, "20642091")
    assert inst is not None and inst.remaining_turns == 1

    # 下一回合再次使用仍触发 +3（验证不是一次性）
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert a.energy == 8
    assert any(e.get("kind") == "prelude_payload"
               and "1019003" in (e.get("effects") or []) for e in st.events)


def test_20642091_brt_round_is_one_turn(data):
    _st, _eng, a, _b = _battle(data)
    inst = bm.apply_buff(a, data.buffs["20642091"], None, stacks=1)
    assert inst is not None and inst.remaining_turns == 1
    bm.tick_buffs(a, data, lambda _e: None)       # 当回合不计时
    assert bm.get_buff(a, "20642091") is not None
    bm.tick_buffs(a, data, lambda _e: None)       # 下一回合末到期
    assert bm.get_buff(a, "20642091") is None
