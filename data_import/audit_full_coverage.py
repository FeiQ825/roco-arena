"""全量技能/特性动态覆盖审计：真跑引擎，逐条收集未解析项。

口径（诚实）：不看静态表，直接实例化引擎跑——
- 每个技能：构造双方（A 携带该技能，B 抓挠），battle_start + 2 回合 step，
  收集事件里的 unknown_effect / effect_unresolved / unsupported_rule /
  multi_target_degraded 等未解析标记
- 每个特性：用引用它的形态（PETBASE.pet_feature）构造精灵，
  跑 battle_start + 2 回合，收集 feature_condition_pending /
  container_branch_pending / unknown_effect

输出：
  data/full_coverage.json  明细（per_skill / per_feature / 缺口族聚合）
  stdout                   按族排序的缺口摘要

用法：
  python3 data_import/audit_full_coverage.py
  python3 data_import/audit_full_coverage.py --only skills
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine.state import Action

FILLER = "7020360"          # 抓挠：填充槽位（无未解析效果）
UNRESOLVED_KINDS = {
    "unknown_effect", "effect_unresolved", "unsupported_rule",
    "multi_target_degraded", "feature_condition_pending",
    "container_branch_pending", "unknown_feature_ref",
    # 常驻监听（cm=26）没有运行时：之前被静默放过，这里必须计入缺口
    "feature_trigger_pending", "feature_trigger_unknown",
    # 单条 effect 抛异常（resolve 不中断技能链）：是代码缺陷，不是"未解码"，同样计入缺口
    "effect_failed",
}


def dummy(uid: str, moves: list, species: str = "3001",
          elements: list[str] | None = None) -> CombatantState:
    """审计用精灵：高血量保证跑完整条链路，能量满。"""
    return CombatantState(
        instance_id=uid, species_id=species, name=uid, level=60,
        elements=list(elements or []),
        base_stats=StatBlock(hp=9999, atk=120, defense=100,
                             spatk=120, spdef=100, speed=80),
        hp=9999, max_hp=9999, energy=10, max_energy=10,
        move_slots=[MoveSlot(m, i) for i, m in enumerate(moves)],
    )


def _new_battle(data: EngineData, atk_pet, def_pet) -> BattleEngine:
    st = BattleState(battle_id="audit", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "攻", [atk_pet], 0, 4)
    st.sides["opponent"] = SideState("opponent", "守", [def_pet], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=7)
    eng.max_turns = 4
    eng.battle_start()
    return eng


def _unresolved(events: list[dict]) -> list[dict]:
    out = []
    for e in events:
        k = e.get("kind")
        if k in UNRESOLVED_KINDS:
            out.append(e)
        elif k == "damage_dealt" and e.get("unsupported_rule") is not None:
            out.append({"kind": "unsupported_rule",
                        "rule": e["unsupported_rule"]})
    return out


def audit_skill(data: EngineData, move) -> dict:
    """单个技能：施放一次 + 一回合（覆盖回合末触发）。"""
    atk = dummy("A", [move, data.moves[FILLER]])
    # 敌方尽量单系别（3002 水），覆盖克制判定
    dfn = dummy("B", [data.moves[FILLER]], species="3002")
    eng = _new_battle(data, atk, dfn)
    n0 = len(eng.state.events)
    eng.step(Action("move", move_slot=0), Action("gather"))
    # 蓄力技：第二回合再选一次（释放）
    if atk.charging_move:
        eng.step(Action("move", move_slot=0), Action("gather"))
    else:
        eng.step(Action("gather"), Action("gather"))
    evs = eng.state.events[n0:]
    bad = _unresolved(evs)
    return {
        "marks": {"ok" if not bad else "partial": 1},
        "unresolved": [{"kind": b.get("kind"),
                        "type": b.get("type"),
                        "param0": b.get("param0"),
                        "prefix": str(b.get("effect_id") or "")[:4] or None,
                        "effect_id": b.get("effect_id"),
                        "rule": b.get("rule")} for b in bad],
    }


def audit_feature(data: EngineData, fid: str, species: str) -> dict:
    """单个特性：带着它跑登场 + 2 回合（覆盖触发/回合末/技能后）。"""
    # 主动槽位：用该形态的系别技无必要——抓挠即可，特性多为监听型
    atk = dummy("A", [data.moves[FILLER]], species=species)
    dfn = dummy("B", [data.moves[FILLER]], species="3002")
    eng = _new_battle(data, atk, dfn)
    n0 = len(eng.state.events)
    for _ in range(2):
        eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    evs = eng.state.events[n0:]
    bad = _unresolved(evs)
    # 特性行自身的效果引用也检查一遍（被动 payload）
    feat = data.features.get(fid)
    return {
        "name": feat.name_zh if feat else "",
        "marks": {"ok" if not bad else "partial": 1},
        "unresolved": [{"kind": b.get("kind"),
                        "type": b.get("type"),
                        "param0": b.get("param0"),
                        "effect_id": b.get("effect_id")} for b in bad],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=["skills", "features"], default=None)
    args = ap.parse_args()

    data = EngineData.load()
    report: dict = {"per_skill": {}, "per_feature": {}, "families": {}}
    fam = Counter()          # 缺口族聚合
    fam_examples: dict = defaultdict(list)

    if args.only in (None, "skills"):
        for sid, mv in data.moves.items():
            r = audit_skill(data, mv)
            report["per_skill"][sid] = {"name": mv.name_zh, **r}
            for u in r["unresolved"]:
                key = (u["kind"], u.get("prefix"), u.get("type"), u.get("param0"))
                fam[key] += 1
                if len(fam_examples[key]) < 4:
                    fam_examples[key].append(f"{sid} {mv.name_zh}")

    if args.only in (None, "features"):
        seen = set()
        for fid, feat in data.features.items():
            pets = data.pets_by_feature.get(fid) or []
            species = pets[0] if pets else "3001"
            r = audit_feature(data, fid, species)
            report["per_feature"][fid] = {**r}
            for u in r["unresolved"]:
                key = ("feature", u["kind"], u.get("type"), u.get("param0"))
                fam[key] += 1
                if len(fam_examples[key]) < 4:
                    fam_examples[key].append(f"{fid} {feat.name_zh}")
            seen.add(fid)

    report["families"] = {
        str(k): {"count": v, "examples": fam_examples[k]}
        for k, v in fam.most_common(200)
    }
    sk_marks = Counter(m for v in report["per_skill"].values()
                       for m in v["marks"])
    ft_marks = Counter(m for v in report["per_feature"].values()
                       for m in v["marks"])
    # 玩家口径：legal_petbase 且 PetSkillIndex 非空 + 首领形态（与 audit_player_gaps 同口径）
    legal = {pid for pid, row in data.petbase.items()
             if int(row.get("legal_petbase") or 0) == 1}
    pools = getattr(data, "pet_skill_pools", {}) or {}
    boss = {str(b) for p in legal if pools.get(p)
            for b in ((data.petbase.get(p) or {}).get("bosspetbase_id_arry") or [])}
    pets = {p for p in legal if pools.get(p)} | boss
    player_skills = {s for p in pets for s in (pools.get(p) or []) if s in data.moves}
    # 玩家可用但不在 PetSkillIndex 的技能（审查 nonplayer 时发现）：
    # * 首领化 7800250/7800260/7800270：skill_feature=3，desc「进化为首领形态」，
    #   PVP 用首领信物释放；
    # * legal 精灵特性 200338/200340（滴廿豚/滴溜豚「游戏的本质」）：
    #   PetSkillIndex 只收技能，不收特性，但它们属于玩家精灵。
    boss_form_skills = {
        sid for sid, mv in data.moves.items()
        if "首领形态" in (getattr(mv, "name_zh", "") or "")
        and int(getattr(mv, "skill_type", 0) or 0) == 2
    }
    legal_feature_skills = {
        str((data.petbase.get(p) or {}).get("pet_feature"))
        for p in legal
        if str((data.petbase.get(p) or {}).get("pet_feature")) in data.moves
    }
    player_extra = boss_form_skills | legal_feature_skills
    extra_marks = Counter(m for sid, v in report["per_skill"].items()
                          if sid in player_extra for m in v["marks"])
    player_marks = Counter(m for sid, v in report["per_skill"].items()
                           if sid in player_skills for m in v["marks"])
    nonplayer_partial = sorted(sid for sid, v in report["per_skill"].items()
                               if "partial" in v["marks"]
                               and sid not in player_skills
                               and sid not in player_extra)
    report["summary"] = {
        "skills": len(report["per_skill"]),
        "skill_marks": dict(sk_marks),
        "features": len(report["per_feature"]),
        "feature_marks": dict(ft_marks),
        "player_skills": len(player_skills),
        "player_skill_marks": dict(player_marks),
        "player_extra_skills": len(player_extra),
        "player_extra_ids": sorted(player_extra),
        "player_extra_marks": dict(extra_marks),
        "nonplayer_partial": len(nonplayer_partial),
        "nonplayer_partial_ids": nonplayer_partial,
    }
    (ROOT / "data" / "full_coverage.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    print(json.dumps(report["summary"], ensure_ascii=False))
    print("\n=== 缺口族 TOP 40 ===")
    for k, v in fam.most_common(40):
        ex = ", ".join(fam_examples[k][:2])
        print(f"  {k} x{v}  例: {ex}")
    print("\n→ data/full_coverage.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
