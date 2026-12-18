"""order 68：真实技能自带 carrier 的事件监听与计数链。

数据链（E0）：
- 冷冻 7090500 → 20680190(68 watch 冻结 → 20680200) + 20401170(40 watch 20680200×2)
- 恋恋不舍 7160440 → 20680240(68 watch 减益 → 20680220) + 20401190(40 ×3)
- 灵扰 7170380 → 20680180(68 watch 偷能 effect → 20642070/23033330)
- 深红龙击 7100350 → 23103510(68 watch 蓄力 → 23103500 能耗-2)
- 画龙点睛 7100380 → 23103840(68 watch 蓄力 → 23103830 计数 + 23103860 watcher)
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (
    Action, BattleEngine, BattleState, CombatantState, EngineData, FieldState,
    MoveSlot, SideState, StatBlock,
)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine import buffs as bm


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _pet(data, iid, moves, elements=None):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60,
        elements=list(elements or ["水"]), ability_id=None,
        base_stats=StatBlock(hp=5000, atk=100, defense=100,
                             spatk=100, spdef=100, speed=100),
        hp=5000, max_hp=5000, energy=10, max_energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def _battle(data, a, b, seed=1):
    st = BattleState(battle_id="o68", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=seed)
    eng.battle_start()
    return st, eng


def test_skill_carriers_mounted_and_choice_branch_not_mounted(data):
    a = _pet(data, "a", ("7090500", "7000364"))
    b = _pet(data, "b", ("7140140",))
    st, eng = _battle(data, a, b)
    assert bm.get_buff(a, "20680190") is not None   # 冷冻 order68 carrier
    assert bm.get_buff(a, "20401170") is not None   # 冷冻 order40 watcher
    # 双生打击 7000364 的 cm24 payload 21500230 是 order150 选择分支，不能自动挂
    assert bm.get_buff(a, "21500230") is None


def test_freeze_counter_unlocks_lengdong_cost_up(data):
    """冷冻：敌方 2 次获得冻结 → 20680200×2 → 后续冷冻使敌方能耗+1。"""
    a = _pet(data, "a", ("7090500", "7090110", "7140140"), elements=["冰"])
    b = _pet(data, "b", ("7140140",), elements=["水"])
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=1), Action("move", move_slot=0))
    assert bm.get_buff(a, "20680200").stacks == 1
    assert bm.get_buff(a, "20642060") is None
    eng.step(Action("move", move_slot=1), Action("move", move_slot=0))
    assert bm.get_buff(a, "20680200").stacks == 2
    assert bm.get_buff(a, "20642060") is not None
    assert bm.get_buff(b, "20680200") is None      # 不能误加给敌方
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    assert bm.get_buff(b, "20320240") is not None  # 冷冻命中后敌方全技能能耗+1


def test_debuff_counter_unlocks_lianlian_power(data):
    """恋恋不舍：敌方累计 3 次减益 → 20680220×3 → 技能威力永久+30。"""
    a = _pet(data, "a", ("7160440", "7140160", "7140140"), elements=["冰"])
    b = _pet(data, "b", ("7140140",), elements=["水"])
    st, eng = _battle(data, a, b)
    for _ in range(2):
        eng.step(Action("move", move_slot=1), Action("move", move_slot=0))
    assert bm.get_buff(a, "20680220").stacks == 3
    assert bm.get_buff(a, "20642080") is not None
    assert bo.skill_power_add(data, a, data.moves["7160440"]) == 30


def test_energy_steal_grants_lingrao_skill_state(data):
    """灵扰：偷取敌方能量后获得技能状态，且回合末不被 order40 误清。"""
    a = _pet(data, "a", ("7170380", "7170250", "7140140"), elements=["幻"])
    b = _pet(data, "b", ("7140140",), elements=["水"])
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=1), Action("move", move_slot=0))
    assert bm.get_buff(a, "20642070") is not None
    assert bm.get_buff(a, "23033330") is not None
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    # 灵扰命中后 order64 payload 21080050（连击）应生效且保留
    assert bm.get_buff(a, "21080050") is not None


def test_charge_start_grants_deep_red_dragon_cost_down(data):
    """深红龙击：进入蓄力状态 → 23103500 → 本技能能耗永久-2。"""
    a = _pet(data, "a", ("7100350", "7100130", "7140140"), elements=["龙"])
    b = _pet(data, "b", ("7140140",), elements=["水"])
    st, eng = _battle(data, a, b)
    assert eng._energy_cost(a, a.move_slots[0].move, a.move_slots[0]) == 5
    eng.step(Action("move", move_slot=1), Action("move", move_slot=0))
    assert bm.get_buff(a, "23103500") is not None
    assert eng._energy_cost(a, a.move_slots[0].move, a.move_slots[0]) == 3


def test_charge_counter_unlocks_huolong_free_after_two(data):
    """画龙点睛：2 次进入蓄力 → 23103830×2 → 23103850；之后免蓄。"""
    a = _pet(data, "a", ("7100380", "7140140"), elements=["龙"])
    b = _pet(data, "b", ("7140140",), elements=["水"])
    st, eng = _battle(data, a, b)
    # 第 1 次：进入蓄力
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    assert bm.get_buff(a, "23103830").stacks == 1
    # 第 2 次：释放
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    # 第 3 次：再次进入蓄力 → 计数 2 → 23103850
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    assert bm.get_buff(a, "23103830").stacks == 2
    assert bm.get_buff(a, "23103850") is not None
    # 第 4 次：释放
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    # 第 5 次：free_after=2 → 不再进入蓄力
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    assert a.charge_stack == 0


def test_poison_counter_tracks_two_applications(data):
    """投毒：敌方 2 次获得中毒 → 23120312 计数到 2（威力+25 见 test_poison_7120310）。"""
    a = _pet(data, "a", ("7120310", "7000378", "7140140"), elements=["毒"])
    b = _pet(data, "b", ("7140140",), elements=["水"])
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=1), Action("move", move_slot=0))
    assert bm.get_buff(a, "23120312").stacks == 1
    eng.step(Action("move", move_slot=1), Action("move", move_slot=0))
    assert bm.get_buff(a, "23120312").stacks == 2


def test_feature_poison_fang_applies_debuffs_to_enemy(data):
    """毒牙 200185（特性 order68 mode=2）：敌方获得中毒 → 物攻/速度 -40%。"""
    a = _pet(data, "a", ("7000378", "7140140"), elements=["毒"])
    a.species_id = "3151"                  # 多多，pet_feature=200185
    a.ability_id = "200185"
    b = _pet(data, "b", ("7140140",), elements=["水"])
    st, eng = _battle(data, a, b)
    assert bm.get_buff(a, "20680120") is not None
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    assert bm.get_buff(b, "20070010") is not None
    atk_down = bm.get_buff(b, "20010030")
    spd_down = bm.get_buff(b, "20010091")
    assert atk_down is not None and atk_down.stacks == 4
    assert spd_down is not None and spd_down.stacks == 4
    assert bm.get_buff(a, "20010030") is None   # 不能把减益挂给自己


def test_feature_hide_and_seek_freeze_cost_up(data):
    """捉迷藏 200116：使敌方获得冻结时，敌方额外获得全技能能耗+1。"""
    a = _pet(data, "a", ("7090110", "7140140"), elements=["冰"])
    a.species_id = "3123"                  # 雪影娃娃，pet_feature=200116
    a.ability_id = "200116"
    b = _pet(data, "b", ("7140140",), elements=["水"])
    st, eng = _battle(data, a, b)
    assert bm.get_buff(a, "20680130") is not None
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    assert bm.get_buff(b, "20580010") is not None
    assert bm.get_buff(b, "20320240") is not None
