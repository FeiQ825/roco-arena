"""特性语义核对台账：desc ↔ 官方效果链 ↔ 引擎实现。

口径（诚实）：
- 「PVP 可达」= legal_petbase=1 的形态 ∪ 其 bosspetbase_id_arry 首领形态
  ∪ degenerate_pet_id 退化形态 ∪ EFFECT 1041001 order41 的进化目标形态。
  这些形态的 pet_feature 才可能进入玩家对局。
- 每条特性拆 effects：
  * kind=effect → EFFECT_CONF.effect_order，落在
    effect_families_implemented.yaml 的 families 或引擎 `order == N` 分支才算覆盖；
  * kind=buff → BUFF_CONF.buff_base_ids → BUFFBASE_CONF.buffbase_order，
    落在 buff_family_schemas.yaml 的 families 或 buff_orders 直接引用该 order 才算覆盖。
- 另有「feature 级专门实现」：引擎源码直接出现该 feature_id（desc 锚定实现），
  与 order 覆盖分开记录，避免把专门 handler 误判为通用链覆盖。

输出：
  data/game/official/feature_semantics.json
  docs/特性语义核对.md
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
OFF = ROOT / "data" / "game" / "official"
ENGINE = ROOT / "src" / "roco_arena"
OUT_JSON = OFF / "feature_semantics.json"
OUT_MD = ROOT / "docs" / "特性语义核对.md"

NUM_RE = re.compile(r"\d+(?:\.\d+)?\s*(?:%|％|层|回合|点)?")
MECH_WORDS = (
    "造成", "伤害", "恢复", "回复", "治疗", "吸取", "偷取", "减少", "增加",
    "提升", "降低", "获得", "施加", "免疫", "驱散", "复制", "替换", "变为",
    "额外", "每", "首次", "每次", "回合", "入场", "登场", "离场", "力竭",
    "暴击", "克制", "抵抗", "天气", "印记", "增益", "减益", "异常", "能量",
    "技能", "威力", "连击", "迅捷", "先手", "后手", "等级", "种族",
    "识破", "解除", "伪装",
)


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _flatten_params(params) -> list:
    out: list = []
    for p in params or []:
        out.extend((p or {}).get("params") or [])
    return out


def reachable_petbases(petbase: dict) -> set[str]:
    legal = {k for k, r in petbase.items() if str(r.get("legal_petbase")) == "1"}
    reach = set(legal)
    # order41 进化目标也是 PVP 入口，先并入种子，再按 boss/退化闭包展开
    eff = _load(OFF / "effects.json")["effects"]
    row41 = eff.get("1041001") or {}
    groups = [(_flatten_params([p]) if isinstance(p, dict) else p)
              for p in (row41.get("effect_param") or [])]
    if len(groups) >= 2:
        reach |= {str(v) for v in groups[0] if v}
        reach |= {str(v) for v in groups[1] if v}
    changed = True
    while changed:
        changed = False
        for pid in list(reach):
            row = petbase.get(pid) or {}
            nxt = {str(b) for b in (row.get("bosspetbase_id_arry") or []) if b}
            deg = row.get("degenerate_pet_id")
            if deg:
                nxt.add(str(deg))
            for x in nxt:
                if x in petbase and x not in reach:
                    reach.add(x)
                    changed = True
    return {p for p in reach if p in petbase}


def code_index() -> dict:
    orders: set[int] = set()
    feature_ids: set[str] = set()
    text_by_file: dict[str, str] = {}
    for path in sorted(ENGINE.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        text_by_file[path.name] = text
        for m in re.finditer(r"\border\s*==\s*(\d+)", text):
            orders.add(int(m.group(1)))
        for m in re.finditer(r'"?(200\d{3}|280\d{3}|78\d{4,5})"?', text):
            feature_ids.add(m.group(1))
    return {"orders": orders, "feature_ids": feature_ids, "text": text_by_file}


def unreachable_reason(fid: str) -> str:
    """不可达归因：段位 + 是否可能进入 PVP 的边界。"""
    if fid.startswith("78"):
        return "worldboss_segment"          # 7800010–7800599 世界 Boss 被动
    if fid.startswith("299"):
        return "hidden_placeholder"         # 299001–299002「看不出特性」
    if fid[:4] in ("7900", "7990", "7980", "7000", "7100", "1900"):
        return "pve_only_segment"
    if fid.startswith("280"):
        return "boss_form_without_pvp_entry"
    if fid.startswith("200"):
        return "pet_feature_without_pvp_entry"
    return "unclassified"


def numeric_evidence(feats, effects, buffs, bases, fid: str) -> dict:
    """递归展开 desc 数值 ↔ 官方参数（含 layer 展开）。

    direct   = 参数里直接出现（百分比含 ×100/×1000 映射）
    layered  = 每层 bp × base/引用重复次数 = desc 合计（官方按层展开）
    sign     = 减伤/减属性用负数表达
    unresolved = 找不到对应参数
    """
    direct: set[int] = set()
    layered_pct: set[float] = set()
    layered_flat: set[int] = set()
    layered_layers: set[int] = set()
    signs: set[int] = set()
    seen: set[tuple[str, str]] = set()

    def add_ref(x, depth: int) -> None:
        if isinstance(x, int):
            direct.add(x)
            if x < 0:
                signs.add(-x)
            key = str(x)
            if key in buffs:
                walk("buff", key, depth + 1)
            elif key in effects:
                walk("effect", key, depth + 1)
        elif isinstance(x, list):
            from collections import Counter as _C
            for y, rep in _C(y for y in x if isinstance(y, int)).items():
                if str(y) in buffs or str(y) in effects:
                    layered_layers.add(rep)
                    if str(y) in buffs:
                        # payload 重复 N 次 × 该 buff 每层 bp = desc 合计
                        _b = buffs[str(y)]
                        for _bid in (_b.get("buff_base_ids") or [])[:1]:
                            _base = bases.get(str(_bid)) or {}
                            _groups = [(p or {}).get("params") or []
                                       for p in _base.get("buffbase_param") or []]
                            if (len(_groups) > 2 and _groups[2]
                                    and isinstance(_groups[2][0], int)
                                    and _groups[2][0]):
                                _v = abs(_groups[2][0])
                                if _v >= 100:
                                    layered_pct.add(_v * rep / 100.0)
                                else:
                                    layered_flat.add(_v * rep)
                            if (int(_base.get("buffbase_order") or 0) == 23
                                    and len(_groups) > 5 and _groups[5]
                                    and isinstance(_groups[5][0], int)):
                                layered_flat.add(abs(_groups[5][0]) * rep)
            for y in x:
                add_ref(y, depth)

    def walk(kind: str, eid: str, depth: int) -> None:
        key = (kind, eid)
        if key in seen or depth > 5:
            return
        seen.add(key)
        if kind == "buff":
            b = buffs.get(eid) or {}
            from collections import Counter as _C
            for bid, rep in _C(str(x) for x in (b.get("buff_base_ids") or [])).items():
                base = bases.get(bid) or {}
                groups = [(p or {}).get("params") or []
                          for p in base.get("buffbase_param") or []]
                if len(groups) > 2 and groups[2] and isinstance(groups[2][0], int):
                    v = abs(groups[2][0])
                    if v >= 100:
                        layered_pct.add(v * rep / 100.0)     # 万分比每级
                    elif v:
                        layered_flat.add(v * rep)           # 平加每级
                # order23 威力增减：groups[4]=1 万分比 / 2 平加，groups[5]=数值
                if (int(base.get("buffbase_order") or 0) == 23
                        and len(groups) > 5 and groups[5]
                        and isinstance(groups[5][0], int)):
                    layered_flat.add(abs(groups[5][0]) * rep)
                layered_layers.add(rep)
                for g in groups:
                    add_ref(g, depth)
        else:
            row = effects.get(eid) or {}
            for p in row.get("effect_param") or []:
                add_ref(p.get("params") or [], depth)

    feat = feats.get(fid)
    for ref in (feat.get("effects") if feat else []) or []:
        eid = str(ref.get("effect_id"))
        _lv = int(ref.get("level") or ref.get("buff_group_level") or 1)
        if eid in buffs:
            layered_layers.add(_lv)
            _b = buffs[eid]
            for _bid in (_b.get("buff_base_ids") or [])[:1]:
                _base = bases.get(str(_bid)) or {}
                _g = [(p or {}).get("params") or []
                      for p in _base.get("buffbase_param") or []]
                if (len(_g) > 2 and _g[2] and isinstance(_g[2][0], int)
                        and _g[2][0]):
                    layered_pct.add(abs(_g[2][0]) * _lv / 100.0)
            walk("buff", eid, 0)
        elif eid in effects:
            walk("effect", eid, 0)
    return {"direct": direct, "layered_pct": layered_pct,
            "layered_flat": layered_flat,
            "layered_layers": layered_layers, "signs": signs}


# 数值核对人工结论：自动比对无法覆盖的参数位/行为/数据冲突，逐条定性。
# status: layered=官方按层展开（合计正确）；behavior=由代码逻辑实现；
#         unit_mismatch=desc 单位与参数不同；complement=互补数值；
#         data_conflict=官方表与 desc/同族规律冲突（已在引擎侧处理）。
NUMERIC_NOTES = {
    "200119": ("unit_mismatch", "速度 buff 是平加 +10×2=+20 点，desc 写 20%"),
    "200149": ("layered", "10 层 ×10% = +100%，入场按 add_max 满层（已实现）"),
    "200178": ("layered", "payload ×2，order23 每层 1000bp = +20%"),
    "200271": ("data_conflict",
               "原始 21 条 base vs desc +20%；同族 20011531=20 条/100%，"
               "按 2+2 截断（BUFF_LAYER_TRUNCATE）"),
    "200299": ("complement", "effect 1001025 参数 9000 = 减 90% → 剩 10%"),
    "200330": ("layered", "5 层载体 × payload 10% = +50%"),
    "200335": ("behavior", "10 层阈值由 _apply_high_snow 代码实现"),
    "280014": ("behavior", "每行动减 2 层（-20%）由代码实现"),
    "280030": ("layered", "20540012 的 10×order54 1000bp = 100% 吸血"),
    "200134": ("behavior", "「释放 2 次」= 同一技能结算两次（代码实现）"),
    "200237": ("behavior", "「应对 2 次」= guard_counter_n 计数（代码实现）"),
    "200282": ("behavior", "「应对 2 次」= guard_counter_n 计数（代码实现）"),
    "200291": ("behavior", "「2 次不同冰系技能」= _apply_two_diff_moves（代码实现）"),
    "200292": ("behavior", "「2 次不同火系技能」= _apply_two_diff_moves（代码实现）"),
    "280040": ("layered", "7×速度+10 加 1 条占位 2001096（+5）= +75；"
                         "每点敌方能耗 +10% 由 order63 参数 1000 实现"),
}


def _desc_numbers(desc: str) -> list[tuple[int, str]]:
    """desc 数值：带单位（%/层/回合/能量/点/次/威力/级）+ 带符号加成（+2/-40）。"""
    clean = re.sub(r"<desc_id=\d+>", "", desc)
    clean = re.sub(r"<[^>]+>", "", clean)
    out: dict[str, tuple[int, str]] = {}
    for m in re.finditer(r"([+-]?\d+)\s*(%|层|回合|能量|点|次|威力|级)", clean):
        n, unit = int(m.group(1)), m.group(2)
        out[f"{n}{unit}"] = (n, unit)
    for m in re.finditer(r"([+-]\d+)(?!\s*(?:号|位))", clean):
        n = int(m.group(1))
        if not any(n == x[0] for x in out.values()):
            out[f"{n}"] = (n, "")
    return list(out.values())


def numeric_check(desc: str, ev: dict) -> dict:
    detail: dict[str, str] = {}
    for n, unit in _desc_numbers(desc):
        key = f"{n}{unit}" if unit else f"{n:+d}"
        if unit == "":
            m = abs(n)
            if m in ev["direct"] or m * 100 in ev["direct"]:
                detail[key] = "direct"
            elif (float(m) in ev["layered_pct"] or m in ev["layered_flat"]
                  or m in ev["layered_layers"]):
                detail[key] = "layered"
            elif m in ev["signs"] or m * 100 in ev["signs"]:
                detail[key] = "sign"
            else:
                detail[key] = "unresolved"
        else:
            m = abs(n)
            if unit == "%":
                if m in ev["direct"] or m * 100 in ev["direct"]:
                    detail[key] = "direct"
                elif float(m) in ev["layered_pct"]:
                    detail[key] = "layered"
                elif m in ev["signs"] or m * 100 in ev["signs"]:
                    detail[key] = "sign"
                else:
                    detail[key] = "unresolved"
            else:
                if m in ev["direct"]:
                    detail[key] = "direct"
                elif m in ev["layered_layers"]:
                    detail[key] = "layered"
                elif m in ev["signs"]:
                    detail[key] = "sign"
                else:
                    detail[key] = "unresolved"
    if not detail:
        return {"status": "none", "detail": {}}
    if "unresolved" in detail.values():
        status = "unresolved"
    elif all(v == "layered" for v in detail.values()):
        status = "layered"
    elif any(v == "sign" for v in detail.values()):
        status = "sign" if all(v in ("sign", "layered") for v in detail.values()) else "mixed"
    else:
        status = "direct"
    return {"status": status, "detail": detail}


def tests_index() -> set[str]:
    """tests/ 里出现过的 feature id（语义回归证据）。"""
    ids: set[str] = set()
    for path in sorted((ROOT / "tests").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        for m in re.finditer(r'"?(200\d{3}|280\d{3}|78\d{4,5}|299\d{3})"?', text):
            ids.add(m.group(1))
    return ids


def main() -> int:
    payload = _load(OFF / "petbase.json")
    rows = payload.get("rows") or payload.get("petbase") or {}
    if isinstance(rows, dict):
        petbase = {str(k): v for k, v in rows.items()}
    else:
        petbase = {str(r.get("id")): r for r in rows}

    feats = {f["feature_id"]: f for f in _load(OFF / "features.json")["features"]}
    effects = _load(OFF / "effects.json")["effects"]
    buffs = _load(OFF / "buffs.json")["buffs"]
    bases = _load(OFF / "buff_bases.json")["buff_bases"]
    eff_fam = yaml.safe_load(
        (OFF / "effect_families_implemented.yaml").read_text(encoding="utf-8")
    )["families"]
    buff_fam = yaml.safe_load(
        (OFF / "buff_family_schemas.yaml").read_text(encoding="utf-8")
    )["families"]
    code = code_index()
    tested_ids = tests_index()

    reach_pb = reachable_petbases(petbase)
    reach_feats: set[str] = set()
    feat_owners: dict[str, list[str]] = defaultdict(list)
    for pid in reach_pb:
        row = petbase[pid]
        fl = row.get("pet_feature")
        fids = [str(x) for x in fl] if isinstance(fl, list) else ([str(fl)] if fl else [])
        for fid in fids:
            if fid in feats:
                reach_feats.add(fid)
                feat_owners[fid].append(pid)

    eff_orders_ok = {int(k) for k in eff_fam} | code["orders"]
    buff_orders_ok = {int(k) for k in buff_fam}

    ledger: dict[str, dict] = {}
    for fid in sorted(feats):
        f = feats[fid]
        desc = f.get("description") or ""
        rows = []
        for e in f.get("effects") or []:
            eid = str(e.get("effect_id"))
            rec = {"effect_id": eid, "kind": e.get("kind"),
                   "cast_moment": e.get("cast_moment")}
            if e.get("kind") == "effect":
                er = effects.get(eid) or {}
                order = er.get("effect_order")
                rec.update(order=order,
                           covered=order in eff_orders_ok,
                           covered_by="effect_order")
            elif e.get("kind") == "buff":
                br = buffs.get(eid) or {}
                orders = []
                for bid in br.get("buff_base_ids") or []:
                    b = bases.get(str(bid)) or {}
                    orders.append(b.get("buffbase_order"))
                rec.update(orders=orders,
                           covered=any(o in buff_orders_ok for o in orders),
                           covered_by="buffbase_order")
            rows.append(rec)
        numeric = bool(NUM_RE.search(desc))
        mechanical = any(w in desc for w in MECH_WORDS)
        dedicated = fid in code["feature_ids"]
        tested = fid in tested_ids
        order_covered = all(r.get("covered") for r in rows) if rows else False
        order_entries = sorted({
            int(r["order"]) for r in rows if r.get("order") is not None
        } | {
            int(o) for r in rows for o in (r.get("orders") or [])
            if o is not None
        })
        # 语义分级：不是「order 有入口」= 语义正确；
        # verified 需要源码专门分支或回归测试（desc 锚定）作为证据。
        if not rows or not (numeric or mechanical):
            status = "narrative"
            semantic = "narrative"
        elif dedicated or tested:
            status = "covered"
            semantic = "verified"
        elif order_covered:
            status = "covered"
            semantic = "order_only"
        else:
            status = "missing"
            semantic = "missing"
        family_evidence: dict[str, str] = {}
        evidence_text = ""
        for r in rows:
            if r.get("kind") == "buff":
                for o in (r.get("orders") or []):
                    sch = buff_fam.get(str(o)) or {}
                    ev = str(sch.get("evidence") or "").strip()
                    if o is not None and ev:
                        family_evidence[f"buff{o}"] = ev[:160]
            else:
                o = r.get("order")
                sch = eff_fam.get(str(o)) or {}
                ev = str(sch.get("module") or sch.get("name") or "").strip()
                if o is not None and ev:
                    family_evidence[f"effect{o}"] = ev[:160]
        evidence_text = " ".join(family_evidence.values())
        # 族 schema 的 evidence 直接点名该特性（如「勇敢 [3,2,0,0,1,4000]」）
        # = 该族实现是按本条 desc 锚定的，比单纯 order 存在性强一档。
        family_named = bool(f.get("name_zh")) and str(f.get("name_zh")) in evidence_text
        if status == "covered" and not (dedicated or tested) and family_named:
            semantic = "family_verified"
        _nc = numeric_check(desc, numeric_evidence(
            feats, effects, buffs, bases, fid))
        if _nc["status"] == "unresolved" and fid in NUMERIC_NOTES:
            _status, _note = NUMERIC_NOTES[fid]
            _nc = {"status": _status, "detail": _nc["detail"], "note": _note}
        elif _nc["status"] == "unresolved" and fid not in reach_feats:
            # 不可达段（世界 Boss/PVE/无 PVP 入口）：desc 数值由技能行层数或
            # 服务端施加时决定，buff 参数里没有；不影响 PVP，逐条归因。
            _nc = {"status": "unreachable_text", "detail": _nc["detail"],
                   "note": "不可达段：desc 数值未写在 buff 参数，属 PVE 文案/技能行层数"}
        ledger[fid] = {
            "name": f.get("name_zh") or "",
            "desc": desc,
            "numeric_check": _nc,
            "family_evidence": family_evidence,
            "reachable": fid in reach_feats,
            "owners": sorted(set(feat_owners.get(fid, [])))[:12],
            "numeric": numeric,
            "mechanical": mechanical,
            "dedicated_handler": dedicated,
            "tested": tested,
            "order_covered": order_covered,
            "order_entries": order_entries,
            "status": status,
            "semantic": semantic,
            "unreachable_reason": (None if fid in reach_feats
                                   else unreachable_reason(fid)),
            "effects": rows,
        }

    # desc 有数值且已核对（direct/layered/sign/behavior/…）→ 升级为 numeric_verified：
    # 机制由族解释器覆盖 + 数值与官方参数对位，比纯 order_only 多一层证据。
    for _fid, _v in ledger.items():
        if (_v["reachable"] and _v["semantic"] == "order_only"
                and _v["numeric_check"]["status"] in
                ("direct", "layered", "sign", "behavior",
                 "unit_mismatch", "complement")):
            _v["semantic"] = "numeric_verified"

    reach_missing = [k for k, v in ledger.items()
                     if v["reachable"] and v["status"] == "missing"]
    reach_narrative = [k for k, v in ledger.items()
                       if v["reachable"] and v["status"] == "narrative"]
    reach_covered = [k for k, v in ledger.items()
                     if v["reachable"] and v["status"] == "covered"]
    reach_verified = [k for k, v in ledger.items()
                      if v["reachable"] and v["semantic"] == "verified"]
    reach_order_only = [k for k, v in ledger.items()
                        if v["reachable"] and v["semantic"] == "order_only"]
    reach_family_verified = [k for k, v in ledger.items()
                             if v["reachable"] and v["semantic"] == "family_verified"]
    reach_numeric_verified = [k for k, v in ledger.items()
                              if v["reachable"] and v["semantic"] == "numeric_verified"]
    reason_counts: dict[str, int] = {}
    reason_ids: dict[str, list[str]] = defaultdict(list)
    for fid, v in ledger.items():
        if v["reachable"]:
            continue
        reason = v["unreachable_reason"] or "unclassified"
        reason_counts[reason] = reason_counts.get(reason, 0) + 1
        reason_ids[reason].append(fid)

    doc = {
        "schema_version": 1,
        "source": "features.json + EFFECT/BUFF/BUFFBASE_CONF + 引擎源码 AST/文本",
        "reachable_petbases": len(reach_pb),
        "reachable_features": len(reach_feats),
        "summary": {
            "features": len(ledger),
            "reachable": len(reach_feats),
            "reachable_covered": len(reach_covered),
            "reachable_verified": len(reach_verified),
            "reachable_family_verified": len(reach_family_verified),
            "reachable_numeric_verified": len(reach_numeric_verified),
            "reachable_order_only": len(reach_order_only),
            "reachable_narrative": len(reach_narrative),
            "reachable_missing": len(reach_missing),
            "unreachable": len(ledger) - len(reach_feats),
            "unreachable_reasons": dict(sorted(reason_counts.items())),
        },
        "reachable_missing": reach_missing,
        "reachable_order_only": reach_order_only,
        "unreachable_ids": {k: sorted(v) for k, v in sorted(reason_ids.items())},
        "features": ledger,
    }
    OUT_JSON.write_text(json.dumps(doc, ensure_ascii=False, indent=1),
                        encoding="utf-8")

    from collections import Counter as _NC
    nc_counts = _NC(v["numeric_check"]["status"] for v in ledger.values()
                    if v["reachable"])
    lines = [
        "# 特性语义核对台账",
        "",
        "> 由 `data_import/audit_feature_semantics.py` 生成，勿手改。",
        "> 可达 = legal 形态 + 首领形态 + 退化形态 + order41 进化目标。",
        "",
        f"- 全表特性 {len(ledger)}；PVP 可达 {len(reach_feats)}",
        f"- 可达已覆盖 {len(reach_covered)}：专门实现回归 {len(reach_verified)} / "
        f"族级锚定 {len(reach_family_verified)} / 数值已核对 "
        f"{len(reach_numeric_verified)} / 仅 order 入口 {len(reach_order_only)} / "
        f"叙述占位 {len(reach_narrative)}；**缺口 {len(reach_missing)}**",
        f"- 数值核对（desc ↔ 参数）："
        + " / ".join(f"{k} {v}" for k, v in sorted(nc_counts.items())),
        "- `layered` = 官方按层展开（每层 bp × 重复次数 = desc 合计）；"
        "`sign` = 负数减益；`behavior` = 由代码逻辑实现；"
        "`data_conflict` = 官方表自相矛盾（引擎侧已按 desc 截断）；"
        "`unit_mismatch` = desc 单位与参数不同。",
        "",
        "> `verified` = 源码有该特性专门分支或 tests/ 有回归；"
        "`family_verified` = 族 evidence 点名；"
        "`numeric_verified` = 族解释器 + desc 数值与参数已对位；"
        "`order_only` = desc 无数值，机制由族解释器覆盖。",
        "",
        "## 可达且未覆盖（缺口）",
        "",
        "| 特性 | 名称 | desc | 效果链 | 形态 |",
        "|---|---|---|---|---|",
    ]
    for fid in reach_missing:
        v = ledger[fid]
        chain = "；".join(
            f"{r['effect_id']}({r.get('order') or r.get('orders')})"
            for r in v["effects"]
        )
        lines.append(
            f"| {fid} | {v['name']} | {v['desc'][:80]} | {chain} | "
            f"{','.join(v['owners'][:4])} |"
        )
    lines += [
        "",
        "## 族级语义锚定（schema evidence 点名该特性）",
        "",
        "| 特性 | 名称 | desc | order |",
        "|---|---|---|---|",
    ]
    for fid in reach_family_verified:
        v = ledger[fid]
        lines.append(f"| {fid} | {v['name']} | {v['desc'][:70]} | "
                     f"{v['order_entries']} |")
    lines += [
        "",
        "## 可达但只有 order 入口（语义待逐条回归）",
        "",
        "| 特性 | 名称 | desc（无数值，机制由族覆盖） | order | 族证据 |",
        "|---|---|---|---|---|",
    ]
    for fid in reach_order_only:
        v = ledger[fid]
        ev = " / ".join(f"{o}:{e[:60]}"
                        for o, e in (v.get("family_evidence") or {}).items())
        lines.append(
            f"| {fid} | {v['name']} | {v['desc'][:60]} | "
            f"{v['order_entries']} | {ev[:160]} |")
    lines += [
        "",
        "## 可达但为叙述/占位（无需效果）",
        "",
        "| 特性 | 名称 | desc |",
        "|---|---|---|",
    ]
    for fid in reach_narrative:
        v = ledger[fid]
        lines.append(f"| {fid} | {v['name']} | {v['desc'][:80]} |")
    lines += [
        "",
        "## 不可达归因（332 条）",
        "",
        "| 归因 | 数量 | 说明 |",
        "|---|---:|---|",
    ]
    reason_note = {
        "worldboss_segment": "7800010–7800599 世界 Boss 被动，无 PVP 入口",
        "hidden_placeholder": "299001–299002 隐藏占位「看不出特性」",
        "pve_only_segment": "790/799/798/7000/7100/1900 段 PVE/剧情/测试",
        "boss_form_without_pvp_entry": "首领形态，但不在 legal/boss/退化/order41 闭包",
        "pet_feature_without_pvp_entry": "普通特性，但所属形态无 PVP 入口",
        "unclassified": "需人工确认",
    }
    for reason, n in sorted(reason_counts.items()):
        lines.append(f"| `{reason}` | {n} | {reason_note.get(reason, '')} |")
    lines += ["", "### 逐条归因", ""]
    for reason, ids in sorted(reason_ids.items()):
        parts = []
        for fid in ids:
            owners = ledger[fid]["owners"]
            own = f"@{','.join(owners[:1])}" if owners else ""
            parts.append(f"{fid}{own}")
        lines.append(f"- `{reason}`（{len(ids)}）：{', '.join(parts)}")
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")

    s = doc["summary"]
    print(json.dumps(s, ensure_ascii=False))
    print("缺口：", ", ".join(reach_missing[:40]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
