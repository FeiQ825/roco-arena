"""选择系统（desc_id=3019 / cast_moment=24）端到端测试。

官方锚定：
- 双生打击 7000364 desc "选择：20威力，3连击 或 60威力"
  → 分支A 3连击（2150023 param[5]=1032003）；分支B 威力+40（20+40=60）
- 双生强化 7000365 desc "选择：连击数+2 或 攻击+60%"
  → 分支A 连击数+2（param[5]=20450050×2）；分支B 双攻各6层×10%=60%（param[8]）
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine.state import Action

DUAL_STRIKE = "7000364"   # 双生打击：A=3连击 B=+40威力
DUAL_BUFF = "7000365"     # 双生强化：A=连击数+2 B=攻击+60%
PLAIN = "7020360"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _pet(data, uid, species, move_id, hp=999):
    return CombatantState(
        instance_id=uid, species_id=species, name=uid, level=60, elements=[],
        base_stats=StatBlock(hp=hp, atk=100, defense=100, spatk=100, spdef=100, speed=100),
        hp=hp, max_hp=hp, energy=10, max_energy=10,
        move_slots=[MoveSlot(data.moves[move_id], 0)],
    )


def _engine(data, player, foe):
    st = BattleState(battle_id="t", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "攻", [player], 0, 4)
    st.sides["opponent"] = SideState("opponent", "守", [foe], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=5)
    eng.battle_start()
    return st, eng


def test_choice_options_listed(data):
    """选择技在 legal_actions 里按分支展开（每个分支一个选项）。"""
    p = _pet(data, "p-1", "3001", DUAL_STRIKE)
    f = _pet(data, "e-1", "3002", PLAIN)
    st, eng = _engine(data, p, f)
    acts = engine_acts = eng.legal_actions("player")
    choices = [a for a in acts if a.is_move and a.move_slot == 0]
    assert len(choices) == 2, "双生打击应有 2 个分支选项"
    assert {a.choice for a in choices} == {0, 1}


def test_choice_branch_a_combo(data):
    """分支 A（20威力，3连击）：段数=3。"""
    p = _pet(data, "p-1", "3001", DUAL_STRIKE)
    f = _pet(data, "e-1", "3002", PLAIN)
    st, eng = _engine(data, p, f)
    n0 = len(st.events)
    eng.step(Action("move", move_slot=0, choice=0), Action("gather"))
    evs = st.events[n0:]
    ch = [e for e in evs if e["kind"] == "choice_applied"]
    assert ch and ch[0]["branch"] == 0 and ch[0]["kind_of"] == "combo"
    dmg = [e for e in evs if e["kind"] == "damage_dealt"]
    assert dmg and dmg[0]["segments"] == 3, "分支A = 3连击"


def test_choice_branch_b_power(data):
    """分支 B（60威力）：威力 20+40=60，单段。"""
    p = _pet(data, "p-1", "3001", DUAL_STRIKE)
    f = _pet(data, "e-1", "3002", PLAIN)
    st, eng = _engine(data, p, f)
    n0 = len(st.events)
    eng.step(Action("move", move_slot=0, choice=1), Action("gather"))
    evs = st.events[n0:]
    ch = [e for e in evs if e["kind"] == "choice_applied"]
    assert ch and ch[0]["branch"] == 1 and ch[0]["kind_of"] == "power_bonus"
    dmg = [e for e in evs if e["kind"] == "damage_dealt"]
    assert dmg and dmg[0]["power"] == 60, "分支B 威力 60"
    assert dmg[0]["segments"] == 1


def test_choice_buff_branch(data):
    """双生强化分支 B（攻击+60%）：双攻 buff 各 6 层。"""
    p = _pet(data, "p-1", "3001", DUAL_BUFF)
    f = _pet(data, "e-1", "3002", PLAIN)
    st, eng = _engine(data, p, f)
    n0 = len(st.events)
    eng.step(Action("move", move_slot=0, choice=1), Action("gather"))
    evs = st.events[n0:]
    applied = [e for e in evs if e["kind"] == "buff_applied"
               and e.get("source") == "choice_branch"]
    assert len(applied) >= 2, "双攻两个 buff 都应施加"
    assert {e["buff_id"] for e in applied} >= {"20010010", "20010020"}
    assert all(e["stacks"] == 6 for e in applied)
