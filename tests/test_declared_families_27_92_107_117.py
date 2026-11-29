"""二次检查补测：order 27 / 92 / 107 / 117 的行为断言（此前只声明未断言）。

锚点（E0 desc / 官方结构）：
- order 27 顺势 200035「若本回合未受到伤害，回复2能量」→ effect 1019026（ET_CHANGE_ENERGY +2）
- order 92 冰封 200123「在场时敌方全技能能耗+1」→ aura buff 20320241（order32 +1）
- order 107 当头棒喝 7021010「若敌方本回合更换精灵…」→ payload 21080012（威力+10 平加 ×10）
- order 117 钢铁洪流 7070040「位于1号位时威力+90」→ 21080010 ×9（模式1 平加 +10/份）
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine import buffs as bm
from roco_arena.engine.state import Action

FILLER = "7020360"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, moves, ability=None, energy=10):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=600, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=600, max_hp=600, energy=energy,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def _battle(data, a, b, team_b=None):
    st = BattleState(battle_id="t2nd", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", team_b or [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


# ---------------- order 27 ----------------

def test_shunshi_energy_when_not_damaged(data):
    a = _mk(data, "a", [FILLER], ability="200035", energy=5)   # 顺势
    assert bo.turn_end_cond_payloads(data, a, took_damage=False) == ["1019026"]
    assert bo.turn_end_cond_payloads(data, a, took_damage=True) == []
    b = _mk(data, "b", [FILLER])
    st, eng = _battle(data, a, b)
    eng._run_turn_end_cond_payloads("player")
    assert a.energy == 7
    assert any(e.get("effect_id") == "1019026" for e in st.events)


def test_stimulating_heal_only_when_damaged(data):
    a = _mk(data, "a", [FILLER], ability="200036")             # 刺激愈合
    assert bo.turn_end_cond_payloads(data, a, took_damage=True) == ["1005010"]
    assert bo.turn_end_cond_payloads(data, a, took_damage=False) == []


# ---------------- order 92 ----------------

def test_bingfeng_aura_costs_enemy_one_more(data):
    a = _mk(data, "a", [FILLER], ability="200123")             # 冰封
    b = _mk(data, "b", [FILLER])
    st, eng = _battle(data, a, b)
    assert bo.aura_buff_ids(data, a) == [("20320241", 2)]
    eng._apply_aura_buffs()
    assert bm.get_buff(b, "20320241") is not None
    # 抓挠基础 0 能耗 + 光环 +1
    assert eng._energy_cost(b, data.moves[FILLER]) == 1


# ---------------- order 107 ----------------

def test_enemy_switch_payload(data):
    """敌方换人 → 持有者立刻获得 payload（换人结束回合，行动后钩子不跑）。"""
    holder = _mk(data, "h", ["7021010"])                       # 当头棒喝
    leaver = _mk(data, "l", [FILLER])
    incoming = _mk(data, "i", [FILLER])
    enemy = _mk(data, "e", [FILLER])
    st = BattleState(battle_id="t107", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [holder], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [leaver, incoming], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    assert bo.enemy_switched_payloads(data, holder,
                                      data.moves["7021010"]) == ["21080012"]
    eng.step(Action("gather"), Action("switch", switch_slot=1))
    inst = bm.get_buff(holder, "21080012")
    assert inst is not None
    # 10 份 order108 属性码1 模式1（每份 +10 平加）= 威力 +100
    assert bo.order108_power_add(data, holder) == (100, 0)
    assert any(e.get("kind") == "order107_enemy_switched" for e in st.events)


# ---------------- order 117 ----------------

def test_steel_torrent_slot1_power_90(data, monkeypatch):
    monkeypatch.delitem(data.gearshift, "7070040", raising=False)  # 本测试只测 order117
    a = _mk(data, "a", ["7070040", FILLER, FILLER, FILLER])
    b = _mk(data, "b", [FILLER])
    st, eng = _battle(data, a, b)
    assert bo.slot_position_payloads(data, a, 1) == []          # 还没挂上 117 buff
    eng.step(Action("move", move_slot=0), Action("gather"))
    inst = bm.get_buff(a, "21080010")
    assert inst is not None and inst.stacks == 9                # 9 × 威力+10 = +90
    # 模式 1 = 平加（不是万分比）
    assert bo.order108_power_add(data, a) == (90, 0)
