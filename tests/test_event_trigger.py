"""order 73 事件时点族：离场 / 力竭 → payload。

结构（E0 参数 + desc）：`[payload],[次数],[时点集合]`，时点 0=离场，2=力竭。
本轮只落地 desc 能直接锚定的离场分支（快充/感电/电容循环/重启）；
力竭分支（不朽/虚假宝箱）目标语义未解，记 pending 不施加。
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
    return {str(e["pet_id"]): [str(x) for x in e.get("move_pool_ids") or []]
            for e in idx.get("entries", [])}


def _build(data, pools, pid, iid=None, energy=0):
    row = data.petbase[pid]
    panel = panel_from_petbase(row, level=60)
    elem = (data.attribute_names or {}).get(str(row.get("skill_dam_type")))
    ms = [m for m in pools.get(pid, []) if m in data.moves][:4] or [next(iter(data.moves))]
    return CombatantState(
        instance_id=iid or f"p{pid}", species_id=pid, name=row.get("name") or pid,
        level=60, elements=[elem] if elem else [],
        ability_id=str(row.get("pet_feature") or "") or None,
        base_stats=StatBlock(hp=panel["hp"], atk=panel["attack"], defense=panel["defense"],
                             spatk=panel["special_attack"], spdef=panel["special_defense"],
                             speed=panel["speed"]),
        hp=panel["hp"], max_hp=panel["hp"], energy=energy,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(ms) if m in data.moves],
    )


def _engine(data, team_a, team_b):
    st = BattleState(battle_id="t73", mode_id="1001")
    st.sides["player"] = SideState("player", "A", team_a, 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", team_b, 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=3)
    eng.battle_start()
    return eng


def test_exit_payload_parsed_from_official_params(data: EngineData, pools: dict) -> None:
    """快充 200163 的 buff 20730070：[1019044],[1],[0,1] → 离场时施加一次回能效果。"""
    pet = _build(data, pools, "3190")           # 电咩咩（快充）
    enemy = _build(data, pools, "3001", iid="e")
    _engine(data, [pet], [enemy])               # 特性 buff 在 battle_start 挂载
    payloads = bo.event_trigger_payloads(data, pet, bo.EVENT_EXIT)
    assert payloads == ["1019044"]


def test_kuai_chong_restores_energy_on_exit(data: EngineData, pools: dict) -> None:
    """desc「离场时回复10能量」：离场 0 → 10。"""
    a = _build(data, pools, "3190", energy=0)
    b1 = _build(data, pools, "3001", iid="b1")
    b2 = _build(data, pools, "3001", iid="b2")
    eng = _engine(data, [a], [b1, b2])
    bench = _build(data, pools, "3001", iid="bench")
    eng.state.sides["player"].team.append(bench)

    eng._fire_exit_hooks("player", a, bench)
    assert a.energy == 10
    kinds = [e.get("kind") for e in eng.state.events]
    assert "event_trigger_effect" in kinds


def test_no_payload_when_not_that_timing(data: EngineData, pools: dict) -> None:
    """快充只在离场时点生效，力竭时点不应取到它的 payload。"""
    pet = _build(data, pools, "3190")
    assert bo.event_trigger_payloads(data, pet, bo.EVENT_FAINT) == []


def test_faint_branch_schedules_revive(data: EngineData, pools: dict) -> None:
    """不朽 200230：[21130010],[0],[2] —— order 113：力竭 4 回合后 100% 复活。"""
    pet = _build(data, pools, "3268")           # 大头骨龙（不朽）
    enemy = _build(data, pools, "3001", iid="e")
    eng = _engine(data, [pet], [enemy])
    faint_payloads = bo.event_trigger_payloads(data, pet, bo.EVENT_FAINT)
    assert faint_payloads == ["21130010"]
    eng._apply_event_triggers(pet, bo.EVENT_FAINT, side_id="player")
    assert pet.ability_state.get("revive_in") == 4
    assert any(e.get("kind") == "revive_scheduled" for e in eng.state.events)
