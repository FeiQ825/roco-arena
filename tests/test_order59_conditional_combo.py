"""order59 条件连击变体：疾风刺先手 / 反击拳后手。"""

from __future__ import annotations

import pytest

from roco_arena.engine import EngineData
from roco_arena.engine.state import Action
from tests.helpers import make_battle, make_pet

SPECIES = "3097"
PLAIN = "7020360"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def test_jifengci_7150090_first_strike_three_segments(data):
    a = make_pet(data, SPECIES, "a", ["7150090"], hp=5000, energy=10)
    b = make_pet(data, SPECIES, "b", [PLAIN], hp=50000, energy=10)
    a.base_stats.speed = 200
    b.base_stats.speed = 10
    st, eng = make_battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    used = [e for e in st.events if e.get("kind") == "move_used"]
    assert used and used[-1]["move_id"] == "7150090"
    assert used[-1]["segments"] == 3
    assert not any(e.get("kind") == "effect_deferred"
                   and e.get("effect_id") == "1059003" for e in st.events)


def test_fanji_7140100_second_strike_three_segments(data):
    a = make_pet(data, SPECIES, "a", ["7140100"], hp=5000, energy=10)
    b = make_pet(data, SPECIES, "b", [PLAIN], hp=50000, energy=10)
    a.base_stats.speed = 10
    b.base_stats.speed = 200
    st, eng = make_battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    used = [e for e in st.events
            if e.get("kind") == "move_used" and e.get("side") == "player"]
    assert used and used[-1]["move_id"] == "7140100"
    assert used[-1]["segments"] == 3
    assert not any(e.get("kind") == "effect_deferred"
                   and e.get("effect_id") == "1059004" for e in st.events)
