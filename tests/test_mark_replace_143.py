"""order 143 吟游之弦：印记默认互相替换 vs 同时生效。

官方数据（E0）：
  特性 200225 → buff 21430010 的 14 行 base 2143001..2143014，
  每行 [印记A],[0],[0],[0],[印记B],[0],[3] —— A/B 是同一个印记的两种编码：
  风起 20210040↔20210042 / 星陨 20940010↔20940011 / 减速 20010090↔20010092 …
desc：「赋予的印记不会替换其他印记，而是同时生效」→ 默认替换、持有特性时共存（E2 结构推导）。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (CombatantState, EngineData, FieldState, MoveSlot,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine.effects import EffectContext, EffectResolver


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, ability=None):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=600, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=600, max_hp=600, energy=10,
        move_slots=[MoveSlot(data.moves["7020360"], 0)],
    )


def _ctx(data, user, target):
    return EffectContext(user=user, target=target, move=data.moves["7020360"],
                         slot=None, field=FieldState(), data=data, rng=None,
                         log=lambda e: None)


def test_pair_table(data):
    pairs = bo.mark_pairs_all(data)
    assert pairs.get("20210040") == "20210042"
    assert pairs.get("20210042") == "20210040"
    assert pairs.get("20940010") == "20940011"
    # 14 行 → 28 个方向
    assert len(pairs) == 28


def test_default_replaces_same_mark(data):
    u = _mk(data, "u")
    t = _mk(data, "t")
    r = EffectResolver()
    r.resolve(_ctx(data, u, t), [{"effect_id": "20210040"}], moment=None)
    r.resolve(_ctx(data, u, t), [{"effect_id": "20210042"}], moment=None)
    ids = [b.buff_id for b in t.active_buffs]
    assert ids == ["20210042"]
    # 同一种印记的两种编码默认合并层数（1+1=2）
    assert [b.stacks for b in t.active_buffs] == [2]


def test_bard_keeps_both(data):
    u = _mk(data, "u", ability="200225")
    t = _mk(data, "t")
    r = EffectResolver()
    r.resolve(_ctx(data, u, t), [{"effect_id": "20210040"}], moment=None)
    r.resolve(_ctx(data, u, t), [{"effect_id": "20210042"}], moment=None)
    ids = {b.buff_id for b in t.active_buffs}
    assert ids == {"20210040", "20210042"}


def test_different_marks_not_replaced(data):
    """不同印记（不在配对表里）互不影响。"""
    u = _mk(data, "u")
    t = _mk(data, "t")
    r = EffectResolver()
    r.resolve(_ctx(data, u, t), [{"effect_id": "20210040"}], moment=None)   # 风起
    r.resolve(_ctx(data, u, t), [{"effect_id": "20320070"}], moment=None)   # 湿润
    ids = {b.buff_id for b in t.active_buffs}
    assert ids == {"20210040", "20320070"}
