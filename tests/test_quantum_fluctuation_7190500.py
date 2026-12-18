"""量子涨落 7190500（order40 cond [2,0]）：若敌方没有星陨印记 → 敌方获得 3 层。

desc（E0）：「造成物伤，若敌方没有星陨印记，则敌方获得 3 层星陨印记。」
数据：技能自带 buff 20401070（order40 `[20940010,20940011],[2,0],
[20940010×3],[1],[2],[1]`）。实现落在 star_fall.yaml `grant_if_absent`
（按命中前是否带印记判断）。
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


def _battle(data):
    a = make_pet(data, "3616", "a", ["7190500"], hp=5000)
    b = make_pet(data, "3001", "b", ["7020360"], hp=5000)
    return a, b, *make_battle(data, a, b)


def test_quantum_fluctuation_grants_3_star_marks_when_absent(data):
    a, b, st, eng = _battle(data)
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    inst = bm.get_buff(b, "20940010")
    assert inst is not None and inst.stacks == 3
    assert any(e.get("kind") == "star_fall_grant"
               and e.get("condition") == "absent"
               and e.get("stacks") == 3 for e in st.events)


def test_quantum_fluctuation_does_not_grant_when_enemy_has_mark(data):
    """敌方已有星陨印记 → 条件不成立，不再加 3 层（幻系也不消耗）。"""
    a, b, st, eng = _battle(data)
    mark = data.buffs["20940010"]
    base = data.buff_bases[str(mark["buff_base_ids"][0])]
    bm.apply_buff(b, mark, base, stacks=1, source_uid="x")
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    inst = bm.get_buff(b, "20940010")
    assert inst is not None and inst.stacks == 1
    assert not any(e.get("kind") == "star_fall_grant"
                   and e.get("condition") == "absent" for e in st.events)
