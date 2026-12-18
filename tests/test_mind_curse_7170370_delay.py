"""冥暗诅咒 7170370：下回合末回复 3 能量，不在当前回合末生效。"""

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


def test_mind_curse_restores_energy_on_next_turn_end(data):
    a = make_pet(data, SPECIES, "a", ["7170370"], hp=5000, energy=10)
    b = make_pet(data, SPECIES, "b", [PLAIN], hp=50000, energy=10)
    st, eng = make_battle(data, a, b)
    # 敌方使用 0 费且不回能的占位技能，避免 gather 回能干扰观测。
    wait = Action("wait")
    eng.step(Action("move", move_slot=0), wait)
    assert b.energy == 5                    # 10 - 5，尚未到下回合末
    assert bm_has(b, "20173820") is True
    eng.step(wait, wait)
    assert b.energy == 8                    # 下回合末 +3
    gained = [e for e in st.events
              if e.get("kind") == "energy_gained"
              and e.get("effect_id") == "1019053"]
    assert len(gained) == 1 and gained[0]["amount"] == 3
    eng.step(wait, wait)
    assert b.energy == 8                    # 不会重复回能


def bm_has(pet, buff_id: str) -> bool:
    return any(b.buff_id == buff_id for b in pet.active_buffs)
