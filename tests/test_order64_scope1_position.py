"""order 64 scope=1：按技能所在位次（1/2/3/4 号位）匹配。

E0 锚点：啮合传递 7070170「自己获得速度+30，本技能位于1号或3号位时额外
获得物攻+80%，传动1」→ 20640740/20640750 → order64 scope1 target -1/-3
→ payload 20010010×8（每层物攻+10%，共 +80%）。

传动会先把 7070170 向下移 1 位（末尾环绕），所以测试按移动后的位次选槽。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import EngineData
from roco_arena.engine import buffs as bm
from roco_arena.engine.state import Action
from tests.helpers import make_battle, make_pet

SPECIES = "3097"       # 灵蔓草王：无特性
SKILL = "7070170"      # 啮合传递（传动1）
PLAIN = "7020360"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _run(data, init_index: int):
    moves = [PLAIN] * 4
    moves[init_index] = SKILL
    a = make_pet(data, SPECIES, "a", moves, hp=5000, energy=10)
    b = make_pet(data, SPECIES, "b", [PLAIN], hp=5000, energy=10)
    st, eng = make_battle(data, a, b)
    # 传动1 向槽位序号+1 移动，末尾环绕
    use_slot = (init_index + 1) % 4
    eng.step(Action("move", move_slot=use_slot), Action("gather"))
    return st, a


@pytest.mark.parametrize("init_index,expected", [(3, 8), (0, None), (1, 8), (2, None)])
def test_hege_passes_attack_only_at_position_1_or_3(data, init_index, expected):
    st, a = _run(data, init_index)
    inst = bm.get_buff(a, "20010010")
    if expected is None:
        assert inst is None
    else:
        assert inst is not None and inst.stacks == expected
    assert a.energy == 9
    assert [s.move.skill_id for s in a.move_slots].count(SKILL) == 1
