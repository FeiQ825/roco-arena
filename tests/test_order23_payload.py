"""order 23 触发式 payload（params[6]/[7]）与 order18 入场偷能回归。

锚点（E0 表结构 + 官方 desc）：
- 碰瓷 200089：恶系技能后敌方失去 2 能量（p7=1019012, p9=2）
- 灵魂灼伤 200150：冰系技能→敌方 4 层灼烧；火系技能→敌方 2 层冻结
- 燃烧效率变更 200154：火系攻击技能→敌方 2 层灼烧（desc 兜底层数）
- 月牙雪糕 200205：攻击前按敌方冻结层数挂星陨印记（p8=3，1053025 路由）
- 与星星同行 200217：只转化敌方印记，且不会把新星陨再翻倍
- 嫁祸 200143：每失去 25% 生命给连击 buff（1043005 只执行一次）
- 力量层：持久 order23 威力 buff 不应被 params[10]=1 误删；旧 power_bonus 不重复叠算
- 小偷小摸 200155 / 大捞一笔 280015：入场偷取敌方能量（order18）
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from roco_arena.engine import (
    BattleEngine, BattleState, CombatantState, EngineData, FieldState,
    MoveSlot, SideState, StatBlock,
)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine import buffs as bufmod
from roco_arena.engine.state import Action


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _pet(data: EngineData, uid: str, move_id: str = "7020360", *,
         ability: str | None = None, energy: int = 10, hp: int = 2000,
         speed: int = 100) -> CombatantState:
    return CombatantState(
        instance_id=uid, species_id="3001", name=uid, level=60, elements=[],
        ability_id=ability or "none",
        base_stats=StatBlock(hp=hp, atk=100, defense=100,
                             spatk=100, spdef=100, speed=speed),
        hp=hp, max_hp=hp, energy=energy, max_energy=10,
        move_slots=[MoveSlot(data.moves[move_id], 0)],
    )


def _battle(data: EngineData, player: CombatantState,
            opponent: CombatantState) -> tuple[BattleState, BattleEngine]:
    st = BattleState(battle_id="order23", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "攻", [player], 0, 4)
    st.sides["opponent"] = SideState("opponent", "守", [opponent], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def _apply(data: EngineData, pet: CombatantState, bid: str, stacks: int = 1) -> None:
    bdef = data.buffs[bid]
    base = data.buff_bases[str(bdef["buff_base_ids"][0])]
    bufmod.apply_buff(pet, bdef, base, stacks=stacks, source_uid="test")


def test_entry_energy_steal(data):
    """order18：小偷小摸 2 能量 / 大捞一笔 3 能量，入场即生效。"""
    for fid, amount in [("200155", 2), ("280015", 3)]:
        a = _pet(data, "a", ability=fid, energy=5)
        b = _pet(data, "b", energy=10)
        st, _eng = _battle(data, a, b)
        assert a.energy == 5 + amount
        assert b.energy == 10 - amount
        stolen = [e for e in st.events if e["kind"] == "energy_stolen"]
        assert stolen and stolen[0]["amount"] == amount


def test_pengci_dark_skill_drains_enemy_energy(data):
    """碰瓷 200089：恶系技能后敌方失去 2 能量；非恶系不触发。"""
    a = _pet(data, "a", "7180070", ability="200089", speed=200)
    b = _pet(data, "b", energy=5, speed=10)
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    lost = [e for e in st.events if e["kind"] == "energy_lost"
            and e.get("effect_id") == "1019012"]
    assert lost and lost[0]["target"] == "b" and lost[0]["amount"] == 2

    a2 = _pet(data, "a2", "7040170", ability="200089", speed=200)
    b2 = _pet(data, "b2", energy=5, speed=10)
    st2, eng2 = _battle(data, a2, b2)
    eng2.step(Action("move", move_slot=0), Action("gather"))
    assert not [e for e in st2.events if e["kind"] == "energy_lost"
                and e.get("effect_id") == "1019012"]


def test_soul_burn_ice_and_fire_branches(data):
    """灵魂灼伤 200150：冰系→4 层灼烧；火系→2 层冻结。"""
    ice = _pet(data, "ice", "7090100", ability="200150", speed=200)
    foe = _pet(data, "foe", speed=10)
    st, eng = _battle(data, ice, foe)
    eng.step(Action("move", move_slot=0), Action("gather"))
    burn = [e for e in st.events if e["kind"] == "buff_applied"
            and e.get("buff_id") == "20070020"]
    assert burn and burn[-1]["target"] == "foe" and burn[-1]["stacks"] == 4

    fire = _pet(data, "fire", "7040170", ability="200150", speed=200)
    foe2 = _pet(data, "foe2", speed=10)
    st2, eng2 = _battle(data, fire, foe2)
    eng2.step(Action("move", move_slot=0), Action("gather"))
    # order35 分支经 BuffDsl 直接施加（只记 dsl_after_skill），以最终 buff 为准
    freeze = bufmod.get_buff(foe2, "20580010")
    assert freeze is not None and freeze.stacks == 2


def test_combustion_efficiency_attack_only_and_two_layers(data):
    """燃烧效率 200154：火系攻击赋予 2 层灼烧；火系状态技不触发。"""
    a = _pet(data, "a", "7040170", ability="200154", speed=200)  # 火苗（物攻）
    b = _pet(data, "b", speed=10)
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    applied = [e for e in st.events if e["kind"] == "buff_applied"
               and e.get("buff_id") == "20070020"]
    assert applied and applied[-1]["target"] == "b" and applied[-1]["stacks"] == 2

    # 烧热 7000333 是火系状态技能（非攻击）
    a2 = _pet(data, "a2", "7000333", ability="200154", speed=200)
    b2 = _pet(data, "b2", speed=10)
    st2, eng2 = _battle(data, a2, b2)
    eng2.step(Action("move", move_slot=0), Action("gather"))
    assert not [e for e in st2.events if e["kind"] == "order23_payload_triggered"
                and e.get("feature_id") == "200154"]


def test_mooncake_adds_star_marks_before_attack(data):
    """月牙雪糕 200205：攻击前按敌方冻结层数挂星陨；幻系攻击不消耗印记。"""
    a = _pet(data, "a", "7190250", ability="200205", speed=200)  # 偷师（幻）
    b = _pet(data, "b", speed=10)
    _apply(data, b, "20580010", stacks=2)
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    pre = [e for e in st.events if e["kind"] == "order23_payload_triggered"
           and e.get("feature_id") == "200205"]
    assert pre and pre[0]["phase"] == "pre_attack"
    assert pre[0]["target"] == "b"
    inst = bufmod.get_buff(b, "20940010")
    assert inst is not None and inst.stacks == 2


def test_star_walker_only_converts_enemy_once(data):
    """与星星同行 200217：敌方 3 层印记→3 层星陨（不递归翻倍），己方印记不动。"""
    a = _pet(data, "a", "7190250", ability="200217", speed=200)
    b = _pet(data, "b", speed=10)
    _apply(data, a, "20070011", stacks=2)
    _apply(data, b, "20070011", stacks=3)
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert bufmod.get_buff(b, "20070011") is None
    star = bufmod.get_buff(b, "20940010")
    assert star is not None and star.stacks == 3
    own = bufmod.get_buff(a, "20070011")
    assert own is not None and own.stacks == 2


def test_jiahuo_applies_combo_buff_once(data):
    """嫁祸 200143：15% 生命→6 层连击 buff（旧路径+新路径会双算成 12）。"""
    a = _pet(data, "a", "7190250", ability="200143", hp=2000, speed=200)
    a.hp = 300
    b = _pet(data, "b", speed=10)
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    used = [e for e in st.events if e["kind"] == "move_used"][0]
    assert used["segments"] == 7            # 1 基础段 + 6 层嫁祸连击
    assert bufmod.get_buff(a, "21080150") is None
    consumed = [e for e in st.events if e["kind"] == "combo_buff_consumed"]
    assert consumed and consumed[0]["stacks"] == 6
    assert len([e for e in st.events if e["kind"] == "order23_payload_triggered"
                and e.get("feature_id") == "200143"]) == 1


def test_order23_power_not_double_counted(data):
    """伺机而动 +70：35 威力技能应为 105，旧 power_bonus 重复叠算会变 175。"""
    a = _pet(data, "a", "7020360", speed=200)
    b = _pet(data, "b", speed=10)
    _apply(data, a, "20230010")
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    dmg = [e for e in st.events if e["kind"] == "damage_dealt"][0]
    assert dmg["power"] == pytest.approx(105.0)


def test_persistent_order23_power_buff_not_consumed(data):
    """20230440「技能威力+10」是持久 buff：命中后不应被 params[10]=1 误删。"""
    a = _pet(data, "a", "7020360", speed=200)
    b = _pet(data, "b", speed=10)
    _apply(data, a, "20230440")
    st, eng = _battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("gather"))
    assert bufmod.get_buff(a, "20230440") is not None
    assert not [e for e in st.events if e["kind"] == "power_buff_consumed"]
    dmg = [e for e in st.events if e["kind"] == "damage_dealt"][0]
    assert dmg["power"] == pytest.approx(45.0)


def test_order23_element_list_filter(data):
    """20230480 身经百练：水系/武系技能 +10%，火系不受影响。"""
    a = _pet(data, "a")
    _apply(data, a, "20230480")
    water = data.moves["7020360"].__class__(
        **{**data.moves["7020360"].__dict__, "element": "水"})
    fire = data.moves["7020360"].__class__(
        **{**data.moves["7020360"].__dict__, "element": "火"})
    assert bo.order23_power_bonus(data, a, water)[1] == pytest.approx(1.1)
    assert bo.order23_power_bonus(data, a, fire)[1] == pytest.approx(1.0)
