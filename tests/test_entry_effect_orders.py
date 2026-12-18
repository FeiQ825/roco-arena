"""入场即结算的 effect order 回归：19 / 66 / 77 / 16（非重复、不越权）。

- order 19：地脉馈赠 280007 → 1019010「立即回复10能量」（突破上限 → 10→20）
- order 66：盲拧 200170 → 1066001（回合开始打乱 + 4号位能耗-4）
- order 77：图书守卫者 200244 / 构装契约者 200245（魔力值=1 条件 payload）
- order 16：游戏的本质 200338/200340（入场随机点数）；抓到你了 280012
  的 1016019（抽取次数=2、目标敌方）仍走专门入场块，不能被重复解析。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, EngineData,
                               FieldState, SideState)
from roco_arena.engine import buffs as bm
from roco_arena.engine.state import Action
from tests.helpers import make_pet, make_battle


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _battle(data, a, b, *, mp_a: int = 4, mp_b: int = 4):
    st = BattleState(battle_id="entry", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "A", [a], 0, mp_a)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, mp_b)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_dima_feedback_280007_gains_10_energy_capped(data):
    """地脉馈赠 280007：入场突破上限并回复 10 能量（10→20）。"""
    a = make_pet(data, "5008", "a", ["7020360"], ability_id="280007", hp=5000)
    b = make_pet(data, "3001", "b", ["7020360"], hp=5000)
    st, eng = _battle(data, a, b)
    assert a.ability_state.get("energy_uncapped") is True
    assert a.energy == 20


def test_blind_twist_200170_sets_order66_shuffle(data):
    """盲拧 200170：1066001 入场解析 → 回合开始乱序 + 4 号位能耗 -4。"""
    a = make_pet(data, "3200", "a",
                 ["7020360", "7000170", "7000180", "7000220"],
                 ability_id="200170", hp=5000)
    b = make_pet(data, "3001", "b", ["7020360"], hp=5000)
    st, eng = _battle(data, a, b)
    assert a.ability_state.get("order66_shuffle") is True
    assert a.ability_state.get("order66_slot4_cost_down") == 4
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    assert any(e.get("kind") == "skills_shuffled" for e in st.events)


def test_library_guardian_200244_and_contractor_200245(data):
    """图书守卫者/构装契约者：仅在对应方魔力值=1 时获得双攻/双防+100%。"""
    a = make_pet(data, "3610", "a", ["7020360"], ability_id="200244", hp=5000)
    b = make_pet(data, "3001", "b", ["7020360"], hp=5000)
    st, eng = _battle(data, a, b, mp_a=1, mp_b=4)
    assert bm.get_buff(a, "20011531") is not None
    # 魔力值 4 时不应触发
    a2 = make_pet(data, "3610", "a2", ["7020360"], ability_id="200244", hp=5000)
    st2, _ = _battle(data, a2, b, mp_a=4, mp_b=4)
    assert bm.get_buff(a2, "20011531") is None
    # 构装契约者：看敌方魔力值 = 1
    a3 = make_pet(data, "3613", "a3", ["7020360"], ability_id="200245", hp=5000)
    st3, _ = _battle(data, a3, b, mp_a=4, mp_b=1)
    assert bm.get_buff(a3, "20011532") is not None
    a4 = make_pet(data, "3613", "a4", ["7020360"], ability_id="200245", hp=5000)
    st4, _ = _battle(data, a4, b, mp_a=4, mp_b=4)
    assert bm.get_buff(a4, "20011532") is None


def test_game_essence_200338_and_200340_roll_point_buffs(data):
    """游戏的本质：入场随机获得 1~20 / 1~6 点 buff。"""
    a = make_pet(data, "3821", "a", ["7020360"], ability_id="200338", hp=5000)
    b = make_pet(data, "3001", "b", ["7020360"], hp=5000)
    st, eng = _battle(data, a, b)
    ids = {x.buff_id for x in a.active_buffs}
    assert ids & {f"230338{i:02d}" for i in range(1, 21)}
    a2 = make_pet(data, "3820", "a2", ["7020360"], ability_id="200340", hp=5000)
    st2, _ = _battle(data, a2, b)
    ids2 = {x.buff_id for x in a2.active_buffs}
    assert ids2 & {f"230338{i}" for i in range(42, 48)}


def test_caught_you_280012_freeze_not_doubled(data):
    """抓到你了 280012：入场给敌方 2 层冻结，不能被 order16 通用分支再挂一次。"""
    a = make_pet(data, "5004", "a", ["7020360"], ability_id="280012", hp=5000)
    b = make_pet(data, "3001", "b", ["7020360"], hp=5000)
    st, eng = _battle(data, a, b)
    inst = bm.get_buff(b, "20580010")
    assert inst is not None
    assert inst.stacks == 2
