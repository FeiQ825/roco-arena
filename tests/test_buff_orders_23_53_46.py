"""order 23 / 53 / 46 三族回归（E0 desc 锚定，来自机制缺口全清单的头部缺口）。

- 23 BFT_INC_DAM_BY_SKILL：平加/万分比 + 系别过滤 + 一次性（伺机而动/攻击印记/鳞脊）
- 53 BFT_SKILL_ACTUAL_REDUSE_COST：按能耗条件加威力（勇敢/挺起胸脯）
- 46 BFT_KILL_BUFF：击败触发 payload（吞噬 +6 能量 / 恶魔的晚宴 双攻+10%×5）
"""

from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bford
from roco_arena.engine import buffs as bufmod
from roco_arena.engine.state import Action


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _pet(data: EngineData, uid: str, move_id: str = "7020360", energy: int = 0):
    return CombatantState(
        instance_id=uid, species_id="3001", name=uid, level=60, elements=[],
        base_stats=StatBlock(hp=600, atk=100, defense=100, spatk=100, spdef=100, speed=100),
        hp=600, max_hp=600, energy=energy, max_energy=10,
        move_slots=[MoveSlot(data.moves[move_id], 0)],
    )


def _apply(data: EngineData, pet: CombatantState, bid: str, stacks: int = 1):
    bdef = data.buffs[bid]
    base = data.buff_bases[str(bdef["buff_base_ids"][0])]
    bufmod.apply_buff(pet, bdef, base, stacks=stacks, source_uid="test")


def _move(data: EngineData, **kw):
    return replace(data.moves["7020360"], **kw)


# ---------------- order 23 ----------------

def test_order23_flat_and_one_shot(data):
    """伺机而动：下一次攻击威力 +70，命中后消耗。"""
    p = _pet(data, "p")
    _apply(data, p, "20230010")
    move = _move(data)
    flat, mult, consume = bford.order23_power_bonus(data, p, move)
    assert flat == 70 and mult == 1.0
    assert consume == ["20230010"]


def test_order23_percent_scales_with_stacks(data):
    """攻击印记：技能威力 +10%/层。"""
    p = _pet(data, "p")
    _apply(data, p, "20230020", stacks=3)
    flat, mult, consume = bford.order23_power_bonus(data, p, _move(data))
    assert flat == 0 and abs(mult - 1.3) < 1e-9
    assert consume == []


def test_order23_element_filter(data):
    """鳞脊：水系技能伤害 +20%，火系不生效。"""
    p = _pet(data, "p")
    _apply(data, p, "20230160")
    water = _move(data, element="水")
    fire = _move(data, element="火")
    assert abs(bford.order23_power_bonus(data, p, water)[1] - 1.2) < 1e-9
    assert bford.order23_power_bonus(data, p, fire)[1] == 1.0


def test_order23_consumed_after_hit(data):
    """端到端：伤害命中后一次性 buff 被消耗。"""
    p = _pet(data, "p")
    f = _pet(data, "f")
    st = BattleState(battle_id="t", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "攻", [p], 0, 4)
    st.sides["opponent"] = SideState("opponent", "守", [f], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    _apply(data, p, "20230010")

    eng.step(Action(kind="move", move_slot=0), Action(kind="move", move_slot=0))
    assert bufmod.get_buff(p, "20230010") is None
    assert [e for e in st.events if e["kind"] == "power_buff_consumed"]


# ---------------- order 53 ----------------

def test_order53_energy_cost_condition(data):
    """勇敢：能耗 > 3 的技能威力 +40%；挺起胸脯：能耗 = 1 的技能 +50%。"""
    p = _pet(data, "p")
    _apply(data, p, "20530010")
    assert abs(bford.order53_power_bonus(data, p, _move(data, energy_cost=4))[1] - 1.4) < 1e-9
    assert bford.order53_power_bonus(data, p, _move(data, energy_cost=3))[1] == 1.0

    p2 = _pet(data, "p2")
    _apply(data, p2, "20530020")
    assert abs(bford.order53_power_bonus(data, p2, _move(data, energy_cost=1))[1] - 1.5) < 1e-9
    assert bford.order53_power_bonus(data, p2, _move(data, energy_cost=2))[1] == 1.0


# ---------------- order 46 ----------------

def test_order46_payload_expansion(data):
    """恶魔的晚宴：payload 20011528 重复 5 次 = 5 层双攻+10%。"""
    killer = _pet(data, "k")
    _apply(data, killer, "20460040")
    payloads = bford.kill_payloads(data, killer)
    assert payloads == ["20011528"] * 5


def test_order46_kill_applies_buff_and_effect(data):
    """击败触发：buff payload 落到击杀者；吞噬的 effect 1019006 回复 6 能量。"""
    killer = _pet(data, "k", energy=0)
    victim = _pet(data, "v")
    st = BattleState(battle_id="t", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "攻", [killer], 0, 4)
    st.sides["opponent"] = SideState("opponent", "守", [victim], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()

    _apply(data, killer, "20460040")          # 恶魔的晚宴（buff payload ×5）
    eng._apply_kill_triggers(killer, victim)
    inst = bufmod.get_buff(killer, "20011528")
    assert inst is not None and inst.stacks == 5

    _apply(data, killer, "20460020")          # 吞噬（effect payload +6 能量）
    before = killer.energy
    eng._apply_kill_triggers(killer, victim)
    assert killer.energy == min(10, before + 6)
    assert [e for e in st.events if e["kind"] == "kill_trigger_effect"]


# ---------------- order 67 ----------------

def test_order67_counter_payloads(data):
    """受身：防御应对成功 → 速度+10 ×4；马步：状态应对成功 → 能量 buff。"""
    p = _pet(data, "p")
    _apply(data, p, "20670030")     # 受身（base 2067003, 类型 3=防御）
    _apply(data, p, "20670040")     # 马步（base 2067004, 类型 2=状态）
    defense = bford.order67_payloads(data, p, ["defense"])
    assert [x[0] for x in defense].count("20010102") == 4
    assert bford.order67_payloads(data, p, ["attack"]) == []
    assert [x[0] for x in bford.order67_payloads(data, p, ["status"])] == ["20170750"]
