"""order 100「入场欠账」族：入场前队伍行为计数 → 入场结算。

锚点（E0 参数 + desc 逐条）：
- 地脉  [8],[0],[0],[4],[1019003]        每放1次地系技能 → +3 能量
- 慢热型 [0]...[4],[1019005],[-1],[1]     每成功应对1次 → +5 能量
- 盗魂铃 [21]...[2],[1019005]             敌方每聚能1次 → +5 能量
- 淬炼火 [4]...[4],[20010039]             每放1次火系技能 → 攻防/速度 +10%（最多10次）
- 「初始能量为0」= 同一特性行 order 17 载荷 effect 1063002（desc 锚定，E2）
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


def _build(data: EngineData, pools: dict, pid: str, moves: list[str] | None = None,
           iid: str | None = None) -> CombatantState:
    row = data.petbase[pid]
    panel = panel_from_petbase(row, level=60)
    elem = (data.attribute_names or {}).get(str(row.get("skill_dam_type")))
    ms = moves or [m for m in pools.get(pid, []) if m in data.moves][:4]
    return CombatantState(
        instance_id=iid or f"p{pid}", species_id=pid,
        name=row.get("name") or pid, level=60,
        elements=[elem] if elem else [],
        ability_id=str(row.get("pet_feature") or "") or None,
        base_stats=StatBlock(hp=panel["hp"], atk=panel["attack"],
                             defense=panel["defense"],
                             spatk=panel["special_attack"],
                             spdef=panel["special_defense"],
                             speed=panel["speed"]),
        hp=panel["hp"], max_hp=panel["hp"], energy=10, max_energy=10,
        move_slots=[MoveSlot(data.moves[m], i)
                    for i, m in enumerate(ms) if m in data.moves],
    )


def _engine(data: EngineData, team_a, team_b) -> BattleEngine:
    st = BattleState(battle_id="t100", mode_id="1001")
    st.sides["player"] = SideState("player", "A", team_a, 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", team_b, 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=7)
    eng.battle_start()
    return eng


# ---------------- 参数解析（E0 结构）----------------

def test_rule_parsed_from_official_params(data: EngineData) -> None:
    rule = bo.entry_debt_rule(data, data.buffs["21000010"])       # 地脉
    assert rule == {"elements": [8], "mode": 4,
                    "payloads": ["1019003"], "variant": 0, "cost": 0}
    rule = bo.entry_debt_rule(data, data.buffs["21000020"])       # 慢热型
    assert rule["variant"] == 1 and rule["elements"] == []
    rule = bo.entry_debt_rule(data, data.buffs["21000160"])       # 盗魂铃
    assert rule["mode"] == 2


def test_zero_energy_prelude_only_where_official(data: EngineData) -> None:
    """地脉带「初始能量为0」载荷；淬炼火没有 → 不能一起清零。"""
    assert bo.entry_zero_energy(data, data.features["200102"].effects) is True
    assert bo.entry_zero_energy(data, data.features["200302"].effects) is False


def test_count_by_team_element(data: EngineData) -> None:
    class Side:
        counters = 0
        gathers = 0
        element_uses = {"地": 2, "火": 1}

    class Enemy:
        gathers = 0

    rule = {"elements": [8], "mode": 4, "payloads": [], "variant": 0}
    assert bo.entry_debt_count(data, rule, Side(), Enemy()) == 2
    rule = {"elements": [4], "mode": 4, "payloads": [], "variant": 0}
    assert bo.entry_debt_count(data, rule, Side(), Enemy()) == 1


def test_count_by_counter_and_enemy_gather(data: EngineData) -> None:
    class Side:
        counters = 3
        gathers = 5
        element_uses = {}

    class Enemy:
        gathers = 4

    assert bo.entry_debt_count(data, {"elements": [], "mode": 4,
                                      "payloads": [], "variant": 1},
                               Side(), Enemy()) == 3
    assert bo.entry_debt_count(data, {"elements": [21], "mode": 2,
                                      "payloads": [], "variant": 0},
                               Side(), Enemy()) == 4


# ---------------- 战斗内结算 ----------------

def test_di_mai_pays_energy_for_prior_ground_moves(data: EngineData, pools: dict) -> None:
    """地脉 200102：开场能量清零；换入时按「已放地系技能次数」×3 回能。"""
    ground = next(m for m in data.moves.values() if m.element == "地" and m.is_attack())
    lead = _build(data, pools, "3103", [ground.skill_id], iid="lead")
    bench = _build(data, pools, "3103", [ground.skill_id], iid="bench")
    foe1 = _build(data, pools, "3001", iid="foe1")
    foe2 = _build(data, pools, "3001", iid="foe2")
    eng = _engine(data, [lead, bench], [foe1, foe2])

    # 地脉「初始能量为0」在登场时生效
    assert lead.energy == 0

    eng.step(Action("move", move_slot=0), Action("gather"))
    assert eng.state.sides["player"].element_uses.get("地") == 1

    eng.step(Action("switch", switch_slot=1), Action("gather"))
    assert bench.energy == 3          # 0 + 3×1
    kinds = [e.get("kind") for e in eng.state.events]
    assert "entry_debt_zero_energy" in kinds
    applied = [e for e in eng.state.events if e.get("kind") == "entry_debt_applied"]
    assert applied and applied[-1]["count"] == 1
    assert applied[-1]["payloads"] == ["1019003"]


def test_gather_counted_for_enemy_side(data: EngineData, pools: dict) -> None:
    """聚能计入本方 gathers（盗魂铃「敌方每聚能1次」的数据来源）。"""
    a = _build(data, pools, "3001", iid="a")
    b = _build(data, pools, "3001", iid="b")
    eng = _engine(data, [a], [b])
    eng.step(Action("gather"), Action("gather"))
    assert eng.state.sides["player"].gathers == 1
    assert eng.state.sides["opponent"].gathers == 1
