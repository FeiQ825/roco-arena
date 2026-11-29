"""RandomAgent：合法性/吞吐基线。"""

from __future__ import annotations

import random

from .base import AgentContext, AgentDecision, BattleObservation


class RandomAgent:
    def __init__(self, side_id: str = "player", seed: int = 0):
        self.side_id = side_id
        self.rng = random.Random(seed)

    def decide(self, obs: BattleObservation, ctx: AgentContext) -> AgentDecision:
        # 逃跑是合法动作，但随机基线不应主动投降（否则整局变成掷硬币）
        legal = [a for a in obs.legal_actions if a.kind not in ("wait", "flee")] \
            or obs.legal_actions
        action = self.rng.choice(legal)
        return AgentDecision(action=action, confidence=1.0, rationale="random")
