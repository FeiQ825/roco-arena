"""当前版 skill_result 缺 buff_group_level 时，用 E0 desc 回推 order1 层数。

锚点：
- 分光 7060280「魔攻+20%，每有1个不同系别额外+10%」→ 20010020 直接 +2 层，
  20401150(order40 mode1) 再额外 +1/系别。
- 矿物置换 +120% → 12 层；仰望夜空 魔攻/魔防+70% → 7 层；
  画龙点睛 双攻+80%/速度+30 → 8/8/3 层。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import EngineData
from roco_arena.engine import buffs as bm
from roco_arena.engine.effects import EffectContext, EffectResolver
from roco_arena.engine.state import Action
from tests.helpers import make_battle, make_pet

SPECIES = "3097"
PLAIN = "7020360"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _apply_buff(data, move_id: str, effect_id: str):
    a = make_pet(data, SPECIES, "a", [move_id], hp=5000, energy=10)
    b = make_pet(data, SPECIES, "b", [PLAIN], hp=5000, energy=10)
    st, eng = make_battle(data, a, b)
    ctx = EffectContext(
        user=a, target=a, move=data.moves[move_id], slot=a.move_slots[0],
        field=st.field, data=data, rng=eng.rng, log=lambda _e: None,
        state=st, user_side="player",
    )
    EffectResolver().resolve(ctx, [{"effect_id": effect_id,
                                    "cast_moment": 11}], moment=11)
    return bm.get_buff(a, effect_id)


@pytest.mark.parametrize("move_id,effect_id,expected", [
    ("7060280", "20010020", 2),    # 分光 魔攻+20%
    ("7080490", "20010020", 12),   # 矿物置换 魔攻+120%
    ("7190480", "20010020", 7),    # 仰望夜空 魔攻+70%
    ("7190480", "20010060", 7),    # 仰望夜空 魔防+70%
    ("7100380", "20010010", 8),    # 画龙点睛 物攻+80%
    ("7100380", "20010020", 8),    # 画龙点睛 魔攻+80%
    ("7100380", "20010100", 3),    # 画龙点睛 速度+30（每级10）
])
def test_order1_buff_level_inferred_from_desc(data, move_id, effect_id, expected):
    inst = _apply_buff(data, move_id, effect_id)
    assert inst is not None and inst.stacks == expected


def test_fenguang_direct_20_plus_10_per_team_element(data):
    """分光：直接 2 层 + 2 个不同系别额外 2 层 = 4 层（+40%）。"""
    a = make_pet(data, SPECIES, "a", ["7060280"], hp=5000, energy=10,
                 elements=["火", "水"])
    b = make_pet(data, SPECIES, "b", [PLAIN], hp=5000, energy=10)
    st, eng = make_battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    inst = bm.get_buff(a, "20010020")
    assert inst is not None and inst.stacks == 4
    # 20401150 到期/后续刷新后不应重复叠加或吞掉直接基数
    eng.step(Action("gather"), Action("gather"))
    assert bm.get_buff(a, "20010020").stacks == 4
