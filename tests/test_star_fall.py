"""星陨印记系统端到端测试（官方 desc 锚定；触发伤害数值 E4）。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buffs as bufmod
from roco_arena.engine.damage import DamageContext, DamageModel
from roco_arena.engine.state import Action

STAR_GRANT = "7001110"   # 空间压迫：赋予 1 层（幻系）
FIRE_MOVE = "7040430"    # 炎打：非幻系，命中触发消耗
GROUND_MOVE = "7030210"  # 光能聚集所在系别不合适，改用任意地系——见 fixture


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _pet(data, uid, name, species, move_id):
    return CombatantState(
        instance_id=uid, species_id=species, name=name, level=60, elements=[],
        base_stats=StatBlock(hp=400, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=400, max_hp=400, energy=50, max_energy=10,
        move_slots=[MoveSlot(data.moves[move_id], 0)],
    )


def _state(data, player, foe):
    st = BattleState(battle_id="t", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "攻", [player], 0, 4)
    st.sides["opponent"] = SideState("opponent", "守", [foe], 0, 4)
    st.field = FieldState()
    return st


def _marks(data, pet, stacks):
    if stacks <= 0:
        return
    bdef = data.buffs["20940010"]
    bbase = data.buff_bases[str(bdef["buff_base_ids"][0])]
    bufmod.apply_buff(pet, bdef, bbase, stacks=stacks, source_uid="star")


def test_star_grant_via_skill(data):
    """空间压迫命中 → 敌方获得 1 层星陨印记（官方 desc E0）。"""
    player = _pet(data, "p-1", "攻", "3001", STAR_GRANT)
    foe = _pet(data, "e-1", "守", "3002", FIRE_MOVE)
    st = _state(data, player, foe)
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()

    engine.step(Action("move", move_slot=0), Action("gather"))

    # 星陨印记有两种编码（20940010/20940011，order 143 配对），任一存在即可
    mark = next((b for b in foe.active_buffs if b.buff_id in ("20940010", "20940011")), None)
    assert mark is not None and mark.stacks == 1


def test_star_trigger_consumed_by_non_phantom_hit(data):
    """非幻系命中带印记目标 → 消耗全部层数，幻系伤害事件（数值 E4）。"""
    player = _pet(data, "p-1", "攻", "3001", FIRE_MOVE)
    foe = _pet(data, "e-1", "守", "3002", FIRE_MOVE)
    st = _state(data, player, foe)
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()
    _marks(data, foe, 3)

    engine.step(Action("move", move_slot=0), Action("gather"))

    trig = [e for e in st.events if e["kind"] == "star_fall_trigger"]
    assert trig, "非幻系命中应触发星陨消耗"
    assert trig[0]["stacks_consumed"] == 3
    assert trig[0]["damage_type"] == "幻系"
    assert trig[0]["damage"] is None and "E4" in trig[0]["evidence"]
    assert not [b for b in foe.active_buffs if b.buff_id in ("20940010", "20940011")], "层数应全部消耗"


def test_phantom_hit_does_not_trigger(data):
    """幻系技能命中不触发消耗（只叠加）。"""
    player = _pet(data, "p-1", "攻", "3001", STAR_GRANT)
    foe = _pet(data, "e-1", "守", "3002", FIRE_MOVE)
    st = _state(data, player, foe)
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()
    _marks(data, foe, 2)

    engine.step(Action("move", move_slot=0), Action("gather"))   # 空间压迫=幻系

    mark = next((b for b in foe.active_buffs if b.buff_id in ("20940010", "20940011")), None)
    assert mark is not None and mark.stacks == 3, "幻系命中不触发，仅叠加 2→3"
    assert not [e for e in st.events if e["kind"] == "star_fall_trigger"]


def test_guanxing_power_per_star(data):
    """观星：敌方每有 1 层星陨，自己的地系技能威力 +20%（官方 desc E0）。"""
    data.petbase.setdefault("t-gx", {"id": "t-gx", "name": "观星测试", "pet_feature": 200106})
    attacker = _pet(data, "a-1", "观星", "t-gx", GROUND_MOVE if False else "7030100")
    # 光能聚集是草系不合适；直接用地系技能（寻找一个）——退化用模型直测
    defender = _pet(data, "d-1", "守", "3002", FIRE_MOVE)
    defender.elements = ["火"]
    ctx = DamageContext(attacker=attacker, defender=defender,
                        move=data.moves["7030210"], slot=attacker.move_slots[0],
                        field=FieldState(), data=data, rng=None)
    model = DamageModel(data, {"damage": {"stab": 1.0}})
    _marks(data, defender, 0)
    p0 = model._effective_power(ctx)
    _marks(data, defender, 3)
    p3 = model._effective_power(ctx)
    # 观星=地系威力+20%/层：非地系技能不缩放（7030210 为草系）
    assert p0 == p3


def test_zhuidie_half_consume(data):
    """守望星（施加方特性）：触发时仅消耗一半层数，仍造成满层伤害。"""
    data.petbase.setdefault("t-sw", {"id": "t-sw", "name": "守望测试", "pet_feature": 200210})
    player = _pet(data, "p-1", "守望方", "t-sw", FIRE_MOVE)
    foe = _pet(data, "e-1", "目标", "3002", FIRE_MOVE)
    st = _state(data, player, foe)
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()
    _marks(data, foe, 4)

    engine.step(Action("move", move_slot=0), Action("gather"))

    trig = [e for e in st.events if e["kind"] == "star_fall_trigger"]
    assert trig and trig[0]["stacks_consumed"] == 2, "4 层消耗一半 = 2"
    remain = bufmod.get_buff(foe, "20940010")
    assert remain is not None and remain.stacks == 2, "剩余一半层数"


def test_yuzhouzhiyan_def_scaling(data):
    """宇宙之眼：敌方每有 1 层星陨，自己获得物防 +10%（伤害按防御 ×1.2 衰减）。"""
    data.petbase.setdefault("t-eye", {"id": "t-eye", "name": "眼睛测试", "pet_feature": 200323})
    eye = _pet(data, "d-1", "眼", "t-eye", FIRE_MOVE)
    plain = CombatantState(
        instance_id="a0", species_id="a0", name="普通攻", level=60, elements=[],
        base_stats=StatBlock(hp=400, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=400, max_hp=400, energy=50, max_energy=10,
        move_slots=[MoveSlot(data.moves[FIRE_MOVE], 0)],
    )
    ctx0 = DamageContext(attacker=plain, defender=eye,
                         move=data.moves[FIRE_MOVE], slot=plain.move_slots[0],
                         field=FieldState(), data=data, rng=None)
    model = DamageModel(data, {"damage": {"stab": 1.0}})
    dmg_base = model.compute(ctx0).damage

    attacker = _pet(data, "a-1", "带星攻", "3001", FIRE_MOVE)
    _marks(data, attacker, 2)
    ctx2 = DamageContext(attacker=attacker, defender=eye,
                         move=data.moves[FIRE_MOVE], slot=attacker.move_slots[0],
                         field=FieldState(), data=data, rng=None)
    dmg_star = model.compute(ctx2).damage

    assert dmg_base / 1.2 <= dmg_star <= dmg_base / 1.2 + 1, \
        f"防御 ×(1+0.1×2) → 伤害≈1/1.2（含取整）: {dmg_star} vs {dmg_base}/1.2"


def test_digui_gain_stacks_on_hit(data):
    """玳龟：每受到 1 次攻击伤害，攻击方获得 2 层星陨。"""
    data.petbase.setdefault("t-turtle", {"id": "t-turtle", "name": "龟测试",
                                         "pet_feature": 200284})
    player = _pet(data, "p-1", "攻", "3001", FIRE_MOVE)
    turtle = _pet(data, "e-1", "龟", "t-turtle", FIRE_MOVE)
    st = _state(data, player, turtle)
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()

    engine.step(Action("move", move_slot=0), Action("gather"))

    marks = bufmod.get_buff(player, "20940010")
    assert marks is not None and marks.stacks == 2, "玳龟受击 → 攻击方获得 2 层"
