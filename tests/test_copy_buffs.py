"""order 84 衡量：入场复制敌方增益 + 在场时镜像敌方新获得的增益。

官方 desc（E0）：衡量 200221「入场时，复制敌方的增益。在场时，若敌方获得增益，自己也会获得。」
params 位未逐位解码 → 行为按 desc 实现，只复制 polarity=positive 的 buff。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buffs as bm
from roco_arena.engine.state import Action

POS = "20010010"      # 物攻等级提升（positive）
NEG = "20070010"      # 中毒（negative）


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, ability=None, spd=50):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=600, atk=100, defense=100, spatk=100, spdef=100, speed=spd),
        hp=600, max_hp=600, energy=10,
        move_slots=[MoveSlot(data.moves["7020360"], 0)],
    )


def _apply(data, pet, bid, stacks=1):
    bdef = data.buffs[bid]
    base = data.buff_bases[str(bdef["buff_base_ids"][0])]
    bm.apply_buff(pet, bdef, base, stacks=stacks, source_uid="src")


def _battle(data, a, b, start=True):
    st = BattleState(battle_id="t84", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    if start:
        eng.battle_start()
    return st, eng


def test_copies_positive_on_enter(data):
    """入场时把敌方的正向 buff 连层数一起复制过来。"""
    a = _mk(data, "a")
    b = _mk(data, "b", "200221")
    _apply(data, a, POS, stacks=2)
    st, eng = _battle(data, a, b)
    inst = next((x for x in b.active_buffs if x.buff_id == POS), None)
    assert inst is not None and inst.stacks == 2
    assert any(e.get("kind") == "copy_buffs" for e in st.events)


def test_does_not_copy_debuffs(data):
    a = _mk(data, "a")
    b = _mk(data, "b", "200221")
    _apply(data, a, NEG, stacks=3)
    st, eng = _battle(data, a, b)
    assert not any(x.buff_id == NEG for x in b.active_buffs)


def test_mirror_when_enemy_gains_buff(data):
    """在场时敌方通过效果解析器获得正向增益 → 持有者同步获得。"""
    from roco_arena.engine.effects import EffectContext

    a = _mk(data, "a")
    b = _mk(data, "b", "200221")
    st, eng = _battle(data, a, b)
    ctx = EffectContext(
        user=a, target=a, move=data.moves["7020360"], slot=None,
        field=st.field, data=data, rng=eng.rng, log=eng.log,
        state=st, user_side="player",
    )
    eng.effect_resolver.resolve(ctx, [{"effect_id": POS}], moment=None)
    assert any(x.buff_id == POS for x in b.active_buffs)
    assert any(e.get("kind") == "copy_buff_mirror" for e in st.events)


def test_no_mirror_for_debuff(data):
    """镜像只对正向 buff 生效。"""
    from roco_arena.engine.effects import EffectContext

    a = _mk(data, "a")
    b = _mk(data, "b", "200221")
    st, eng = _battle(data, a, b)
    ctx = EffectContext(
        user=a, target=a, move=data.moves["7020360"], slot=None,
        field=st.field, data=data, rng=eng.rng, log=eng.log,
        state=st, user_side="player",
    )
    eng.effect_resolver.resolve(ctx, [{"effect_id": NEG}], moment=None)
    assert not any(x.buff_id == NEG for x in b.active_buffs)
