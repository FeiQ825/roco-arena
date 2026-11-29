"""模式 profile 接引擎：BattleEngine 按官方 BATTLE_CONF 流程行初始化（单元D）。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _state(mode_id: str, data) -> BattleState:
    st = BattleState(battle_id="t", mode_id=mode_id)
    a = CombatantState(instance_id="p-1", species_id="3001", name="喵喵", level=60,
                       elements=[], base_stats=StatBlock(hp=400, atk=66, defense=49,
                       spatk=66, spdef=91, speed=33), hp=400, max_hp=400,
                       energy=10, max_energy=10,
                       move_slots=[MoveSlot(next(iter(data.moves.values())), 0)])
    b = CombatantState(instance_id="e-1", species_id="3002", name="水蓝蓝", level=60,
                       elements=[], base_stats=StatBlock(hp=400, atk=35, defense=56,
                       spatk=76, spdef=79, speed=51), hp=400, max_hp=400,
                       energy=10, max_energy=10,
                       move_slots=[MoveSlot(next(iter(data.moves.values())), 0)])
    st.sides["player"] = SideState("player", "攻", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "守", [b], 0, 4)
    st.field = FieldState()
    return st


def test_mode_profile_lookup(data):
    """闪耀大赛（pvp_mode_id 1001 → battle_config 340001）profile 命中。"""
    eng = BattleEngine(_state("1001", data), data, seed=1)
    assert eng.mode_profile is not None
    assert eng.mode_profile["pvp_mode_id"] == "1001"
    assert eng.mode_profile["battle"]["max_round"] == 50
    assert eng.max_turns == 50


def test_mode_profile_by_name_and_config(data):
    eng = BattleEngine(_state("闪耀大赛", data), data, seed=1)
    assert eng.mode_profile is not None
    eng2 = BattleEngine(_state("340002", data), data, seed=1)   # 命运对决 battle_config
    assert eng2.mode_profile is not None
    assert eng2.mode_profile["name_zh"] == "命运对决"


def test_unknown_mode_falls_back(data):
    eng = BattleEngine(_state("nonexistent-mode", data), data, seed=1)
    assert eng.mode_profile is None
    assert eng.max_turns == 50  # 配置缺省


def test_six_pvp_profiles_present(data):
    profiles = data.battle_modes
    ids = {m.get("pvp_mode_id") for m in profiles}
    assert {"1001", "2001", "3001", "4001", "5001", "6001"} <= ids
