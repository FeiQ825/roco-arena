"""order 64 op=1 的三种威力模式 + order160 条件 payload。

E0 锚点：
- 热成像 200315：上回合有火系 → 本回合虫系技能威力+100%
  → order160 2160008 → 20642000 → order64 scope4(13 虫), mode2, 10000。
- 冷光源 200316：上回合有翼系 → 本回合冰系技能威力+100%
  → 20642010 → order64 scope4(9 冰), mode2, 10000。
- 阳火增辉 7040620：每次击败威力永久翻倍
  → 20640810 → order64 scope7, mode3, 20000（每层 ×2）。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import EngineData
from roco_arena.engine import buff_orders as bo
from roco_arena.engine import buffs as bm
from roco_arena.engine.state import Action
from tests.helpers import make_battle, make_pet

SPECIES = "3097"
PLAIN = "7020360"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


@pytest.fixture(scope="module")
def bug_move(data) -> str:
    return next(m.skill_id for m in data.moves.values()
                if m.element == "虫" and m.is_attack()
                and m.power_params and m.power_params[0] > 0)


def _battle(data, move_id: str, ability_id: str | None = None):
    a = make_pet(data, SPECIES, "a", [move_id], hp=5000, energy=10,
                 ability_id=ability_id)
    b = make_pet(data, SPECIES, "b", [PLAIN], hp=50000, energy=10)
    return make_battle(data, a, b)


def test_hot_imaging_order160_mode2_doubles_bug_damage(data, bug_move):
    # 基线：没有上回合火系
    st0, eng0 = _battle(data, bug_move, ability_id="200315")
    b0 = st0.sides["opponent"].active
    eng0.step(Action("move", move_slot=0), Action("gather"))
    base = 50000 - b0.hp

    # 上回合双方有火系 → 本回合施加 20642000（虫系 +100%）
    st1, eng1 = _battle(data, bug_move, ability_id="200315")
    a1 = st1.sides["player"].active
    b1 = st1.sides["opponent"].active
    for s in st1.sides.values():
        s.last_turn_elements = {"火"}
    eng1.step(Action("move", move_slot=0), Action("gather"))
    buffed = 50000 - b1.hp

    assert base > 0
    assert buffed == pytest.approx(base * 2, rel=0.01)
    assert bm.get_buff(a1, "20642000") is not None
    assert bo.skill_power_pct_bp(data, a1, data.moves[bug_move]) == 10000
    assert bo.skill_power_add(data, a1, data.moves[bug_move]) == 0


def test_order160_payload_removed_when_last_turn_condition_disappears(data, bug_move):
    st, eng = _battle(data, bug_move, ability_id="200315")
    a = st.sides["player"].active
    for s in st.sides.values():
        s.last_turn_elements = {"火"}
    eng.step(Action("gather"), Action("gather"))
    assert bm.get_buff(a, "20642000") is not None
    # 上一轮没有火系（只记录了本回合双方聚能）→ 下一回合开始移除
    eng.step(Action("gather"), Action("gather"))
    assert bm.get_buff(a, "20642000") is None


def test_order64_mode3_power_multiplier_is_per_stack(data):
    a = make_pet(data, SPECIES, "a", ["7040620"], hp=5000, energy=10)
    move = data.moves["7040620"]
    bdef = data.buffs["20640810"]
    base = data.buff_bases[str(bdef["buff_base_ids"][0])]

    assert bo.skill_power_multiplier(data, a, move) == 1.0
    bm.apply_buff(a, bdef, base, stacks=1)
    assert bo.skill_power_multiplier(data, a, move) == pytest.approx(2.0)
    assert bo.skill_power_add(data, a, move) == 0
    bm.apply_buff(a, bdef, base, stacks=1)       # 第二层累计 → ×4
    assert bo.skill_power_multiplier(data, a, move) == pytest.approx(4.0)


def test_immovable_200099_only_buffs_skills_without_extra_effects(data):
    """不移 200099：无额外效果攻击技 +30%；带 effects 的技能被 2064070 抵消。"""
    a = make_pet(data, SPECIES, "a", ["7040200", "7020360"], hp=5000,
                 energy=10, ability_id="200099")
    b = make_pet(data, SPECIES, "b", [PLAIN], hp=5000, energy=10)
    make_battle(data, a, b)
    assert bm.get_buff(a, "20640700") is not None
    assert bm.get_buff(a, "20640710") is not None
    # 吹火无 effects（无额外效果）→ +30%
    assert bo.skill_power_pct_bp(data, a, data.moves["7040200"]) == 3000
    # 抓挠带 effect 1019001（额外效果）→ +30% -30% = 0
    assert bo.skill_power_pct_bp(data, a, data.moves["7020360"]) == 0
