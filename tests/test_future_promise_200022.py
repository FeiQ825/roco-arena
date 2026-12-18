"""未来可期 200022：使用 3 次武系技能后武系技能伤害 +100%。

数据链（E0）：
- 特性 200022 → buff 20350080（order35 武系技能后挂 20010300「锻炼中」）
- buff 20400010（order40 watch 20010300，cond [5,3] → payload 20230170）
- 20230170「锻炼完毕」order23 武系威力 +100%，order17 → 1004005 清除计数链
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (
    Action, BattleEngine, BattleState, CombatantState, EngineData, FieldState,
    MoveSlot, SideState, StatBlock,
)
from roco_arena.engine import buffs as bufmod


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _pet(data, iid, ability, moves):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=["武"],
        ability_id=ability,
        base_stats=StatBlock(hp=5000, atk=100, defense=100,
                             spatk=100, spdef=100, speed=100),
        hp=5000, max_hp=5000, energy=10, max_energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def _battle(data, a, b):
    st = BattleState(battle_id="fp022", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def _player_damage(st, start):
    return [e for e in st.events[start:]
            if e.get("kind") == "damage_dealt" and e.get("side") == "player"]


def test_future_promise_counts_three_fighting_skills(data):
    a = _pet(data, "a", "200022", ("7140050", "7140050", "7140050"))
    b = _pet(data, "b", "200076", ("7140140",))
    st, eng = _battle(data, a, b)
    for i in range(2):
        eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
        inst = bufmod.get_buff(a, "20010300")
        assert inst is not None and inst.stacks == i + 1
        assert bufmod.get_buff(a, "20230170") is None
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    # 第 3 次武系技能后转化：锻炼完毕出现，计数链被 1004005 清除
    assert bufmod.get_buff(a, "20010300") is None
    assert bufmod.get_buff(a, "20400010") is None
    assert bufmod.get_buff(a, "20350080") is None
    done = bufmod.get_buff(a, "20230170")
    assert done is not None and done.stacks == 1
    assert any(e.get("kind") == "prelude_effect_on_gain"
               and e.get("effect_id") == "1004005" for e in st.events)


def test_future_promise_boosts_fighting_damage_once(data):
    a = _pet(data, "a", "200022",
             ("7140050", "7140050", "7140050", "7140050", "7020360"))
    b = _pet(data, "b", "200076", ("7140140",))
    st, eng = _battle(data, a, b)
    for _ in range(3):
        eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    # 第 4 回合：武系技能吃 20230170 → 30 × 2 = 60
    start = len(st.events)
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    dmg = _player_damage(st, start)
    assert dmg and dmg[0]["power"] == pytest.approx(60.0)
    # 非武系技能不吃加成
    start = len(st.events)
    eng.step(Action("move", move_slot=4), Action("move", move_slot=0))
    dmg = _player_damage(st, start)
    assert dmg and dmg[0]["power"] == pytest.approx(35.0)
    # 继续用武系技能不会重新计数/叠第二层
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    assert bufmod.get_buff(a, "20010300") is None
    assert bufmod.get_buff(a, "20400010") is None
    assert bufmod.get_buff(a, "20350080") is None
    assert bufmod.get_buff(a, "20230170").stacks == 1


def test_future_promise_ignores_non_fighting_skills(data):
    a = _pet(data, "a", "200022", ("7020360", "7020360", "7020360"))
    b = _pet(data, "b", "200076", ("7140140",))
    st, eng = _battle(data, a, b)
    for _ in range(3):
        eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    assert bufmod.get_buff(a, "20010300") is None
    assert bufmod.get_buff(a, "20230170") is None


def test_future_promise_counts_fighting_status_skill(data):
    a = _pet(data, "a", "200022", ("7140140",))
    b = _pet(data, "b", "200076", ("7140140",))
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    inst = bufmod.get_buff(a, "20010300")
    assert inst is not None and inst.stacks == 1
