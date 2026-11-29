"""order 91 按层数加连击：侵蚀（敌方中毒）/ 自由飘（自身萌化）/ 多维击打（敌方星陨）。

官方数据（E0）：
  200204 侵蚀 buff base 2091001 = [20070010],[1],[21080150],[4]
  200183 自由飘 2091002 = [萌化×7],[1],[21080151×3],[1]
  7190260 多维击打 2091003 = [20940010/11],[4],[21080050],[2]
  payload 均 order108 属性码 3（连击数）；出现次数即点数（自由飘 ×3）
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine import buffs as bm
from roco_arena.engine.state import Action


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
    st = BattleState(battle_id="t91", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def _apply(data, target, bid, stacks=1):
    b = data.buffs[bid]
    base = data.buff_bases[str(b["buff_base_ids"][0])]
    bm.apply_buff(target, b, base, stacks=stacks)


def test_multi_hit_skill_counts_enemy_marks(data):
    a = _mk(data, "a", ["7190260"])
    b = _mk(data, "b", ["7020360"])
    st, eng = _battle(data, a, b)
    _apply(data, b, "20940010", 3)
    assert bo.order91_combo_bonus(data, a, b, data.moves["7190260"]) == 3


def test_erosion_counts_enemy_poison(data):
    a = _mk(data, "a", ["7020360"], ability="200204")
    b = _mk(data, "b", ["7020360"])
    st, eng = _battle(data, a, b)
    _apply(data, b, "20070010", 2)
    assert bo.order91_combo_bonus(data, a, b, data.moves["7020360"]) == 2


def test_free_float_counts_own_cute(data):
    a = _mk(data, "a", ["7020360"], ability="200183")
    b = _mk(data, "b", ["7020360"])
    st, eng = _battle(data, a, b)
    _apply(data, a, "21020010", 2)
    # 每层 +3
    assert bo.order91_combo_bonus(data, a, b, data.moves["7020360"]) == 6


def test_segments_include_bonus_in_turn(data):
    """多维击打：敌方 2 层星陨 → 本次 1+2=3 段（log segments）。"""
    a = _mk(data, "a", ["7190260"])
    b = _mk(data, "b", ["7020360"])
    st, eng = _battle(data, a, b)
    _apply(data, b, "20940010", 2)
    eng.step(Action("move", move_slot=0), Action("gather"))
    used = [e for e in st.events if e.get("kind") == "move_used" and e["move_id"] == "7190260"]
    assert used and used[-1]["segments"] == 3


def test_no_yaml_double_count(data):
    """自由飘：数据路径命中时 yaml combo_per_buff 不得再叠一次。"""
    a = _mk(data, "a", ["7020360"], ability="200183")
    b = _mk(data, "b", ["7020360"])
    st, eng = _battle(data, a, b)
    _apply(data, a, "21020010", 1)
    assert eng._total_segments(a, b, data.moves["7020360"]) == 4   # 1 + 3
