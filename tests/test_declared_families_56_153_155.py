"""首领化特性族：order 56 裁决替换 / 151 资源转化 / 153 盛宴阈值 / 155 夺目补技能。

官方 desc（E0）：
- 280025 裁决「造成克制伤害后，获得攻防速+20%，回复2能量，首个技能替换为光系愿力冲击」
  → order56 2056051 [7],[3],[1],[1],[1],[7700005]
- 280031 草木苏醒时「每回复1能量，物攻和魔攻永久+20%，攻击后重置」→ order151 1/1
- 280032 贪得无厌「每过量回复5%生命转化为10%物攻」→ order151 2/2（阈值 500）
- 280038 月相「每过量回复10%生命敌方获得1层中毒」→ order151 2/2（阈值 1000）
- 280030 盛宴「生命低于50%时获得吸血100%」→ order153 阈值 5000
- 280009 夺目「额外获得三个未携带的随机技能」→ order155（池=PetSkillIndex，E3）
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine import buffs as bm
from roco_arena.engine.state import Action


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, moves=("7020360",), ability=None, energy=10, hp=600,
        species="3001", elems=None):
    return CombatantState(
        instance_id=iid, species_id=species, name=iid, level=60,
        elements=list(elems or []), ability_id=ability,
        base_stats=StatBlock(hp=600, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=hp, max_hp=600, energy=energy,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def _battle(data, a, b):
    st = BattleState(battle_id="tboss", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


# ---------------- order 56 ----------------

def test_wish_replace_on_super_effective(data):
    a = _mk(data, "a", ("7040200",), ability="280025")   # 吹火（火）
    b = _mk(data, "b", elems=["草"])                       # 火→草 2×
    st, eng = _battle(data, a, b)
    a.energy = 5
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert a.move_slots[0].move.skill_id == "7700005"     # 光系愿力冲击
    assert bm.get_buff(a, "20011601") is not None         # 攻防速+20%
    assert a.energy == 6                                   # 5 -1 +2


def test_wish_replace_not_on_normal_hit(data):
    a = _mk(data, "a", ("7040200",), ability="280025")
    b = _mk(data, "b", elems=["幽"])                       # 火→幽 1×
    st, eng = _battle(data, a, b)
    a.energy = 5
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert a.move_slots[0].move.skill_id == "7040200"
    assert bm.get_buff(a, "20011601") is None
    assert a.energy == 4                                   # 只扣能耗


# ---------------- order 151 ----------------

def test_grass_awakening_energy_then_reset(data):
    a = _mk(data, "a", ability="280031", energy=5)
    b = _mk(data, "b")
    st, eng = _battle(data, a, b)
    a.gain_energy(3)
    eng._flush_order151()
    inst = bm.get_buff(a, "20011589")
    assert inst is not None and inst.stacks == 3           # 每 1 能量 1 层
    eng._reset_order151_on_attack("player")
    assert bm.get_buff(a, "20011589") is None              # 攻击后重置


def test_greed_overheal_to_attack(data):
    a = _mk(data, "a", ability="280032", hp=600)
    b = _mk(data, "b")
    st, eng = _battle(data, a, b)
    a.heal(60)                                             # 10% 过量 → 2 × 5%
    eng._flush_order151()
    inst = bm.get_buff(a, "20011590")
    assert inst is not None and inst.stacks == 2


def test_moon_phase_overheal_poisons_enemy(data):
    a = _mk(data, "a", ability="280038", hp=600)
    b = _mk(data, "b")
    st, eng = _battle(data, a, b)
    a.heal(60)                                             # 10% 过量 → 1 层中毒
    eng._flush_order151()
    assert bm.get_buff(b, "20070010") is not None
    assert bm.get_buff(a, "20070010") is None


# ---------------- order 153 ----------------

def test_feast_below_half_hp_gains_drain(data):
    a = _mk(data, "a", ability="280030", hp=200)           # 33% < 50%
    b = _mk(data, "b")
    st, eng = _battle(data, a, b)
    eng._apply_hp_threshold_buffs()
    assert bm.get_buff(a, "20540012") is not None
    assert any(e.get("kind") == "hp_threshold_buff" for e in st.events)


def test_feast_above_half_no_drain(data):
    a = _mk(data, "a", ability="280030", hp=600)
    b = _mk(data, "b")
    st, eng = _battle(data, a, b)
    eng._apply_hp_threshold_buffs()
    assert bm.get_buff(a, "20540012") is None


# ---------------- order 155 ----------------

def test_dazzle_adds_three_random_skills(data):
    a = _mk(data, "a", ("7020360", "7140210", "7140230", "7140250"),
            ability="280009", species="5023")
    b = _mk(data, "b")
    st, eng = _battle(data, a, b)
    assert len(a.move_slots) == 7                          # 4 + 3
    gained = [s for s in a.move_slots[4:]]
    carried = {"7020360", "7140210", "7140230", "7140250"}
    assert all(s.move.skill_id not in carried for s in gained)
    assert all(s.move.skill_id in data.pet_skill_pools["5023"] for s in gained)
    # 再次入场不会重复发放
    eng.features.on_enter("player")
    assert len(a.move_slots) == 7
