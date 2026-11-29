"""PVP 模式字段 / 同速权重 / 逃跑：官方 BATTLE_CONF + BATTLE_GLOBAL 证据。"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine.state import Action


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _pet(data, iid, hp=500):
    mv = data.moves["7020360"]
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        base_stats=StatBlock(hp=hp, atk=100, defense=100, spatk=100,
                             spdef=100, speed=100),
        hp=hp, max_hp=hp, energy=10, max_energy=10,
        move_slots=[MoveSlot(mv, 0)])


def _battle(data, mode="1001", n=1, seed=1):
    st = BattleState(battle_id="tmode", mode_id=mode)
    st.sides["player"] = SideState("player", "A",
                                   [_pet(data, f"p{i}") for i in range(n)], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B",
                                     [_pet(data, f"o{i}") for i in range(n)], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=seed)
    eng.battle_start()
    return st, eng


def test_mode_fields_from_battle_conf(data):
    _, eng = _battle(data, mode="6001", n=3)
    assert eng.team_num == 3
    assert eng.can_switch is True
    assert eng.can_escape is True
    assert eng.can_use_item is False
    assert eng.is_mark_close is False


def test_escape_is_legal_but_random_agent_skips(data):
    st, eng = _battle(data, n=1)
    kinds = {a.kind for a in eng.legal_actions("player")}
    assert "flee" in kinds
    eng.step(Action("flee"), Action("gather"))
    assert st.finished and st.winner == "opponent"
    assert any(e.get("kind") == "battle_fled" for e in st.events)


def test_same_speed_uses_official_weights(data):
    _, eng = _battle(data, n=1, seed=12345)
    assert eng.tie_weights == [3, 2]
    wins = 0
    n = 2000
    for _ in range(n):
        first, *_ = eng._determine_order(
            "player", Action("gather"), "opponent", Action("gather"))
        wins += first == "player"
    # 3:2 → 0.60；允许抽样误差
    assert 0.55 < wins / n < 0.65, wins / n


def test_can_switch_false_blocks_switch_actions(data, monkeypatch):
    modes = list(data.battle_modes)
    fake = {"pvp_mode_id": "9001", "name_zh": "test", "team_num": 1,
            "battle": {"max_round": 50, "player_available_hp": 4,
                       "enemy_available_hp": 4, "can_switch": 0,
                       "can_escape": 0, "can_use_item": 0,
                       "is_mark_close": False}}
    monkeypatch.setattr(data, "battle_modes", modes + [fake])
    st, eng = _battle(data, mode="9001", n=2)
    kinds = {a.kind for a in eng.legal_actions("player")}
    assert "switch" not in kinds
    assert "flee" not in kinds


def test_both_switch_uses_speed_order(data):
    st, eng = _battle(data, n=2, seed=7)
    eng.step(Action("switch", switch_slot=1), Action("switch", switch_slot=1))
    assert st.sides["player"].active_index == 1
    assert st.sides["opponent"].active_index == 1
    assert any(e.get("kind") == "switch_both" for e in st.events)


def test_switch_does_not_end_turn_opponent_acts(data):
    """E2 实测：主动换人不结束回合；对手行动打新上场精灵，换人方不主动行动。"""
    st, eng = _battle(data, n=2, seed=7)
    assert eng.switch_ends_turn is False
    new = st.sides["player"].team[1]
    eng.step(Action("switch", switch_slot=1), Action("move", move_slot=0))
    assert st.sides["player"].active is new
    assert new.hp < new.max_hp, "对手攻击应落在新上场精灵"
    assert any(e.get("kind") == "move_used" and e.get("side") == "opponent"
               for e in st.events)
    assert not any(e.get("kind") == "move_used" and e.get("side") == "player"
                   for e in st.events), "未带 move_slot 的换人只换人、不行动"


def test_switch_and_move_same_turn(data):
    """E2 实测 r12：换人后新上场精灵同回合仍可用技能（401 换上场后放 7150260）。"""
    st, eng = _battle(data, n=2, seed=7)
    new = st.sides["player"].team[1]
    eng.step(Action("switch", switch_slot=1, move_slot=0),
             Action("move", move_slot=0))
    assert st.sides["player"].active is new
    used = [e for e in st.events
            if e.get("kind") == "move_used" and e.get("side") == "player"]
    assert used, "换人+技能同回合：新精灵应执行技能"
    assert used[-1]["move_id"] == new.move_slots[0].move.skill_id


def test_positive_mark_cap_replaces_old(data):
    from roco_arena.engine import buffs as bm
    st, eng = _battle(data, n=1)
    cur = st.sides["player"].active
    b1 = data.buffs["20230020"]
    b2 = data.buffs["20230021"]
    bm.apply_buff(cur, b1, data.buff_bases[str(b1["buff_base_ids"][0])], stacks=1)
    bm.apply_buff(cur, b2, data.buff_bases[str(b2["buff_base_ids"][0])], stacks=1)
    assert bm.get_buff(cur, "20230020") is None
    assert bm.get_buff(cur, "20230021") is not None
    eng.step(Action("gather"), Action("gather"))
    assert any(e.get("kind") == "mark_replaced" for e in st.events)


def test_side_level_player_magic(data):
    st, eng = _battle(data, n=1)
    side = st.sides["player"]
    side.magic_skill = "7010010"
    side.magic_uses = 1
    assert "magic" in {a.kind for a in eng.legal_actions("player")}
    eng.step(Action("magic", magic_target=0), Action("gather"))
    assert side.magic_uses == 0
    assert any(e.get("kind") == "magic_used" for e in st.events)


def test_is_mark_close_rejects_marks(data, monkeypatch):
    from roco_arena.engine import buffs as bm
    modes = list(data.battle_modes)
    fake = {"pvp_mode_id": "9002", "name_zh": "test-close", "team_num": 1,
            "battle": {"max_round": 50, "player_available_hp": 4,
                       "enemy_available_hp": 4, "can_switch": 1,
                       "can_escape": 1, "can_use_item": 0,
                       "is_mark_close": True}}
    monkeypatch.setattr(data, "battle_modes", modes + [fake])
    st, eng = _battle(data, mode="9002", n=1)
    cur = st.sides["player"].active
    b = data.buffs["20230020"]
    assert bm.apply_buff(cur, b, data.buff_bases[str(b["buff_base_ids"][0])],
                         stacks=1) is None
