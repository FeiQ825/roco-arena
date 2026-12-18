"""击鼓传花 7160270：脱离后下个入场精灵继承自己的正向增益。"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buffs as bm
from roco_arena.engine.state import Action

FILLER = "7020360"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid: str, moves=None, hp: int = 600):
    ms = moves or [FILLER]
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        base_stats=StatBlock(hp=600, atk=100, defense=100, spatk=100,
                             spdef=100, speed=50),
        hp=hp, max_hp=600, energy=10, max_energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(ms)],
    )


def _battle(data, team_a, team_b):
    st = BattleState(battle_id="t7160270", mode_id="1001")
    st.sides["player"] = SideState("player", "A", team_a, 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", team_b, 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def _add(data, pet, bid: str, stacks: int = 1) -> None:
    bdef = data.buffs[bid]
    base = data.buff_bases[str((bdef.get("buff_base_ids") or [None])[0])]
    bm.apply_buff(pet, bdef, base, stacks=stacks, source_uid=pet.instance_id)


def _buffs(pet):
    return {x.buff_id: x.stacks for x in pet.active_buffs}


def test_jigu_7160270_inherits_positive_only(data):
    a = _mk(data, "a", ["7160270"])
    bench = _mk(data, "bench")
    b = _mk(data, "b")
    st, eng = _battle(data, [a, bench], [b])
    _add(data, a, "20010010", 3)          # 物攻+30%（正向）
    _add(data, a, "20070010", 2)          # 中毒（负向）
    eng.step(Action("move", move_slot=0), Action("gather"))
    got = _buffs(bench)
    assert got.get("20010010") == 3
    assert "20070010" not in got
    assert "20070010" in _buffs(a)         # 离场者自身保留原 buff 对象
    ev = [e for e in st.events if e.get("kind") == "inherit_buffs_on_switch"]
    assert ev and ev[-1]["evidence"] == "E0 击鼓传花 7160270"


def test_jigu_7160270_marks_not_inherited(data):
    a = _mk(data, "a", ["7160270"])
    bench = _mk(data, "bench")
    b = _mk(data, "b")
    st, eng = _battle(data, [a, bench], [b])
    _add(data, a, "20210040", 2)          # 风起印记 polarity=mark
    eng.step(Action("move", move_slot=0), Action("gather"))
    # 印记属于队伍，由 team_marks_carried 原样搬到入场者；不能又被“继承正向”
    # 复制一次变成 4 层。
    assert _buffs(bench).get("20210040") == 2
    assert "20210040" not in _buffs(a)
