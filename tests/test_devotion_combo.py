"""奉献连击：7130120 给 20640020 印记，7130130 总段数上限 6（E2 抓包）。"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buffs as bm


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _pet(data, iid="p", moves=("7130130",), atk=100, defense=100, hp=600):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=["虫"],
        base_stats=StatBlock(hp=hp, atk=atk, defense=defense, spatk=100,
                             spdef=100, speed=50),
        hp=hp, max_hp=hp, energy=10, max_energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def _battle(data, actor, enemy):
    st = BattleState(battle_id="t", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [actor], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [enemy], 0, 4)
    st.field = FieldState()
    return BattleEngine(st, data, seed=1)


def test_devotion_combo_caps_at_six(data):
    actor, enemy = _pet(data), _pet(data, "e")
    eng = _battle(data, actor, enemy)
    move = data.moves["7130130"]
    assert eng._total_segments(actor, enemy, move) == 1

    bm.apply_buff(actor, data.buffs["20640020"],
                  data.buff_bases["2064002"], stacks=5, source_uid=actor.instance_id)
    # base 1 + 5 层 = 6，param[5]=6 是总段数上限
    assert eng._total_segments(actor, enemy, move) == 6

    # 层数超过上限时仍被 6 截断
    bm.apply_buff(actor, data.buffs["20640020"],
                  data.buff_bases["2064002"], stacks=10, source_uid=actor.instance_id)
    assert eng._total_segments(actor, enemy, move) == 6


def test_devotion_counter_adds_segments(data):
    """20640090 每次虫系技能 +1 层；虫群 1+层数，上限 6（抓包 24 层仍 6 段）。"""
    actor, enemy = _pet(data), _pet(data, "e")
    eng = _battle(data, actor, enemy)
    bm.apply_buff(actor, data.buffs["20640090"],
                  data.buff_bases["2064009"], stacks=5,
                  source_uid=actor.instance_id)
    assert eng._total_segments(actor, enemy, data.moves["7130130"]) == 6
    # 其他技能不吃奉献计数
    assert eng._total_segments(actor, enemy, data.moves["7130110"]) == 1

    # 层数超过上限仍截断到 6
    bm.apply_buff(actor, data.buffs["20640090"],
                  data.buff_bases["2064009"], stacks=19,
                  source_uid=actor.instance_id)
    assert eng._total_segments(actor, enemy, data.moves["7130130"]) == 6


def test_poison_devotion_payload_is_not_combo(data):
    """20640030（附加 2 层中毒）是 op3 的附加 payload，不能当连击。"""
    actor, enemy = _pet(data), _pet(data, "e")
    eng = _battle(data, actor, enemy)
    bm.apply_buff(actor, data.buffs["20640030"],
                  data.buff_bases["2064003"], stacks=5,
                  source_uid=actor.instance_id)
    assert eng._total_segments(actor, enemy, data.moves["7130130"]) == 1


def test_poison_payload_applies_two_stacks(data):
    """20640030：虫群附加 2 层中毒（20070010×2，目标=敌方）。"""
    from roco_arena.engine.state import Action
    actor, enemy = _pet(data), _pet(data, "e")
    eng = _battle(data, actor, enemy)
    bm.apply_buff(actor, data.buffs["20640030"],
                  data.buff_bases["2064003"], stacks=1,
                  source_uid=actor.instance_id)
    eng.step(Action("move", move_slot=0), Action("gather"))
    inst = bm.get_buff(enemy, "20070010")
    assert inst is not None
    assert inst.stacks == 2


def test_drain_payload_heals_ten_percent(data):
    """20640050：虫群吸血 10%（1011010 order11，目标=自己）。"""
    from roco_arena.engine.state import Action
    actor = _pet(data, "p", atk=1000)
    enemy = _pet(data, "e", defense=10)
    eng = _battle(data, actor, enemy)
    bm.apply_buff(actor, data.buffs["20640050"],
                  data.buff_bases["2064005"], stacks=1,
                  source_uid=actor.instance_id)
    actor.hp = 300
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert actor.hp > 300


def test_devotion_power_add_still_works(data):
    actor, enemy = _pet(data), _pet(data, "e")
    eng = _battle(data, actor, enemy)
    move = data.moves["7130130"]
    bm.apply_buff(actor, data.buffs["20640010"],
                  data.buff_bases["2064001"], stacks=2, source_uid=actor.instance_id)
    from roco_arena.engine import buff_orders as bo
    assert bo.skill_power_add(data, actor, move) == 40
