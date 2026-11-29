"""化蝶四种形态的化茧/萌化行为。

官方 PETBASE：
* 3138 化蝶（平常的样子）
* 3470 化蝶（幽冥眼的样子）
* 3471 化蝶（喵喵的样子）
* 3472 化蝶（奇丽花的样子）
四种形态特性都是 200195 化茧，degenerate 都是 3137 爬爬。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine.panel import panel_from_petbase

ROOT = Path(__file__).resolve().parents[1]
FORMS = [("3138", "平常的样子"), ("3470", "幽冥眼的样子"),
         ("3471", "喵喵的样子"), ("3472", "奇丽花的样子")]


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


@pytest.fixture(scope="module")
def pools() -> dict[str, list[str]]:
    idx = json.loads((ROOT / "data/raw/aoe/PetSkillIndex.json").read_text(encoding="utf-8"))
    return {str(e["pet_id"]): [str(x) for x in (e.get("move_pool_ids") or [])]
            for e in idx.get("entries", [])}


def _mk(data, pools, pid, iid):
    row = data.petbase[pid]
    panel = panel_from_petbase(row, level=60)
    ms = [m for m in pools.get(pid, []) if m in data.moves][:4] or [next(iter(data.moves))]
    return CombatantState(
        instance_id=iid, species_id=pid, name=row.get("name") or pid, level=60,
        elements=[], ability_id=str(row.get("pet_feature") or "") or None,
        base_stats=StatBlock(hp=panel["hp"], atk=panel["attack"],
                             defense=panel["defense"],
                             spatk=panel["special_attack"],
                             spdef=panel["special_defense"],
                             speed=panel["speed"]),
        hp=panel["hp"], max_hp=panel["hp"], energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(ms)
                    if m in data.moves],
    )


def _battle(data, pools, pid):
    a = _mk(data, pools, pid, "a")
    b = _mk(data, pools, "3002", "b")
    st = BattleState(battle_id="thd", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return a, b, st, eng


@pytest.mark.parametrize("pid,form", FORMS)
def test_hudie_forms_share_cocoon(data, pid, form):
    row = data.petbase[pid]
    assert row["form"] == form
    assert str(row["pet_feature"]) == "200195"
    assert str(row["degenerate_pet_id"]) == "3137"


@pytest.mark.parametrize("pid,form", FORMS)
def test_hudie_cocoon_immunes_and_degenerates(data, pools, pid, form):
    a, b, st, eng = _battle(data, pools, pid)
    a.hp = max(1, a.max_hp // 2)
    before = a.hp
    a.take_damage(9999)
    assert eng._check_side_faints("player") is None
    # 化茧「免疫此次伤害」：HP 回到受伤前
    assert a.hp == before
    # 同时获得萌化 → 退化到 3137 爬爬
    assert a.species_id == "3137"
    assert any(x.buff_id == "21020040" for x in a.active_buffs)

    # 第二次化茧：仍免疫，萌化再退化到 3136 毛毛
    a.hp = max(1, a.max_hp // 2)
    before2 = a.hp
    a.take_damage(9999)
    assert eng._check_side_faints("player") is None
    assert a.hp == before2
    assert a.species_id == "3136"

    # 第三次：次数用完，力竭
    a.take_damage(9999)
    assert eng._check_side_faints("player") == "opponent"
    assert a.fainted


def test_min_form_cocoon_does_not_save(data, pools):
    """最低形态 3136 毛毛：无法获得萌化退化，化茧不触发，直接力竭。"""
    a, b, st, eng = _battle(data, pools, "3136")
    assert data.petbase["3136"].get("degenerate_pet_id") is None
    assert str(data.petbase["3136"]["pet_feature"]) == "200195"

    a.hp = max(1, a.max_hp // 2)
    a.take_damage(9999)
    assert eng._check_side_faints("player") == "opponent"
    assert a.fainted
    assert a.ability_state.get("fatal_save_used", 0) == 0


def test_remove_moe_does_not_reset_cocoon_limit(data, pools):
    """解除萌化不会重置化茧「最多触发2次」的每场计数。"""
    from roco_arena.engine import buffs as bm

    a, b, st, eng = _battle(data, pools, "3138")
    for expected_species in ("3137", "3136"):
        a.hp = max(1, a.max_hp // 2)
        before = a.hp
        a.take_damage(9999)
        assert eng._check_side_faints("player") is None
        assert a.hp == before
        assert a.species_id == expected_species
        # 解除萌化：只移除 buff，不重置 fatal_save_used
        bm.remove_buff(a, "21020040")
        assert bm.get_buff(a, "21020040") is None

    assert a.ability_state.get("fatal_save_used") == 2
    # 第三次：计数已满，即使萌化被解除，也不再触发
    a.take_damage(9999)
    assert eng._check_side_faints("player") == "opponent"
    assert a.fainted
