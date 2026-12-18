"""离场时点特性（order 10）：瞳中倒影 200142 / 洁癖 200126 / 木桶戏法 200082。

E0 desc：
  200142 瞳中倒影「自己或其他精灵<离场>时，自己与更换入场的精灵交换血量百分比。」
         → buff 20100040 base 2010004 [1044001]（order 44 mode 1 换血%）
  200126 洁癖「离场后，自己的增益和减益会被更换入场的精灵继承。」
  200082 木桶戏法「离场后，更换入场的精灵以木桶状态登场。」（原 relay 路径回归）

修复前：200142 走通用 order10 relay → 换血对象错成「入场者 ↔ 敌方」。
"""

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


def _mk(data, iid, ability=None, hp=600):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=600, atk=100, defense=100, spatk=100,
                             spdef=100, speed=50),
        hp=hp, max_hp=600, energy=10, max_energy=10,
        move_slots=[MoveSlot(data.moves[FILLER], 0)],
    )


def _battle(data, team_a, team_b):
    st = BattleState(battle_id="t10", mode_id="1001")
    st.sides["player"] = SideState("player", "A", team_a, 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", team_b, 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def _buffs(pet):
    return {x.buff_id: x.stacks for x in pet.active_buffs}


# ---------------- 200142 瞳中倒影 ----------------

def test_eye_reflection_self_switch(data):
    """自己离场：自己 ↔ 入场者 换血量百分比（敌方不受影响）。"""
    a = _mk(data, "a", "200142", hp=600)
    bench = _mk(data, "bench", hp=300)
    b = _mk(data, "b", hp=600)
    st, eng = _battle(data, [a, bench], [b])
    eng.step(Action("switch", switch_slot=1), Action("gather"))
    assert a.hp == 300 and bench.hp == 600 and b.hp == 600
    assert any(e.get("kind") == "hp_ratio_swapped" for e in st.events)


def test_eye_reflection_enemy_switch(data):
    """其他精灵离场：在场持有者与敌方入场者换血量百分比。"""
    a = _mk(data, "a", "200142", hp=300)
    b = _mk(data, "b", hp=600)
    bench_b = _mk(data, "bench_b", hp=150)
    st, eng = _battle(data, [a], [b, bench_b])
    eng.step(Action("gather"), Action("switch", switch_slot=1))
    # a: 300/600=50% ↔ bench_b: 150/600=25% → a=150, bench_b=300
    assert a.hp == 150 and bench_b.hp == 300


# ---------------- 200126 洁癖 ----------------

def test_clean_freak_inherits_buffs_on_exit(data):
    """洁癖：离场后自己的增益/减益被入场者继承（复制层数）。"""
    a = _mk(data, "a", "200126")
    bench = _mk(data, "bench")
    b = _mk(data, "b")
    st, eng = _battle(data, [a, bench], [b])
    bm.apply_buff(a, data.buffs["20010010"], data.buff_bases["2001001"], stacks=1)
    bm.apply_buff(a, data.buffs["20070010"], data.buff_bases["2007001"], stacks=2)
    eng.step(Action("switch", switch_slot=1), Action("gather"))
    got = _buffs(bench)
    assert got.get("20010010") == 1
    assert got.get("20070010") == 2
    ev = [e for e in st.events if e.get("kind") == "inherit_buffs_on_switch"]
    assert ev and ev[-1]["evidence"] == "E0 洁癖 200126"


def test_non_clean_freak_does_not_inherit(data):
    a = _mk(data, "a")
    bench = _mk(data, "bench")
    b = _mk(data, "b")
    st, eng = _battle(data, [a, bench], [b])
    bm.apply_buff(a, data.buffs["20070010"], data.buff_bases["2007001"], stacks=2)
    eng.step(Action("switch", switch_slot=1), Action("gather"))
    assert "20070010" not in _buffs(bench)


# ---------------- 200082 木桶戏法（回归，原有 relay 路径） ----------------

def test_barrel_trick_still_relays_to_incoming(data):
    a = _mk(data, "a", "200082")
    bench = _mk(data, "bench")
    b = _mk(data, "b")
    st, eng = _battle(data, [a, bench], [b])
    eng._turn_end()
    assert "20100010" in _buffs(a)
    eng.step(Action("switch", switch_slot=1), Action("gather"))
    got = _buffs(bench)
    assert "20990010" in got and "20230560" in got


# ---------------- 200304 迎宾 ----------------

def test_welcome_gesture_buffs_incoming_on_self_exit(data):
    """迎宾 200304：自己离场 → 入场者获得萌化。"""
    a = _mk(data, "a", "200304")
    bench = _mk(data, "bench")
    b = _mk(data, "b")
    st, eng = _battle(data, [a, bench], [b])
    eng.step(Action("switch", switch_slot=1), Action("gather"))
    assert _buffs(bench).get("21020040") == 1
    assert any(e.get("kind") == "welcome_gesture" for e in st.events)


def test_welcome_gesture_on_enemy_exit(data):
    """迎宾 200304：敌方离场 → 敌方入场者获得萌化。"""
    a = _mk(data, "a", "200304")
    b = _mk(data, "b")
    bench_b = _mk(data, "bench_b")
    st, eng = _battle(data, [a], [b, bench_b])
    eng.step(Action("gather"), Action("switch", switch_slot=1))
    assert _buffs(bench_b).get("21020040") == 1


def test_welcome_gesture_only_with_holder(data):
    a = _mk(data, "a")
    bench = _mk(data, "bench")
    b = _mk(data, "b")
    st, eng = _battle(data, [a, bench], [b])
    eng.step(Action("switch", switch_slot=1), Action("gather"))
    assert "21020040" not in _buffs(bench)
