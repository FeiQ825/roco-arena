"""重组 7190460：下一次攻击额外造成 100% 幻系伤害（应对变体 300%）。

官方链（E0 表）：
  7190460 → buff 20642030（base 2064203, order64 op3, payload 1001030, trigger 9）
  7190461 → buff 20642040（base 2064204, payload 1001030×3 → 300%）
  effect 1001030（order1）：params[6]=10000bp、params[7]=20（幻系）。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import EngineData
from roco_arena.engine import buffs as bm
from roco_arena.engine.state import Action
from tests.helpers import make_battle, make_pet


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _battle(data, moves):
    a = make_pet(data, "3006", "a", moves)
    b = make_pet(data, "3002", "b", ["7020360"])
    # 沙包加厚：300% 变体要能完整打出 3 段（真实面板会被第 1 段打死）
    b.max_hp = b.hp = 5000
    st, eng = make_battle(data, a, b)
    return st, eng, a, b


def test_recombination_pends_until_next_attack(data):
    st, eng, a, b = _battle(data, ["7190460", "7020360"])
    # 第一回合：使用重组（变化技）→ 只挂 buff，不追加伤害
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert any(x.buff_id == "20642030" for x in a.active_buffs)
    assert not [e for e in st.events if e.get("kind") == "extra_element_damage"]
    hp = b.hp

    # 第二回合：普通攻击 → 触发追加幻系伤害，并消耗重组 buff
    eng.step(Action("move", move_slot=1), Action("gather"))
    extra = [e for e in st.events if e.get("kind") == "extra_element_damage"]
    assert len(extra) == 1
    assert extra[0]["element"] == "幻"
    assert extra[0]["bp"] == 10000
    assert extra[0]["damage"] > 0
    assert b.hp < hp
    assert not any(x.buff_id == "20642030" for x in a.active_buffs)
    assert any(e.get("kind") == "order64_next_attack_consumed" for e in st.events)


def test_recombination_counter_variant_is_three_hits(data):
    """应对！重组（20642040）payload 重复 3 次 = 300%。"""
    st, eng, a, b = _battle(data, ["7020360"])
    bm.apply_buff(a, data.buffs["20642040"], data.buff_bases["2064204"], stacks=1,
                  source_uid=a.instance_id)
    eng.step(Action("move", move_slot=0), Action("gather"))
    extra = [e for e in st.events if e.get("kind") == "extra_element_damage"]
    assert len(extra) == 3
    assert sum(e["damage"] for e in extra) > 0
    assert not any(x.buff_id == "20642040" for x in a.active_buffs)


def test_recombination_counter_chain_via_defense(data):
    """整链：重组应对敌方守护技 → 变体 7190461 → 下次攻击 3 段。"""
    a = make_pet(data, "3006", "a", ["7190460", "7020360"])
    b = make_pet(data, "3002", "b", ["7000320"])
    b.max_hp = b.hp = 5000
    st, eng = make_battle(data, a, b)

    # 第一回合：a 用重组，b 用防御 → 应对成功，执行应对！重组 7190461
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    assert any(e.get("kind") == "counter_success" and e.get("side") == "player"
               for e in st.events)
    assert any(e.get("kind") == "counter_mode"
               and e.get("variant_id") == "7190461" for e in st.events)
    assert any(x.buff_id == "20642040" for x in a.active_buffs)

    # 第二回合：普通攻击 → 3 段追加幻系伤害
    eng.step(Action("move", move_slot=1), Action("gather"))
    extra = [e for e in st.events if e.get("kind") == "extra_element_damage"]
    assert len(extra) == 3
    assert not any(x.buff_id == "20642040" for x in a.active_buffs)
