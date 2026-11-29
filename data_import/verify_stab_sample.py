"""STAB 采样判定：对局 pcap → 同威力异系技能对 → 伤害比值 → 本系倍率。

为什么需要实测：官方表里没有 stab 字段（ATTR_GLOBAL_CONFIG / BATTLE_GLOBAL /
PETBASE 全查过，见 docs/协议与面板.md）。只能构造
「同一攻击者 × 同一目标 × 同威力 × 同类别 × 同克制类型」的两个不同系技能，
用伤害比值把 atk/def/等级系数全部约掉，只剩 本系倍率/异系倍率。

判据（全部来自协议，不靠猜）：
- 同一 caster/target：协议 uid 对齐
- 同威力、同类别：SKILL_CONF.power_params[0] / category
- 同克制类型：BattleDamageInfo.restraint_type（1=克制 0=普通 -1=抵抗）
- 同技能两次伤害一致：目标防御/减伤没有漂移
- 排除：暴击、护盾、击杀一击（伤害可能被 HP 截断）、带 damage_rule 的动态威力技能

用法：
    python data_import/verify_stab_sample.py <pcap>
    python data_import/verify_stab_sample.py <pcap> --pet 恶魔叮
    python data_import/verify_stab_sample.py <pcap> --stab-skill 7150190 --other-skill 7170200
    python data_import/verify_stab_sample.py <pcap> --allow-mixed-restraint

输出：控制台判定 + data/protocol/replays/stab_result.json
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parents[1]
OFFICIAL = ROOT / "data" / "game" / "official"
REPLAYS = ROOT / "data" / "protocol" / "replays"

# 克制倍率（ATTR_GLOBAL_CONFIG：double_restraint=20000 / restrained=5000，万分比）
RESTRAINT_MULT = {1: 2.0, 0: 1.0, -1: 0.5}

# 常见设计值。裁决只报「落在容差内的候选」，不硬猜。
STAB_CANDIDATES = [1.0, 1.1, 1.2, 1.25, 1.3, 1.4, 1.5]

# PETBASE 的元素强化字段（值全是 2500 = +25%，E0）。这是数据里已有的「元素强化」，
# 不一定是本系加成的全部：实测总倍率 / 已知强化 = 额外本系加成。
ENHANCE_FIELD = {
    "草": "grass_enhance", "水": "water_enhance", "火": "fire_enhance",
    "光": "light_enhance", "翼": "wing_enhance", "恶": "demon_enhance",
    "普通": "common_enhance", "虫": "insect_enhance", "地": "stone_enhance",
    "毒": "toxic_enhance", "幻": "phantom_enhance", "萌": "moe_enhance",
    "幽": "ghost_enhance", "武": "fight_enhance", "冰": "ice_enhance",
    "龙": "dragon_enhance", "电": "electric_enhance", "机械": "mechanic_enhance",
}

# 会在样本窗口内改变面板的事件类型
WINDOW_NOISE = {"weather_change", "change_pet", "death", "change_model"}


def _signed(v: int | None) -> int | None:
    """protobuf uint64 编码的 -1 → -1。"""
    if isinstance(v, int) and v > 2**63:
        return v - 2**64
    return v


@dataclass
class Dmg:
    seq: int                 # 事件序号（同一 pcap 内单调）
    caster: int
    target: int
    skill_id: str
    skill_name: str
    element: str | None
    category: str
    power: int
    restraint: int
    crit: bool
    shield: bool
    damage: int
    hp_after: int | None


@dataclass
class Sample:
    caster: int
    target: int
    a: str                   # 本系候选技能 id
    b: str                   # 异系技能 id
    a_hits: list[int] = field(default_factory=list)
    b_hits: list[int] = field(default_factory=list)
    restraint_a: int = 0
    restraint_b: int = 0
    mixed: bool = False
    ratio: float = 0.0
    band: tuple[float, float] = (0.0, 0.0)
    matches: list[float] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    valid: bool = True

    def orient(self, stab_skill: str) -> None:
        """把 A 端固定为「本系技能」；比值随之取倒数。"""
        if self.a == stab_skill or not self.valid:
            return
        self.a, self.b = self.b, self.a
        self.a_hits, self.b_hits = self.b_hits, self.a_hits
        self.restraint_a, self.restraint_b = self.restraint_b, self.restraint_a
        if self.ratio:
            self.ratio = 1.0 / self.ratio
            self.band = (1.0 / self.band[1], 1.0 / self.band[0])
            self.matches = _candidates(self.ratio, self.band)

    def as_dict(self) -> dict:
        return {
            "caster": self.caster,
            "target": self.target,
            "stab_skill": self.a,
            "other_skill": self.b,
            "stab_hits": self.a_hits,
            "other_hits": self.b_hits,
            "restraint": [self.restraint_a, self.restraint_b],
            "mixed_restraint": self.mixed,
            "ratio": round(self.ratio, 4),
            "band": [round(self.band[0], 4), round(self.band[1], 4)],
            "candidates": self.matches,
            "valid": self.valid,
            "warnings": self.warnings,
        }


# ---------------- 从 pcap 抽伤害记录 ----------------

def load_skills() -> dict[str, dict]:
    doc = json.loads((OFFICIAL / "skills.json").read_text(encoding="utf-8"))
    return {str(s["skill_id"]): s for s in doc["skills"]}


def skill_from_source(source_id: int | None, skills: dict[str, dict]) -> dict | None:
    """伤害事件的 source_id 是技能 id×100（实测 717020000 → 7170200）。

    也兼容个别技能 id 直接下发的情况；buff/effect 的 source_id（如 20070010）
    不是整数倍，会被 %100 规则排除。
    """
    if not isinstance(source_id, int) or source_id <= 0:
        return None
    if source_id % 100 == 0 and str(source_id // 100) in skills:
        return skills[str(source_id // 100)]
    if str(source_id) in skills:
        return skills[str(source_id)]
    return None


def extract_records(cap, skills: dict[str, dict]) -> list[Dmg]:
    out: list[Dmg] = []
    seen: set[tuple] = set()
    for seq, e in enumerate(cap.events):
        if e.get("type") != "damage":
            continue
        skill = skill_from_source(e.get("source_id"), skills)
        if skill is None:
            continue
        power = int((skill.get("power_params") or [0])[0] or 0)
        if power <= 0 or skill.get("category") not in ("physical", "magic"):
            continue
        if skill.get("damage_rule"):
            continue                      # 动态威力（规则 5/9/41…）不进比值样本
        for s in e.get("sync") or []:
            if s.get("pet_id") is not None and e.get("target_id") is not None \
                    and s.get("pet_id") != e.get("target_id"):
                continue                  # 这条 sync 不是被打的那只
            dmg = s.get("original_damage")
            if dmg is None:
                hp = s.get("hp_change")
                dmg = -hp if isinstance(hp, int) and hp < 0 else None
            if not dmg or dmg <= 0:
                continue
            # 实测：同一 PerformCmd 会从 0x1324/0x13FC 各解一遍 → 完全相同的一条
            # （caster/target/skill/伤害/克制/hp_after 全等）只保留第一次；
            # 真正的多段伤害每段 hp_after 不同，不会被误合并。
            key = (e.get("caster_id"), e.get("target_id"), str(skill["skill_id"]),
                   int(dmg), _signed(e.get("restraint_type")) or 0, s.get("hp_result"))
            if key in seen:
                continue
            seen.add(key)
            out.append(Dmg(
                seq=seq,
                caster=int(e.get("caster_id") or 0),
                target=int(e.get("target_id") or 0),
                skill_id=str(skill["skill_id"]),
                skill_name=str(skill.get("name_zh") or ""),
                element=skill.get("element"),
                category=str(skill.get("category")),
                power=power,
                restraint=_signed(e.get("restraint_type")) or 0,
                crit=bool(e.get("is_critical")),
                shield=bool(e.get("has_shield")),
                damage=int(dmg),
                hp_after=s.get("hp_result"),
            ))
    return out


def noise_seqs(cap, targets: Iterable[tuple[int, int]] | None = None) -> set[int]:
    """窗口内可能改变面板的事件序号：天气/换人/死亡 + 采样双方的 buff 变化。"""
    wanted = set(targets or ())
    out: set[int] = set()
    for seq, e in enumerate(cap.events):
        t = e.get("type")
        if t in WINDOW_NOISE:
            out.add(seq)
        elif t in ("buff_change", "buff_trigger"):
            pair1 = (e.get("caster_id"), e.get("target_id"))
            pair2 = (e.get("target_id"), e.get("caster_id"))
            if not wanted or pair1 in wanted or pair2 in wanted:
                out.add(seq)
    return out


# ---------------- 判定 ----------------

def _floor_band(va: list[int], vb: list[int]) -> tuple[float, float]:
    """整数截断下的比值区间：dmg=floor(x) ⇒ x∈[dmg, dmg+1)。"""
    mean_a = sum(va) / len(va)
    mean_b = sum(vb) / len(vb)
    lo = (mean_a - 0.5) / (mean_b + 0.5)
    hi = (mean_a + 0.5) / (mean_b - 0.5)
    return lo, hi


def _candidates(ratio: float, band: tuple[float, float]) -> list[float]:
    """落在比值区间（含 3% 容差）内的设计值候选。"""
    tol = max(0.03, (band[1] - band[0]) / 2 + 0.01)
    return [c for c in STAB_CANDIDATES if abs(c - ratio) <= tol]


def evaluate_pair(caster: int, target: int, a: Dmg, b: Dmg,
                  a_hits: list[Dmg], b_hits: list[Dmg],
                  allow_mixed: bool, danger: set[int]) -> Sample | None:
    if a.power != b.power or a.category != b.category:
        return None
    if a.element == b.element:
        return None
    same_restraint = a.restraint == b.restraint
    if not same_restraint and not allow_mixed:
        return None
    sample = Sample(caster=caster, target=target, a=a.skill_id, b=b.skill_id)
    sample.restraint_a, sample.restraint_b = a.restraint, b.restraint
    sample.mixed = not same_restraint
    if a.restraint not in RESTRAINT_MULT or b.restraint not in RESTRAINT_MULT:
        sample.valid = False
        sample.warnings.append(f"未知克制类型 {a.restraint}/{b.restraint}")
        return sample

    for label, hits in (("A", a_hits), ("B", b_hits)):
        for h in hits:
            if h.crit:
                sample.valid = False
                sample.warnings.append(f"{label} 出现暴击，排除")
            if h.shield:
                sample.valid = False
                sample.warnings.append(f"{label} 有护盾，伤害不等于原伤，排除")
            if h.hp_after == 0:
                sample.valid = False
                sample.warnings.append(f"{label} 击杀一击，伤害可能被 HP 截断，排除")
    if not sample.valid:
        return sample

    va = [h.damage for h in a_hits]
    vb = [h.damage for h in b_hits]
    sample.a_hits, sample.b_hits = va, vb
    if len(set(va)) > 1 or len(set(vb)) > 1:
        sample.valid = False
        sample.warnings.append(
            f"重复伤害不一致（A={va} B={vb}）→ 目标防御/减伤在变，样本作废")
        return sample
    if len(va) < 2 or len(vb) < 2:
        sample.warnings.append(f"每种技能只有 {len(va)}/{len(vb)} 次，建议各 2 次")

    ratio = (sum(va) / len(va)) / (sum(vb) / len(vb))
    band = _floor_band(va, vb)
    if sample.mixed:
        f = RESTRAINT_MULT[a.restraint] / RESTRAINT_MULT[b.restraint]
        ratio, band = ratio / f, (band[0] / f, band[1] / f)
        sample.warnings.append("克制类型不同，已按 2×/1×/0.5× 折算；"
                               "若攻击方有『造成克制伤害后』类特性则不可用")
    sample.ratio, sample.band = ratio, band
    sample.matches = _candidates(ratio, band)

    seqs = [h.seq for h in a_hits + b_hits]
    lo, hi = min(seqs), max(seqs)
    if any(lo < s < hi for s in danger):
        sample.warnings.append("样本窗口内有 buff/天气/换人事件，确认是否改面板")
    return sample


def analyze(records: list[Dmg], stab_skill: str | None = None,
            other_skill: str | None = None,
            allow_mixed: bool = False, danger: set[int] | None = None,
            stab_power_mult: float = 1.0) -> list[Sample]:
    danger = danger or set()
    groups: dict[tuple[int, int], list[Dmg]] = {}
    for r in records:
        groups.setdefault((r.caster, r.target), []).append(r)

    samples: list[Sample] = []
    for (caster, target), items in sorted(groups.items()):
        by_skill: dict[str, list[Dmg]] = {}
        for r in sorted(items, key=lambda x: x.seq):
            by_skill.setdefault(r.skill_id, []).append(r)
        ids = sorted(by_skill)
        for i, a_id in enumerate(ids):
            for b_id in ids[i + 1:]:
                if stab_skill and other_skill:
                    if {a_id, b_id} != {stab_skill, other_skill}:
                        continue
                elif stab_skill and stab_skill not in (a_id, b_id):
                    continue
                s = evaluate_pair(caster, target, by_skill[a_id][0], by_skill[b_id][0],
                                  by_skill[a_id], by_skill[b_id], allow_mixed, danger)
                if s is None:
                    continue
                if stab_skill:
                    s.orient(stab_skill)
                if s.valid and stab_skill and stab_power_mult != 1.0:
                    s.ratio /= stab_power_mult
                    s.band = (s.band[0] / stab_power_mult,
                              s.band[1] / stab_power_mult)
                    s.matches = _candidates(s.ratio, s.band)
                    s.warnings.append(f"已扣除本系技能威力乘区 ×{stab_power_mult:g}")
                samples.append(s)
    return samples


def verdict(samples: list[Sample], known_enhance: float | None = None) -> dict:
    good = [s for s in samples if s.valid]
    if not good:
        return {"status": "no_sample", "stab": None,
                "note": "没有可用样本（原因见各样本 warnings）"}
    ratios = [s.ratio for s in good]
    mean = sum(ratios) / len(ratios)
    cands = list(STAB_CANDIDATES)
    if known_enhance:
        # 总倍率 = 已知元素强化 × 额外本系加成，把组合值也放进候选
        cands += [round(known_enhance * c, 4) for c in STAB_CANDIDATES]
    cands = sorted(set(cands))
    common = [c for c in cands if abs(c - mean) <= 0.03]
    out = {"status": "ok" if len(common) == 1 else "ambiguous",
           "stab": common[0] if len(common) == 1 else None,
           "total_ratio": round(mean, 4),
           "candidates": common, "ratio": round(mean, 4),
           "samples": len(good)}
    if known_enhance:
        extra = mean / known_enhance
        out["known_enhance"] = round(known_enhance, 4)
        out["extra_stab"] = round(extra, 4)
        out["extra_candidates"] = [c for c in STAB_CANDIDATES if abs(c - extra) <= 0.03]
    if len(common) > 1:
        out["note"] = "样本精度不足以区分 " + " / ".join(str(c) for c in common)
    elif not common:
        out["note"] = "比值不落在任何常见设计值附近，先检查样本是否干净"
    return out


# ---------------- CLI ----------------

def pet_elements(name: str) -> set[str]:
    pb = json.loads((OFFICIAL / "petbase.json").read_text(encoding="utf-8"))["rows"]
    pe = json.loads((OFFICIAL / "pet_elements.json").read_text(encoding="utf-8"))["elements"]
    out: set[str] = set()
    for pid, row in pb.items():
        if row.get("name") != name:
            continue
        out.update(pe.get(str(pid)) or [])
    return out


def pet_enhance(name: str) -> dict[str, float]:
    """PETBASE 里该精灵自带的元素强化（E0 字段，值 2500 → 1.25）。"""
    pb = json.loads((OFFICIAL / "petbase.json").read_text(encoding="utf-8"))["rows"]
    out: dict[str, float] = {}
    for row in pb.values():
        if row.get("name") != name:
            continue
        for element, field in ENHANCE_FIELD.items():
            v = int(row.get(field) or 0)
            if v:
                out[element] = max(out.get(element, 0.0), 1.0 + v / 10000.0)
    return out


def _describe(records: list[Dmg], skill_id: str) -> str:
    r = next((x for x in records if x.skill_id == skill_id), None)
    if not r:
        return skill_id
    return f"{r.skill_name}({r.element} {r.power})"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pcap")
    ap.add_argument("--pet", help="本系精灵名（如 恶魔叮/迪莫/魔力猫），用于确认哪一招是本系")
    ap.add_argument("--stab-skill", help="本系技能 id（与 --other-skill 成对）")
    ap.add_argument("--other-skill", help="异系技能 id")
    ap.add_argument("--allow-mixed-restraint", action="store_true",
                    help="允许两招克制类型不同（按 2×/1×/0.5× 折算）")
    ap.add_argument("--stab-power-mult", type=float, default=1.0,
                    help="本系技能自带的威力乘区（如草系强化 grass_enhance=2500 → 1.25）")
    ap.add_argument("--out", default=str(REPLAYS / "stab_result.json"))
    args = ap.parse_args()

    from roco_arena.protocol import decode_battle, read_tcp_streams

    skills = load_skills()
    cap = decode_battle(read_tcp_streams(args.pcap, port=8195))
    if not cap.keys:
        print("FAIL: 没抓到 0x1002 会话 key——抓包要在登录前开始。", file=sys.stderr)
        return 2
    records = extract_records(cap, skills)
    if not records:
        print("FAIL: 没解出任何技能伤害记录。", file=sys.stderr)
        return 2

    stab_skill = args.stab_skill
    if args.pet and not stab_skill:
        els = pet_elements(args.pet)
        if not els:
            print(f"FAIL: 找不到精灵「{args.pet}」的属性", file=sys.stderr)
            return 2
        on = {r.skill_id for r in records if r.element in els}
        off = {r.skill_id for r in records if r.element and r.element not in els}
        print(f"{args.pet} 属性 {'/'.join(sorted(els))}："
              f"本系技能 {sorted({_describe(records, s) for s in on})}，"
              f"异系技能 {sorted({_describe(records, s) for s in off})}")
        if len(on) == 1:
            stab_skill = next(iter(on))
            print(f"自动锁定本系技能：{_describe(records, stab_skill)}")
        elif len(on) > 1:
            print("记录里有多个本系技能；用 --stab-skill/--other-skill 指定对子")

    danger = noise_seqs(cap)
    samples = analyze(records, stab_skill, args.other_skill,
                      args.allow_mixed_restraint, danger, args.stab_power_mult)
    if args.pet and not args.stab_skill:
        els = pet_elements(args.pet)
        for s in samples:
            if not s.valid:
                continue
            a_el = next((r.element for r in records if r.skill_id == s.a), None)
            b_el = next((r.element for r in records if r.skill_id == s.b), None)
            if (a_el in els) == (b_el in els):
                s.valid = False
                s.warnings.append(f"两招属性（{a_el}/{b_el}）必须一对一异")

    # PETBASE 已带的元素强化（E0）：解释「实测总倍率」里有多少是数据里本来就有的
    known_enhance = None
    stab_element = None
    if args.pet:
        enh = pet_enhance(args.pet)
        if enh:
            print(f"{args.pet} 的 PETBASE 元素强化："
                  + "、".join(f"{e} ×{v:g}" for e, v in sorted(enh.items())))
        if stab_skill:
            stab_element = next((r.element for r in records
                                 if r.skill_id == stab_skill), None)
            known_enhance = enh.get(stab_element or "")

    print(f"\n伤害记录 {len(records)} 笔；候选样本 {len(samples)} 组\n")
    for n, s in enumerate(samples, 1):
        print(f"== 样本 {n} == {s.caster} → {s.target} | "
              f"{_describe(records, s.a)} ×{len(s.a_hits)} = {s.a_hits} | "
              f"{_describe(records, s.b)} ×{len(s.b_hits)} = {s.b_hits}")
        if s.valid:
            print(f"   克制 {s.restraint_a}/{s.restraint_b}"
                  f"{'（已折算）' if s.mixed else ''} | "
                  f"比值 {s.ratio:.3f}（区间 {s.band[0]:.3f}–{s.band[1]:.3f}）")
            print(f"   候选：{s.matches or '无'}")
        for w in s.warnings:
            print(f"   ! {w}")

    v = verdict(samples, known_enhance)
    print("\n== 判定 ==")
    if v["status"] == "ok":
        print(f"总倍率 ≈ {v['stab']:.2f}（本系技能 / 异系技能），来自 {v['samples']} 组样本，"
              f"平均比值 {v['ratio']:.3f}")
    elif v["status"] == "ambiguous":
        print(f"无法唯一裁决：平均比值 {v['ratio']:.3f}，候选 {v['candidates']}")
        print(v.get("note", ""))
    else:
        print("没有可用样本：" + v.get("note", ""))
    if known_enhance:
        print(f"已知元素强化（{stab_element}）≈ ×{known_enhance:g}；"
              f"额外本系加成 ≈ ×{v['extra_stab']:.3f}")
        extra = v["extra_candidates"]
        if abs(v["extra_stab"] - 1.0) <= 0.03:
            print("→ 本系差异全部来自 PETBASE 元素强化字段，没有额外全局 stab。")
        elif len(extra) == 1:
            print(f"→ 元素强化之上还有额外本系加成 ≈ ×{extra[0]}")
        else:
            print(f"→ 额外本系加成落在候选 {extra} 之间，精度不够")

    payload = {
        "pcap": str(Path(args.pcap).resolve()),
        "key_found": bool(cap.keys),
        "damage_records": len(records),
        "pet": args.pet,
        "stab_skill": stab_skill,
        "stab_element": stab_element,
        "known_enhance": known_enhance,
        "other_skill": args.other_skill,
        "stab_power_mult": args.stab_power_mult,
        "samples": [s.as_dict() for s in samples],
        "verdict": v,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8")
    print(f"\n结果已写入 {out}")
    return 0 if v["status"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
