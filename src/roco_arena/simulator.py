"""伤害模拟器：直接复用引擎 `DamageModel.compute`，不复制任何战斗公式。

Web 的「伤害」页只负责收集配置、构造 `CombatantState` / `FieldState`，
然后调用与生产对局完全相同的伤害实现；倍率、克制、天气、本系、特效族
都由引擎给出，避免网页端与模拟器口径分叉。

只做单次技能命中；连击数按段数线性叠加（每段独立结算，浮动按区间放大）。
"""

from __future__ import annotations

import copy
import random
import re
from functools import lru_cache
from typing import Any

from . import dex
from .core.stats import apply_nature, load_natures, resolve_nature_name
from .engine.damage import DamageContext, DamageModel
from .engine.panel import panel_from_petbase
from .engine.state import CombatantState, FieldState, MoveSlot, StatBlock

PVP_EFFORT = dex.PVP_EFFORT
# 面板键（panel_from_petbase）→ StatBlock / stages 键
PANEL_TO_STAT = {"hp": "hp", "attack": "atk", "defense": "defense",
                 "special_attack": "spatk", "special_defense": "spdef", "speed": "speed"}
STAGE_KEYS = ("atk", "defense", "spatk", "spdef", "speed")
STATUS_ZH = {"poison": "中毒", "burn": "灼烧", "freeze": "冻结", "leech": "寄生",
             "charge": "引电", "lock": "禁止更换", "cute": "萌化", "stun": "眩晕"}
TAG_RE = re.compile(r"<[^>]+>")


def _clean(text: Any) -> str:
    return TAG_RE.sub("", str(text or "")).strip()


@lru_cache(maxsize=1)
def _player_feature_ids() -> list[str]:
    data = dex.engine()
    out, seen = [], set()
    for pid in sorted(dex.player_pets()):
        fid = str(data.petbase[pid].get("pet_feature") or "")
        if fid and fid not in seen and fid in data.features:
            seen.add(fid)
            out.append(fid)
    return out


def meta() -> dict:
    data = dex.engine()
    names = dex.element_names()
    pets = []
    for pid in dex.player_pets():
        row = data.petbase[pid]
        pets.append({
            "id": pid,
            "name": row.get("name") or pid,
            "elements": [names.get(c, str(c)) for c in dex._elements(row)],
            "feature": str(row.get("pet_feature") or ""),
            "book_id": row.get("pictorial_book_id"),
        })
    pets.sort(key=lambda p: (p["book_id"] or 99999, p["name"]))
    moves = [{
        "id": m.skill_id, "name": m.name_zh, "element": m.element,
        "category": m.category, "power": m.base_power(), "cost": m.energy_cost,
    } for m in data.moves.values() if str(m.skill_id) in dex.player_skills()]
    moves.sort(key=lambda m: (m["element"] or "", m["name"]))
    features = [{"id": fid, "name": data.features[fid].name_zh,
                 "desc": _clean(data.features[fid].desc)} for fid in _player_feature_ids()]
    features.sort(key=lambda f: f["name"])
    natures = [{"id": n.id, "name": n.name_zh} for n in load_natures()[0].values()]
    weathers = [{"id": k, "name": v.get("name_zh") or k, "notes": _clean(v.get("notes"))}
                for k, v in data.weathers.items()]
    environments = [{"id": str(k), "name": _clean(v.get("title")),
                     "desc": _clean(v.get("desc"))[:80]}
                    for k, v in data.battle_rule_conf.items()]
    return {"pets": pets, "moves": moves, "features": features, "natures": natures,
            "weathers": weathers, "statuses": [{"id": k, "name": v} for k, v in STATUS_ZH.items()],
            "environments": environments}


def _clamp(value: Any, lo: float, hi: float, default: float) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


def _build(req: dict, data, instance: str) -> CombatantState:
    pid = str(req.get("pet_id") or "")
    row = data.petbase.get(pid)
    if not row:
        raise ValueError(f"unknown petbase: {pid}")
    level = int(_clamp(req.get("level"), 1, 100, 60))
    talent = {k: int(_clamp((req.get("talent") or {}).get(k), 0, 50, 0))
              for k in PANEL_TO_STAT}
    effort = req.get("effort") or PVP_EFFORT
    effort = {k: int(_clamp(effort.get(k), 0, 255, PVP_EFFORT[k])) for k in PANEL_TO_STAT}
    panel = panel_from_petbase(row, level, talent, effort)

    nature = resolve_nature_name(req.get("nature")) or req.get("nature")
    if nature and nature in {n.name_zh for n in load_natures()[0].values()}:
        nat = apply_nature({PANEL_TO_STAT[k]: panel[k] for k in panel}, str(nature),
                           pvp=True, star=5)
        panel = {k: nat[PANEL_TO_STAT[k]] for k in panel}

    chrom = CombatantState(
        instance_id=instance, species_id=pid, name=row.get("name") or pid,
        level=level,
        elements=[dex.element_names().get(c, str(c)) for c in dex._elements(row)],
        base_stats=StatBlock(hp=int(panel["hp"]), atk=int(panel["attack"]),
                             defense=int(panel["defense"]),
                             spatk=int(panel["special_attack"]),
                             spdef=int(panel["special_defense"]),
                             speed=int(panel["speed"])),
        hp=int(panel["hp"]), max_hp=int(panel["hp"]), energy=10,
        ability_id=str(row.get("pet_feature") or "") or None,
        nature=str(nature) if nature else None,
    )
    chosen_feature = str(req.get("feature_id") or "")
    if chosen_feature:
        if chosen_feature not in data.features:
            raise ValueError(f"unknown feature: {chosen_feature}")
        chrom.feature_override = chosen_feature

    stages = req.get("stages") or {}
    for key in STAGE_KEYS:
        pct = _clamp(stages.get(key), -100, 300, 0)
        if pct:
            chrom.stages[key] = pct / 100.0
    for status in req.get("statuses") or []:
        if str(status) in STATUS_ZH:
            chrom.statuses[str(status)] = 1
    return chrom


def simulate(req: dict) -> dict:
    data = dex.engine()
    attacker = _build(req.get("attacker") or {}, data, "attacker")
    defender = _build(req.get("defender") or {}, data, "defender")
    move_id = str(req.get("move_id") or "")
    move = data.moves.get(move_id)
    if not move:
        raise ValueError(f"unknown move: {move_id}")

    env = req.get("environment") or {}
    field = FieldState()
    weather = str(env.get("weather") or "") or None
    if weather and weather not in data.weathers:
        raise ValueError(f"unknown weather: {weather}")
    field.weather = weather
    field.weather_turns = int(env.get("weather_turns") or (8 if weather else 0))
    field.order_rule = str(env.get("order_rule") or "normal")
    rules_sel = env.get("environments") or []
    field.environments = {f"battle_rule:{r}" for r in rules_sel
                          if str(r) in data.battle_rule_conf}

    opts = req.get("options") or {}
    use_random = bool(opts.get("random"))
    hits = max(1, min(int(_clamp(opts.get("hits"), 1, 10, 1)), 10))
    seed = int(_clamp(opts.get("seed"), 0, 2**31, 7))

    rules = copy.deepcopy(getattr(data, "battle_rules", None) or {})
    rules.setdefault("damage", {})
    rules["damage"]["random_enabled"] = use_random
    rules["damage"]["random_range"] = rules["damage"].get("random_range") or [0.9, 1.0]
    # 引擎在 turn 里把当前天气写入规则副本，伤害模型从这里读天气倍率
    rules["_runtime_weather"] = field.weather

    model = DamageModel(data, rules)
    ctx = DamageContext(
        attacker=attacker, defender=defender, move=move, slot=MoveSlot(move, 0),
        field=field, data=data, rng=random.Random(seed), dry_run=True,
        actual_cost=move.energy_cost, uses_before=0, enemy_team=[],
    )
    result = model.compute(ctx)
    if not move.is_attack():
        return {
            "is_attack": False,
            "move": {"id": move.skill_id, "name": move.name_zh,
                     "category": move.category, "element": move.element,
                     "cost": move.energy_cost},
            "message": "该技能不造成直接伤害（变化/防御类）",
            "damage": 0, "min": 0, "max": 0, "hits": hits,
            "total": 0, "total_min": 0, "total_max": 0,
        }

    if use_random:
        rolls = []
        for i in range(120):
            ctx.rng = random.Random(seed * 1000 + i)
            rolls.append(model.compute(ctx).damage)
        lo, hi = min(rolls), max(rolls)
        avg = sum(rolls) // len(rolls)
    else:
        lo = hi = avg = result.damage

    total = avg * hits
    max_hp = defender.max_hp
    remaining = max(0, max_hp - total)
    panel = {
        "attacker": {"name": attacker.name, "id": attacker.species_id,
                     "panel": _panel_dict(attacker),
                     "stages": {k: int(v * 100) for k, v in attacker.stages.items()}},
        "defender": {"name": defender.name, "id": defender.species_id,
                     "panel": _panel_dict(defender), "hp": max_hp},
    }
    return {
        "is_attack": True,
        "damage": avg, "min": lo, "max": hi, "hits": hits,
        "total": total, "total_min": lo * hits, "total_max": hi * hits,
        "power": round(result.power, 2),
        "type_mult": result.type_mult,
        "weather_mult": result.weather_mult,
        "stab_mult": result.stab_mult,
        "unsupported_rule": result.unsupported_rule,
        "pre_reduction": result.pre_reduction,
        "reduction_pct": round(max(0.0, (result.pre_reduction - result.damage)
                                   / result.pre_reduction * 100), 1)
        if result.pre_reduction else 0.0,
        "remaining": remaining,
        "hp_percent": round(remaining / max_hp * 100, 1) if max_hp else 0.0,
        "move": {"id": move.skill_id, "name": move.name_zh,
                 "category": move.category, "element": move.element,
                 "cost": move.energy_cost, "power": move.base_power()},
        "environment": {"weather": weather, "order_rule": field.order_rule,
                        "environments": sorted(field.environments)},
        "random": use_random,
        **panel,
    }


def _panel_dict(c: CombatantState) -> dict[str, int]:
    return {"hp": c.max_hp, "atk": int(c.base_stats.atk), "defense": int(c.base_stats.defense),
            "spatk": int(c.base_stats.spatk), "spdef": int(c.base_stats.spdef),
            "speed": int(c.base_stats.speed)}
