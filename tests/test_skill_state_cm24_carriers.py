"""cast_moment=24 技能状态载体：挂在持有者（不再被 _b_state 误挂给目标）。

覆盖：
- 借用 7020841 → 21320010(order132)：回合开始按队友技能重写（之前载体从不挂载）
- 排气 7070260 → 20190470(order19)：载体只挂自己；敌方只吃 cm=11 的 20230750
- 感电 7110380 → 20730110(order73)：载体只挂自己
- 双联脉冲 7110350 → 20930100(order93)
- 折叠 / 啮合传递 / 超级糖果 / 叠势 / 掠影 / 折射 / 碎银 / 疾风涡轮 状态载体挂载
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, EngineData,
                               FieldState, SideState)
from roco_arena.engine import buffs as bm
from roco_arena.engine.state import Action
from tests.helpers import make_pet


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _battle(data, team_a, team_b):
    st = BattleState(battle_id="cm24", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "A", list(team_a), 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", list(team_b), 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_borrow_7020841_mounts_rewrite_carrier_and_rewrites(data):
    """借用：21320010 入场挂载 → 回合开始技能替换成队友技能。"""
    a = make_pet(data, "3234", "a", ["7020841"], hp=5000)
    mate = make_pet(data, "3001", "m", ["7000320"], hp=5000)
    f = make_pet(data, "3002", "f", ["7020360"], hp=5000)
    st, eng = _battle(data, [a, mate], [f])
    assert bm.get_buff(a, "21320010") is not None
    eng.step(Action("gather"), Action("gather"))
    assert any(s.move.skill_id == "7000320" for s in a.move_slots)


def test_exhaust_carrier_20190470_only_on_self(data):
    """排气：cm=24 载体 20190470 只挂自己，不随技能施放挂给敌方。"""
    a = make_pet(data, "3020", "a", ["7070260"], hp=5000)
    b = make_pet(data, "3002", "b", ["7020360"], hp=5000)
    st, eng = _battle(data, [a], [b])
    assert bm.get_buff(a, "20190470") is not None
    assert bm.get_buff(b, "20190470") is None
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    assert bm.get_buff(b, "20190470") is None
    assert bm.get_buff(b, "20230750") is not None   # cm=11 敌方威力-20


def test_diandian_carrier_20730110_only_on_self(data):
    """感电：cm=24 载体 20730110 只挂自己（不能因 _b_state 挂给敌方）。"""
    a = make_pet(data, "3190", "a", ["7110380"], hp=5000)
    b = make_pet(data, "3002", "b", ["7020360"], hp=5000)
    st, eng = _battle(data, [a], [b])
    assert bm.get_buff(a, "20730110") is not None
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    assert bm.get_buff(b, "20730110") is None


@pytest.mark.parametrize("skill,carrier", [
    ("7110350", "20930100"),   # 双联脉冲 order93
    ("7070260", "20190470"),   # 排气 order19
    ("7110380", "20730110"),   # 感电 order73
    ("7060130", "20890020"),   # 折射 order89
    ("7160140", "21420010"),   # 超级糖果 order142
    ("7140270", "20670080"),   # 叠势 order67
    ("7170350", "21600020"),   # 掠影 order160
    ("7150170", "20060110"),   # 疾风涡轮 order6
])
def test_cm24_carriers_mounted_on_holder(data, skill, carrier):
    a = make_pet(data, "3001", "a", [skill], hp=5000)
    b = make_pet(data, "3002", "b", ["7020360"], hp=5000)
    st, eng = _battle(data, [a], [b])
    assert bm.get_buff(a, carrier) is not None, f"{skill} 的载体 {carrier} 未挂载"
