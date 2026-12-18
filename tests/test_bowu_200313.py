"""博物 200313 回归：在场光环 20920250 → 敌方 20490400 → 解除其伪装。

数据链（E0 表结构）：
  特性 200313 博物 → buff 20920250（order92 光环 [20490400],[2]）
  → 敌方每回合挂 20490400（order49 [1004109],[1],...）
  → 敌方行动后经 order49_mark_payloads 执行 effect 1004109（type1 驱散
    [20500050 隐藏, 20990010]）→ 移除其隐藏/伪装 buff。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import EngineData
from roco_arena.engine import buffs as bm
from roco_arena.engine.state import Action
from tests.helpers import make_pet, make_battle


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _apply(data, pet, bid):
    bdef = data.buffs[bid]
    base = data.buff_bases[str(bdef["buff_base_ids"][0])]
    bm.apply_buff(pet, bdef, base, stacks=1, source_uid="x")


def test_bowu_aura_marks_enemy_and_dispels_disguise(data):
    a = make_pet(data, "3740", "a", ["7020360"], hp=5000, ability_id="200313")
    b = make_pet(data, "3001", "b", ["7020360"], hp=5000)
    st, eng = make_battle(data, a, b)
    _apply(data, b, "20500050")                       # 敌方处于「隐藏」
    assert any(x.buff_id == "20500050" for x in b.active_buffs)
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    # 博物在场光环把 20490400 挂到敌方
    assert any(e.get("kind") == "aura_applied"
               and e.get("buff_id") == "20490400"
               and e.get("side") == "opponent" for e in st.events)
    # 敌方行动后，隐藏 20500050 被 1004109 驱散
    assert not any(x.buff_id == "20500050" for x in b.active_buffs)
    disp = [e for e in st.events if e.get("kind") == "buff_dispelled"
            and e.get("effect_id") == "1004109"]
    assert disp and disp[-1]["buff_id"] == "20500050"
