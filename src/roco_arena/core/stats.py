"""Stat/nature rules.

Important: nature does **not** change base stats. It changes the final panel
after level/growth/star/aptitude have been applied. This module only implements
the nature layer; the rest of the panel formula is a pluggable ``StatModel``
(see ``data/game/stat_model.yaml``) that still needs calibration.

Evidence:
* 30 nature names/directions: NATURE_CONF (current_version, E0); attribute ids
  79..84 = hp/atk/spatk/def/spdef/speed anchored by in-game text
  (固执=物攻↑魔攻↓, 稳重=物防↑物攻↓)
* positive 1000bp + 200bp/star → 10%..20%; negative 1000bp → -10% (E0)
* PVP uses the same negative -10% as normal mode (E0 proportion has no mode split)
* normal star scaling 10%..20%: positive_effect_grow=200 (E0)
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

from ..config import GAME_DIR

STAT_KEYS = ("hp", "atk", "defense", "spatk", "spdef", "speed")


@dataclass(frozen=True)
class NatureDef:
    id: str
    name_zh: str
    up: str
    down: str


@dataclass(frozen=True)
class NatureRules:
    pvp_positive: float = 0.20
    pvp_negative: float = -0.10
    normal_negative: float = -0.10
    normal_positive_by_star: tuple[float, ...] = (0.10, 0.12, 0.14, 0.16, 0.18, 0.20)


@lru_cache(maxsize=1)
def load_natures(path: Path | None = None) -> tuple[dict[str, NatureDef], NatureRules]:
    p = path or (GAME_DIR / "natures.yaml")
    doc = yaml.safe_load(p.read_text(encoding="utf-8"))
    natures = {}
    for nid, item in (doc.get("natures") or {}).items():
        up, down = item["up"], item["down"]
        if up not in STAT_KEYS or down not in STAT_KEYS or up == down:
            raise ValueError(f"invalid nature directions for {nid}: {up}/{down}")
        natures[nid] = NatureDef(nid, item["name_zh"], up, down)
    rules_doc = doc.get("rules") or {}
    pvp = rules_doc.get("pvp") or {}
    normal = rules_doc.get("normal") or {}
    star_map = normal.get("positive_by_star") or {}
    by_star = tuple(float(star_map.get(i, 0.20)) for i in range(6))
    rules = NatureRules(
        pvp_positive=float(pvp.get("positive", 0.20)),
        pvp_negative=float(pvp.get("negative", -0.10)),
        normal_negative=float(normal.get("negative", -0.10)),
        normal_positive_by_star=by_star,
    )
    return natures, rules


def nature_by_name(name: str) -> NatureDef | None:
    natures, _ = load_natures()
    for n in natures.values():
        if n.name_zh == name or n.id == name:
            return n
    return None


def apply_nature(panel: dict[str, float], nature: str, *,
                 pvp: bool = True, star: int = 5) -> dict[str, float]:
    """Apply the nature layer to a final panel.

    ``panel`` must contain hp/atk/defense/spatk/spdef/speed.
    Returns a new dict; inputs are not mutated.
    Raises ``ValueError`` for unknown nature or missing stats.
    """
    natures, rules = load_natures()
    nd = natures.get(nature) or next((n for n in natures.values() if n.name_zh == nature), None)
    if nd is None:
        raise ValueError(f"unknown nature: {nature}")
    for key in STAT_KEYS:
        if key not in panel:
            raise ValueError(f"panel missing stat: {key}")
    if pvp:
        pos, neg = rules.pvp_positive, rules.pvp_negative
    else:
        pos = rules.normal_positive_by_star[max(0, min(5, int(star)))]
        neg = rules.normal_negative
    out = {k: float(v) for k, v in panel.items()}
    out[nd.up] *= 1.0 + pos
    out[nd.down] *= 1.0 + neg
    return out


@lru_cache(maxsize=1)
def load_official_nature_names() -> dict[str, str]:
    """NATURE_CONF nature_id → NRC 性格名（按 up/down 方向匹配，不按名字）。

    协议 Enter 的 `nature` 是数字 id；官方 NATURE_CONF 的 name 与主性格名
    存在混用，不能按名字映射。方向（positive_stat/negative_stat）是唯一的。
    """
    path = GAME_DIR / "official" / "natures.json"
    if not path.exists():
        return {}
    rows = (json.loads(path.read_text(encoding="utf-8")) or {}).get("natures") or []
    natures, _ = load_natures()
    by_dir = {(n.up, n.down): n.name_zh for n in natures.values()}
    out: dict[str, str] = {}
    for row in rows:
        name = by_dir.get((row.get("positive_stat"), row.get("negative_stat")))
        nid = row.get("nature_id")
        if name and nid is not None:
            out[str(nid)] = name
    return out


def resolve_nature_name(value) -> str | None:
    """把协议数字 id / NRC 拼音 id / 中文名统一成 NRC 中文性格名。"""
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    if s.isdigit():
        return load_official_nature_names().get(s)
    n = nature_by_name(s)
    return n.name_zh if n else None
