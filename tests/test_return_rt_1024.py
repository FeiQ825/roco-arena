"""返场（desc_id=1024，order 48 mode=5）回归。

E0 语义：DESC_NOTE_CONF["1024"] =「精灵离场，并立即入场。本回合入场的精灵免疫此效果。」
数据链（E0）：
- 安可 200290（特性）→ order35 buff 20350840 → 20171660（order17 tt=7）→ 20480098（base 2048009，order48 [5]）
- 远程访问 7110370 → 20480096（cast_moment=9，order48 [5]）
- 过载回路 7110360 → 20171060（order17 tt=7）→ 20480095（order48 [5]）
"""

from __future__ import annotations

import pytest

from roco_arena.engine import EngineData
from roco_arena.engine import buff_orders as bo
from roco_arena.engine.state import Action
from tests.helpers import make_pet, make_battle


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _kinds(st, kind):
    return [e for e in st.events if e.get("kind") == kind]


def test_order48_return_marker_detection(data):
    """20480098 是 order48 param[0]=5 的返场标记。"""
    assert bo.is_return_buff(data, "20480098")
    assert bo.is_return_buff(data, "20480096")
    assert not bo.is_return_buff(data, "20480171")     # mode 6 = 立即替换
    assert bo.TRANSE_RETURN == 5 and bo.TRANSE_REPLACE == 6


def test_anke_200290_returns_only_after_entry_turn(data):
    """安可 200290：光系技能后回合末返场；入场当回合免疫，次回合生效。"""
    a = make_pet(data, "3736", "a", ["7020360", "7060220"], ability_id="200290", hp=5000)
    b = make_pet(data, "3001", "b", ["7020360"], hp=5000)
    st, eng = make_battle(data, a, b)
    # 第 1 回合：入场当回合使用光系技能 → 免疫返场
    eng.step(Action("move", move_slot=1), Action("move", move_slot=0))
    imm = _kinds(st, "return_immune")
    assert imm and imm[0]["target"] == a.instance_id
    assert not _kinds(st, "return_event")
    # 第 2 回合（本回合 2）：安可返场生效
    eng.step(Action("move", move_slot=1), Action("move", move_slot=0))
    re_ev = _kinds(st, "return_event")
    assert re_ev and re_ev[-1]["target"] == a.instance_id
    assert a.ability_state["entered_turn"] == 2
    # 返场 = 离场 + 立即入场：入场次数重跑
    assert all(s.entry_count == 2 for s in a.move_slots)


def test_remote_access_7110370_returns_enemy_after_entry_turn(data):
    """远程访问 7110370：使敌方返场；敌方入场当回合免疫，次回合返场。"""
    a = make_pet(data, "3062", "a", ["7110370", "7020360"], hp=5000)
    b = make_pet(data, "3001", "b", ["7020360"], hp=5000)
    st, eng = make_battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    imm = _kinds(st, "return_immune")
    assert imm and imm[0]["target"] == b.instance_id
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    re_ev = _kinds(st, "return_event")
    assert re_ev and re_ev[-1]["target"] == b.instance_id
    assert b.ability_state["entered_turn"] == 2


def test_overload_circuit_7110360_returns_self_at_turn_end(data):
    """过载回路 7110360：回合结束自己返场（order17 tt=7 → 20480095）。"""
    a = make_pet(data, "3070", "a", ["7110360", "7020360"], hp=5000)
    b = make_pet(data, "3001", "b", ["7020360"], hp=5000)
    st, eng = make_battle(data, a, b)
    eng.step(Action("move", move_slot=1), Action("move", move_slot=0))
    assert not _kinds(st, "return_event") or _kinds(st, "return_event")[-1]["target"] != a.instance_id
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    re_ev = _kinds(st, "return_event")
    assert re_ev and re_ev[-1]["target"] == a.instance_id
