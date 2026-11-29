"""order 75 回合末效果放大器：双向光速 / 陨落 / 复方汤剂。

结构 `[倍率码],[限定 buff 列表]`：
- 1   = 回合末效果额外触发 1 次（双向光速 200095 [1],[0]）
- -99 = 回合末效果不触发（陨落 200241 [-99],[0]）
- 列表非空 = 只放大该 buff（复方汤剂 200186 [1],[中毒 20070010/11/12]）
同一持有者的多行是同一规则的变体（复方汤剂 3 行），必须去重，不能相加。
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
from roco_arena.engine.state import Action

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


@pytest.fixture(scope="module")
def pools() -> dict[str, list[str]]:
    idx = json.loads((ROOT / "data/raw/aoe/PetSkillIndex.json").read_text(encoding="utf-8"))
    return {str(e["pet_id"]): [str(x) for x in e.get("move_pool_ids") or []]
            for e in idx.get("entries", [])}


def _build(data, pools, pid, iid=None):
    row = data.petbase[pid]
    panel = panel_from_petbase(row, level=60)
    ms = [m for m in pools.get(pid, []) if m in data.moves][:4] or [next(iter(data.moves))]
    return CombatantState(
        instance_id=iid or f"p{pid}", species_id=pid, name=row.get("name") or pid,
        level=60, elements=list((data.pet_elements or {}).get(pid) or []),
        ability_id=str(row.get("pet_feature") or "") or None,
        base_stats=StatBlock(hp=panel["hp"], atk=panel["attack"], defense=panel["defense"],
                             spatk=panel["special_attack"], spdef=panel["special_defense"],
                             speed=panel["speed"]),
        hp=panel["hp"], max_hp=panel["hp"], energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(ms) if m in data.moves],
    )


def _run(data, pools, pid, status="poison", stacks=3):
    a = _build(data, pools, pid, iid="a")
    b = _build(data, pools, "3001", iid="b")
    st = BattleState(battle_id="t75", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    a.apply_status(status, stacks)
    b.apply_status(status, stacks)
    eng.step(Action("gather"), Action("gather"))
    ticks = [e for e in st.events if e.get("kind") == "status_ticked"]
    return a, b, ticks


def test_baseline_two_ticks(data, pools):
    """无放大器：双方各结算 1 次。"""
    a, b, ticks = _run(data, pools, "3001")
    assert len(ticks) == 2


def test_double_speed_extra_tick(data, pools):
    """双向光速 200095 [1],[0]：双方回合末效果额外触发 1 次 → 各 2 次。"""
    a, b, ticks = _run(data, pools, "3319")        # 粉星仔
    assert len(ticks) == 4
    assert sum(1 for _ in ticks) == 4


def test_fallen_suppresses_all(data, pools):
    """陨落 200241 [-99],[0]：双方回合末效果不触发。"""
    a, b, ticks = _run(data, pools, "3485")        # 落陨星兔
    assert ticks == []


def test_compound_only_poison_and_deduped(data, pools):
    """复方汤剂 3 行变体只放大中毒 1 次（去重后 extra=1），不叠加成 3 次。"""
    a, b, ticks = _run(data, pools, "3367")        # 嘟嘟煲
    assert len(ticks) == 4                          # 双方各 2 次，而不是各 4 次

    # 非中毒状态不受放大：灼烧仍各 1 次
    a2, b2, burn_ticks = _run(data, pools, "3367", status="burn")
    assert len(burn_ticks) == 2


def test_amplifier_reads_official_params(data, pools):
    """参数直读：1→extra，-99→suppress，列表→only。"""
    a, _, _ = _run(data, pools, "3319")
    amp = bo.turn_end_amplifier(data, [a])
    assert amp["extra"] == 1 and amp["suppress"] is False and amp["only"] == set()

    f, _, _ = _run(data, pools, "3485")
    assert bo.turn_end_amplifier(data, [f])["suppress"] is True

    c, _, _ = _run(data, pools, "3367")
    amp = bo.turn_end_amplifier(data, [c])
    assert amp["extra"] == 1 and "20070010" in amp["only"]
