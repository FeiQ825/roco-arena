"""食腐 7130310：驱散敌方印记，每层回复自己 10% 生命。"""

from __future__ import annotations

import pytest

from roco_arena.engine import EngineData
from roco_arena.engine import buffs as bm
from roco_arena.engine.state import Action
from tests.helpers import make_battle, make_pet

SPECIES = "3097"
PLAIN = "7020360"
WIND = "20210040"          # 风起印记（order 42 来源池成员）


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _add_mark(data, pet, stacks: int) -> None:
    bdef = data.buffs[WIND]
    base = data.buff_bases[str((bdef.get("buff_base_ids") or [None])[0])]
    bm.apply_buff(pet, bdef, base, stacks=stacks, source_uid=pet.instance_id)


def _run(data, foe_marks: int, own_marks: int = 0):
    a = make_pet(data, SPECIES, "a", ["7130310"], hp=5000, energy=10)
    b = make_pet(data, SPECIES, "b", [PLAIN], hp=50000, energy=10)
    st, eng = make_battle(data, a, b)
    a.hp = 2000
    if foe_marks:
        _add_mark(data, b, foe_marks)
    if own_marks:
        _add_mark(data, a, own_marks)
    eng.step(Action("move", move_slot=0), Action("gather"))
    return st, a, b


def test_eat_corpse_heals_ten_percent_per_enemy_mark(data):
    st, a, b = _run(data, foe_marks=3)
    assert bm.get_buff(b, WIND) is None
    assert a.hp == 3500                     # 2000 + 3 × 5000×10%
    heals = [e for e in st.events
             if e.get("kind") == "heal" and e.get("effect_id") == "1005010"]
    assert len(heals) == 3
    assert not any(e.get("kind") == "effect_deferred"
                   and e.get("effect_id") == "1042018" for e in st.events)


def test_eat_corpse_does_not_eat_own_marks(data):
    _st, a, b = _run(data, foe_marks=1, own_marks=2)
    assert bm.get_buff(b, WIND) is None
    assert bm.get_buff(a, WIND) is not None
    assert bm.get_buff(a, WIND).stacks == 2
    assert a.hp == 2500                     # 只按敌方 1 层回复 500


def test_eat_corpse_no_enemy_marks_is_noop(data):
    st, a, b = _run(data, foe_marks=0)
    assert a.hp == 2000
    assert not any(e.get("kind") == "heal" and e.get("effect_id") == "1005010"
                   for e in st.events)
    assert bm.get_buff(b, WIND) is None
