"""蓄力状态机端到端测试（desc_id=1007，官方 desc 锚定 charge.yaml）。

官方锚定（E0）：
- 蓄力技使用后挂蓄力 buff 20880010（add_max=1、无回合数、
  is_clean_when_rest=1）→ 蓄力是持续状态，不是自动行动
- 释放 = 玩家再次选择正在蓄力的技能（嫉妒"蓄力状态下可以使用任一携带
  技能"反证：默认只能用蓄力中的那个技能）
- 积蓄"可继续蓄力一回合，最终技能释放次数+1"→ 释放段数 = 蓄力层数
- 龙血/龙守望"本技能可以在蓄力状态下使用"→ 豁免技
- 怨力打击"蓄力期间受到攻击，威力变为敌方技能威力的3倍"
- 上古战龙"应对成功时，下次技能无需蓄力"
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine.state import Action

BLOW_FIRE = "7100130"     # 吹炎：蓄力大招 威力170
CHARGE_ACT = "7100100"    # 蓄力：纯蓄力技（状态展示技，只叠层不锁招）
REVENGE = "7100140"       # 怨力打击：蓄力+被打→威力=敌威力×3
DRAGON_BLOOD = "7100250"  # 龙血：豁免技（"可以在蓄力状态下使用"）
PLAIN = "7020360"         # 抓挠 威力35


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


def _state(data, player, foe, bench_p=None):
    st = BattleState(battle_id="t", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "攻", [player] + (bench_p or []), 0, 4)
    st.sides["opponent"] = SideState("opponent", "守", [foe], 0, 4)
    st.field = FieldState()
    return st


def test_charged_move_defers_then_manual_release(data):
    """吹炎使用→进蓄力不出伤；下回合玩家再次选择才释放（非自动）。"""
    player = _pet(data, "p-1", "3001", BLOW_FIRE)
    foe = _pet(data, "e-1", "3002", PLAIN)
    st = _state(data, player, foe)
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()

    n0 = len(st.events)
    engine.step(Action("move", move_slot=0), Action("gather"))
    evs = st.events[n0:]
    assert any(e["kind"] == "charge_start" and e.get("locked") for e in evs)
    assert not any(e["kind"] == "damage_dealt" for e in evs), "蓄力回合不出伤"
    assert player.charge_stack == 1 and player.charging_move == BLOW_FIRE

    # T2：蓄力状态保留（不是回合结束就消失/自动放）
    assert player.charging_move == BLOW_FIRE
    acts = engine.legal_actions("player")
    releases = [a for a in acts if a.is_move and a.move_slot == 0]
    assert releases, "下回合仍需玩家主动选择该技能释放"
    assert any(a.kind == "gather" for a in acts), "可聚能保留蓄力"

    n1 = len(st.events)
    engine.step(Action("move", move_slot=0), Action("gather"))
    evs1 = st.events[n1:]
    assert any(e["kind"] == "charge_release" for e in evs1), "选择该技能=释放"
    dmg = [e for e in evs1 if e["kind"] == "damage_dealt"]
    assert dmg and dmg[0]["amount"] > 0, "释放造成伤害"
    assert dmg[0]["segments"] == 1, "单层蓄力=1段"
    assert player.charge_stack == 0 and player.charging_move is None


def test_charge_lock_limits_options(data):
    """蓄力锁定：legal_actions 只有释放技/豁免技/聚能/换人。"""
    player = _pet(data, "p-1", "3001", BLOW_FIRE)
    foe = _pet(data, "e-1", "3002", PLAIN)
    st = _state(data, player, foe)
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()

    engine.step(Action("move", move_slot=0), Action("gather"))
    acts = engine.legal_actions("player")
    assert not any(a.is_move and a.move_slot != 0 for a in acts), "其他技能被锁"
    assert any(a.kind == "gather" for a in acts)


def test_charge_exempt_skill_available(data):
    """豁免技（龙血"可以在蓄力状态下使用"）在蓄力锁定下仍可选（E0）。"""
    player = _pet(data, "p-1", "3001", BLOW_FIRE)
    player.move_slots.append(MoveSlot(data.moves[DRAGON_BLOOD], 1))
    foe = _pet(data, "e-1", "3002", PLAIN)
    st = _state(data, player, foe)
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()

    engine.step(Action("move", move_slot=0), Action("gather"))
    acts = engine.legal_actions("player")
    assert any(a.is_move and a.move_slot == 1 for a in acts), "龙血可选用"
    # 用龙血后蓄力保留
    engine.step(Action("move", move_slot=1), Action("gather"))
    assert player.charging_move == BLOW_FIRE, "豁免技不打断蓄力"


def test_multi_release_segments_equal_stack(data):
    """积蓄式叠加：层数=释放段数（"每蓄一回合，释放次数+1"）。"""
    player = _pet(data, "p-1", "3001", CHARGE_ACT)
    foe = _pet(data, "e-1", "3002", PLAIN)
    st = _state(data, player, foe)
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()
    player.move_slots.append(MoveSlot(data.moves[BLOW_FIRE], 1))

    # 纯蓄力技两回合叠 2 层，不锁招
    engine.step(Action("move", move_slot=0), Action("gather"))
    assert player.charge_stack == 1 and player.charging_move is None
    engine.step(Action("move", move_slot=0), Action("gather"))
    assert player.charge_stack == 2, "可继续蓄力"

    # 用吹炎 → 进蓄力（+1 层），charging_move=吹炎
    engine.step(Action("move", move_slot=1), Action("gather"))
    assert player.charging_move == BLOW_FIRE and player.charge_stack == 3

    # 释放 → 3 段（层数=段数）
    n0 = len(st.events)
    engine.step(Action("move", move_slot=1), Action("gather"))
    dmg = [e for e in st.events[n0:] if e["kind"] == "damage_dealt"]
    assert dmg and dmg[0]["segments"] == 3, "3层蓄力→3段释放"


def test_charge_free_skips_charge(data):
    """"下次技能无需蓄力"：免蓄层消耗后当回合直接释放。"""
    player = _pet(data, "p-1", "3001", BLOW_FIRE)
    foe = _pet(data, "e-1", "3002", PLAIN)
    st = _state(data, player, foe)
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()
    player.charge_free = 1

    n0 = len(st.events)
    engine.step(Action("move", move_slot=0), Action("gather"))
    evs = st.events[n0:]
    assert any(e["kind"] == "damage_dealt" for e in evs), "免蓄当回合直接出伤"
    assert not any(e["kind"] == "charge_start" for e in evs)
    assert player.charge_free == 0 and player.charging_move is None


def test_revenge_power_scales_with_hit(data):
    """怨力打击：蓄力期间被打 → 释放威力=敌方技能威力×3（desc E0）。"""
    player = _pet(data, "p-1", "3001", REVENGE)
    foe = _pet(data, "e-1", "3002", PLAIN, speed=50)  # 保证玩家先手进蓄力
    st = _state(data, player, foe)
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()

    n0 = len(st.events)
    engine.step(Action("move", move_slot=0), Action("move", move_slot=0))
    hit = [e for e in st.events[n0:] if e["kind"] == "charge_hit_recorded"]
    assert hit, "蓄力期间被攻击应记录敌方技能威力"
    hit_power = hit[0]["hit_power"]
    assert hit_power > 0

    n1 = len(st.events)
    engine.step(Action("move", move_slot=0), Action("gather"))
    evs1 = st.events[n1:]
    rev = [e for e in evs1 if e["kind"] == "charge_revenge"]
    assert rev and rev[0]["revenge_power"] == hit_power * 3, "威力=敌威力×3"
    dmg = [e for e in evs1 if e["kind"] == "damage_dealt"]
    assert dmg and dmg[0]["power"] == hit_power * 3


def test_switch_clears_charge_field_state(data):
    """蓄力属在场状态（is_clean_when_rest=1）：换人清层/待放招。"""
    bench = _pet(data, "p-2", "3001", PLAIN)
    player = _pet(data, "p-1", "3001", BLOW_FIRE)
    foe = _pet(data, "e-1", "3002", PLAIN)
    st = _state(data, player, foe, bench_p=[bench])
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()

    engine.step(Action("move", move_slot=0), Action("gather"))
    assert player.charge_stack == 1
    player.charge_free = 2

    engine.step(Action("switch", switch_slot=1), Action("gather"))
    assert player.charge_stack == 0 and player.charging_move is None, "下场清蓄力"
    assert player.charge_free == 2, "免蓄层跟人保留"


def test_ancient_dragon_grants_free_on_counter(data):
    """上古战龙（species 3712，特性 200265）：应对成功时下次免蓄（E0 desc）。"""
    player = _pet(data, "p-1", "3712", BLOW_FIRE)
    foe = _pet(data, "e-1", "3002", PLAIN)
    st = _state(data, player, foe)
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()

    engine._grant_free_on_counter("player")
    assert player.charge_free == 1, "应对成功→下次免蓄"
    evs = [e for e in st.events if e["kind"] == "charge_free_granted"]
    assert evs and evs[-1]["source"] == "上古战龙"
