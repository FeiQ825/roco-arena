"""Bridge: 引擎 BattleState ↔ 子智能体 BattleObservation/Action。"""

from __future__ import annotations

from typing import Any

from ..engine.state import Action as EngineAction
from ..engine.state import BattleState
from .base import Action as AgentAction
from .base import AgentDecision, BattleObservation, InvalidAction


def _hidden_member() -> dict[str, Any]:
    return {"hidden": True}


def _visible_member(c, *, include_moves: bool = True) -> dict[str, Any]:
    return {
        "instance_id": c.instance_id,
        "species_id": c.species_id,
        "name": c.name,
        "level": c.level,
        "elements": list(c.elements),
        "hp": c.hp,
        "max_hp": c.max_hp,
        "energy": c.energy,
        "statuses": dict(c.statuses),
        "stages": dict(c.stages),
        "fainted": c.fainted,
        "moves": (
            [
                {
                    "slot": m.slot_index,
                    "move_id": m.move.skill_id,
                    "name_zh": m.move.name_zh,
                    "element": m.move.element,
                    "category": m.move.category,
                    "energy_cost": m.move.energy_cost,
                    "priority": m.move.priority,
                    "power_params": list(m.move.power_params),
                }
                for m in c.active_moves()
            ]
            if include_moves
            else None
        ),
    }


def observation_from_state(state: BattleState, side_id: str,
                           legal: list[EngineAction]) -> BattleObservation:
    sides = {}
    for sid, side in state.sides.items():
        if sid == side_id:
            members = [_visible_member(c) for c in side.team]
        else:
            # 官方规则：对手后排只有登场过后才可见；这里先只暴露当前出战
            members = [
                _visible_member(c) if i == side.active_index else _hidden_member()
                for i, c in enumerate(side.team)
            ]
        sides[sid] = {
            "name": side.name,
            "available_hp": side.available_hp,
            "active_index": side.active_index,
            "alive_count": side.alive_count(),
            "team": members,
        }
    visible_state = {
        "turn": state.turn,
        "mode_id": state.mode_id,
        "field": {
            "weather": state.field.weather,
            "weather_turns": state.field.weather_turns,
            "order_rule": state.field.order_rule,
        },
        "sides": sides,
        "you": side_id,
    }
    legal_actions = [
        AgentAction(kind=a.kind, move_slot=a.move_slot,
                    switch_slot=a.switch_slot, item_id=a.item_id,
                    magic_target=a.magic_target, choice=a.choice)
        for a in legal
    ]
    return BattleObservation(
        state=visible_state,
        action_mask=[True] * len(legal_actions),
        legal_actions=legal_actions,
        turn=state.turn,
        history=[e for e in state.events[-50:]],
    )


def to_engine_action(decision: AgentDecision,
                     legal: list[EngineAction]) -> EngineAction:
    a = decision.action
    for cand in legal:
        if (cand.kind == a.kind
                and cand.move_slot == a.move_slot
                and cand.switch_slot == a.switch_slot
                and cand.item_id == a.item_id
                and cand.magic_target == a.magic_target
                and cand.choice == a.choice):
            return cand
    raise InvalidAction(f"action not legal: {a}")


def fallback_action(legal: list[EngineAction]) -> EngineAction:
    for a in legal:
        if a.kind == "move":
            return a
    for a in legal:
        if a.kind == "gather":
            return a
    return legal[0] if legal else EngineAction("wait")
