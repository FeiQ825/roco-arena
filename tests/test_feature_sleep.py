"""安眠特性（200308）：条件门控语义 + 回合末载体机制测试。

官方结构（当前版 E0）：
  特性 200308 → 容器 BUFF 21330030（base 2133003：条件码[3] + payload[20320244, 20173450]）
  - payload 20320244：base [2032024 ×2] = 能耗+2（base 重复即层数）
  - payload 20173450：base 2017345 trigger_type=7 → 效果引用 [1019001, 1005005]

纪律：条件码语义（3=入夜?）未解码 → payload 不施加（不模拟为已满足）；
效果族判据带证据（恢复族 param[1]、能量族 add_des+范围）。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buffs as bufmod

GRASS_MOVE = "7030100"   # 疯狂生长，能耗 3


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _pet(data, uid, name, species, energy=3):
    return CombatantState(
        instance_id=uid, species_id=species, name=name, level=60, elements=[],
        base_stats=StatBlock(hp=400, atk=66, defense=49, spatk=66, spdef=91, speed=33),
        hp=400, max_hp=400, energy=energy, max_energy=10,
        move_slots=[MoveSlot(data.moves[GRASS_MOVE], 0)],
    )


def _state(data, player, foe):
    st = BattleState(battle_id="t", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "攻", [player], 0, 4)
    st.sides["opponent"] = SideState("opponent", "守", [foe], 0, 4)
    st.field = FieldState()
    return st


def test_sleep_container_gated(data):
    """容器挂载 + 条件码 3=入夜；白天（默认 game_time.night=False）payload 不施加。"""
    data.petbase.setdefault("t-sleep", {"id": "t-sleep", "name": "测试安眠",
                                        "pet_feature": 200308})
    player = _pet(data, "p-1", "测试安眠", "t-sleep")
    foe = _pet(data, "e-1", "对手", "3002")
    st = _state(data, player, foe)
    engine = BattleEngine(st, data, seed=1)

    engine.battle_start()

    assert bufmod.get_buff(player, "21330030") is not None, "容器本体应挂载"
    assert bufmod.get_buff(player, "20320244") is None, "白天不该施加"
    assert bufmod.get_buff(player, "20173450") is None, "白天不该施加"
    pend = [e for e in st.events if e["kind"] == "feature_condition_false"]
    assert pend, "应记录条件未满足事件"
    assert pend[0]["condition_code"] == 3
    assert set(pend[0]["payloads"]) == {20320244, 20173450}
    # 能耗不变（+2 未生效——白天不该有）
    assert engine._energy_cost(player, data.moves[GRASS_MOVE]) == 3


def test_sleep_applies_at_night(data, monkeypatch):
    """入夜（ROCO_GAME_TIME=night）→ 容器条件满足：能耗+2 与回合末载体生效。"""
    monkeypatch.setenv("ROCO_GAME_TIME", "night")
    data.petbase.setdefault("t-sleep", {"id": "t-sleep", "name": "测试安眠",
                                        "pet_feature": 200308})
    player = _pet(data, "p-1", "测试安眠", "t-sleep")
    foe = _pet(data, "e-1", "对手", "3002")
    st = _state(data, player, foe)
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()
    assert bufmod.get_buff(player, "20320244") is not None
    assert bufmod.get_buff(player, "20173450") is not None
    assert engine._energy_cost(player, data.moves[GRASS_MOVE]) == 5   # 3 + 2
    assert any(e["kind"] == "feature_condition_met" for e in st.events)


def test_turn_end_carrier_mechanism(data):
    """回合末载体机制：持有 tt=7 载荷 buff → 效果引用结算（5% 恢复 + 1 能量）。

    直接构造载荷 buff 验证机制本身；条件解码后由容器自动挂载走同一路径。
    """
    data.petbase.setdefault("t-sleep", {"id": "t-sleep", "name": "测试安眠",
                                        "pet_feature": 200308})
    player = _pet(data, "p-1", "测试安眠", "t-sleep", energy=3)
    player.hp = 200
    foe = _pet(data, "e-1", "对手", "3002")
    st = _state(data, player, foe)
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()

    bufmod.apply_buff(player, data.buffs["20173450"],
                      data.buff_bases.get("2017345"), stacks=1,
                      source_uid=player.instance_id)
    engine.features.on_turn_end("player")

    assert player.hp == 220, f"5%×400=20 回复后 220, got {player.hp}"
    assert player.energy == 4, f"1 能量后 4, got {player.energy}"
    kinds = [(e["kind"], e.get("effect_id")) for e in st.events]
    assert ("buff_turn_end_effect", "1005005") in kinds
    assert ("buff_turn_end_effect", "1019001") in kinds
    healed = [e for e in st.events if e["kind"] == "heal" and e.get("effect_id") == "1005005"]
    assert healed and healed[0]["amount"] == 20 and healed[0]["fraction_max_hp"] == 0.05
    gained = [e for e in st.events if e["kind"] == "energy_gained" and e.get("effect_id") == "1019001"]
    assert gained and gained[0]["amount"] == 1


def test_energy_cost_unaffected_without_buff(data):
    player = _pet(data, "p-1", "普通", "3001")
    foe = _pet(data, "e-1", "对手", "3002")
    st = _state(data, player, foe)
    engine = BattleEngine(st, data, seed=1)
    engine.battle_start()
    assert engine._energy_cost(player, data.moves[GRASS_MOVE]) == 3
