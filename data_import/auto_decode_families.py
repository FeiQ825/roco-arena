"""族参数位自动解码器：把「手工逐个看 desc」变成批量对齐。

原理（就是我手工做了几十次的那个过程，机械化）：
1. 对每个未声明族的每一行，取挂载它的技能/特性的 **官方 desc**
2. 从 desc 抽取数字：百分比（"100%"→10000）、整数（"威力+70"）、回合数、系别名
3. 与 buffbase_param 的每个参数位比对：desc 数字出现在参数哪一位
4. 跨样本统计：同一族的同一参数位被反复命中同一语义 → 高置信度

输出：每个族的「参数位 → 语义」候选表 + 支持样本数 + 置信度，供批量生成 schema。

用法：
  python3 data_import/auto_decode_families.py            # 全部未声明族
  python3 data_import/auto_decode_families.py --family 115
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from roco_arena.engine import EngineData

# desc 语义词 → 参数语义假设
SEMANTIC_HINTS = {
    "威力": "power", "伤害": "damage", "能耗": "energy_cost", "能量": "energy",
    "回合": "turns", "层": "stacks", "生命": "hp", "速度": "speed",
    "攻击": "atk", "防御": "def", "魔攻": "spatk", "魔防": "spdef",
    "连击": "combo", "印记": "mark", "命中": "accuracy", "闪避": "evasion",
}


def extract_desc_numbers(desc: str) -> list[tuple[str, int]]:
    """从 desc 抽 (语义假设, 数值)。百分比转万分比。"""
    out: list[tuple[str, int]] = []
    text = re.sub(r"<[^>]+>", "", desc or "")      # 去 desc_id 标签
    for m in re.finditer(r"(威力|伤害|能耗|能量|回合|层|生命|速度|攻击|防御|魔攻|魔防|连击)"
                         r"\s*([+\-]?)(\d+)(%|)", text):
        word, sign, num, pct = m.groups()
        val = int(num)
        if pct:
            val *= 100                              # 百分比 → 万分比
        if sign == "-":
            val = -val
        out.append((SEMANTIC_HINTS.get(word, word), val))
    return out


def row_owners(data: EngineData) -> dict[str, list[tuple[str, str, str]]]:
    """base_id → [(kind, name, desc)]，挂载该 base 的技能/特性。"""
    base_to_buffs: dict[str, list[str]] = defaultdict(list)
    for bid, b in data.buffs.items():
        for x in b.get("buff_base_ids") or []:
            base_to_buffs[str(x)].append(bid)
    buff_rev: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
    for m in list(data.moves.values()) + list(data.features.values()):
        for ref in m.effects or []:
            eid = str(ref.get("effect_id"))
            bdef = data.buffs.get(eid)
            if bdef:
                buff_rev[eid].append(("skill" if m.skill_id in data.moves else "feature",
                                      m.name_zh, m.effects and ""))
    out: dict[str, list[tuple[str, str, str]]] = {}
    for base, buffs in base_to_buffs.items():
        owners: list[tuple[str, str, str]] = []
        for b in buffs:
            for kind, name, _ in buff_rev.get(b, []):
                owners.append((kind, name, ""))
        out[base] = owners
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--family", type=int, default=None)
    args = ap.parse_args()

    data = EngineData.load()
    declared = {int(k) for k in (data.buff_family_schemas or {})}

    # base → 挂载者 desc
    base_owners: dict[str, list[str]] = defaultdict(list)
    for bid, b in data.buffs.items():
        for x in b.get("buff_base_ids") or []:
            base_owners[str(x)].append(bid)
    buff_desc: dict[str, str] = {}
    for m in list(data.moves.values()) + list(data.features.values()):
        for ref in m.effects or []:
            eid = str(ref.get("effect_id"))
            if eid in data.buffs:
                buff_desc.setdefault(eid, m.name_zh + ":" + "")

    # 用 skill/feature 的 description 作为文本源
    desc_by_effect: dict[str, str] = {}
    for m in list(data.moves.values()) + list(data.features.values()):
        d = ""
        row = None
        for ref in m.effects or []:
            eid = str(ref.get("effect_id"))
            if eid in data.buffs:
                desc_by_effect.setdefault(eid, getattr(m, "name_zh", "") + "|" + (row or ""))

    # 直接从官方表取 desc（更准）
    sk_raw = json.loads((ROOT / "data/raw/current_version/SKILL_CONF.json")
                        .read_text(encoding="utf-8"))["RocoDataRows"]
    desc_of_effect: dict[str, str] = {}
    for sid, row in sk_raw.items():
        for r in row.get("skill_result") or []:
            eid = str(r.get("effect_id"))
            desc_of_effect.setdefault(eid, row.get("desc") or "")

    # 按族聚合
    fam_rows: dict[int, list[tuple[str, list, str]]] = defaultdict(list)
    for bid, base in data.buff_bases.items():
        order = int(base.get("buffbase_order") or 0)
        if order in declared:
            continue
        if args.family is not None and order != args.family:
            continue
        grp = [(p.get("params") or []) for p in (base.get("buffbase_param") or [])]
        # 找 desc：经 buff → 引用者
        desc = ""
        for buff_id in base_owners.get(str(bid), []):
            if desc_of_effect.get(buff_id):
                desc = desc_of_effect[buff_id]
                break
        fam_rows[order].append((str(bid), grp, desc))

    print(f"未声明族 {len(fam_rows)} 个\n")
    results = {}
    for order in sorted(fam_rows, key=lambda o: -len(fam_rows[o])):
        rows = fam_rows[order]
        # 参数位 → 语义命中计数
        pos_votes: dict[int, Counter] = defaultdict(Counter)
        supported = 0
        for base_id, grp, desc in rows:
            pairs = extract_desc_numbers(desc)
            if not pairs:
                continue
            hit = False
            for idx, vals in enumerate(grp):
                for v in vals:
                    if not isinstance(v, int):
                        continue
                    for sem, num in pairs:
                        if v == num and num != 0:
                            pos_votes[idx][sem] += 1
                            hit = True
            if hit:
                supported += 1
        if not pos_votes:
            continue
        results[order] = {
            "rows": len(rows), "supported": supported,
            "pos": {idx: dict(c.most_common(3)) for idx, c in
                    sorted(pos_votes.items()) if sum(c.values()) >= 2},
        }

    print(f"{'order':<6}{'行数':<6}{'desc可对':<8}参数位候选")
    for order, r in sorted(results.items(), key=lambda x: -x[1]["supported"]):
        pos_s = "; ".join(f"[{i}]={list(v.keys())}×{sum(v.values())}"
                          for i, v in r["pos"].items())
        print(f"{order:<6}{r['rows']:<6}{r['supported']:<8}{pos_s[:110]}")

    out = ROOT / "data" / "family_auto_decode.json"
    out.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {out}")
    print("说明：命中数 ≥2 的参数位才列出；这是候选，不是定论（需交叉验证后才能生成 schema）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
