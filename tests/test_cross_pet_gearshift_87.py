"""order 87 跨精灵技能传递（过山车 7070290 / effect 1087001）回归。

E0 desc：过山车「使己方队伍中的所有精灵携带的技能跨精灵向下移动1个位置」。
口径：按队伍顺序把各精灵 4 个技能槽拍平，向下 1 位、末尾回卷（与传动 order115 同 E3）。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, EngineData,
                               FieldState, SideState)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine.state import Action
from tests.helpers import make_pet


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


# 无传动/巧变干扰的普通攻击技能（避免回合开始 _apply_gearshift 先打乱顺序）
_A = ["7000170", "7000180", "7000220", "7000290"]
_B = ["7000300", "7000310", "7000348", "7000349"]


def _team(data):
    """两只 4 技能精灵：A=[a1..a4]，B=[b1..b4]（技能互不相同，无传动/巧变）。"""
    a = make_pet(data, "3070", "a", _A, hp=5000)
    b = make_pet(data, "3071", "b", _B, hp=5000)
    return a, b


def test_cross_pet_gearshift_flattens_team_and_wraps(data):
    a, b = _team(data)
    before = [s.move.skill_id for s in a.move_slots] + [s.move.skill_id for s in b.move_slots]
    logs = []
    n = bo.cross_pet_gearshift(data, [a, b], log=logs.append)
    after = [s.move.skill_id for s in a.move_slots] + [s.move.skill_id for s in b.move_slots]
    assert n == 8
    # 向下 1 位：new[i] = old[i-1]，末尾回卷到 0
    assert after == [before[-1]] + before[:-1]
    assert logs and logs[-1]["kind"] == "cross_pet_gearshift"


def test_cross_pet_gearshift_crosses_pet_boundary(data):
    a, b = _team(data)
    bo.cross_pet_gearshift(data, [a, b], log=None)
    # 原来的 a1 跨过精灵边界进入 B 的 2 号位
    assert a.move_slots[1].move.skill_id == _A[0]
    # 原 b4 回卷进入 A 的 1 号位
    assert a.move_slots[0].move.skill_id == _B[3]


def test_cross_pet_gearshift_via_skill_7070290(data):
    """真实施放过山车 7070290 触发 effect 1087001 → 全队移位。"""
    a, b = _team(data)
    a.move_slots[3].move = data.moves["7070290"]        # 4 号位换成过山车
    foe = make_pet(data, "3001", "f", ["7020360"], hp=5000)
    st = BattleState(battle_id="t87", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "A", [a, b], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [foe], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    before = ([s.move.skill_id for s in a.move_slots]
              + [s.move.skill_id for s in b.move_slots])
    eng.step(Action("move", move_slot=3), Action("move", move_slot=0))
    ev = [e for e in st.events if e.get("kind") == "cross_pet_gearshift"]
    assert ev, "过山车未触发 order87 跨精灵传递"
    assert not [e for e in st.events
                if e.get("kind") in ("effect_unresolved", "unknown_effect")]
    # 过山车用后自身有「巧变」会替换所在槽，先只验证原 b4 回卷到了 A 的 1 号位
    assert a.move_slots[0].move.skill_id == before[-1]
