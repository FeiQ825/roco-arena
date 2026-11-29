"""order 52 能量条件族（本轮只做模式 0 的「能量为 0 → 结算」）。

锚点（desc E0）：莫比乌斯 200297「回合结束时，若自己的能量为 0，则回复 10 能量」，
payload effect 1019052（effect_order 19 获得能量，params=[10]）。

同族未解：囤积 200091（模式 1「每有1能量双防+10%」，需要 stages 重算）、
星地善良 200166（回合末能量=0 → 自己替换上场，依赖 order 48 语义）→ 族为 partial。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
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


def _mk(data, pools, pid, iid, energy=0):
    row = data.petbase[pid]
    panel = panel_from_petbase(row, level=60)
    ms = [m for m in pools.get(pid, []) if m in data.moves][:4] or [next(iter(data.moves))]
    return CombatantState(
        instance_id=iid, species_id=pid, name=row.get("name") or pid, level=60,
        elements=list((data.pet_elements or {}).get(pid) or []),
        ability_id=str(row.get("pet_feature") or "") or None,
        base_stats=StatBlock(hp=panel["hp"], atk=panel["attack"], defense=panel["defense"],
                             spatk=panel["special_attack"], spdef=panel["special_defense"],
                             speed=panel["speed"]),
        hp=panel["hp"], max_hp=panel["hp"], energy=energy,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(ms) if m in data.moves],
    )


def _engine(data, pools, pid):
    a = _mk(data, pools, pid, "a")
    b = _mk(data, pools, "3002", "b")
    st = BattleState(battle_id="t52", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return a, b, st, eng


def test_rule_read_from_feature_row(data, pools):
    """莫比乌斯的 order 52 规则来自特性行静态引用（buff 未实例化也能读到）。"""
    a, _, _, _ = _engine(data, pools, "3747")
    assert bo.energy_zero_effects(data, a) == ["1019052"]


def test_energy_zero_grants_ten(data, pools):
    """能量 0 → 回合末 +10。"""
    a, _, st, eng = _engine(data, pools, "3747")
    a.energy = 0
    eng._turn_end()
    assert a.energy == 10
    assert any(e.get("kind") == "energy_zero_effect" for e in st.events)


def test_no_rule_no_free_energy(data, pools):
    """没有该特性的精灵能量为 0 时不会被回复。"""
    a, _, st, eng = _engine(data, pools, "3002")
    assert bo.energy_zero_effects(data, a) == []
    a.energy = 0
    eng._turn_end()
    assert a.energy == 0


def test_nonzero_energy_not_triggered(data, pools):
    """能量不为 0 时不触发。"""
    a, _, _, eng = _engine(data, pools, "3747")
    a.energy = 3
    eng._turn_end()
    assert a.energy == 3
