"""本系加成 = PETBASE.<元素>_enhance（E0 字段 + 2026-11-28 实测）。

实测：恶魔叮（3010，unit_type 恶/翼，wing_enhance=2500）
同一目标同威力 鹰爪(翼60) vs 幻象(幽60) 伤害比 1.248 ≈ 1.25；
扣掉 wing_enhance 后残差 0.998 → 没有额外全局 stab。

覆盖：
- 翼系技能吃到 wing_enhance（+25%）
- 非强化系别（幽）不吃 demon_enhance（恶≠幽）
- 无任何强化字段的精灵（噜噜 4077）不被全局加成
- 草系原有行为不变（回归）
"""

from __future__ import annotations

import pytest

from roco_arena.engine import CombatantState, EngineData, FieldState, MoveSlot, StatBlock
from roco_arena.engine.damage import DamageContext, DamageModel


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _power(data, species_id: str, move_id: str) -> float:
    attacker = CombatantState(
        instance_id="a", species_id=species_id, name="攻", level=60, elements=[],
        base_stats=StatBlock(hp=400, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=400, max_hp=400, energy=0, max_energy=10,
        move_slots=[MoveSlot(data.moves[move_id], 0)],
    )
    defender = CombatantState(
        instance_id="d", species_id="3002", name="守", level=60, elements=[],
        base_stats=StatBlock(hp=400, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=400, max_hp=400, energy=0, max_energy=10,
        move_slots=[MoveSlot(next(iter(data.moves.values())), 0)],
    )
    slot = attacker.move_slots[0]
    model = DamageModel(data, {"damage": {"stab": 1.0}})
    ctx = DamageContext(attacker=attacker, defender=defender, move=slot.move,
                        slot=slot, field=FieldState(), data=data, rng=None)
    return model.compute(ctx).power


def test_wing_enhance_applies(data):
    assert _power(data, "3010", "7150190") == pytest.approx(60 * 1.25)


def test_non_matching_element_not_enhanced(data):
    # 恶魔叮有 demon_enhance，但幻象是幽系 → 不吃
    assert _power(data, "3010", "7170200") == pytest.approx(60)


def test_pet_without_enhance_field_gets_nothing(data):
    # 噜噜 4077：unit_type 普通，PETBASE 无任何 *_enhance 字段
    assert _power(data, "4077", "7050360") == pytest.approx(80)


def test_grass_enhance_regression(data):
    assert _power(data, "3001", "7030440") == pytest.approx(100 * 1.25)
