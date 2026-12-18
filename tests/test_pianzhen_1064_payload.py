"""偏振 200074 / 完全偏振 280010：1064 携带技能系别 payload 必须真正施加。

旧实现：1064xxx 只记 carried_element_count，`groups[4]` payload 永不挂 →
- 偏振 200074 的 20111160..20111340（order11 该系别伤害 -40%）空转（desc：-40%）；
- 完全偏振 280010 的 20980010..20980180（order98 [-1] 标记）不落地。

本文件锚定：200074 真减伤 40%（E0 desc + order11 -4000）；280010 挂出对应系别
order98 标记（order98 自身语义仍 E4，见 docs/未解事项.md）。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import EngineData
from roco_arena.engine.damage import DamageContext, DamageModel
from roco_arena.engine.state import Action
from tests.helpers import make_pet, make_battle


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _dmg(data, eng, st, attacker, defender):
    ctx = DamageContext(attacker=attacker, defender=defender,
                        move=data.moves["7020360"],
                        slot=attacker.move_slots[0], field=st.field,
                        data=data, rng=eng.rng, enemy_team=[attacker],
                        first_strike=True)
    return eng.damage_model.compute(ctx).damage


def test_pianzhen_200074_applies_only_carried_element_buffs(data):
    """200074 偏振：携带普通系技能 → 只挂普通系 -40% buff 20111160。"""
    a = make_pet(data, "3307", "a", ["7020360"], ability_id="200074", hp=5000)
    b = make_pet(data, "3001", "b", ["7020360"], hp=5000)
    st, eng = make_battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    ids = {x.buff_id for x in a.active_buffs}
    assert "20111160" in ids            # 普通系（element code 2）
    assert "20111170" not in ids        # 没有草系技能 → 不该挂草系
    assert st is not None


def test_pianzhen_200074_reduces_matching_element_damage_40pct(data):
    """E0 desc -40%：携带普通系技能的 200074 精灵受普通系攻击伤害 ×0.6。"""
    a = make_pet(data, "3307", "a", ["7020360"], ability_id="200074", hp=5000)
    b = make_pet(data, "3001", "b", ["7020360"], hp=5000)
    st, eng = make_battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    with_buff = _dmg(data, eng, st, b, a)
    # 同面板无 buff 对照
    a2 = make_pet(data, "3307", "a2", ["7020360"], ability_id="200074", hp=5000)
    st2, eng2 = make_battle(data, a2, b)
    a2.active_buffs = []                # 去掉偏振 buff（模拟未生效）
    baseline = _dmg(data, eng2, st2, b, a2)
    assert baseline > 0 and with_buff < baseline
    assert abs(with_buff / baseline - 0.6) < 0.03


def test_wanquan_pianzhen_280010_applies_order98_element_markers(data):
    """280010 完全偏振：回合末按携带技能系别挂出 2098001x（order98）。"""
    a = make_pet(data, "5001", "a", ["7020360"], ability_id="280010", hp=5000)
    b = make_pet(data, "3001", "b", ["7020360"], hp=5000)
    st, eng = make_battle(data, a, b)
    assert not any(x.buff_id.startswith("20980") for x in a.active_buffs)
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    ids = {x.buff_id for x in a.active_buffs if x.buff_id.startswith("20980")}
    assert "20980010" in ids            # 普通系（2）→ 20980010
    assert "20980020" not in ids        # 没带草系技能
    base = data.buff_bases[str(data.buffs["20980010"]["buff_base_ids"][0])]
    assert int(base.get("buffbase_order") or 0) == 98
