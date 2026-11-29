from __future__ import annotations

import pytest

from roco_arena.agents import Action, AgentDecision, BattleObservation, InvalidAction, validate_decision


def _obs() -> BattleObservation:
    move = Action("move", move_slot=0)
    return BattleObservation(
        state={"turn": 1},
        action_mask=[True, False],
        legal_actions=[move, Action("wait")],
        turn=1,
    )


def test_validate_decision_accepts_legal_action():
    obs = _obs()
    d = AgentDecision(action=obs.legal_actions[0], confidence=0.9, rationale="kill")
    assert validate_decision(d, obs) is d


def test_validate_decision_rejects_illegal_action():
    obs = _obs()
    d = AgentDecision(action=Action("move", move_slot=3), rationale="illegal")
    with pytest.raises(InvalidAction):
        validate_decision(d, obs)
