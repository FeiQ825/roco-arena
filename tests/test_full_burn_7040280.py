"""充分燃烧 7040280：灼烧翻倍并触发一次灼烧伤害，不再误设敌方 HP=2%。"""

from __future__ import annotations

import pytest

from roco_arena.engine import EngineData
from roco_arena.engine import buffs as bm
from roco_arena.engine.state import Action
from tests.helpers import make_battle, make_pet

SPECIES = "3097"
PLAIN = "7020360"
BURN = "20070020"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def test_full_burn_doubles_and_triggers_burn_damage(data):
    a = make_pet(data, SPECIES, "a", ["7040280"], hp=5000, energy=10)
    b = make_pet(data, SPECIES, "b", [PLAIN], hp=50000, energy=10)
    st, eng = make_battle(data, a, b)
    bdef = data.buffs[BURN]
    bm.apply_buff(b, bdef, data.buff_bases[str(bdef["buff_base_ids"][0])],
                  stacks=3, source_uid=a.instance_id)
    eng.step(Action("move", move_slot=0), Action("gather"))
    # 3 → 翻倍 6，立即触发 6×2% = 12% 最大生命（6000）；回合末再正常结算一次后
    # 灼烧衰减回 3 层，因此最终 HP=50000-6000-6000=38000，且不是 2% 的 1000。
    assert b.hp == 38000
    assert b.statuses.get("burn", 0) == 3
    trig = [e for e in st.events if e.get("kind") == "burn_triggered"]
    assert len(trig) == 1
    assert trig[0]["stacks_before"] == 3 and trig[0]["stacks_after"] == 6
    assert trig[0]["damage"] == 6000
    assert not any(e.get("kind") == "effect_deferred"
                   and e.get("effect_id") == "1053028" for e in st.events)


def test_full_burn_without_burn_does_not_set_hp(data):
    a = make_pet(data, SPECIES, "a", ["7040280"], hp=5000, energy=10)
    b = make_pet(data, SPECIES, "b", [PLAIN], hp=50000, energy=10)
    st, eng = make_battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert b.hp == 50000
    assert not any(e.get("kind") == "burn_triggered" for e in st.events)
