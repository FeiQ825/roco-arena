"""传动（order 115）/ 巧变（order 146）回归：表抽取 + 引擎行为。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _pet(data: EngineData, uid: str, moves: list[str]):
    return CombatantState(
        instance_id=uid, species_id="3001", name=uid, level=60, elements=[],
        base_stats=StatBlock(hp=500, atk=100, defense=100, spatk=100, spdef=100, speed=100),
        hp=500, max_hp=500, energy=10, max_energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def _engine(data, p, f):
    st = BattleState(battle_id="t", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "p", [p], 0, 4)
    st.sides["opponent"] = SideState("opponent", "f", [f], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=7)
    eng.battle_start()
    return st, eng


# ---------------- 表抽取 ----------------

def test_gearshift_table_from_desc(data):
    assert len(data.gearshift) == 26
    assert data.gearshift["7070010"]["amount"] == 1      # 械斗 传动1
    assert data.gearshift["7070040"]["amount"] == 2      # 钢铁洪流 传动2


def test_qiaobian_pool_from_desc(data):
    assert len(data.qiaobian) == 16                      # 10 个基础 + 6 个应对变体
    same = data.qiaobian["7021220"]                      # 同频：魔攻技能
    assert same["category"] == "magic" and len(same["pool"]) > 100
    guard = data.qiaobian["7100320"]                     # 守护咒：龙系状态
    assert guard["element"] == "龙" and guard["category"] == "status"
    arrow = data.qiaobian["7150380"]                     # 飞箭：翼系防御
    assert arrow["category"] == "defense" and len(arrow["pool"]) >= 1


# ---------------- 引擎行为 ----------------

def test_gearshift_moves_skill_down(data):
    """传动1：1 号位技能移到 2 号位；传动2：移到 3 号位（末尾环绕 E3）。"""
    p = _pet(data, "p", ["7070010", "7020360", "7020360", "7020360"])
    f = _pet(data, "f", ["7020360"] * 4)
    st, eng = _engine(data, p, f)
    eng._apply_gearshift()
    assert [s.move.skill_id for s in p.move_slots][:2] == ["7020360", "7070010"]
    assert [e for e in st.events if e["kind"] == "gearshift"]

    p2 = _pet(data, "p2", ["7070040", "7020360", "7020360", "7020360"])
    st2, eng2 = _engine(data, p2, f)
    eng2._apply_gearshift()
    assert [s.move.skill_id for s in p2.move_slots][2] == "7070040"


def test_qiaobian_morphs_slot(data):
    """同频使用后变成随机魔攻技能（能耗-1）。"""
    p = _pet(data, "p", ["7021220", "7020360"])
    f = _pet(data, "f", ["7020360"] * 2)
    st, eng = _engine(data, p, f)
    slot = p.move_slots[0]
    eng._apply_qiaobian("player", slot)
    assert slot.move.skill_id != "7021220"
    assert slot.move.category == "magic"
    ev = [e for e in st.events if e["kind"] == "qiaobian"]
    assert ev and ev[-1]["from"] == "7021220" and ev[-1]["pool_size"] > 100


def test_qiaobian_after_real_action(data):
    """真实走一步：同频使用后槽位已被替换。"""
    from roco_arena.engine.state import Action
    p = _pet(data, "p", ["7021220", "7020360", "7020360", "7020360"])
    f = _pet(data, "f", ["7020360"] * 4)
    st, eng = _engine(data, p, f)
    eng.step(Action(kind="move", move_slot=0), Action(kind="move", move_slot=0))
    assert p.move_slots[0].move.skill_id != "7021220"
    assert [e for e in st.events if e["kind"] == "qiaobian"]


def test_gearshift_applied_at_turn_start(data):
    """真实走一步：回合开始传动生效（本回合行动前槽位已变化）。"""
    from roco_arena.engine.state import Action
    p = _pet(data, "p", ["7070010", "7020360", "7020360", "7020360"])
    f = _pet(data, "f", ["7020360"] * 4)
    st, eng = _engine(data, p, f)
    eng.step(Action(kind="move", move_slot=0), Action(kind="move", move_slot=0))
    assert [s.move.skill_id for s in p.move_slots][1] == "7070010"
    assert [e for e in st.events if e["kind"] == "gearshift"]


def test_gearshift_wrap_moves_skill_only_once(data):
    """末尾环绕（4 号位传动1）只移动一次到 1 号位，不能在低位再次被循环处理。"""
    p = _pet(data, "p", ["7020360", "7020360", "7020360", "7070170"])
    f = _pet(data, "f", ["7020360"] * 4)
    st, eng = _engine(data, p, f)
    eng._apply_gearshift()
    assert [s.move.skill_id for s in p.move_slots][0] == "7070170"
    assert [s.move.skill_id for s in p.move_slots].count("7070170") == 1
