"""RuleAgent：规则参数读取与 runner 的崩溃留痕。

RuleAgent 是配置化打分智能体（configs/rules.yaml）。旧实现在 decide 里把 `_w()`
（只返回权重数值）当成规则 dict 去调 `.get()`，只要有可用技能或聚能可选就抛
AttributeError；runner 的盲捕获把它换成兜底动作，于是 `agent_player="rule"`
大半场实际不是规则智能体在决策，而测试照样通过。
"""

from __future__ import annotations

import pytest

from roco_arena.agents.random_agent import RandomAgent
from roco_arena.agents.rule_agent import RuleAgent
from roco_arena.engine import (BattleState, CombatantState, EngineData, MoveSlot,
                               SideState, StatBlock)
from roco_arena.engine.runner import run_battle

PLAIN = "7020360"        # 抓挠
REST = "7020640"         # 休息回复


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _pet(data, uid, moves, speed=100):
    return CombatantState(
        instance_id=uid, species_id="3001", name=uid, level=60, elements=[],
        base_stats=StatBlock(hp=600, atk=100, defense=100, spatk=100, spdef=100, speed=speed),
        hp=600, max_hp=600, energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def test_rule_parameters_come_from_the_rule_dict(data):
    agent = RuleAgent("player", seed=1)
    assert agent._w("heal_when_low", 0.0) == 40.0          # _w 只给权重
    assert agent._rule("heal_when_low")["hp_threshold"] == 0.35
    assert agent._rule("energy_management")["low_energy"] == 2


def test_rule_agent_battle_has_no_agent_error(data):
    st = BattleState(battle_id="rule", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [_pet(data, "p-1", [PLAIN, REST])], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [_pet(data, "e-1", [PLAIN], speed=10)], 0, 4)
    res = run_battle(st, data, seed=5,
                     agent_player=RuleAgent("player", seed=5),
                     agent_opponent=RandomAgent("opponent", seed=6))
    assert res.steps > 0
    assert not any(e.get("kind") == "agent_error" for e in res.events), [
        e for e in res.events if e.get("kind") == "agent_error"][:3]
