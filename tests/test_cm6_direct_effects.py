"""cast_moment=6 的无条件技能效果回归（E0 desc 锚定）。

覆盖此前被统一记为 effect_deferred 的四类直接效果：
- 飞羽 7150260：驱散敌方 1 种增益（1004054，order4 type2）。
- 消毒法 7021070：驱散敌方 5 层增益（1004052，参数位控制层数）。
- 星陨状态技：超维投射 7190280 / 星轨裂变 7190290 / 超新星馈赠 7190310。
- 赤子之心 7160180：order142 自施加，需在 order64 消耗前落地。
- order63 技能：过敏原 7120280、耍赖 7160390、心灵洞悉 7190320。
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


def _add(data, pet, bid: str, stacks: int = 1) -> None:
    bdef = data.buffs[bid]
    base = data.buff_bases[str((bdef.get("buff_base_ids") or [None])[0])]
    bm.apply_buff(pet, bdef, base, stacks=stacks, source_uid=pet.instance_id)


def _no_deferred(st, *eids: str) -> None:
    bad = [e for e in st.events
           if e.get("kind") == "effect_deferred"
           and str(e.get("effect_id")) in set(eids)]
    assert not bad, bad


def test_feiyu_7150260_dispels_one_positive_buff_type(data):
    """飞羽「驱散敌方1种增益」：只移除 1 种，不逐种各扣 1 层。"""
    a = make_pet(data, SPECIES, "a", ["7150260"], hp=5000, energy=10)
    b = make_pet(data, SPECIES, "b", [PLAIN], hp=50000, energy=10)
    st, eng = make_battle(data, a, b)
    _add(data, b, "20010010", 2)           # 物攻+20%
    _add(data, b, "20010020", 2)           # 魔攻+20%
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert bm.get_buff(b, "20010010") is None
    assert bm.get_buff(b, "20010020") is not None
    assert bm.get_buff(b, "20010020").stacks == 2
    _no_deferred(st, "1004054", "1051001")


def test_disinfect_7021070_dispels_five_layers_total(data):
    """消毒法「驱散敌方5层增益」：总层数封顶 5，不是把每种 buff 清空。"""
    a = make_pet(data, SPECIES, "a", ["7021070"], hp=5000, energy=10)
    b = make_pet(data, SPECIES, "b", [PLAIN], hp=50000, energy=10)
    st, eng = make_battle(data, a, b)
    _add(data, b, "20010010", 10)
    eng.step(Action("move", move_slot=0), Action("gather"))
    inst = bm.get_buff(b, "20010010")
    assert inst is not None and inst.stacks == 5


@pytest.mark.parametrize("move_id,stacks", [
    ("7190280", 4),      # 超维投射
    ("7190290", 2),      # 星轨裂变
])
def test_status_star_fall_skills_apply_direct_marks(data, move_id, stacks):
    """status 技的 cm=6 星陨直接引用必须落地到敌方。"""
    a = make_pet(data, SPECIES, "a", [move_id], hp=5000, energy=10)
    b = make_pet(data, SPECIES, "b", [PLAIN], hp=50000, energy=10)
    st, eng = make_battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    mark = bm.get_buff(b, "20940010")
    assert mark is not None and mark.stacks == stacks
    _no_deferred(st, "20940010")


def test_supernova_gift_7190310_grows_stacks_each_use(data):
    """超新星馈赠：首次 2 层，第二次使用再赋予 3 层（累计 5）。"""
    a = make_pet(data, SPECIES, "a", ["7190310"], hp=5000, energy=10)
    b = make_pet(data, SPECIES, "b", [PLAIN], hp=50000, energy=10)
    st, eng = make_battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert bm.get_buff(b, "20940010").stacks == 2
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert bm.get_buff(b, "20940010").stacks == 5
    _no_deferred(st, "20940010")


def test_chizi_7160180_self_payload_before_order64(data):
    """赤子之心：order142 payload 在 order64 前落地 → 全技能能耗-2 当回合生效。"""
    a = make_pet(data, SPECIES, "a", ["7160180", "7050410"],
                 hp=5000, energy=10)
    b = make_pet(data, SPECIES, "b", [PLAIN], hp=50000, energy=10)
    st, eng = make_battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert bm.get_buff(a, "21420040") is not None
    assert bm.get_buff(a, "20640910") is not None
    assert bm.get_buff(a, "20320224").stacks == 2
    assert eng._energy_cost(a, data.moves["7050410"], a.move_slots[1]) == 0
    _no_deferred(st, "21420040")


def test_order63_allergen_7120280_combo_bonus(data):
    """过敏原：敌方有中毒时，本次技能由 1 连击变 3 连击。"""
    a = make_pet(data, SPECIES, "a", ["7120280"], hp=5000, energy=10)
    b = make_pet(data, SPECIES, "b", [PLAIN], hp=50000, energy=10)
    st, eng = make_battle(data, a, b)
    _add(data, b, "20070010", 1)          # 中毒
    eng.step(Action("move", move_slot=0), Action("gather"))
    used = [e for e in st.events if e.get("kind") == "move_used"]
    assert used and used[-1]["segments"] == 3
    _no_deferred(st, "20630240")


def test_order63_prank_7160390_combo_bonus(data):
    """耍赖：自己有减益时，本次技能由 2 连击变 3 连击。"""
    a = make_pet(data, SPECIES, "a", ["7160390"], hp=5000, energy=10)
    b = make_pet(data, SPECIES, "b", [PLAIN], hp=50000, energy=10)
    st, eng = make_battle(data, a, b)
    _add(data, a, "20010040", 1)          # 自身魔攻-10%（减益）
    eng.step(Action("move", move_slot=0), Action("gather"))
    used = [e for e in st.events if e.get("kind") == "move_used"]
    assert used and used[-1]["segments"] == 3
    _no_deferred(st, "20630230")


def test_order63_mind_insight_7190320_star_equals_marks(data):
    """心灵洞悉：敌方有 3 层风起印记 → 获得 3 层星陨印记。"""
    a = make_pet(data, SPECIES, "a", ["7190320"], hp=5000, energy=10)
    b = make_pet(data, SPECIES, "b", [PLAIN], hp=50000, energy=10)
    st, eng = make_battle(data, a, b)
    _add(data, b, "20210040", 3)          # 风起印记（watched 列表成员）
    eng.step(Action("move", move_slot=0), Action("gather"))
    star = bm.get_buff(b, "20940010")
    assert star is not None and star.stacks == 3
    _no_deferred(st, "20630040")
