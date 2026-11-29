"""官方等级换算 / 应对系统 / 多目标路由 端到端测试。

- 等级换算（E0）：强度 = buff_group_level × buffbase_param[2]/10000，方向由属性码（加成/削弱）定
- 应对（E0 结构 + E2 触发条件）：'应对！X' 变体同名配对基础技能 'X'，官方标签 1015/1016/1017
  声明应对类型；对手行动类别匹配 → 应对成功必定先手，转变体执行
- 多目标（E3）：rt=3 己方全体 / rt=5 场下 / rt=8 1VN 后备
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine.effects import EffectContext, EffectResolver
from roco_arena.engine.state import Action


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _pet(data, uid, name, hp_panel=400, atk=66, speed=33):
    return CombatantState(
        instance_id=uid, species_id=uid, name=name, level=60, elements=[],
        base_stats=StatBlock(hp=hp_panel, atk=atk, defense=49, spatk=66, spdef=91, speed=speed),
        hp=hp_panel, max_hp=hp_panel, energy=10, max_energy=10,
        move_slots=[MoveSlot(next(iter(data.moves.values())), 0)],
    )


def _state(data, player, foe, bench=None):
    st = BattleState(battle_id="t", mode_id="pvp_ranked")
    team_p = [player] + (bench or [])
    st.sides["player"] = SideState("player", "攻方", team_p, 0, 4)
    st.sides["opponent"] = SideState("opponent", "守方", [foe], 0, 4)
    st.field = FieldState()
    return st


# ---------------- 官方等级换算 ----------------

def test_stat_level_conversion_positive(data):
    """物攻等级提升 12 级 = +120%（官方怒火样例：12×1000bp）。"""
    user = _pet(data, "p-1", "攻方", atk=66)
    foe = _pet(data, "e-1", "守方")
    st = _state(data, user, foe)
    resolver = EffectResolver()
    events = []
    ctx = EffectContext(user=user, target=foe, move=next(iter(data.moves.values())),
                        slot=None, field=st.field, data=data, rng=None, log=events.append)
    resolver.resolve(ctx, [{"effect_id": 20010010, "result_target_type": 1,
                            "buff_group_level": 12}])
    assert user.stages.get("atk") == pytest.approx(1.2)
    assert user.stat("atk") == pytest.approx(66 * 2.2)
    stat_ev = [e for e in events if e["kind"] == "stat_changed"]
    assert stat_ev and stat_ev[0]["attr_code"] == "29"
    assert stat_ev[0]["evidence"] == "E0"


def test_stat_level_conversion_negative(data):
    """魔防等级降低 15 级 = -150%（官方骑士领域样例）。"""
    user = _pet(data, "p-1", "攻方")
    foe = _pet(data, "e-1", "守方")
    st = _state(data, user, foe)
    resolver = EffectResolver()
    events = []
    # rt=2 跟随技能 target_type：用敌方目标技能（炎打 target_code=1）
    ctx = EffectContext(user=user, target=foe, move=data.moves["7040430"],
                        slot=None, field=st.field, data=data, rng=None, log=events.append,
                        state=st, user_side="player")
    resolver.resolve(ctx, [{"effect_id": 20010080, "result_target_type": 2,
                            "buff_group_level": 15}])
    assert foe.stages.get("spdef") == pytest.approx(-1.5)


def test_stat_stage_no_artificial_clamp(data):
    """官方数据存在 ±150% 级别效果（骑士领域），自创 clamp 已移除。"""
    user = _pet(data, "p-1", "攻方")
    user.add_stage("spdef", -1.5)
    assert user.stages["spdef"] == pytest.approx(-1.5)
    user.add_stage("atk", 1.2)
    user.add_stage("atk", 1.2)
    assert user.stages["atk"] == pytest.approx(2.4)


# ---------------- 应对系统 ----------------

def test_counter_success_priority_and_variant(data):
    """突袭（应对状态）vs 变化技 → 应对成功：先手 + 转 应对！突袭 变体执行。"""
    player = _pet(data, "p-1", "攻方", speed=99)
    player.move_slots = [MoveSlot(data.moves["7020450"], 0)]     # 突袭（应对状态）
    foe = _pet(data, "e-1", "守方", speed=1)
    foe.move_slots = [MoveSlot(data.moves["7030100"], 0)]        # 疯狂生长（变化技）
    st = _state(data, player, foe)
    engine = BattleEngine(st, data, seed=1)

    engine.step(Action("move", move_slot=0), Action("move", move_slot=0))

    kinds = [e["kind"] for e in st.events]
    assert "counter_success" in kinds
    cm = [e for e in st.events if e["kind"] == "counter_mode"]
    assert cm and cm[0]["variant_id"] == "7020451" and cm[0]["side"] == "player"
    # 应对成功必定先手：变体（player）在对手行动之前执行
    seq_cm = next(e["seq"] for e in st.events if e["kind"] == "counter_mode")
    seq_foe = next(e["seq"] for e in st.events if e["kind"] == "move_used"
                   and e["side"] == "opponent")
    assert seq_cm < seq_foe


def test_counter_not_triggered_on_mismatch(data):
    """突袭只应对状态技：对手用攻击技不触发应对。"""
    player = _pet(data, "p-1", "攻方", speed=99)
    player.move_slots = [MoveSlot(data.moves["7020450"], 0)]     # 突袭（应对状态）
    foe = _pet(data, "e-1", "守方", speed=1)
    foe.move_slots = [MoveSlot(data.moves["7040430"], 0)]        # 炎打（攻击技）
    st = _state(data, player, foe)
    engine = BattleEngine(st, data, seed=1)

    engine.step(Action("move", move_slot=0), Action("move", move_slot=0))

    assert not [e for e in st.events if e["kind"] == "counter_success"]


# ---------------- 多目标路由 ----------------

def test_rt5_targets_bench_only(data):
    """rt=5 场下/其他己方：buff 落后备席，不在场精灵不吃。"""
    user = _pet(data, "p-1", "在场")
    bench = _pet(data, "p-2", "场下")
    foe = _pet(data, "e-1", "守方")
    st = _state(data, user, foe, bench=[bench])
    resolver = EffectResolver()
    events = []
    ctx = EffectContext(user=user, target=foe, move=next(iter(data.moves.values())),
                        slot=None, field=st.field, data=data, rng=None, log=events.append,
                        state=st, user_side="player")
    resolver.resolve(ctx, [{"effect_id": 20010010, "result_target_type": 5,
                            "buff_group_level": 2}])
    assert user.stages.get("atk") is None, "在场精灵不应吃 rt=5"
    assert bench.stages.get("atk") == pytest.approx(0.2), "场下精灵应吃 rt=5"


def test_rt3_targets_all_allies(data):
    """rt=3 己方全体：在场 + 场下都吃。"""
    user = _pet(data, "p-1", "在场")
    bench = _pet(data, "p-2", "场下")
    foe = _pet(data, "e-1", "守方")
    st = _state(data, user, foe, bench=[bench])
    resolver = EffectResolver()
    events = []
    ctx = EffectContext(user=user, target=foe, move=next(iter(data.moves.values())),
                        slot=None, field=st.field, data=data, rng=None, log=events.append,
                        state=st, user_side="player")
    resolver.resolve(ctx, [{"effect_id": 20010010, "result_target_type": 3,
                            "buff_group_level": 1}])
    assert user.stages.get("atk") == pytest.approx(0.1)
    assert bench.stages.get("atk") == pytest.approx(0.1)
    applied = [e for e in events if e["kind"] == "buff_applied"]
    assert {e["target"] for e in applied} == {"p-1", "p-2"}


def test_dual_attr_stat_buff(data):
    """双属性 buff（张弛有度结果 buff：物攻29+魔攻30）两个属性都要吃到。

    回归：修复前只应用第一个 base，魔攻丢失。
    层数口径：20011539 的 base 行重复 4 次（4×(物攻+10%,魔攻+10%) = +40%），
    真实引用 level=1；重复 base 行按级数计（stat_attrs_of repeat）。
    """
    user = _pet(data, "p-1", "在场")
    foe = _pet(data, "e-1", "守方")
    st = _state(data, user, foe)
    resolver = EffectResolver()
    ctx = EffectContext(user=user, target=foe, move=data.moves["7040430"],
                        slot=None, field=st.field, data=data, rng=None,
                        log=lambda e: None, state=st, user_side="player")
    resolver.resolve(ctx, [{"effect_id": 20011539, "result_target_type": 1,
                            "buff_group_level": 1}])
    assert user.stages.get("atk") == pytest.approx(0.4), "物攻 +40%（attr 29）"
    assert user.stages.get("spatk") == pytest.approx(0.4), "魔攻 +40%（attr 30）"


def test_nuhuo_engine_step_self_buffs(data):
    """引擎 step 全链路：怒火（自己双攻+120%双防-40%）增益归攻方、数值按官方等级。

    回归：修复前 turn.py 重建 effect 引用剥掉 rt/level，
    导致增益挂到守方且数值只有 1 级（±0.1）。
    """
    player = _pet(data, "p-1", "攻方")
    player.move_slots = [MoveSlot(data.moves["7040440"], 0)]   # 怒火，能耗1，自益
    foe = _pet(data, "e-1", "守方")
    st = _state(data, player, foe)
    engine = BattleEngine(st, data, seed=1)

    engine.step(Action("move", move_slot=0), Action("gather"))

    assert player.stages.get("atk") == pytest.approx(1.2), "12级×1000bp=+120%"
    assert player.stages.get("spatk") == pytest.approx(1.2)
    assert player.stages.get("defense") == pytest.approx(-0.4), "4级×1000bp=-40%"
    assert player.stages.get("spdef") == pytest.approx(-0.4)
    assert foe.stages == {}, "守方不应吃到怒火的效果"
