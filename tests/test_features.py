"""特性系统 + 种族值：官方数据加载与解释器跑通测试。

官方结构（E0）：
- 特性 = SKILL_CONF 被动行（energy_cost=0），features.json 按 id 段分类
- PETBASE_CONF.pet_feature 引用特性 id；六维种族值在 PETBASE_CONF 行内
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from roco_arena.engine import EngineData


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def test_feature_rows_loaded(data):
    # 当前版特性行：pet 339 + boss 41 + worldboss 199 + hidden 18 = 597
    assert len(data.features) == 597
    f = data.features["200076"]
    assert f.name_zh == "氧循环"
    assert f.energy_cost == 0
    assert f.is_status()
    # 效果链与主动技能同构：第一个引用落 BUFF_CONF
    assert f.effects[0]["kind"] == "buff"
    assert f.effects[0]["effect_id"] == 20350030
    # 当前版新增特性存在
    assert data.features["200308"].name_zh == "安眠"


def test_feature_categories(data):
    # boss / hidden / worldboss 段（当前版扩容：41/18/199）
    assert data.features["280001"].name_zh == "浪潮"       # 首领特性
    assert data.features["299002"].name_zh == "？？？"     # 隐藏占位
    assert data.features["7800010"].name_zh == "风起"      # 世界 Boss
    worldboss = [k for k in data.features if 7800000 <= int(k) <= 7899999]
    assert len(worldboss) == 199


def test_petbase_race_stats(data):
    # 喵喵 3001 官方种族值（当前版本解码，六维与 aoe 一致）
    row = data.petbase["3001"]
    assert row["name"] == "喵喵"
    assert row["hp_max_race"] == 65
    assert row["phy_attack_race"] == 66
    assert row["spe_attack_race"] == 66
    assert row["phy_defence_race"] == 49
    assert row["spe_defence_race"] == 91
    assert row["speed_race"] == 33
    # SUM_race 当前 schema 已移除，由六维计算；aoe 存的 346 与其自身六维（370）不符（字段陈旧）
    assert row["SUM_race"] == 370
    assert row["max_energy"] == 10
    assert row["base_point_limit"] == 126
    # 官方暴伤万分比（2×）
    assert row["critical_dam"] == 20000


def test_pet_feature_index(data):
    # 喵喵引用特性 200076
    assert "3001" in data.pets_by_feature["200076"]
    row = data.petbase["3001"]
    assert str(row["pet_feature"]) == "200076"
    # 当前版本 schema 已移除 pet_chaos_feature/pet_glass_feature（异色/闪光形态
    # 改用独立形态行表达，如 3746 雪影娃娃·春日）；索引只用 pet_feature
    referenced = {str(r["pet_feature"]) for r in data.petbase.values()
                  if r.get("pet_feature")}
    assert referenced <= set(data.pets_by_feature)


def test_feature_runs_through_interpreter(data):
    """特性行的 skill_result 走同一个官方解释器（0 能耗被动技能）。"""
    from roco_arena.engine import BattleEngine, BattleState, CombatantState, FieldState, MoveSlot, SideState, StatBlock
    from roco_arena.engine import buffs as bufmod
    from roco_arena.engine.effects import EffectContext, EffectResolver

    feat = data.features["200076"]
    # 氧循环：使用草系技能后回复10%生命 → 官方实现是给自身挂 buff 20350030
    user = CombatantState(
        instance_id="p-1", species_id="3001", name="喵喵", level=60, elements=["草"],
        base_stats=StatBlock(hp=400, atk=66, defense=49, spatk=66, spdef=91, speed=33),
        hp=200, max_hp=400, energy=0, max_energy=10,
        move_slots=[MoveSlot(next(iter(data.moves.values())), 0)],
    )
    foe = CombatantState(
        instance_id="e-1", species_id="3002", name="水蓝蓝", level=60, elements=["水"],
        base_stats=StatBlock(hp=400, atk=35, defense=56, spatk=76, spdef=79, speed=51),
        hp=400, max_hp=400, energy=0, max_energy=10,
        move_slots=[MoveSlot(next(iter(data.moves.values())), 0)],
    )
    st = BattleState(battle_id="t", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "攻方", [user], 0, 4)
    st.sides["opponent"] = SideState("opponent", "守方", [foe], 0, 4)
    st.field = FieldState()

    resolver = EffectResolver()
    events: list[dict] = []
    ctx = EffectContext(user=user, target=foe, move=feat, slot=None,
                        field=st.field, data=data, rng=None,
                        log=events.append)
    resolver.resolve(ctx, feat.effects)

    buffs = [e for e in events if e["kind"] == "buff_applied"]
    assert buffs, f"特性行应通过官方解释器挂 buff: {events}"
    inst = bufmod.get_buff(user, "20350030")
    assert inst is not None, "氧循环 buff 应挂在自身"
