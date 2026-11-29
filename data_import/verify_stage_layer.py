"""等级层闭合验证：真实样本 × 阶段倍率（官方 per-stack 表）× 威力层修正。

流程（台账第十五节）：
1. enter 初始 buff + 逐事件 buff_change → 每 (pet, buff_id) 层数
2. 每层倍率表（官方 desc E0）：20010010 族 ±10%/层、爆燃 物攻魔攻+10%/层、专注力 物攻+10%/层
3. damage action 过滤：damage_rule≠None（特殊公式单独解码）、护盾、暴击（样本无）
4. 按 (方向, caster, target, 技能) 分组做隐变量一致性检验
结果（见台账）：13/17 组完美恒定；光刃漂移=威力提升 5 层(+50%)精确解释；
械斗=槽位威力+60（105/45=2.344 精确）；超导/甩水#2 两处开放（迸发/吸收待解）。
"""

from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CV = ROOT / "data" / "raw" / "current_version"

PER_STACK = {
    "20010010": {"atk": +0.10}, "20010030": {"atk": -0.10},
    "20010020": {"spatk": +0.10}, "20010040": {"spatk": -0.10},
    "20010050": {"def": +0.10}, "20010070": {"def": -0.10},
    "20010060": {"spdef": +0.10}, "20010080": {"spdef": -0.10},
    "20011522": {"atk": +0.10, "spatk": +0.10},   # 爆燃：物攻和魔攻永久+10%/层
    "20010014": {"atk": +0.10},                    # 专注力：物攻+10%/层
}


def main() -> int:
    sk = json.loads((CV / "SKILL_CONF.json").read_text(encoding="utf-8"))["RocoDataRows"]
    sys.path.insert(0, str(ROOT / "data_import"))
    from calibrate_damage import parse_enter_panels

    txt = (ROOT / "data" / "protocol" / "replays" / "pvp_25round_enter.txt").read_text(encoding="utf-8")
    pets = parse_enter_panels(txt)
    m = json.loads((ROOT / "data" / "protocol" / "battle_1128_module.json").read_text())
    events = m["events"]

    state: dict[tuple[str, str], int] = {}
    for mm in re.finditer(r"pets \{\n(.*?)\n        \}", txt, re.S):
        blk = mm.group(1)
        pid = re.search(r"pet_id: (\d+)", blk).group(1)
        for bid, _, st in re.findall(r"buffs \{\s*buff_id: (\d+)\s*append_round: (\d+)\s*stack: (\d+)", blk):
            state[(pid, bid)] = state.get((pid, bid), 0) + int(st)

    def stage_mult(pet: str, stat: str) -> float:
        total = 0.0
        for (p, b), st in state.items():
            if p == pet and st > 0:
                eff = PER_STACK.get(b)
                if eff and stat in eff:
                    total += eff[stat] * st
        return 1.0 + total

    mult = {1: 2.0, 0: 1.0, -1: 0.5}
    lvl_coef = (60 * 0.45 + 10) / 41.0
    g: dict[tuple, list] = defaultdict(list)
    skipped: dict[str, int] = {}
    n_ok = 0
    for i, e in enumerate(events):
        if e.get("type") == "buff_change":
            for d in e.get("details") or []:
                bid = str(d.get("buff_id")); tgt = str(d.get("target_id"))
                for s in e.get("sync") or []:
                    if str(s.get("buff_id")) == bid and s.get("buff_stack_change") is not None:
                        state[(tgt, bid)] = state.get((tgt, bid), 0) + int(s["buff_stack_change"])
            continue
        if e.get("type") != "perform":
            continue
        for a in e.get("actions") or []:
            if a.get("type") != "damage":
                continue
            sid = str(a.get("source_id"))
            cand = sid[:-2] if sid[:-2] in sk else None
            if not cand:
                continue
            s = sk[cand]
            if not s.get("dam_para") or s.get("damage_rule") is not None:
                skipped["special_rule"] = skipped.get("special_rule", 0) + 1
                continue
            if a.get("has_shield"):
                skipped["shield"] = skipped.get("shield", 0) + 1
                continue
            power = s["dam_para"][0]
            hp_change = abs((a.get("sync") or [{}])[0].get("hp_change") or 0)
            if not power or not hp_change:
                skipped["zero"] = skipped.get("zero", 0) + 1
                continue
            caster = str(a.get("caster_id")); target = str(a.get("target_id"))
            restraint = a.get("restraint_type", 0)
            if restraint > 2 ** 63:
                restraint -= 2 ** 64
            physical = s.get("damage_type") == 2
            astat_key = "atk" if physical else "spatk"
            dstat_key = "def" if physical else "spdef"
            a_panel = pets.get(caster, {}).get("attack" if physical else "special_attack")
            d_panel = pets.get(target, {}).get("defense" if physical else "special_defense")
            rm = mult.get(restraint, 1.0)
            same = pets.get(caster, {}).get("dam_type") == s.get("skill_dam_type")
            disp = round(power * (1.25 if same else 1.0) * rm)
            a_mult = stage_mult(caster, astat_key)
            d_mult = stage_mult(target, dstat_key)
            imp_a = round(hp_change * d_panel / (disp * lvl_coef * d_mult), 1) if d_panel else None
            imp_d = round((a_panel * disp * lvl_coef * a_mult) / hp_change, 1) if a_panel else None
            if imp_a is not None:
                g[("atk", caster, target, s.get("name"))].append(imp_a)
            if imp_d is not None:
                g[("def", caster, target, s.get("name"))].append(imp_d)
            n_ok += 1

    print(f"参与验证 hit: {n_ok}（剔除 {skipped}）")
    n_const = 0
    for k, vs in sorted(g.items()):
        spread = max(vs) - min(vs)
        if spread < 2:
            n_const += 1
        print(f"  {k}: n={len(vs)} {sorted(set(vs))} 极差{round(spread, 2)} "
              f"{'✓恒定' if spread < 2 else '✗漂移(见台账开放项)'}")
    print(f"\n恒定组 {n_const}/{len(g)}；漂移组=威力层修正/槽位威力/迸发吸收（台账开放项）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
