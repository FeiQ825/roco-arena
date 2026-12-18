"""灯笼果 7030660（2026-12-18 新增技能）：「己方场下能量最少的精灵回复5能量」。

E0 数据链：
  SKILL_CONF 7030660 skills → buff 20176200 → base 2017620（order 17）
  params [1019005], [10000], [100], [0], [1, 1]
  → 1019005 = effect order 19 获得 5 能量；第 3 组 100 = 目标选择器
    「己方场下能量最少的精灵」（desc 锚定）。

修复前：buff 20176200 被挂到敌方（skill target_type=1 → ctx.target），
且 order17 的 effect payload 在 DSL 里被跳过 → 场下谁都拿不到 +5。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine.state import Action

FILLER = "7020360"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, moves, energy=10):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        ability_id=None,
        base_stats=StatBlock(hp=600, atk=100, defense=100, spatk=100,
                             spdef=100, speed=50),
        hp=600, max_hp=600, energy=energy, max_energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def _battle(data, team_a, team_b):
    st = BattleState(battle_id="tlf", mode_id="1001")
    st.sides["player"] = SideState("player", "A", team_a, 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", team_b, 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_lantern_fruit_heals_lowest_energy_bench(data):
    a = _mk(data, "a", ["7030660"], energy=10)
    b1 = _mk(data, "b1", [FILLER], energy=2)     # 能量最少
    b2 = _mk(data, "b2", [FILLER], energy=7)
    foe = _mk(data, "foe", [FILLER], energy=10)
    st, eng = _battle(data, [a, b1, b2], [foe])
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert b1.energy == 7                          # 2 + 5
    assert b2.energy == 7                          # 不被选
    assert foe.energy == 10                        # 敌方不受影响
    assert a.energy == 9                           # 只扣技能能耗 1
    # 载体挂施法者，不挂敌方
    assert "20176200" in {b.buff_id for b in a.active_buffs}
    assert "20176200" not in {b.buff_id for b in foe.active_buffs}
    assert any(e.get("kind") == "dsl_ref_effect" and e.get("target") == "b1"
               for e in st.events)


def test_lantern_fruit_no_bench_is_noop(data):
    a = _mk(data, "a", ["7030660"], energy=10)
    foe = _mk(data, "foe", [FILLER], energy=10)
    st, eng = _battle(data, [a], [foe])
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert a.energy == 9 and foe.energy == 10
    assert any(e.get("kind") == "dsl_selector_no_target" for e in st.events)


def test_lantern_fruit_caps_at_max_energy(data):
    a = _mk(data, "a", ["7030660"], energy=10)
    b1 = _mk(data, "b1", [FILLER], energy=8)
    foe = _mk(data, "foe", [FILLER], energy=10)
    st, eng = _battle(data, [a, b1], [foe])
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert b1.energy == 10                         # 8 + 5 封顶 10
