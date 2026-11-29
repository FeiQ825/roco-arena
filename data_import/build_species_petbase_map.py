"""生成 NRC species id → 官方 PETBASE id / 特性 id 的映射（离线可复现）。

背景（2026-11-28 审计 P0）：
- `species` 表来自 NRC AI 数据，id 形如 `NO.037`；PETBASE_CONF 的键是官方
  pet id（`3001`）。生产 `_combatant_from_member` 直接把 `NO.037` 塞进
  `CombatantState.species_id`，导致 petbase 查表全部 miss：
  特性不触发 / 本系强化缺失 / consume_role_hp 等逐精灵字段走默认值。
- NRC `spirits.json` 同时带 `name` 与 `ability`（"保守派:总技能能耗小于4…"）。
  特性名与 SKILL_CONF 特性行 name 一致 → 可反查 feature id；
  再用「同名 + 特性一致」在 PETBASE 里挑出官方形态。

匹配规则（全部可复现，无手填）：
1. ability 字符串取 `:`/`：` 前的名字 → 特性 id；
2. species.name 精确匹配 PETBASE name，候选里优先 pet_feature == 特性 id，
   其次 legal_petbase=1，其次 4 位官方 id（3001 形态）而非 8 位/衍生 id；
3. 精确名无候选时去掉括号后缀（"鸭吉吉（蓬松的样子）" → "鸭吉吉"）再匹配；
4. 仍无 → 记 unmapped（不猜）。

输出：data/game/official/species_petbase_map.json
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from roco_arena.engine import EngineData  # noqa: E402

OUT = ROOT / "data" / "game" / "official" / "species_petbase_map.json"


def ability_name(raw: str | None) -> str:
    if not raw:
        return ""
    return re.split(r"[:：]", raw, maxsplit=1)[0].strip()


def strip_form(name: str) -> str:
    return re.sub(r"[（(].*?[)）]", "", name or "").strip()


def main() -> int:
    data = EngineData.load()
    spirits = json.loads((ROOT / "data" / "game" / "spirits.json")
                         .read_text(encoding="utf-8"))["spirits"]

    feat_by_name: dict[str, list[str]] = {}
    for fid, f in data.features.items():
        nm = (f.name_zh or "").strip()
        if nm:
            feat_by_name.setdefault(nm, []).append(fid)

    by_name: dict[str, list[str]] = {}
    for pid, row in data.petbase.items():
        nm = (row.get("name") or "").strip()
        if nm:
            by_name.setdefault(nm, []).append(str(pid))

    def pick(cands: list[str], feature_id: str | None) -> str | None:
        if not cands:
            return None

        def score(pid: str) -> tuple:
            row = data.petbase.get(pid) or {}
            return (
                1 if (feature_id and str(row.get("pet_feature")) == feature_id) else 0,
                1 if int(row.get("legal_petbase") or 0) == 1 else 0,
                1 if len(pid) == 4 else 0,
                -len(pid),
                pid,
            )

        return max(cands, key=score)

    mapping: dict[str, dict] = {}
    unmapped: list[dict] = []
    method_count: dict[str, int] = {}
    for sp in spirits:
        sid = str(sp.get("id"))
        nm = (sp.get("name") or "").strip()
        ab = ability_name(sp.get("ability"))
        fids = feat_by_name.get(ab) or []
        feature_id = fids[0] if fids else None

        cands = by_name.get(nm) or []
        method = "name"
        if not cands:
            stem = strip_form(nm)
            cands = by_name.get(stem) or []
            method = "stem"
        pid = pick(cands, feature_id)
        if pid is None:
            unmapped.append({"species_id": sid, "name": nm, "ability": ab})
            continue
        row = data.petbase.get(pid) or {}
        method = f"{method}+feature" if (feature_id and
                                         str(row.get("pet_feature")) == feature_id) else method
        method_count[method] = method_count.get(method, 0) + 1
        mapping[sid] = {
            "petbase_id": pid,
            "feature_id": feature_id or (str(row.get("pet_feature"))
                                         if row.get("pet_feature") else None),
            "method": method,
        }

    payload = {
        "schema_version": 1,
        "evidence": "E2：NRC spirits.name/ability × PETBASE.name/pet_feature 双键匹配",
        "note": "生产 services._combatant_from_member 用 petbase_id 作为引擎 species_id",
        "counts": {
            "spirits": len(spirits),
            "mapped": len(mapping),
            "unmapped": len(unmapped),
            "methods": method_count,
        },
        "mapping": mapping,
        "unmapped": unmapped,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8")
    print(json.dumps(payload["counts"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
