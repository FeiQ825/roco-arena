"""order 73 力竭分支 + 冰钻威力 + 孤傲继承。

官方 desc（E0）：
  200235 虚假宝箱「自己力竭时，敌方获得攻防+20%」→ 8 条 payload（每种属性 2 份）
  200230 不朽「力竭4回合后复活」→ 21130010 order113 [4],[payloads]
  200117 冰钻「敌方携带技能总能耗每有1点，自己攻击时威力+10%」
  200231 孤傲「敌方精灵离场后，其增益和减益会被更换入场的精灵继承」
"""

from __future__ import annotations

import random

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine import buffs as bm
from roco_arena.engine.damage import DamageContext, DamageModel
from roco_arena.engine.state import Action

FILLER = "7020360"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, moves, ability=None, hp=600):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=hp, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=hp, max_hp=hp, energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def _battle(data, a, b, team_a=None):
    st = BattleState(battle_id="t73", mode_id="1001")
    st.sides["player"] = SideState("player", "A", team_a or [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_false_treasure_gives_enemy_20pct(data):
    a = _mk(data, "a", [FILLER], ability="200235")
    b = _mk(data, "b", [FILLER])
    st, eng = _battle(data, a, b)
    a.hp = 1
    a.take_damage(9999)
    eng._check_side_faints("player")
    enemy = st.sides["opponent"].active
    assert abs(enemy.stages.get("atk", 0) - 0.2) < 1e-9
    assert abs(enemy.stages.get("defense", 0) - 0.2) < 1e-9
    assert abs(enemy.stages.get("spatk", 0) - 0.2) < 1e-9


def test_immortal_revives_after_four_ticks(data):
    a = _mk(data, "a", [FILLER], ability="200230")
    b = _mk(data, "b", [FILLER])
    st, eng = _battle(data, a, b)
    a.hp = 1
    a.take_damage(9999)
    eng._check_side_faints("player")
    assert a.ability_state.get("revive_in") == 4
    for _ in range(3):
        eng._tick_revives()
        assert a.fainted
    eng._tick_revives()
    assert not a.fainted and a.hp == a.max_hp
    assert any(e.get("kind") == "revived" for e in st.events)


def test_ice_diamond_power_scales_with_enemy_cost(data):
    a = _mk(data, "a", [FILLER], ability="200117")
    b = _mk(data, "b", ["7040400", "7001180", FILLER, FILLER])   # 4+3+1+1=9
    st, eng = _battle(data, a, b)
    model = DamageModel(data, {"damage": {"stab": 1.0}})
    move = data.moves[FILLER]
    ctx = DamageContext(attacker=a, defender=b, move=move, slot=None,
                        field=st.field, data=data, rng=random.Random(1))
    d1 = model.compute(ctx).damage
    a.ability_id = None
    ctx2 = DamageContext(attacker=a, defender=b, move=move, slot=None,
                         field=st.field, data=data, rng=random.Random(1))
    d2 = model.compute(ctx2).damage
    assert d1 > d2 * 1.5


def test_arrogance_inherits_enemy_buffs_on_switch(data):
    """敌方（对手）换人：我方持有孤傲 → 对手离场者的增益复制给入场者。"""
    watcher = _mk(data, "w", [FILLER], ability="200231")
    leaver = _mk(data, "leaver", [FILLER])
    incoming = _mk(data, "incoming", [FILLER])
    enemy = _mk(data, "e", [FILLER])
    st = BattleState(battle_id="t73b", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [watcher], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [leaver, incoming], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    bm.apply_buff(leaver, data.buffs["20010010"], data.buff_bases["2001001"], stacks=1)
    eng.step(Action("gather"), Action("switch", switch_slot=1))
    got = [x for x in incoming.active_buffs if x.buff_id == "20010010"]
    assert got and got[0].stacks == 1
    assert any(e.get("kind") == "inherit_buffs_on_switch" for e in st.events)
