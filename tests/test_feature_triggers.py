"""特性被动触发引擎端到端测试。

官方链路：PETBASE.pet_feature → SKILL 特性行 → skill_result → BUFF/BUFFBASE.trigger_type
触发语义（E2 数据交叉验证）：12=登场时 / 11+TT12=使用技能时(系别过滤) / 10+TT7=回合末。
数值载荷在未公开被动表 → feature_impl.yaml（E0 描述锚定）。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buffs as bufmod
from roco_arena.engine.state import Action


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


GRASS_MOVE = "7030100"   # 疯狂生长（草系攻击，能耗3，自带双攻+100% buff）
FIRE_MOVE = "7040430"    # 炎打（火系攻击）


def _pet(data, uid, species, name, hp_panel, move_id, energy=10):
    return CombatantState(
        instance_id=uid, species_id=species, name=name, level=60,
        elements=[data.petbase[species]["name"]],
        base_stats=StatBlock(hp=hp_panel, atk=66, defense=49, spatk=66, spdef=91, speed=33),
        hp=hp_panel, max_hp=hp_panel, energy=energy, max_energy=10,
        move_slots=[MoveSlot(data.moves[move_id], 0)],
    )


def _state(data, player, foe):
    st = BattleState(battle_id="t", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "攻方", [player], 0, 4)
    st.sides["opponent"] = SideState("opponent", "守方", [foe], 0, 4)
    st.field = FieldState()
    return st


def test_oxygen_cycle_heals_on_grass_skill(data):
    """喵喵（氧循环）使用草系技能 → 回复10%最大生命（官方结构链）+ buff 挂自身。

    结构链：base 2035003(trigger 12, param=3 草系, 引用 1005010)
    → EFFECT"恢复" effect_param[1]=1000 → 回复 10%（E2 effect_param 官方结构）。
    """
    player = _pet(data, "p-1", "3001", "喵喵", 400, GRASS_MOVE, energy=10)
    player.hp = 200
    foe = _pet(data, "e-1", "3002", "水蓝蓝", 400, FIRE_MOVE)
    st = _state(data, player, foe)
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()

    engine.step(Action("move", move_slot=0), Action("gather"))

    heals = [e for e in st.events if e["kind"] == "heal"
             and e.get("effect_id") == "1005010"]
    assert heals, "草系技能后应触发氧循环结构化回复"
    assert heals[0]["amount"] == 40  # effect_param[1]=1000 → 10% × 400
    assert heals[0]["fraction_max_hp"] == 0.1
    assert player.hp == 240
    # 官方链：buff 20350030 挂自身（跟随技能 target_type=9）
    assert bufmod.get_buff(player, "20350030") is not None
    trig = [e for e in st.events if e["kind"] == "feature_trigger"
            and e.get("hook") == "after_skill_use"]
    assert trig and trig[0]["feature_name"] == "氧循环"
    # order 35 payload 现由 BuffDsl 统一执行（特性侧不再重复扫参数）
    ref = [e for e in st.events if e["kind"] == "dsl_after_skill_effect"]
    assert ref and ref[0]["effect_id"] == "1005010"


def test_oxygen_cycle_not_triggered_by_fire(data):
    player = _pet(data, "p-1", "3001", "喵喵", 400, FIRE_MOVE, energy=10)
    foe = _pet(data, "e-1", "3002", "水蓝蓝", 400, FIRE_MOVE)
    st = _state(data, player, foe)
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()

    engine.step(Action("move", move_slot=0), Action("gather"))

    hits = [e for e in st.events if e["kind"] in ("impl_effect", "feature_trigger")
            and e.get("feature_id") == "200076"]
    assert not hits, "非草系技能不应触发氧循环（BUFFBASE param[0]=3 系别过滤）"


def test_on_enter_feature_lion_roar(data):
    """登场特性（cast_moment=12）：狮吼 200061 登场时挂增益 buff。"""
    # 合成 id，避免撞真实 PETBASE 行（9999 是真实精灵）
    data.petbase.setdefault("t-lion", {"id": "t-lion", "name": "测试狮吼",
                                       "pet_feature": 200061})
    player = _pet(data, "p-1", "t-lion", "测试狮吼", 400, GRASS_MOVE)
    foe = _pet(data, "e-1", "3002", "水蓝蓝", 400, FIRE_MOVE)
    st = _state(data, player, foe)
    engine = BattleEngine(st, data, seed=1)

    engine.battle_start()

    applied = [e for e in st.events if e["kind"] == "buff_applied"
               and e.get("buff_id") == "20010410"]
    assert applied, "登场时官方链应挂狮吼 buff"
    assert applied[0]["target"] == "p-1"
    assert bufmod.get_buff(player, "20010410") is not None


def test_turn_end_feature_and_guardian_moment6(data):
    """回合末触发（moment=10）+ 守护者 moment=6 已由 order40 入场结算处理。"""
    data.petbase.setdefault("t-gm", {"id": "t-gm", "name": "GM测试",
                                     "pet_feature": 200000})   # GM被动 回合末
    data.petbase.setdefault("t-guard", {"id": "t-guard", "name": "守护测试",
                                        "pet_feature": 200109})   # 守护者 moment=6
    gm = _pet(data, "p-1", "t-gm", "GM测试", 400, GRASS_MOVE)
    guard = _pet(data, "e-1", "t-guard", "守护测试", 400, FIRE_MOVE)
    st = _state(data, gm, guard)
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()
    n_events = len(st.events)

    engine.features.on_turn_end("player")
    engine.features.on_turn_end("opponent")

    new = st.events[n_events:]
    fired = [e for e in new if e["kind"] == "feature_trigger"
             and e.get("feature_id") == "200000" and e.get("hook") == "on_turn_end"]
    assert fired, "GM被动（moment=10）应在回合末触发"
    prelude = [e for e in new if e["kind"] == "prelude_payload"
               and "20170170" == e.get("buff_id")]
    assert prelude and "1019010" in (prelude[0].get("effects") or []), \
        "GM被动 order17 payload（回合末回能）应展开"
    unknown = [e for e in new if e["kind"] == "feature_trigger_unknown"
               and e.get("feature_id") == "200109"]
    assert not unknown, "200109 已实现，不应再记 feature_trigger_unknown"


def test_forced_switch_triggers_on_enter(data):
    data.petbase.setdefault("t-lion", {"id": "t-lion", "name": "测试狮吼",
                                       "pet_feature": 200061})
    a = _pet(data, "p-1", "3001", "喵喵", 400, GRASS_MOVE)
    b = _pet(data, "p-2", "t-lion", "测试狮吼", 400, GRASS_MOVE)
    foe = _pet(data, "e-1", "3002", "水蓝蓝", 400, FIRE_MOVE)
    st = _state(data, a, foe)
    st.sides["player"].team = [a, b]
    engine = BattleEngine(st, data, seed=1)

    engine.step(Action("switch", switch_slot=1), Action("gather"))

    assert st.sides["player"].active is b
    applied = [e for e in st.events if e["kind"] == "buff_applied"
               and e.get("buff_id") == "20010410"]
    assert applied, "换入时登场特性应触发"


def test_reentry_refires_on_enter(data):
    """登场特性换人再上场应重新触发（官方"登场时"语义，非"首次登场"）。

    回归：修复前 _entered 永久去重导致再上场只触发 1 次。
    """
    data.petbase.setdefault("t-lion", {"id": "t-lion", "name": "测试狮吼",
                                       "pet_feature": 200061})
    a = _pet(data, "p-a", "t-lion", "测试狮吼", 400, GRASS_MOVE)
    b = _pet(data, "p-b", "3001", "喵喵", 400, GRASS_MOVE)
    foe = _pet(data, "e-1", "3002", "水蓝蓝", 400, FIRE_MOVE)
    st = _state(data, a, foe)
    st.sides["player"].team = [a, b]
    engine = BattleEngine(st, data, seed=1)

    engine.battle_start()                                          # 第 1 次登场
    engine.step(Action("switch", switch_slot=1), Action("gather"))  # 换下
    engine.step(Action("switch", switch_slot=0), Action("gather"))  # 再上场

    applied = [e for e in st.events if e["kind"] == "buff_applied"
               and e.get("buff_id") == "20010410"]
    assert len(applied) == 2, f"登场两次应触发两次，实际 {len(applied)}"
