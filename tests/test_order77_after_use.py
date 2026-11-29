"""order 77 第二行：贪心算法「使用后使敌方获得6层灼烧」。

官方数据（E0）：
  200171 → buff 20770100 → base 2077010 = [1],[-1],[1],[3],[20070020×6],[9],[2]
  params[3]=1/params[4]=-1 → 1号位；params[8]=9 目标码；params[9]=2 = 使用后
  重复 6 次即 6 层（与野火 order150 的 7×20070020 同型）
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine.state import Action

FILLER = "7020360"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, moves, ability=None):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=600, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=600, max_hp=600, energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def _battle(data, a, b):
    st = BattleState(battle_id="t77", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_rule_declares_six_payloads(data):
    a = _mk(data, "a", [FILLER] * 4, ability="200171")
    mv = data.moves[FILLER]
    assert bo.order77_after_use(data, a, mv, slot_no=0) == ["20070020"] * 6
    # 2 号位不触发
    assert bo.order77_after_use(data, a, mv, slot_no=1) == []


def test_after_use_burns_enemy(data):
    a = _mk(data, "a", [FILLER] * 4, ability="200171")
    b = _mk(data, "b", [FILLER])
    st, eng = _battle(data, a, b)
    enemy = st.sides["opponent"].active
    eng.step(Action("move", move_slot=0), Action("gather"))
    seen = [e for e in st.events if e.get("kind") == "order77_after_use"]
    assert seen and seen[-1]["target"] == "b"
    # 回合末灼烧 6 层结算后衰减为 3
    assert enemy.statuses.get("burn", 0) == 3
