"""流程级回归：先手击杀→强制换人后不行动；换人分支不绕过 max_turns；rule 27。

官方语义（E0 文本 / 用户实测）：
- 精灵力竭换人后，本回合新上场的精灵不行动
- 对局超过 max_round 必须结束（不能靠 runner 兜底）
- 坟场搏击「敌方每有1能量，威力-10%」→ 180 基础，10 能量归零
"""

from __future__ import annotations

import random

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine.damage import DamageContext, DamageModel
from roco_arena.engine.state import Action


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, moves=("7020360",), hp=600, speed=50, energy=10, ability=None):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        base_stats=StatBlock(hp=hp, atk=200, defense=100, spatk=100, spdef=100, speed=speed),
        ability_id=ability,
        hp=hp, max_hp=hp, energy=energy,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def _battle(data, a, b):
    st = BattleState(battle_id="tflow", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideSide if False else SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_faint_switch_does_not_act(data):
    """玩家先手击杀 → 敌方替补上场，但本回合不再行动。"""
    killer = _mk(data, "k", hp=600, speed=200)
    victim = _mk(data, "v", hp=30, speed=10)
    bench = _mk(data, "bench", hp=600, speed=10)
    b_side = SideState("opponent", "B", [victim, bench], 0, 4)
    st = BattleState(battle_id="tfs", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [killer], 0, 4)
    st.sides["opponent"] = b_side
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    assert b_side.active.instance_id == "bench"          # 已强制换人
    used = [e for e in st.events if e.get("kind") == "move_used"]
    assert not any(e.get("side") == "opponent" for e in used)
    assert any(e.get("kind") == "action_skipped"
               and e.get("reason") == "faint_switch" for e in st.events)


def test_switch_branch_respects_max_turns(data):
    """连续换人不能绕过 50 回合上限（旧实现 turn=56 仍未结束）。"""
    a = _mk(data, "a")
    bench_a = _mk(data, "ba")
    b = _mk(data, "b")
    bench_b = _mk(data, "bb")
    st = BattleState(battle_id="tmx", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a, bench_a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b, bench_b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    eng.max_turns = 3
    for i in range(6):
        if st.finished:
            break
        target = 1 if st.sides["player"].active_index == 0 else 0
        tgt_o = 1 if st.sides["opponent"].active_index == 0 else 0
        eng.step(Action("switch", switch_slot=target),
                 Action("switch", switch_slot=tgt_o))
    assert st.finished is True
    assert st.winner is None
    assert any(e.get("kind") == "battle_end" for e in st.events)


def test_rule27_graveyard_bash_enemy_energy(data):
    model = DamageModel(data, {"damage": {"stab": 1.0}})

    def power(enemy_energy):
        att = _mk(data, "a", ("7170120",))
        dfn = _mk(data, "d", energy=enemy_energy)
        ctx = DamageContext(attacker=att, defender=dfn, move=data.moves["7170120"],
                            slot=att.move_slots[0], field=FieldState(), data=data,
                            rng=random.Random(1))
        return model.compute(ctx).power

    assert power(0) == 180.0
    assert power(5) == 90.0         # 每能量 -10% 基础威力（-18）
    assert power(10) == 0.0


def test_events_are_json_serializable(data):
    """事件落库要求：所有事件可 json.dumps（order75 amplifier 曾把 set 写进事件）。"""
    import json
    a = _mk(data, "a", ability="200095")      # 双向光速（order 75）
    b = _mk(data, "b", ability="200095")
    st, eng = _battle(data, a, b)
    eng.step(Action("gather"), Action("gather"))
    for e in st.events:
        json.dumps(e, ensure_ascii=False)      # 不应抛 TypeError
