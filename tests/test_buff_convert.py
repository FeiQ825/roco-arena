"""order 42（ET_BUFF_CONVERT）：毒雾「敌方所有增益 → 相同层数中毒」。

官方 desc（E0）：毒雾 7120130 把敌方所有增益转化为同层数中毒。
参数 `[2],[1],[20070010],[99],[0]`：范围=敌方、模式 1=所有正向增益、payload=中毒、上限 99。
同族其它技能（焚毁/焚尽/焚烧烙印/食腐）的来源是印记 id 列表、payload 目标各不相同，未实现。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine import buffs as bm
from roco_arena.engine.state import Action

FOG = "7120130"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, move, spd=50):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        base_stats=StatBlock(hp=600, atk=100, defense=100, spatk=100, spdef=100, speed=spd),
        hp=600, max_hp=600, energy=10,
        move_slots=[MoveSlot(data.moves[move], 0)],
    )


def _apply(data, pet, bid, stacks=1):
    bdef = data.buffs[bid]
    base = data.buff_bases[str(bdef["buff_base_ids"][0])]
    bm.apply_buff(pet, bdef, base, stacks=stacks, source_uid="x")


def test_rule_parsed(data):
    rule = bo.order42_convert_rule(data, data.moves[FOG])
    assert rule == {"scope": 2, "payloads": ["20070010"], "cap": 99}


def test_converts_positive_buffs_to_poison(data):
    a = _mk(data, "a", FOG, spd=200)
    b = _mk(data, "b", "7020360", spd=10)
    st = BattleState(battle_id="t42", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()

    _apply(data, b, "20010010", 3)      # 物攻提升 ×3
    _apply(data, b, "20010020", 2)      # 魔攻提升 ×2
    eng.step(Action("move", move_slot=0), Action("gather"))

    assert not any(x.buff_id in ("20010010", "20010020") for x in b.active_buffs)
    poison = next((x for x in b.active_buffs if x.buff_id == "20070010"), None)
    assert poison is not None and poison.stacks == 5
    assert b.statuses.get("poison") == 5
    assert any(e.get("kind") == "buff_converted" for e in st.events)


def test_ignores_negative_buffs(data):
    a = _mk(data, "a", FOG, spd=200)
    b = _mk(data, "b", "7020360", spd=10)
    st = BattleState(battle_id="t42b", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()

    _apply(data, b, "20010031", 2)      # 物攻降低（negative）
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert any(x.buff_id == "20010031" for x in b.active_buffs)
    assert not any(x.buff_id == "20070010" for x in b.active_buffs)
