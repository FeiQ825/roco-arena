"""PVP 防御类技能不可连续使用（PVP_MATCH_TIPS_CONF[4] 官方文本）。

「如果精灵上回合用过防御的话，本回合是一定无法防御的，抓住机会吧！」
实现：config0_official.turn.defense_no_repeat=true；Skill_Type=3 归 defense。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import EngineData
from roco_arena.engine.state import Action
from roco_arena.pvp.config import load_config
from tests.helpers import make_battle, make_pet

SPECIES = "3001"
DEFEND = "7020780"     # 防御：Skill_Type=3
PREVENT = "7021110"    # 有效预防：Skill_Type=3
PLAIN = "7020360"      # 抓挠：普通攻击技


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _battle(data):
    a = make_pet(data, SPECIES, "a", [DEFEND, PREVENT, PLAIN], hp=600, energy=20)
    b = make_pet(data, SPECIES, "b", [PLAIN], hp=600, energy=20)
    a.base_stats.speed = 200
    b.base_stats.speed = 10
    return make_battle(data, a, b, pvp_config=load_config("config0_official"))


def test_defense_skills_removed_from_legal_actions_after_defense_turn(data):
    st, eng = _battle(data)
    a = st.sides["player"].active
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    assert a.last_turn_category == "defense"
    legal = eng.legal_actions("player")
    move_slots = {act.move_slot for act in legal if act.kind == "move"}
    assert 0 not in move_slots and 1 not in move_slots      # 两个防御技都被禁
    assert 2 in move_slots                                  # 普通攻击技仍可选
    assert any(act.kind == "gather" for act in legal)


def test_illegal_defense_action_is_blocked_without_cost(data):
    st, eng = _battle(data)
    a = st.sides["player"].active
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    energy_before = a.energy
    n0 = len(st.events)
    eng.step(Action("move", move_slot=1), Action("gather"))
    assert any(e.get("kind") == "defense_blocked" and e.get("skill_id") == PREVENT
               for e in st.events[n0:])
    assert not any(e.get("kind") == "move_used" and e.get("move_id") == PREVENT
                   for e in st.events[n0:])
    assert a.energy == energy_before                        # 被拦截不扣能量


def test_defense_becomes_legal_again_after_non_defense_turn(data):
    st, eng = _battle(data)
    a = st.sides["player"].active
    eng.step(Action("move", move_slot=0), Action("gather"))  # 回合1 防御
    legal1 = {act.move_slot for act in eng.legal_actions("player") if act.kind == "move"}
    assert 0 not in legal1
    eng.step(Action("move", move_slot=2), Action("gather"))  # 回合2 普通攻击
    assert a.last_turn_category == "attack"
    legal2 = {act.move_slot for act in eng.legal_actions("player") if act.kind == "move"}
    assert 0 in legal2 and 1 in legal2                      # 回合3 防御恢复可用


def test_config0_enables_defense_no_repeat(data):
    cfg = load_config("config0_official")
    assert cfg.get("turn.defense_no_repeat") is True
