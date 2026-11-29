"""Battle sub-agent interface.

The orchestrator (main AI) owns goals, data refresh, evaluation and scheduling.
A ``BattleAgent`` owns only the per-turn decision. It reads a visible
``BattleObservation`` and returns an ``Action`` plus a short rationale; all
state changes go through the engine.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class Action:
    kind: str                       # move / switch / magic / item / wait / flee
    move_slot: int | None = None    # 0..3
    switch_slot: int | None = None  # 0..5
    item_id: str | None = None
    target: str | None = None       # opponent / self
    magic_target: int | None = None # 玩家魔法目标（我方队伍位次）
    choice: int | None = None       # 选择分支（desc_id=3019）


@dataclass
class BattleObservation:
    """Visible state only; hidden backline is masked/unknown."""
    state: dict[str, Any]
    action_mask: list[bool]
    legal_actions: list[Action]
    turn: int
    history: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class AgentContext:
    seed: int
    time_budget_ms: int = 100
    engine: Any = None              # optional read-only simulation tools
    tools: dict[str, Any] = field(default_factory=dict)


@dataclass
class AgentDecision:
    action: Action
    confidence: float = 1.0
    rationale: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)


class BattleAgent(Protocol):
    def decide(self, obs: BattleObservation, ctx: AgentContext) -> AgentDecision:
        ...


class InvalidAction(ValueError):
    pass


def validate_decision(decision: AgentDecision, obs: BattleObservation) -> AgentDecision:
    """Reject illegal actions; the runtime falls back to a legal one."""
    if decision.action not in obs.legal_actions:
        raise InvalidAction(f"action not in legal_actions: {decision.action}")
    return decision
