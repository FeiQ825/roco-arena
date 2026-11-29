"""order 43（ET_BUFF_BY_HP）：按血量条件施加 payload。

官方 desc（E0）：
- 撕咬 7180110「3 连击，若自己生命低于 50%，本次连击数 +2」
- 极限撕裂 7180130「若自己生命高于 50%，使用后自己获得双攻 -50%」
结构 `[阈值万分比],[payload buff],[比较码],[payload effect],[比较码]`
比较码：299903 = 低于阈值 / 299901 = 高于阈值。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine.state import Action

BITE = "7180110"        # 撕咬
TEAR = "7180130"        # 极限撕裂


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, move, spd=50, hp=600):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        base_stats=StatBlock(hp=hp, atk=100, defense=100, spatk=100, spdef=100, speed=spd),
        hp=hp, max_hp=hp, energy=10,
        move_slots=[MoveSlot(data.moves[move], 0)],
    )


def _run(data, move, hp_frac):
    a = _mk(data, "a", move, spd=200)
    b = _mk(data, "b", "7020360", spd=10, hp=2000)
    st = BattleState(battle_id="t43hp", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    a.hp = int(a.max_hp * hp_frac)
    eng.step(Action("move", move_slot=0), Action("gather"))
    return a, st


def test_rule_parsed(data):
    r = bo.order43_hp_rule(data, data.moves[BITE])
    assert r and r["threshold"] == 5000 and r["compare"] == bo.HP_BELOW
    assert r["effects"] == ["1032002"]

    r2 = bo.order43_hp_rule(data, data.moves[TEAR])
    assert r2 and r2["compare"] == bo.HP_ABOVE
    assert set(r2["buffs"]) == {"20010030", "20010040"}


def test_bite_extra_hits_when_low_hp(data):
    """低血 3 连击 → 5 连击。"""
    a, st = _run(data, BITE, 0.3)
    seg = [e.get("segments") for e in st.events if e.get("kind") == "damage_dealt"]
    assert seg and seg[0] == 5
    assert any(e.get("kind") == "hp_condition_payload" for e in st.events)


def test_bite_normal_when_high_hp(data):
    a, st = _run(data, BITE, 0.8)
    seg = [e.get("segments") for e in st.events if e.get("kind") == "damage_dealt"]
    assert seg and seg[0] == 3
    assert not any(e.get("kind") == "hp_condition_payload" for e in st.events)


def test_tear_debuff_when_high_hp(data):
    a, st = _run(data, TEAR, 0.8)
    assert any(x.buff_id in ("20010030", "20010040") for x in a.active_buffs)
    assert any(e.get("kind") == "hp_condition_payload" for e in st.events)


def test_tear_no_debuff_when_low_hp(data):
    a, st = _run(data, TEAR, 0.3)
    assert not any(x.buff_id in ("20010030", "20010040") for x in a.active_buffs)
