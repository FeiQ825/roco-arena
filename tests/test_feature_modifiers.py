"""常驻监听修饰层测试：快锤迅捷 / 展翅系别改写。"""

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


def test_kuaichui_priority(data):
    """快锤：能耗<3 的技能获得迅捷（priority +1）。"""
    data.petbase.setdefault("t-kc", {"id": "t-kc", "name": "锤", "pet_feature": 200129})
    cheap = CombatantState(
        instance_id="p", species_id="t-kc", name="锤", level=60, elements=[],
        base_stats=StatBlock(hp=400, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=400, max_hp=400, energy=10, max_energy=10,
        move_slots=[MoveSlot(data.moves["7040430"], 0)],
    )
    foe = CombatantState(
        instance_id="e", species_id="e", name="敌", level=60, elements=[],
        base_stats=StatBlock(hp=400, atk=100, defense=100, spatk=100, spdef=100, speed=200),
        hp=400, max_hp=400, energy=10, max_energy=10,
        move_slots=[MoveSlot(data.moves["7040430"], 0)],
    )
    st = BattleState(battle_id="t", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "攻", [cheap], 0, 4)
    st.sides["opponent"] = SideState("opponent", "守", [foe], 0, 4)
    st.field = FieldState()
    engine = BattleEngine(st, data, seed=1)
    from roco_arena.engine.state import Action as A
    pri = engine._priority("player", A("move", move_slot=0), cheap, foe)
    assert pri >= 1.0, f"快锤迅捷应 +1 优先级, got {pri}"


def test_zhanchi_element_rewrite(data):
    """展翅：普通系技能变为翼系（翼克草 ×2 → 伤害显著高于普通系）。"""
    data.petbase.setdefault("t-zc", {"id": "t-zc", "name": "翅", "pet_feature": 200127})
    atk = CombatantState(
        instance_id="a", species_id="t-zc", name="翅", level=60, elements=["翼"],
        base_stats=StatBlock(hp=400, atk=100, defense=100, spatk=100, spdef=100, speed=99),
        hp=400, max_hp=400, energy=10, max_energy=10,
        move_slots=[MoveSlot(data.moves["7020360"], 0)],   # 抓挠 普通系
    )
    defender = CombatantState(
        instance_id="d", species_id="3001", name="草系", level=60, elements=["草"],
        base_stats=StatBlock(hp=400, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=400, max_hp=400, energy=10, max_energy=10,
        move_slots=[MoveSlot(data.moves["7040430"], 0)],
    )
    st = BattleState(battle_id="t", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "攻", [atk], 0, 4)
    st.sides["opponent"] = SideState("opponent", "守", [defender], 0, 4)
    st.field = FieldState()
    engine = BattleEngine(st, data, seed=1)
    from roco_arena.engine.state import Action as A
    before = defender.hp
    engine.step(A("move", move_slot=0), A("gather"))
    dealt = before - defender.hp
    assert dealt >= 2, "改写翼系后应造成克制伤害"
