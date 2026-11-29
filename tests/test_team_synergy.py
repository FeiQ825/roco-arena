"""队伍组成联动测试（虫群鼓舞族，官方结构 E0）。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buffs as bufmod


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def test_team_bug_synergy(data):
    """虫群鼓舞 200132：队伍中每有 1 只虫系精灵，攻防速+10%/层。"""
    data.petbase.setdefault("t-own", {"id": "t-own", "name": "鼓舞者", "pet_feature": 200132})
    data.petbase.setdefault("t-b1", {"id": "t-b1", "name": "虫甲", "pet_feature": 20010014})
    data.pet_elements.setdefault("t-own", ["虫"])
    data.pet_elements.setdefault("t-b1", ["虫"])
    mv = data.moves["7040430"]

    def mk(uid, species):
        return CombatantState(
            instance_id=uid, species_id=species, name=uid, level=60, elements=["虫"],
            base_stats=StatBlock(hp=400, atk=100, defense=100, spatk=100, spdef=100, speed=50),
            hp=400, max_hp=400, energy=10, max_energy=10,
            move_slots=[MoveSlot(mv, 0)],
        )
    owner = mk("o1", "t-own")     # 虫系（自己）
    mate = mk("b1", "t-b1")       # 虫系队友
    grass = CombatantState(
        instance_id="g1", species_id="3001", name="草系", level=60, elements=["草"],
        base_stats=StatBlock(hp=400, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=400, max_hp=400, energy=10, max_energy=10,
        move_slots=[MoveSlot(mv, 0)],
    )
    foe = mk("e1", "3002")
    st = BattleState(battle_id="t", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "攻", [owner, mate, grass], 0, 4)
    st.sides["opponent"] = SideState("opponent", "守", [foe], 0, 4)
    st.field = FieldState()
    engine = BattleEngine(st, data, seed=1)

    engine.battle_start()

    applied = [e for e in st.events if e["kind"] == "team_synergy"]
    assert applied, "应触发队伍联动"
    # desc：「队伍中每有1只**其他**的虫系精灵」→ 自己不计入
    assert applied[0]["members"] == 1, "虫系成员：只算队友（自己不算）"
    marks = bufmod.get_buff(owner, "20010016")
    assert marks is not None and marks.stacks == 1, "虫群鼓舞 buff 层数=其他虫系队友数"
    # 官方倍率：每层攻防速 +10%（base param[2]=1000bp × 1 层）
    for stat in ("atk", "defense", "spatk", "spdef", "speed"):
        assert owner.stages.get(stat) == pytest.approx(0.1), f"{stat} +10%"


def test_team_synergy_no_members(data):
    """队伍无虫系 → 不触发。"""
    data.petbase.setdefault("t-own2", {"id": "t-own2", "name": "孤立鼓舞", "pet_feature": 200132})
    data.pet_elements.setdefault("t-own2", ["草"])   # 自身非虫
    solo = CombatantState(
        instance_id="s1", species_id="t-own2", name="孤立", level=60, elements=["草"],
        base_stats=StatBlock(hp=400, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=400, max_hp=400, energy=10, max_energy=10,
        move_slots=[MoveSlot(data.moves["7040430"], 0)],
    )
    foe = CombatantState(
        instance_id="e1", species_id="e1", name="敌", level=60, elements=[],
        base_stats=StatBlock(hp=400, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=400, max_hp=400, energy=10, max_energy=10,
        move_slots=[MoveSlot(data.moves["7040430"], 0)],
    )
    st = BattleState(battle_id="t2", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "攻", [solo], 0, 4)
    st.sides["opponent"] = SideState("opponent", "守", [foe], 0, 4)
    st.field = FieldState()
    engine = BattleEngine(st, data, seed=1)

    engine.battle_start()

    assert not [e for e in st.events if e["kind"] == "team_synergy"]
    assert solo.stages == {}
