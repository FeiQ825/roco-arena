"""PETBASE 当前版本入库 + 逐精灵字段接线回归测试。

对账（docs/数据与解码.md）：169 只官方平衡调整（伊贝儿 HP 85→94）+250 新精灵。
逐精灵 max_energy / consume_role_hp 为官方 E0 字段。
"""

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


def test_petbase_current_version_rows(data):
    assert len(data.petbase) == 1315, "当前版本 1315 形态"


def test_official_balance_adjustment(data):
    """官方平衡调整：伊贝儿 3043 HP 种族值 85→94。"""
    row = data.petbase["3043"]
    assert row["name"] == "伊贝儿"
    assert row["hp_max_race"] == 94
    # SUM_race 由六维重算
    six = (row["hp_max_race"], row["phy_attack_race"], row["spe_attack_race"],
           row["phy_defence_race"], row["spe_defence_race"], row["speed_race"])
    assert row["SUM_race"] == sum(six)


def test_per_pet_battle_fields(data):
    """逐精灵 max_energy / consume_role_hp（E0 官方字段）。"""
    mm = data.petbase["3001"]
    assert mm["max_energy"] == 10
    assert mm["consume_role_hp"] == 1
    assert mm["base_point_limit"] == 126  # legacy 回填
    assert "pet_feature" in mm


def test_faint_loss_uses_consume_role_hp(data):
    """倒地扣格按逐精灵 consume_role_hp（官方字段），不再固定 1。"""
    a = CombatantState(
        instance_id="p-1", species_id="p-1", name="重甲", level=60, elements=[],
        base_stats=StatBlock(hp=400, atk=66, defense=49, spatk=66, spdef=91, speed=33),
        hp=400, max_hp=400, energy=10, max_energy=10,
        move_slots=[MoveSlot(next(iter(data.moves.values())), 0)],
        consume_role_hp=2,
    )
    foe = CombatantState(
        instance_id="e-1", species_id="e-1", name="对手", level=60, elements=[],
        base_stats=StatBlock(hp=400, atk=66, defense=49, spatk=66, spdef=91, speed=33),
        hp=400, max_hp=400, energy=10, max_energy=10,
        move_slots=[MoveSlot(next(iter(data.moves.values())), 0)],
    )
    st = BattleState(battle_id="t", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "攻", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "守", [foe], 0, 4)
    st.field = FieldState()
    engine = BattleEngine(st, data, seed=1)

    a.take_damage(a.hp)  # 击倒
    engine._check_side_faints("player")

    assert st.sides["player"].available_hp == 2, "consume_role_hp=2 应扣 2 格"
    mp = [e for e in st.events if e["kind"] == "mp_lost"]
    assert mp and mp[0]["amount"] == 2
