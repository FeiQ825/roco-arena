"""RuleAgent：配置化打分（斩杀/克制/回复/换宠/能量/先手）。

权重来自 configs/rules.yaml；估计伤害用引擎的 DamageModel（只读）。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from ..engine.damage import DamageContext, DamageModel
from ..engine.state import BattleState
from .base import AgentContext, AgentDecision, BattleObservation

DEFAULT_WEIGHTS = {
    "lethal": {"enabled": True, "weight": 100.0},
    "type_advantage": {"enabled": True, "weight": 30.0},
    "avoid_resisted": {"enabled": True, "weight": 20.0},
    "heal_when_low": {"enabled": True, "weight": 40.0, "hp_threshold": 0.35},
    "switch_when_countered": {"enabled": True, "weight": 25.0},
    "energy_management": {"enabled": True, "weight": 15.0, "low_energy": 2},
    "priority_move": {"enabled": True, "weight": 10.0},
    "counter_play": {"enabled": True, "weight": 12.0},
    "defaults": {"fallback_action": "highest_score", "min_score": -1000.0},
}


def _load_weights(path: Path | None) -> dict[str, Any]:
    if path and path.exists():
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        return {**DEFAULT_WEIGHTS, **(doc.get("rules") or {}), **(doc.get("defaults") or {})}
    return DEFAULT_WEIGHTS


class RuleAgent:
    def __init__(self, side_id: str = "player", seed: int = 0,
                 weights_path: Path | None = None):
        self.side_id = side_id
        self.rng = __import__("random").Random(seed)
        self.w = _load_weights(weights_path)

    def decide(self, obs: BattleObservation, ctx: AgentContext) -> AgentDecision:
        engine = (ctx.tools or {}).get("engine")
        data = (ctx.tools or {}).get("data")
        if engine is None or data is None:
            # 没有引擎上下文时退化为随机（不应发生在 runner 中）
            legal = [a for a in obs.legal_actions if a.kind not in ("wait", "flee")] \
                or obs.legal_actions
            return AgentDecision(action=self._pick(legal, self.rng),
                                 confidence=0.0, rationale="no_engine_ctx")

        side_id = self.side_id
        enemy_id = "opponent" if side_id == "player" else "player"
        cur = engine.state.sides[side_id].active
        enemy = engine.state.sides[enemy_id].active
        dmg_model = DamageModel(data, engine.rules)

        best_move = None
        best_move_score = None
        for slot in cur.active_moves():
            m = slot.move
            cost = engine._energy_cost(cur, m)
            if cur.energy < cost or cur.cooldowns.get(slot.slot_index, 0) > 0:
                continue
            est = 0
            tm = data.type_chart.multiplier(m.element, enemy.elements)
            if m.is_attack():
                ectx = DamageContext(
                    attacker=cur, defender=enemy, move=m, slot=slot,
                    field=engine.state.field, data=data, rng=self.rng,
                )
                est = dmg_model.compute(ectx).damage
            score = 0.0
            if est >= enemy.hp:
                score += self._w("lethal", 100.0)
            if tm > 1.0:
                score += self._w("type_advantage", 30.0) * (tm - 1.0)
            elif tm < 1.0:
                score -= self._w("avoid_resisted", 20.0) * (1.0 - tm)
            if m.priority > 0 and est > 0:
                score += self._w("priority_move", 10.0)
            score += est * 0.01
            if best_move_score is None or score > best_move_score:
                best_move, best_move_score = (m, slot), score

        hp_ratio = cur.hp / max(1, cur.max_hp)
        has_heal = any(
            e.get("kind") in ("heal_hp", "heal_energy")
            for slot in cur.active_moves() for e in slot.move.plugin_effects
        )
        scores: list[tuple[float, Any, str]] = []

        for a in obs.legal_actions:
            score = 0.0
            why = ""
            if a.kind == "move" and best_move is not None and \
                    cur.move_slots[a.move_slot].move is best_move[0]:
                score = 10.0 + best_move_score * 0.1
                why = "best_move"
                if hp_ratio <= self._rule("heal_when_low").get("hp_threshold", 0.35) and has_heal:
                    score += self._w("heal_when_low", 40.0)
                    why = "heal_when_low"
            elif a.kind == "gather":
                low = cur.energy <= self._rule("energy_management").get("low_energy", 2)
                score = self._w("energy_management", 15.0) if low else 1.0
                why = "gather_low_energy" if low else "gather"
            elif a.kind == "switch":
                bench_best = self._bench_best_mult(data, engine.state, side_id, enemy)
                cur_best = self._current_best_mult(data, cur, enemy)
                if bench_best > cur_best + 0.5:
                    score = self._w("switch_when_countered", 25.0) * (bench_best - cur_best)
                    why = "switch_type_advantage"
            scores.append((score, a, why))

        if not scores:
            legal = [a for a in obs.legal_actions if a.kind not in ("wait", "flee")] \
                or obs.legal_actions
            return AgentDecision(action=self._pick(legal, self.rng), confidence=0.0,
                                 rationale="no_scores")
        scores.sort(key=lambda x: x[0], reverse=True)
        score, action, why = scores[0]
        return AgentDecision(action=action, confidence=min(1.0, max(0.0, score / 100.0)),
                             rationale=why)

    # ---- helpers ----
    def _pick(self, legal, rng):
        return legal[rng.randrange(len(legal))]

    def _w(self, key: str, default):
        w = self.w.get(key)
        if isinstance(w, dict):
            return w.get("weight", default)
        if w is None:
            if isinstance(default, dict):
                return default
            return default
        return w

    def _rule(self, key: str) -> dict[str, Any]:
        """规则的整体参数（hp_threshold / low_energy …）。

        `_w` 只返回权重数值；规则配置缺省或被写成标量时按空规则处理。
        """
        w = self.w.get(key)
        return w if isinstance(w, dict) else {}

    def _affordable_moves(self, engine, cur):
        out = []
        for slot in cur.active_moves():
            cost = engine._energy_cost(cur, slot.move)
            if cur.energy >= cost and cur.cooldowns.get(slot.slot_index, 0) <= 0:
                out.append(slot)
        return out

    def _current_best_mult(self, data, cur, enemy):
        best = 1.0
        for slot in cur.active_moves():
            if slot.move.is_attack():
                best = max(best, data.type_chart.multiplier(slot.move.element, enemy.elements))
        return best

    def _bench_best_mult(self, data, state: BattleState, side_id: str, enemy):
        side = state.sides[side_id]
        best = 1.0
        for i, c in enumerate(side.team):
            if i == side.active_index or not c.is_alive():
                continue
            for slot in c.active_moves():
                if slot.move.is_attack():
                    best = max(best, data.type_chart.multiplier(slot.move.element, enemy.elements))
        return best
