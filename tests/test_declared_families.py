"""已声明 Buff 族的结构化门禁：每个族都必须可追溯到证据/执行模块。"""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SCHEMAS = ROOT / "data" / "game" / "official" / "buff_family_schemas.yaml"
ALLOWED_MODES = {"instant", "after_skill", "passive", "external",
                 "server_side", "unresolved"}
ALLOWED_OPS = {"apply_ref", "after_skill_payload", "check_layer",
               "damage_taken_mult", "skill_power_add", "skill_cost_add",
               "strengthen_skill", "stat_stage", "immune_check",
               "energy_cost_add", "self_cooldown"}


def _tokens(text: str) -> list[str]:
    import re
    return [t for t in re.split(r"[\s,，、+（）()：:]+", text) if t]


def _resolvable(token: str) -> bool:
    token = token.strip("`'\"").strip()
    if not token:
        return False
    if (ROOT / token).exists():
        return True
    name = token.split(".")[0].split("/")[0]
    candidates = [
        ROOT / f"src/roco_arena/engine/{name}.py",
        ROOT / f"data/game/official/{name}.yaml",
        ROOT / f"data/game/{name}.yaml",
        ROOT / f"data_import/{name}.py",
        ROOT / f"src/roco_arena/engine/{name}",
    ]
    return any(c.exists() for c in candidates)


def _families() -> dict:
    return (yaml.safe_load(SCHEMAS.read_text(encoding="utf-8")) or {}).get("families") or {}


def test_every_family_has_evidence_and_valid_mode():
    families = _families()
    assert len(families) >= 30
    for order, spec in families.items():
        assert spec.get("name"), order
        assert spec.get("mode") in ALLOWED_MODES, (order, spec.get("mode"))
        ev = str(spec.get("evidence") or spec.get("unresolved_reason") or "")
        assert len(ev) >= 10, f"族 {order} 缺证据说明"


def test_external_families_point_to_a_module_or_file():
    for order, spec in _families().items():
        if spec.get("mode") != "external":
            continue
        mod = str(spec.get("external_module") or "")
        assert mod, f"external 族 {order} 缺 external_module"
        assert any(_resolvable(t) for t in _tokens(mod)), \
            f"族 {order} 的 external_module 不可定位: {mod}"


def test_ops_are_registered():
    for order, spec in _families().items():
        for op in spec.get("ops") or []:
            assert op.get("op") in ALLOWED_OPS, (order, op.get("op"))


def test_player_gaps_consistent_with_declared_families():
    import json
    gaps = json.loads((ROOT / "data/game/official/player_gaps.json").read_text(encoding="utf-8"))
    declared = {str(k) for k in _families()}
    for row in (gaps.get("skill_gaps") or []) + (gaps.get("feature_gaps") or []):
        assert row["missing"] or row.get("partial") or row.get("runtime_partial"), row["id"]
        for order in row["missing"]:
            assert str(order) not in declared, (row["id"], order)
        for order in row.get("partial") or []:
            assert str(order) in declared, (row["id"], order)
