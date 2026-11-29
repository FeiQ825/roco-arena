"""换人封锁（禁足/禁止更换）端到端测试。

官方锚定（E0）：
- BUFF_CONF 20040010..20040015 desc："无法被<更换下场>"
- 20040014 禁足独有："精灵无法离场，且无法获得新的禁足状态。"
- 石锁 7080150 / 流沙 7080190 / 矿物置换 7080490 desc："3回合禁足"
- 力竭强制下场不受拦截 = E4 工程默认（官方无反证）
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buffs as bufmod
from roco_arena.engine.state import Action

ROCK_LOCK = "7080150"    # 石锁：敌方 3 回合禁足（target_code=1 敌方单体）
MINERAL_SWAP = "7080490"  # 矿物置换：自己 3 回合禁足（target_code=9 自身）
PLAIN_MOVE = "7020360"   # 抓挠：无效果的普通攻击（对照组）
LOCK_ID = "20040014"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _pet(data, uid, name, species, move_id):
    return CombatantState(
        instance_id=uid, species_id=species, name=name, level=60, elements=[],
        base_stats=StatBlock(hp=400, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=400, max_hp=400, energy=50, max_energy=10,
        move_slots=[MoveSlot(data.moves[move_id], 0)],
    )


def _state(data, player, foe, bench_p=None, bench_f=None):
    st = BattleState(battle_id="t", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "攻",
                                   [player] + (bench_p or []), 0, 4)
    st.sides["opponent"] = SideState("opponent", "守",
                                     [foe] + (bench_f or []), 0, 4)
    st.field = FieldState()
    return st


def _events(st, engine, n0):
    return [e for e in st.events[n0:]]


def test_rock_lock_blocks_switch(data):
    """石锁命中 → 敌方获得禁足(3回合)，敌方无法选择换人（E0 desc 链）。"""
    player = _pet(data, "p-1", "攻", "3001", ROCK_LOCK)
    foe = _pet(data, "e-1", "守", "3002", PLAIN_MOVE)
    bench = _pet(data, "e-2", "守2", "3002", PLAIN_MOVE)
    st = _state(data, player, foe, bench_f=[bench])
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()

    n0 = len(st.events)
    engine.step(Action("move", move_slot=0), Action("gather"))
    evs = _events(st, engine, n0)

    assert any(e["kind"] == "buff_applied" and e["buff_id"] == LOCK_ID
               for e in evs), "敌方应获得禁足"
    applied = next(e for e in evs
                   if e["kind"] == "buff_applied" and e["buff_id"] == LOCK_ID)
    assert applied["remaining_turns"] == 3, "石锁 desc：3回合禁足"

    locked = st.sides["opponent"].active
    assert engine._switch_locked(locked)
    acts = engine.legal_actions("opponent")
    assert not any(a.is_switch for a in acts), "禁足下不可换人"
    assert any(a.kind == "gather" for a in acts), "仍可聚能/行动"


def test_lock_expires_after_3_turns(data):
    """3 回合后禁足到期 → 换人恢复（desc "3回合" + tick_buffs 递减）。"""
    player = _pet(data, "p-1", "攻", "3001", ROCK_LOCK)
    foe = _pet(data, "e-1", "守", "3002", PLAIN_MOVE)
    bench = _pet(data, "e-2", "守2", "3002", PLAIN_MOVE)
    st = _state(data, player, foe, bench_f=[bench])
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()

    engine.step(Action("move", move_slot=0), Action("gather"))
    assert engine._switch_locked(st.sides["opponent"].active)

    for _ in range(3):
        engine.step(Action("gather"), Action("gather"))

    assert not engine._switch_locked(st.sides["opponent"].active), "3回合后应过期"
    acts = engine.legal_actions("opponent")
    assert any(a.is_switch for a in acts), "过期后换人恢复"


def test_lock_immune_when_already_locked(data):
    """禁足免疫（E0）："无法获得新的禁足状态"——已有禁足再被石锁命中即拒。"""
    player = _pet(data, "p-1", "攻", "3001", ROCK_LOCK)
    foe = _pet(data, "e-1", "守", "3002", PLAIN_MOVE)
    bench = _pet(data, "e-2", "守2", "3002", PLAIN_MOVE)
    st = _state(data, player, foe, bench_f=[bench])
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()

    # 预挂禁足（等同已被石锁）
    bdef = data.buffs[LOCK_ID]
    bufmod.apply_buff(foe, bdef, data.buff_bases[str(bdef["buff_base_ids"][0])],
                      stacks=1, source_uid="p-1")

    n0 = len(st.events)
    engine.step(Action("move", move_slot=0), Action("gather"))
    evs = _events(st, engine, n0)
    # 免疫现由官方数据驱动（BUFF 20040014 的 base 2003058 = order 3 [6],[20040014]）
    assert any(e["kind"] in ("buff_immune", "buff_resisted")
               for e in evs), "重复禁足应被免疫拒绝"


def test_faint_forces_switch_past_lock(data):
    """力竭强制下场不受封锁拦截（E4 工程默认，官方无反证）。"""
    player = _pet(data, "p-1", "攻", "3001", ROCK_LOCK)
    foe = _pet(data, "e-1", "守", "3002", PLAIN_MOVE)
    bench = _pet(data, "e-2", "守2", "3002", PLAIN_MOVE)
    st = _state(data, player, foe, bench_f=[bench])
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()

    engine.step(Action("move", move_slot=0), Action("gather"))
    foe.hp = 0  # 直接力竭
    acts = engine.legal_actions("opponent")
    assert foe.statuses or True
    assert all(a.is_switch for a in acts) and acts, "力竭后仅剩换人选项"
    assert len(acts) == 1, "只能换上场的那一只"


def test_mineral_swap_locks_self(data):
    """矿物置换（target_code=9 自身技）：锁自己换魔攻 buff（E0 desc）。"""
    player = _pet(data, "p-1", "攻", "3001", MINERAL_SWAP)
    foe = _pet(data, "e-1", "守", "3002", PLAIN_MOVE)
    bench = _pet(data, "p-2", "攻2", "3001", PLAIN_MOVE)
    st = _state(data, player, foe, bench_p=[bench])
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()

    n0 = len(st.events)
    engine.step(Action("move", move_slot=0), Action("gather"))
    evs = _events(st, engine, n0)
    assert any(e["kind"] == "buff_applied" and e["buff_id"] == LOCK_ID
               for e in evs), "自己应获得禁足"
    acts = engine.legal_actions("player")
    assert not any(a.is_switch for a in acts), "自己被锁不可换人"
