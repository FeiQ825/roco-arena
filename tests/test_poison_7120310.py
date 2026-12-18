"""投毒 7120310：使敌方获至少 2 次中毒后，攻击中毒目标时威力 +25（E0 desc）。

数据链：7120310 cast_moment=24 → 23120311（order68 监视 20070010）
→ payload 23120312（add_max=2 计数）；满 2 层 + 目标带中毒 → 本技能威力 +25
（90 → 115）。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import EngineData
from roco_arena.engine import buffs as bm
from roco_arena.engine.damage import DamageContext, DamageModel
from roco_arena.engine.state import Action
from tests.helpers import make_pet, make_battle


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _dmg(data, eng, st, a, b):
    mv = data.moves["7120310"]
    ctx = DamageContext(attacker=a, defender=b, move=mv, slot=a.move_slots[0],
                        field=st.field, data=data, rng=eng.rng,
                        enemy_team=[a], first_strike=True)
    return eng.damage_model.compute(ctx).damage


def _apply_buff(data, pet, bid, stacks=1):
    bdef = data.buffs[bid]
    base_ids = bdef.get("buff_base_ids") or []
    base = data.buff_bases.get(str(base_ids[0])) if base_ids else None
    bm.apply_buff(pet, bdef, base, stacks=stacks, source_uid="test")


def test_poison_power_needs_two_poison_events_and_poisoned_target(data):
    a = make_pet(data, "3017", "a", ["7120310"], hp=5000)
    b = make_pet(data, "3001", "b", ["7020360"], hp=5000)
    st, eng = make_battle(data, a, b)
    base = _dmg(data, eng, st, a, b)
    # 不足 2 层：不加
    _apply_buff(data, a, "23120312", 1)
    _apply_buff(data, b, "20070010", 1)
    assert _dmg(data, eng, st, a, b) == base
    # 计数到 2 但目标无中毒：不加
    a.active_buffs.clear()
    b.active_buffs.clear()
    _apply_buff(data, a, "23120312", 2)
    assert _dmg(data, eng, st, a, b) == base
    # 2 层 + 目标中毒：90 → 115（威力比 115/90）
    _apply_buff(data, b, "20070010", 1)
    boosted = _dmg(data, eng, st, a, b)
    assert boosted > base
    assert abs(boosted / base - 115 / 90) < 0.03


def test_poison_two_poison_applications_drive_counter(data):
    """实打：队友技能给敌方叠 2 次中毒 → 23120312 到 2 层 → 投毒威力 +25。"""
    a = make_pet(data, "3017", "a", ["7120310", "7000378"], hp=5000)
    b = make_pet(data, "3001", "b", ["7020360"], hp=5000)
    st, eng = make_battle(data, a, b)
    eng.step(Action("move", move_slot=1), Action("gather"))
    eng.step(Action("move", move_slot=1), Action("gather"))
    cnt = bm.get_buff(a, "23120312")
    assert cnt is not None and cnt.stacks >= 2
    poison = bm.get_buff(b, "20070010")
    assert poison is not None and poison.stacks >= 2
    from roco_arena.engine import buff_orders as bo
    assert bo.poison_skill_power_add(
        data, a, b, data.moves["7120310"]) == 25
    assert bo.poison_skill_power_add(
        data, a, b, data.moves["7020360"]) == 0
