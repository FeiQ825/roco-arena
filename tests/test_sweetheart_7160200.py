"""甜心续航 7160200：自己和敌方获得萌化，并各回复 40% 生命。

官方目标证据（aoe BinData SKILL_CONF 旧字段 result_target_type，与当前版
desc/effect 序列一致）：21020040[2→敌方, 1→自己] / 21420050[1→自己] /
21420060[2→敌方]；当前版 schema 移除了 result_target_type，导入时仅对
desc + 引用序列完全一致的技能做回填。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import EngineData
from roco_arena.engine import buffs as bm
from roco_arena.engine.state import Action
from tests.helpers import make_battle, make_pet

SPECIES = "3001"      # 喵喵：无退化形态，便于验证 40% 治疗数值
SWEET = "7160200"     # 甜心续航
PLAIN = "7020360"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _battle(data):
    a = make_pet(data, SPECIES, "a", [SWEET], hp=600, energy=10)
    b = make_pet(data, SPECIES, "b", [PLAIN], hp=600, energy=10)
    a.hp, b.hp = 100, 100
    a.base_stats.speed = 200
    b.base_stats.speed = 10
    return make_battle(data, a, b)


def test_sweetheart_7160200_dual_moe_and_heals(data):
    """双方各 1 层萌化；自己立即回 40%，敌方下次用技能回 40%。"""
    st, eng = _battle(data)
    a, b = st.sides["player"].active, st.sides["opponent"].active
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))

    assert bm.get_buff(a, "21020040") is not None
    assert bm.get_buff(a, "21020040").stacks == 1
    assert bm.get_buff(b, "21020040") is not None
    assert bm.get_buff(b, "21020040").stacks == 1

    heals = [e for e in st.events if e.get("kind") == "heal"
             and abs(float(e.get("fraction_max_hp") or 0) - 0.4) < 1e-9]
    assert any(e.get("target") == "a" and e.get("amount") == 240 for e in heals)
    assert any(e.get("target") == "b" and e.get("amount") == 240 for e in heals)

    # 21420050（自己）不得再 deferred；21420060（敌方）已挂上
    assert not any(e.get("kind") == "effect_deferred"
                   and e.get("effect_id") == "21420050" for e in st.events)
    assert not any(e.get("kind") == "effect_unresolved"
                   and e.get("effect_id") in ("21420050", "21420060")
                   for e in st.events)
    assert bm.get_buff(b, "21420060") is not None


def test_sweetheart_enemy_heal_waits_for_enemy_skill(data):
    """敌方回合聚能（不用技能）不回血；下一回合用技能时触发 40% 治疗。"""
    st, eng = _battle(data)
    a, b = st.sides["player"].active, st.sides["opponent"].active
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert a.hp == 340                       # 100 + 240（自己立即回血）
    assert b.hp == 100                       # 敌方未用技能，未回血
    assert bm.get_buff(b, "21420060") is not None

    eng.step(Action("gather"), Action("move", move_slot=0))
    assert b.hp == 340                       # 敌方用技能 → 21420060 触发 40%
