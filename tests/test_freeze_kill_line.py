"""冻结斩杀线（官方 E0 desc + 抓包 E2 四点数列）。

官方 desc（BUFF_CONF 20580010）："冻结5%生命，若当前生命低于冻结比例，则力竭。"
官方 BUFFBASE 2058001（order=58=BFT_FREEZE）：params=[[1],[500],[0],[50]] → 每层 5% 最大生命。
抓包实测（max_hp=486 的精灵，协议 instant_kill_change/result）：
    5 层→121 / 10 层→243 / 15 层→364 / 25 层→486（封顶 100%）
力竭：伤害=当前生命，dam_type=0，随后移除全部层数。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (
    BattleEngine, BattleState, CombatantState, EngineData, MoveSlot, SideState, StatBlock,
)

MAX_HP = 486   # 抓包中该精灵 battle_attr[1]=486
MOVE_ID = "7020360"   # 抓挠：普通物攻，用于常规回合推进


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def make_state(data: EngineData, max_hp: int = MAX_HP) -> BattleState:
    def combat(instance_id: str, name: str) -> CombatantState:
        st = StatBlock(hp=max_hp, atk=100, defense=100, spatk=100, spdef=100, speed=100)
        return CombatantState(
            instance_id=instance_id, species_id=instance_id, name=name, level=60,
            elements=["普通"], base_stats=st,
            hp=max_hp, max_hp=max_hp, energy=10, max_energy=10,
            move_slots=[MoveSlot(data.moves[MOVE_ID], 0)],
        )

    st = BattleState(battle_id="freeze-test", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "玩家", [combat("p1", "玩家宠")], 0, 4)
    st.sides["opponent"] = SideState("opponent", "对手", [combat("o1", "对手宠")], 0, 4)
    return st


@pytest.mark.parametrize("stacks,expected", [(5, 121), (10, 243), (15, 364), (25, 486)])
def test_kill_line_matches_official_capture(data, stacks, expected):
    """官方四点数列：万万分比整数运算，无任何拟合。"""
    st = make_state(data)
    eng = BattleEngine(st, data, seed=1)
    c = st.sides["opponent"].active
    c.statuses["freeze"] = stacks
    assert eng._freeze_kill_line(c) == expected


def test_kill_line_capped_at_max_hp(data):
    st = make_state(data)
    eng = BattleEngine(st, data, seed=1)
    c = st.sides["opponent"].active
    c.statuses["freeze"] = 99           # 495% → 封顶 100%
    assert eng._freeze_kill_line(c) == MAX_HP
    c.statuses["freeze"] = 0
    assert eng._freeze_kill_line(c) == 0


def test_frozen_death_deals_current_hp(data):
    """生命 ≤ 斩杀线 → 力竭：伤害=当前生命（实测 486/486），dam_type=0，清空层数。"""
    st = make_state(data)
    eng = BattleEngine(st, data, seed=1)
    c = st.sides["opponent"].active
    c.statuses["freeze"] = 25
    c.hp = 400
    assert eng._check_freeze_execution("opponent") is True

    assert c.hp == 0 and c.fainted
    assert c.statuses["freeze"] == 0
    ev = [e for e in st.events if e["kind"] == "frozen_death"]
    assert ev and ev[-1]["damage"] == 400
    assert ev[-1]["kill_at_hp"] == MAX_HP
    assert ev[-1]["source_id"] == "20580010"
    assert ev[-1]["dam_type"] == 0 and ev[-1]["restraint_type"] == 0


def test_no_chip_damage_while_above_line(data):
    """冻结不是 DoT：高于斩杀线时回合末不扣血。"""
    st = make_state(data)
    eng = BattleEngine(st, data, seed=1)
    c = st.sides["opponent"].active
    c.statuses["freeze"] = 15           # 斩杀线 364
    eng._status_tick("opponent", c)
    assert c.hp == MAX_HP and c.is_alive()
    assert not [e for e in st.events if e["kind"] == "frozen_death"]


def test_turn_end_check_executes_below_line(data):
    """回合末结算路径也走同一斩杀线：血线以下直接力竭。"""
    st = make_state(data)
    eng = BattleEngine(st, data, seed=1)
    c = st.sides["opponent"].active
    c.statuses["freeze"] = 15
    c.hp = 300                          # < 364
    eng._status_tick("opponent", c)
    assert c.hp == 0 and c.fainted
    assert [e for e in st.events if e["kind"] == "frozen_death"]


def test_kill_line_follows_stack_removal(data):
    st = make_state(data)
    eng = BattleEngine(st, data, seed=1)
    c = st.sides["opponent"].active
    c.statuses["freeze"] = 25
    assert eng._freeze_kill_line(c) == MAX_HP
    c.statuses["freeze"] = 10
    assert eng._freeze_kill_line(c) == 243


def test_statuses_yaml_declares_official_kill_line(data):
    spec = (data.status("freeze") or {}).get("kill_line") or {}
    assert spec.get("per_stack_permyriad") == 500
    assert spec.get("cap_permyriad") == 10000
    assert spec.get("damage") == "current_hp"
    assert (data.status("freeze") or {}).get("official", {}).get("buffbase_id") == "2058001"
