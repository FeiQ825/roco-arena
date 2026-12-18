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
