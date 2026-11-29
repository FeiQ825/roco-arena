"""order 21 先手威力族（顺风 / 扇风）。

锚点（desc E0）：
- 顺风 200124 / 扇风 7150060「若先于敌方攻击，本次技能威力 +50%」
  参数 `[0],[2,3],[0],[5000],…`（params[3]=万分比）
- 风起 7001020「自己获得 1 层风起印记」同为该族但 params[1] 为空 →
  **不是**威力行（是授予印记行），本实现必须返回 0，否则会把印记数值当成先手加成
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine.state import Action

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, ability, iid, speed=50, move="7020360", hp=500):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=["普通"],
        ability_id=ability,
        base_stats=StatBlock(hp=hp, atk=100, defense=100, spatk=100, spdef=100, speed=speed),
        hp=hp, max_hp=hp, energy=10,
        move_slots=[MoveSlot(data.moves[move], 0)],
    )


def _battle(data, attacker, defender):
    st = BattleState(battle_id="t21", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [attacker], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [defender], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_shunfeng_bonus_read(data):
    a = _mk(data, "200124", "a")
    _battle(data, a, _mk(data, None, "b"))
    assert bo.first_strike_bonus_bp(data, a) == 5000


def test_no_ability_no_bonus(data):
    a = _mk(data, None, "a")
    _battle(data, a, _mk(data, None, "b"))
    assert bo.first_strike_bonus_bp(data, a) == 0


def test_fengqi_row_is_not_power_bonus(data):
    """风起 7001020 的 [2000] 是印记数值，不能当先手加成。"""
    a = _mk(data, "200131", "a", move="7001020")
    _battle(data, a, _mk(data, None, "b"))
    assert bo.first_strike_bonus_bp(data, a) == 0


def test_first_strike_damage_is_50_percent_higher(data):
    """先手时威力 ×1.5：同参数下伤害比值 ≈ 1.5（取整数放宽到 1.35~1.65）。"""
    fast_plain = _mk(data, None, "p", speed=200)
    fast_buff = _mk(data, "200124", "q", speed=200)
    dummy1 = _mk(data, None, "d1", speed=10)
    dummy2 = _mk(data, None, "d2", speed=10)

    st1, eng1 = _battle(data, fast_plain, dummy1)
    eng1.step(Action("move", move_slot=0), Action("gather"))
    dmg_plain = dummy1.max_hp - dummy1.hp

    st2, eng2 = _battle(data, fast_buff, dummy2)
    eng2.step(Action("move", move_slot=0), Action("gather"))
    dmg_buff = dummy2.max_hp - dummy2.hp

    assert dmg_plain > 0 and dmg_buff > dmg_plain
    assert 1.35 <= dmg_buff / dmg_plain <= 1.65
