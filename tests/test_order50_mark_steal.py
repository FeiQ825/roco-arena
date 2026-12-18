"""order 50 印记池偷取（2026-12 补齐）。

E0 desc 锚点：
- 200256 特殊清洁场景「回合结束时偷取敌方1层印记」→ order17 base 2017153
  [1050010],[10000],[2]（目标码 2 = 敌方）
- 7130340 拟寄生「造成魔伤，偷取敌方1层印记」→ effect 1050010
  [0],[0],[0],[28 个印记 id 池],[1],[0],[1]（p4=1 = 1 层）
- 7130291 应对！翅刃「…驱散敌方所有印记，应对状态：改为偷取印记」
  → effect 1050009（同池，p4=90 = 全部）；普通 7130290 走 1004137 驱散
- 1050011 焚烧烙印（p3=标记 buff 20011578）仍走原有「驱散双方存入标记」分支
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buffs as bm
from roco_arena.engine.state import Action

FILLER = "7020360"
STAR = "20940010"      # 星陨印记（受击会被消耗，用于回合末测试）
WIND = "20210040"      # 风起印记（伤害不消耗，用于技能偷取测试）
WIND_BASE = "2021004"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, ability=None, move=FILLER):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=600, atk=100, defense=100, spatk=100,
                             spdef=100, speed=50),
        hp=600, max_hp=600, energy=10, max_energy=10,
        move_slots=[MoveSlot(data.moves[move], 0)],
    )


def _battle(data, a, b):
    st = BattleState(battle_id="t50", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def _buffs(pet):
    return {x.buff_id: x.stacks for x in pet.active_buffs}


def test_special_cleaning_steals_one_enemy_mark_at_turn_end(data):
    a = _mk(data, "a", ability="200256")
    b = _mk(data, "b")
    st, eng = _battle(data, a, b)
    bm.apply_buff(b, data.buffs[STAR], data.buff_bases["2094001"], stacks=2)
    eng._turn_end()
    assert _buffs(b).get(STAR) == 1
    assert _buffs(a).get(STAR) == 1
    assert any(e.get("kind") == "marks_stolen" for e in st.events)


def test_parasitoid_skill_steals_one_layer(data):
    a = _mk(data, "a", move="7130340")
    b = _mk(data, "b")
    st, eng = _battle(data, a, b)
    bm.apply_buff(b, data.buffs[WIND], data.buff_bases[WIND_BASE], stacks=3)
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert _buffs(b).get(WIND) == 2
    assert _buffs(a).get(WIND) == 1


def test_counter_wing_blade_steals_all_enemy_marks(data):
    a = _mk(data, "a", move="7130291")
    b = _mk(data, "b")
    st, eng = _battle(data, a, b)
    bm.apply_buff(b, data.buffs[WIND], data.buff_bases[WIND_BASE], stacks=3)
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert WIND not in _buffs(b)
    assert _buffs(a).get(WIND) == 3


def test_no_enemy_marks_is_noop(data):
    a = _mk(data, "a", ability="200256")
    b = _mk(data, "b")
    st, eng = _battle(data, a, b)
    eng._turn_end()
    ev = [e for e in st.events if e.get("kind") == "marks_stolen"]
    assert ev and ev[-1]["layers"] == 0
    assert STAR not in _buffs(a)
