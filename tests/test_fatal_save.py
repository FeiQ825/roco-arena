"""order 38 致命伤害保命族（不死鸟 / 化茧）。

参数 `[次数位],[0/1],[payload],[0/1],[payload2],[0/1]`；次数在两行里位置不一致，
无法自证 → 按官方 desc 锚定在 `data/game/official/fatal_save.yaml`：
- 不死鸟 200151：每场 1 次，保留 1 血，敌方获得 15 层灼烧
- 化茧   200195：最多 2 次，获得 1 层萌化，免疫此次伤害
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
        base_stats=StatBlock(hp=panel["hp"], atk=panel["attack"], defense=panel["defense"],
                             spatk=panel["special_attack"], spdef=panel["special_defense"],
                             speed=panel["speed"]),
        hp=panel["hp"], max_hp=panel["hp"], energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(ms) if m in data.moves],
    )


def _battle(data, pools, pid):
    a = _mk(data, pools, pid, "a")
    b = _mk(data, pools, "3002", "b")
    st = BattleState(battle_id="t38", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return a, b, st, eng


def _kill(eng, pet):
    pet.hp = 1
    pet.take_damage(9999)
    return eng._check_side_faints("player")


def test_bu_si_niao_survives_and_burns(data, pools):
    """不死鸟：致命 → 保留 1 血 + 敌方 15 层灼烧。"""
    a, b, st, eng = _battle(data, pools, "3078")
    _kill(eng, a)
    assert a.hp == 1 and not a.fainted
    burn = next((x for x in b.active_buffs if x.buff_id == "20070020"), None)
    assert burn is not None and burn.stacks == 15
    assert any(e.get("kind") == "fatal_save" for e in st.events)
    assert data.fatal_save["200151"]["limit"] == 1


def test_bu_si_niao_only_once(data, pools):
    """不死鸟每场 1 次：第二次致命照常倒下。"""
    a, b, st, eng = _battle(data, pools, "3078")
    assert _kill(eng, a) is None          # 第一次保命
    winner = _kill(eng, a)                 # 第二次：真的死
    assert winner == "opponent"
    assert a.fainted


def test_hua_jian_survives_with_meng_hua(data, pools):
    """化茧：致命 → 保留 HP + 获得萌化（21020040）并退化到 3136。"""
    a, b, st, eng = _battle(data, pools, "3137")
    _kill(eng, a)
    assert a.hp == 1 and not a.fainted
    assert a.species_id == "3136"
    assert any(x.buff_id == "21020040" for x in a.active_buffs)


def test_hua_jian_restores_pre_damage_hp(data, pools):
    """E2 抓包：化茧「免疫此次伤害」= 回滚到伤害前 HP（不是保留 1 血）。"""
    a, b, st, eng = _battle(data, pools, "3137")
    a.hp = max(1, a.max_hp // 2)
    before = a.hp
    a.take_damage(9999)
    assert eng._check_side_faints("player") is None
    assert a.hp == before and not a.fainted


def test_hua_jian_limit_two(data, pools):
    """化茧：3137 退化到 3136（最低形态）后无法再触发。"""
    a, b, st, eng = _battle(data, pools, "3137")
    assert _kill(eng, a) is None
    assert a.species_id == "3136"
    assert _kill(eng, a) == "opponent"
    assert a.ability_state.get("fatal_save_used") == 1


def test_no_ability_dies_normally(data, pools):
    """没有保命特性：一次致命就倒。"""
    a, b, st, eng = _battle(data, pools, "3002")
    assert _kill(eng, a) == "opponent"
    assert a.fainted
