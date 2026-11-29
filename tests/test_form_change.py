"""萌化 21020040：退化到上一阶（官方 desc「退化到上一阶，种族资质相应降低」）。"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleState, CombatantState, EngineData,
                               FieldState, MoveSlot, SideState, StatBlock)
from roco_arena.engine.effects import EffectContext, EffectResolver
from roco_arena.engine.panel import panel_from_petbase


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def test_moehua_degenerates_to_previous_form(data):
    row = data.petbase["3138"]          # 化蝶（平常的样子），degenerate → 3137 爬爬
    panel = panel_from_petbase(row, 60, talent={},
                               effort={"hp": 100, "attack": 50, "defense": 50,
                                       "special_attack": 50,
                                       "special_defense": 50, "speed": 50})
    target = CombatantState(
        instance_id="a", species_id="3138", name="化蝶", level=60, elements=[],
        base_stats=StatBlock(hp=panel["hp"], atk=panel["attack"],
                             defense=panel["defense"],
                             spatk=panel["special_attack"],
                             spdef=panel["special_defense"],
                             speed=panel["speed"]),
        hp=panel["hp"] // 2, max_hp=panel["hp"], energy=10,
        move_slots=[MoveSlot(data.moves["7020360"], 0)],
    )
    st = BattleState(battle_id="t", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [target], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [], 0, 4)
    st.field = FieldState()
    ctx = EffectContext(user=target, target=target, move=data.moves["7020360"],
                        slot=target.move_slots[0], field=st.field, data=data,
                        rng=None, log=lambda e: st.events.append(e),
                        state=st, user_side="player")

    EffectResolver().resolve(ctx, [{"effect_id": 21020040}], moment=None)

    assert target.species_id == "3137"
    assert target.ability_id == str(data.petbase["3137"].get("pet_feature"))
    new_panel = panel_from_petbase(data.petbase["3137"], 60, talent={},
                                   effort={"hp": 100, "attack": 50, "defense": 50,
                                           "special_attack": 50,
                                           "special_defense": 50, "speed": 50})
    assert target.max_hp == new_panel["hp"]
    # 形态切换保持绝对 HP（E2 抓包 96→0→96），不按比例缩放
    assert target.hp == min(new_panel["hp"], panel["hp"] // 2)
    assert any(e.get("kind") == "form_degenerated" for e in st.events)


def test_game_essence_grants_random_point_buff(data):
    """游戏的本质 200338：order16 从 23033801..09 随机获得一个点数 buff。"""
    target = CombatantState(
        instance_id="a", species_id="3001", name="滴廿豚", level=60, elements=[],
        base_stats=StatBlock(hp=500, atk=100, defense=100, spatk=100,
                             spdef=100, speed=50),
        hp=500, max_hp=500, energy=10,
        move_slots=[MoveSlot(data.moves["7020360"], 0)],
    )
    st = BattleState(battle_id="t16", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [target], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [], 0, 4)
    st.field = FieldState()
    ctx = EffectContext(user=target, target=target, move=data.moves["7020360"],
                        slot=target.move_slots[0], field=st.field, data=data,
                        rng=None, log=lambda e: st.events.append(e),
                        state=st, user_side="player")
    EffectResolver().resolve(ctx, [{"effect_id": 1330003}], moment=None)
    ids = {b.buff_id for b in target.active_buffs}
    assert ids & {f"2303380{i}" for i in range(1, 10)}
    assert any(e.get("kind") == "random_point_buff" for e in st.events)


def test_boss_form_change(data):
    """首领化 7800250：进化为 PETBASE.bosspetbase_id_arry[0]，技能替换为默认技。"""
    row = data.petbase["3552"]          # 棋绮后，boss 形态 5040 棋契陛下
    panel = panel_from_petbase(row, 60, talent={},
                               effort={"hp": 100, "attack": 50, "defense": 50,
                                       "special_attack": 50,
                                       "special_defense": 50, "speed": 50})
    target = CombatantState(
        instance_id="a", species_id="3552", name="棋绮后", level=60, elements=[],
        base_stats=StatBlock(hp=panel["hp"], atk=panel["attack"],
                             defense=panel["defense"],
                             spatk=panel["special_attack"],
                             spdef=panel["special_defense"],
                             speed=panel["speed"]),
        hp=panel["hp"] // 2, max_hp=panel["hp"], energy=10,
        move_slots=[MoveSlot(data.moves["7800250"], 0)],
    )
    st = BattleState(battle_id="t36", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [target], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [], 0, 4)
    st.field = FieldState()
    ctx = EffectContext(user=target, target=target, move=data.moves["7800250"],
                        slot=target.move_slots[0], field=st.field, data=data,
                        rng=None, log=lambda e: st.events.append(e),
                        state=st, user_side="player")
    EffectResolver().resolve(ctx, list(data.moves["7800250"].effects), moment=11)

    assert target.species_id == "5040"
    assert target.ability_id == str(data.petbase["5040"].get("pet_feature"))
    new_panel = panel_from_petbase(data.petbase["5040"], 60, talent={},
                                   effort={"hp": 100, "attack": 50, "defense": 50,
                                           "special_attack": 50,
                                           "special_defense": 50, "speed": 50})
    assert target.max_hp == new_panel["hp"]
    assert target.move_slots[0].move.skill_id == "7000010"
    assert any(e.get("kind") == "form_changed" for e in st.events)
    assert any(e.get("kind") == "skill_replaced" for e in st.events)
