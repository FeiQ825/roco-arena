"""进化之力 7010070 / effect 1041001：战斗内进化。"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleState, CombatantState, EngineData,
                               FieldState, MoveSlot, SideState, StatBlock)
from roco_arena.engine.effects import EffectContext, EffectResolver
from roco_arena.engine.forms import PVP_EFFORT
from roco_arena.engine.panel import panel_from_petbase


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, pid, iid):
    row = data.petbase[pid]
    panel = panel_from_petbase(row, 60)
    return CombatantState(
        instance_id=iid, species_id=pid, name=row.get("name") or pid, level=60,
        elements=[], ability_id=str(row.get("pet_feature") or "") or None,
        base_stats=StatBlock(hp=panel["hp"], atk=panel["attack"],
                             defense=panel["defense"],
                             spatk=panel["special_attack"],
                             spdef=panel["special_defense"],
                             speed=panel["speed"]),
        hp=panel["hp"], max_hp=panel["hp"], energy=10,
        move_slots=[MoveSlot(data.moves["7020360"], 0)],
    )


def _resolve(data, target):
    st = BattleState(battle_id="tevo", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [target], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [], 0, 4)
    st.field = FieldState()
    ctx = EffectContext(user=target, target=target,
                        move=data.moves.get("7010070") or data.moves["7020360"],
                        slot=target.move_slots[0], field=st.field, data=data,
                        rng=None, log=lambda e: st.events.append(e),
                        state=st, user_side="player")
    EffectResolver().resolve(ctx, [{"effect_id": 1041001}], moment=None)
    return st


@pytest.mark.parametrize("src,dst", [("3136", "3137"),
                                    ("3137", "3138"),
                                    ("3002", "3033"),
                                    ("3005", "5001")])
def test_battle_evolution_pairs(data, src, dst):
    """1041001 的 [0]/[1] 是 (当前形态, 进化目标) 对。"""
    a = _mk(data, src, "a")
    st = _resolve(data, a)
    assert a.species_id == dst
    assert a.max_hp == panel_from_petbase(data.petbase[dst], 60,
                                           effort=PVP_EFFORT)["hp"]
    assert any(e.get("kind") == "battle_evolution" for e in st.events)


def test_battle_evolution_noop_for_unlisted_form(data):
    """不在 1041001 列表里的形态不进化，记录 noop。"""
    a = _mk(data, "3013", "a")          # 铠甲虫，不在列表
    st = _resolve(data, a)
    assert a.species_id == "3013"
    assert any(e.get("kind") == "evolution_noop" for e in st.events)
