"""BattleRunner：把子智能体接到 BattleEngine 上跑整场。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from ..agents.base import AgentContext
from ..agents.bridge import fallback_action, observation_from_state, to_engine_action
from .data import EngineData
from .state import BattleState
from .turn import BattleEngine


@dataclass
class RunnerResult:
    winner: str | None
    turns: int
    steps: int
    state_hash: str
    events: list[dict]


def run_battle(state: BattleState, data: EngineData, seed: int,
               agent_player=None, agent_opponent=None,
               on_event: Callable[[dict], None] | None = None,
               max_steps: int | None = None,
               pvp_config=None) -> RunnerResult:
    engine = BattleEngine(state, data, seed=seed, pvp_config=pvp_config)
    # 开局初始化必须在所有生产入口统一执行：印记模式（正/负上限、is_mark_close）
    # 与登场特性（cast_moment=12）都只在这里注入。battle_start 幂等，测试/脚本
    # 已手动调用时不会重复。
    engine.battle_start()
    from ..agents.random_agent import RandomAgent
    ap = agent_player or RandomAgent("player", seed=seed)
    ao = agent_opponent or RandomAgent("opponent", seed=seed + 1)
    ctx = AgentContext(seed=seed, tools={"engine": engine, "data": data})
    max_steps = max_steps or (engine.max_turns * 2 + 12)

    # 增量事件游标：一次 step 可能产生多条事件，逐条推送（旧实现只推 events[-1]）
    seen = 0
    if on_event:
        for e in engine.state.events:
            on_event(e)
        seen = len(engine.state.events)

    steps = 0
    while not engine.state.finished and steps < max_steps:
        legal_p = engine.legal_actions("player")
        legal_o = engine.legal_actions("opponent")
        obs_p = observation_from_state(engine.state, "player", legal_p)
        obs_o = observation_from_state(engine.state, "opponent", legal_o)
        # 智能体崩溃降级为兜底动作，但必须留痕：否则 Agent 的 bug 会被当成"它自己选的"
        # （RuleAgent 曾整场抛 AttributeError 而测试全绿）。
        try:
            dec_p = ap.decide(obs_p, ctx)
            a_p = to_engine_action(dec_p, legal_p)
        except Exception as exc:      # noqa: BLE001 —— 降级可接受，静默不可接受
            a_p = fallback_action(legal_p)
            engine.log({"kind": "agent_error", "side": "player",
                        "agent": type(ap).__name__,
                        "error": f"{type(exc).__name__}: {exc}",
                        "fallback": a_p.kind})
        try:
            dec_o = ao.decide(obs_o, ctx)
            a_o = to_engine_action(dec_o, legal_o)
        except Exception as exc:      # noqa: BLE001
            a_o = fallback_action(legal_o)
            engine.log({"kind": "agent_error", "side": "opponent",
                        "agent": type(ao).__name__,
                        "error": f"{type(exc).__name__}: {exc}",
                        "fallback": a_o.kind})
        engine.step(a_p, a_o)
        if on_event:
            for e in engine.state.events[seen:]:
                on_event(e)
            seen = len(engine.state.events)
        steps += 1

    return RunnerResult(
        winner=engine.state.winner,
        turns=engine.state.turn,
        steps=steps,
        state_hash=engine.state.state_hash(),
        events=engine.state.events,
    )
