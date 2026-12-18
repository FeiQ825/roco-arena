"""打断（desc_id=1011）与脱离/离场 hook（1003/3009）端到端测试。

官方锚定（E0 desc）：
- 地刺"应对状态：额外打断被应对技能"→ 对方本回合行动作废
- 芳香诱引/摇篮曲"应对防御：额外造成打断，且敌方下回合获得眩晕"
- 威慑"打断敌方时，自己获得双攻+30%，被打断的技能进入2回合冷却"
- 闪光弹"造成物伤，自己脱离"；警惕"回合结束时若自己能量为0则脱离"
- 下黑手"敌方精灵离场后，更换入场的精灵获得5层中毒"
- 茶多酚"离场后，更换入场的精灵回复20%生命且免疫寄生"
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine.state import Action

SPIKE = "7080130"        # 地刺：应对状态→打断
LULLABY = "7021160"      # 摇篮曲：应对防御→打断+眩晕
FLASH = "7060290"        # 闪光弹：造成物伤，自己脱离
REST = "7020640"         # 休息回复：status 类（触发地刺应对）
GUARD = "7000320"        # 防御：Skill_Type=3 defense 类（触发摇篮曲应对）
PLAIN = "7020360"        # 抓挠


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _pet(data, uid, species, move_id, hp=600, speed=100, energy=50):
    return CombatantState(
        instance_id=uid, species_id=species, name=uid, level=60, elements=[],
        base_stats=StatBlock(hp=hp, atk=100, defense=100, spatk=100, spdef=100, speed=speed),
        hp=hp, max_hp=hp, energy=energy, max_energy=10,
        move_slots=[MoveSlot(data.moves[move_id], 0)],
    )


def _state(data, player, foe, bench_p=None, bench_f=None):
    st = BattleState(battle_id="t", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "攻", [player] + (bench_p or []), 0, 4)
    st.sides["opponent"] = SideState("opponent", "守", [foe] + (bench_f or []), 0, 4)
    st.field = FieldState()
    return st


def test_interrupt_cancels_foe_action(data):
    """地刺应对状态技 → 打断：对方本回合行动作废（休息回复效果未执行）。"""
    player = _pet(data, "p-1", "3001", SPIKE)
    foe = _pet(data, "e-1", "3002", REST)
    st = _state(data, player, foe)
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()

    n0 = len(st.events)
    engine.step(Action("move", move_slot=0), Action("move", move_slot=0))
    evs = st.events[n0:]
    assert any(e["kind"] == "counter_success" and e["side"] == "player" for e in evs)
    assert any(e["kind"] == "interrupted" for e in evs), "应对成功应打断对方"
    assert not any(e["kind"] == "heal" and e.get("target") == "e-1"
                   for e in evs), "被打断的休息回复不应生效"


def test_interrupt_with_stun_next_turn(data):
    """摇篮曲应对防御 → 打断 + 对方下回合眩晕；眩晕 1 回合后恢复。"""
    player = _pet(data, "p-1", "3001", LULLABY)
    foe = _pet(data, "e-1", "3002", GUARD)
    st = _state(data, player, foe)
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()

    n0 = len(st.events)
    engine.step(Action("move", move_slot=0), Action("move", move_slot=0))
    evs = st.events[n0:]
    assert any(e["kind"] == "interrupted" and e.get("stun_next_turn") for e in evs)
    # T1 末已衰减：2→1，下回合全程锁定
    assert foe.statuses.get("stun") == 1

    # T2：眩晕锁定
    acts = engine.legal_actions("opponent")
    assert acts == [Action("wait")], "眩晕回合只能 wait"
    engine.step(Action("gather"), Action("wait"))
    assert not foe.statuses.get("stun"), "眩晕 1 回合后恢复（T2 末清）"
    # T3：行动恢复
    acts = engine.legal_actions("opponent")
    assert any(a.kind == "gather" for a in acts)


def test_deterrent_interrupt_bonus(data):
    """威慑（species 3237）打断时双攻+30%、被打断技能冷却 2（desc E0）。"""
    player = _pet(data, "p-1", "3237", SPIKE)
    foe = _pet(data, "e-1", "3002", REST)
    st = _state(data, player, foe)
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()

    n0 = len(st.events)
    engine.step(Action("move", move_slot=0), Action("move", move_slot=0))
    evs = st.events[n0:]
    assert any(e["kind"] == "interrupt_bonus" and e.get("atk_bonus") == 0.3 for e in evs)
    assert player.stages.get("atk") == pytest.approx(0.3)
    assert player.stages.get("spatk") == pytest.approx(0.3)
    # T1 末冷却递减 2→1：休息回复还被锁 1 个完整回合
    assert foe.cooldowns.get(0) == 1, "被打断技能进入2回合冷却（T1 末剩1）"


def test_exit_move_forces_substitute(data):
    """闪光弹：造成物伤后自己脱离 → 回合末自动换上 bench 首只（E4 自动化）。"""
    bench = _pet(data, "p-2", "3001", PLAIN)
    player = _pet(data, "p-1", "3001", FLASH)
    foe = _pet(data, "e-1", "3002", PLAIN)
    st = _state(data, player, foe, bench_p=[bench])
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()

    n0 = len(st.events)
    engine.step(Action("move", move_slot=0), Action("gather"))
    evs = st.events[n0:]
    assert any(e["kind"] == "exit_marked" for e in evs), "闪光弹应标记脱离"
    assert any(e["kind"] == "switch_out" and e["instance_id"] == "p-1" for e in evs), \
        "回合末离场"
    assert any(e["kind"] == "switch_in" and e["instance_id"] == "p-2" for e in evs)
    assert st.sides["player"].active is bench, "bench 首只自动上场"


def test_enemy_exit_poison_hook(data):
    """下黑手（species 3065）："敌方离场后，换入者获得5层中毒"（E0）。"""
    player = _pet(data, "p-1", "3065", PLAIN)          # 持有下黑手
    foe = _pet(data, "e-1", "3002", FLASH)             # 敌方用闪光弹脱离
    foe_bench = _pet(data, "e-2", "3002", PLAIN)
    st = _state(data, player, foe, bench_f=[foe_bench])
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()

    n0 = len(st.events)
    engine.step(Action("gather"), Action("move", move_slot=0))
    evs = st.events[n0:]
    assert any(e["kind"] == "switch_in" and e["instance_id"] == "e-2" for e in evs)
    assert any(e["kind"] == "status_applied" and e["target"] == "e-2"
               and e["status"] == "poison" and e["stacks"] == 5 for e in evs), \
        "换入者应获得5层中毒"


def test_self_exit_heal_hook(data):
    """茶多酚（species 3118）：自己离场→换入者回复20%生命且免疫寄生（E0）。"""
    bench = _pet(data, "p-2", "3001", PLAIN, hp=100)
    player = _pet(data, "p-1", "3118", FLASH)
    foe = _pet(data, "e-1", "3002", PLAIN)
    st = _state(data, player, foe, bench_p=[bench])
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()
    bench.hp = 50  # 压低血量验证回 20%（满血=100 的 20%）

    n0 = len(st.events)
    engine.step(Action("move", move_slot=0), Action("gather"))
    evs = st.events[n0:]
    healed = [e for e in evs if e["kind"] == "heal" and e.get("feature") == "茶多酚"]
    assert healed and healed[0]["amount"] == 20, "换入者回复20%生命（max_hp 100）"
    assert bench.ability_state.get("immune_parasite"), "免疫寄生 flag"


def test_vigilant_exit_on_zero_energy(data):
    """警惕（species 3020）："回合结束时若自己能量为0则脱离"（E0）。"""
    bench = _pet(data, "p-2", "3001", PLAIN)
    player = _pet(data, "p-1", "3020", "7030410", energy=0)   # 飞叶 能耗0
    foe = _pet(data, "e-1", "3002", PLAIN)
    st = _state(data, player, foe, bench_p=[bench])
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()

    # 玩家能量 0，用飞叶（能耗0 无附加效果）后能量仍 0 → 回合末脱离
    n0 = len(st.events)
    engine.step(Action("move", move_slot=0), Action("gather"))
    evs = st.events[n0:]
    assert any(e["kind"] == "exit_marked" and e.get("feature") == "警惕" for e in evs)
    assert any(e["kind"] == "switch_in" and e["instance_id"] == "p-2" for e in evs)


def test_counter_variant_chain_executes(data):
    """应对变体里的 1003xxx「打断！」容器递归执行其参数 effect，不得静默失败。

    官方结构（E0）：应对！阻断 7020521 = [1003001（order 3，add_des「打断！」，参数
    [1],[1004055],[3]）]。旧实现递归时引用了未定义的 ref，NameError 被 resolve 的
    effect_failed 吞掉——16 个「应对！」变体的附加效果一个都没执行过。
    """
    player = _pet(data, "p-1", "3001", "7020520")   # 阻断：应对状态
    foe = _pet(data, "e-1", "3002", REST)
    st = _state(data, player, foe)
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()

    n0 = len(st.events)
    engine.step(Action("move", move_slot=0), Action("move", move_slot=0))
    evs = st.events[n0:]
    assert any(e["kind"] == "counter_success" and e["side"] == "player" for e in evs)
    chain = [e for e in evs if e["kind"] == "effect_chain" and e.get("effect_id") == "1003001"]
    assert chain and chain[0]["chain"] == ["1004055"], "容器应展开到 1004055"
    assert not any(e["kind"] == "effect_failed" for e in evs)


def test_fenshen_self_stun_and_recovery(data):
    """焚身 7040650：自己下回合眩晕（order6 mode3 + 20060040 计时），1 回合后恢复。"""
    player = _pet(data, "p-1", "3001", "7040650")
    foe = _pet(data, "e-1", "3002", PLAIN)
    st = _state(data, player, foe)
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()

    engine.step(Action("move", move_slot=0), Action("gather"))
    assert player.statuses.get("stun") == 1
    assert any(x.buff_id == "20060040" for x in player.active_buffs)
    assert not any(x.buff_id == "20060040" for x in foe.active_buffs)
    assert engine.legal_actions("player") == [Action("wait")]

    engine.step(Action("wait"), Action("gather"))
    assert not player.statuses.get("stun")
    assert not any(x.buff_id == "20060040" for x in player.active_buffs)
    assert any(a.kind == "move" for a in engine.legal_actions("player"))
