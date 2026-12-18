"""BRT_SKILL（reduce_type=12）在行动后的消耗回归。

锚点：
- 沙滩节拍 200333「使用水系技能后，下次行动草系技能能耗-3」→ buff 20642290
  必须在本次水系行动后保留、下一次草系行动后消失，不能变成永久 -3。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from roco_arena.engine import (
    BattleEngine, BattleState, CombatantState, EngineData, FieldState,
    MoveSlot, SideState, StatBlock,
)
from roco_arena.engine import buffs as bufmod
from roco_arena.engine.state import Action


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _pet(data, uid, moves):
    return CombatantState(
        instance_id=uid, species_id="3001", name=uid, level=60, elements=[],
        ability_id="none",
        base_stats=StatBlock(hp=1000, atk=100, defense=100,
                             spatk=100, spdef=100, speed=200),
        hp=1000, max_hp=1000, energy=10, max_energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def test_beach_rhythm_next_grass_cost_then_expires(data):
    a = _pet(data, "a", ["7050380", "7030100"])   # 激流（水）→ 疯狂生长（草）
    a.ability_id = "200333"
    b = _pet(data, "b", ["7020360"])
    st = BattleState(battle_id="brt", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "攻", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "守", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()

    eng.step(Action("move", move_slot=0), Action("gather"))
    buff = bufmod.get_buff(a, "20642290")
    assert buff is not None and buff.stacks == 1
    grass = a.move_slots[1]
    assert eng._energy_cost(a, grass.move, grass) == 0   # 原 3 费 - 3

    eng.step(Action("move", move_slot=1), Action("gather"))
    assert bufmod.get_buff(a, "20642290") is None
    assert eng._energy_cost(a, grass.move, grass) == 3
    consumed = [e for e in st.events if e["kind"] == "skill_buff_consumed"
                and e.get("buff_id") == "20642290"]
    assert consumed and consumed[0]["remaining"] == 0
