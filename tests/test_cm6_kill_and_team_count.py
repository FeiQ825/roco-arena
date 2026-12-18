"""cast_moment=6 的 order46 击败触发与 order40 双方计数回归。"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buffs as bm
from roco_arena.engine.state import Action
from tests.helpers import make_battle, make_pet

SPECIES = "3097"
PLAIN = "7020360"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid: str, moves):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        base_stats=StatBlock(hp=600, atk=100, defense=100, spatk=100,
                             spdef=100, speed=50),
        hp=600, max_hp=600, energy=10, max_energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def _add(data, pet, bid: str, stacks: int = 1) -> None:
    bdef = data.buffs[bid]
    base = data.buff_bases[str((bdef.get("buff_base_ids") or [None])[0])]
    bm.apply_buff(pet, bdef, base, stacks=stacks, source_uid=pet.instance_id)


def _kill_run(data, move_id: str, energy: int = 10):
    a = make_pet(data, SPECIES, "a", [move_id], hp=5000, energy=energy)
    b = make_pet(data, SPECIES, "b", [PLAIN], hp=1, energy=10)
    st, eng = make_battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    return st, a, b


def test_kill_trigger_devour_7020590_restores_six_energy(data):
    """吞噬：击败敌方回复 6 能量（6 能耗后 4→10）。"""
    st, a, b = _kill_run(data, "7020590")
    assert b.fainted and a.energy == 10
    assert any(e.get("kind") == "kill_trigger_effect"
               and e.get("effect_id") == "1019006" for e in st.events)


def test_kill_trigger_opportunist_7180340_adds_combo_buff(data):
    """趁火打劫：击败敌方后获得永久连击 buff 20450120。"""
    st, a, _b = _kill_run(data, "7180340")
    assert bm.get_buff(a, "20450120") is not None
    assert any(e.get("kind") == "kill_trigger_buff"
               and e.get("buff_id") == "20450120" for e in st.events)


def test_kill_trigger_collapse_7190230_adds_seven_magic_up(data):
    """坍缩：击败敌方后获得 7 层魔攻+10%（共 +70%）。"""
    st, a, _b = _kill_run(data, "7190230")
    inst = bm.get_buff(a, "20010020")
    assert inst is not None and inst.stacks == 7
    assert sum(1 for e in st.events
               if e.get("kind") == "kill_trigger_buff"
               and e.get("buff_id") == "20010020") == 7


def test_moonlight_ensemble_7160280_counts_both_teams_cute(data):
    """月光合奏：双方队伍所有精灵的萌化层数都计入连击（3 层 → 4 连击）。"""
    main = _mk(data, "main", ["7160280"])
    ally = _mk(data, "ally", [PLAIN])
    foe1 = _mk(data, "foe1", [PLAIN])
    foe2 = _mk(data, "foe2", [PLAIN])
    foe3 = _mk(data, "foe3", [PLAIN])
    st = BattleState(battle_id="t7160280", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [main, ally], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [foe1, foe2, foe3], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    _add(data, ally, "21020040", 1)
    _add(data, foe1, "21020040", 1)
    _add(data, foe2, "21020040", 1)
    eng.step(Action("move", move_slot=0), Action("gather"))
    used = [e for e in st.events if e.get("kind") == "move_used"]
    assert used and used[-1]["segments"] == 4
    assert not any(e.get("kind") == "effect_deferred"
                   and e.get("effect_id") == "20400390" for e in st.events)
