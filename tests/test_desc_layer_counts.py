"""层数来源：SKILL_CONF 无「层数」字段，官方只有 desc「获得N层X」（E0 文本）。

锚点：
- 7030260 孢子「敌方获得3层寄生」→ 20050010 level=3 → 每回合 3×2%
- 7040260 引燃「敌方获得10层灼烧」→ 20070020 level=10（表内原有，与 desc 一致）
- 7040630 花火「敌方获得4层灼烧」→ 表内 level 缺失，由 desc 补齐
- 包装型 buff（野火 21500090 order150 里 7×20070020、不死鸟 order38 里 15×灼烧）
  不得被 desc 改写，否则 N×N 叠层
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine.state import Action

SPORE = "7030260"
IGNITE = "7040260"
FIREWORK = "7040630"
WILDFIRE = "7040660"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, moves, hp=600):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        base_stats=StatBlock(hp=hp, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=hp, max_hp=hp, energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def _battle(data, a, b):
    st = BattleState(battle_id="t5", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_spore_declares_three_layers(data):
    ref = [r for r in data.moves[SPORE].effects if str(r["effect_id"]) == "20050010"][0]
    assert ref["level"] == 3


def test_ignite_ten_layers(data):
    ref = [r for r in data.moves[IGNITE].effects if str(r["effect_id"]) == "20070020"][0]
    assert ref["level"] == 10


def test_firework_layers_from_desc(data):
    ref = [r for r in data.moves[FIREWORK].effects if str(r["effect_id"]) == "20070020"][0]
    assert ref["level"] == 4


def test_wrapper_buff_not_rewritten(data):
    """野火 21500090 是 order150 包装：7×20070020 在 base 参数里，引用行 level 必须保持 1。"""
    refs = [r for r in data.moves[WILDFIRE].effects if str(r["effect_id"]) == "21500090"]
    assert refs and int(refs[0].get("level") or 1) == 1


def test_spore_applies_three_stacks_and_ticks_six_percent(data):
    """3 层寄生：挂 3 层，回合末掉 6%（600 血 → 36）。"""
    a = _mk(data, "a", [SPORE])
    b = _mk(data, "b", ["7020360"], hp=600)
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    enemy = st.sides["opponent"].active
    inst = next((x for x in enemy.active_buffs if x.buff_id == "20050010"), None)
    assert inst is not None and inst.stacks == 3
    before = enemy.hp
    eng._turn_end()
    ticks = [e for e in st.events if e.get("kind") == "status_ticked"
             and e.get("status") == "leech"]
    assert ticks and ticks[-1]["amount"] == 36
    assert enemy.hp == before - 36
    # 镜像状态只结算一次（buff_tick 不再重复扣血）
    assert not [e for e in st.events if e.get("kind") == "buff_tick"
                and e.get("buff_id") == "20050010"]
