"""target_code=1 技能上的 order1 自身属性 buff 目标判定。

锚点（E0 描述）：
- 嘲弄 7170240「自己获得魔攻+90%」→ 20010020×9 应挂自己，不是敌方。
- 快速移动 7020690「自己获得速度+80」→ 20010100×8 应挂自己。
- 电离爆破 7110410「敌方获得魔攻-20%」→ 20010040×2 仍挂敌方。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import EngineData
from roco_arena.engine import buffs as bm
from roco_arena.engine.state import Action
from tests.helpers import make_battle, make_pet

SPECIES = "3097"
PLAIN = "7020360"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _run(data, move_id: str):
    a = make_pet(data, SPECIES, "a", [move_id], hp=5000, energy=10)
    b = make_pet(data, SPECIES, "b", [PLAIN], hp=50000, energy=10)
    st, eng = make_battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    return st, a, b


def test_mock_7170240_self_magic_up_not_enemy(data):
    _st, a, b = _run(data, "7170240")
    assert bm.get_buff(a, "20010020") is not None
    assert bm.get_buff(a, "20010020").stacks == 9
    assert bm.get_buff(b, "20010020") is None


def test_quick_move_7020690_self_speed(data):
    _st, a, b = _run(data, "7020690")
    assert bm.get_buff(a, "20010100") is not None
    assert bm.get_buff(a, "20010100").stacks == 8
    assert bm.get_buff(b, "20010100") is None


def test_ion_blast_7110410_debuff_stays_on_enemy(data):
    _st, a, b = _run(data, "7110410")
    assert bm.get_buff(a, "20010040") is None
    # 该技能 effect cast_moment=23（每连击段）2 连击 → 2 层/段 × 2 段
    assert bm.get_buff(b, "20010040") is not None
    assert bm.get_buff(b, "20010040").stacks == 4


def test_non_stat_self_buffs_on_enemy_target_skills_stay_self(data):
    """盛开/盐水浴/超级糖果等 target_code=1 技能的自增益应挂自己。"""
    for move_id, buff_id in [
        ("7030230", "20230440"),   # 盛开：全技能威力+30
        ("7050410", "20320220"),   # 盐水浴：全技能能耗-2
        ("7160140", "21020040"),   # 超级糖果：自己获得萌化
    ]:
        _st, a, b = _run(data, move_id)
        assert bm.get_buff(a, buff_id) is not None, (move_id, buff_id)
        assert bm.get_buff(b, buff_id) is None, (move_id, buff_id)


def test_talei_7110460_self_return_and_burst_state(data):
    """踏雷：回合末返场/下回合迸发 carrier 必须挂自己，不是敌方。"""
    st, a, b = _run(data, "7110460")
    assert bm.get_buff(a, "20173030") is not None
    assert bm.get_buff(a, "20930150") is not None
    # 20171660 是 order17 载体，结算时被 DSL 消耗，不应残留在任何一方。
    assert bm.get_buff(a, "20171660") is None
    assert bm.get_buff(b, "20171660") is None
    assert bm.get_buff(b, "20173030") is None
    assert bm.get_buff(b, "20930150") is None
    # 返场标记 20480098 与迸发状态 20930150 的 DSL 引用都应落到施法者。
    for ref in ("20480098", "20930150"):
        assert any(e.get("kind") == "dsl_ref_applied"
                   and e.get("target") == "a"
                   and e.get("ref") == ref
                   for e in st.events), ref
