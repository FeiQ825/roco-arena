"""当前版本核心战斗表 → data/game/official/ canonical 迁移。

来源：data/raw/current_version/（OBB schema 驱动解码，885/885 表，官方字段名，E0）。
本脚本是映射步骤：保留官方原始字段，未定案语义保持原码，不猜。

产出（EngineData 同名直读，无需改引擎加载代码）：
  skills.json (2091) / features.json (597) / effects.json (1395) /
  buffs.json (3770) / buff_bases.json (3434) / skill_meta.json / battle_modes.json

版本差异处理（已核验）：
- BUFF 极性：BUFF_CONF.type 是官方 BUFF_TYPE 分类（1 增益/2 减益/3 其他/4 印记/5 特性），
  不是 type_id（type_id 是更细的业务子类，1/2 恰好与增益/减益重合但 3/4/5 不是极性）。
  历史实现误把 type_id 当极性，导致 2734 行无 type_id 的 Buff 全变 neutral。
- EFFECT：当前版无 is_special（aoe 专属），新增 type + effect_param（数值层，Unit B 启用）
- SKILL：hit_para/target_count 已从当前版 schema 移除；damage_rule 保留（94 行）
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "data" / "raw" / "current_version"
OUT = ROOT / "data" / "game" / "official"

DAMAGE_CATEGORY = {1: "status", 2: "physical", 3: "magic", 4: "defense"}
# 官方 BUFF_TYPE（BUFF_TYPE_CONF）：BUFF_CONF.type 的权威语义。
# 证据：data/raw/current_version/BUFF_TYPE.json（1 增益/2 减益/3 其他/4 印记/5 特性）。
BUFF_TYPE_POLARITY = {"1": "positive", "2": "negative", "3": "neutral",
                      "4": "mark", "5": "neutral"}
FEATURE_RANGES = [("pet", 200000, 200999), ("boss", 280000, 280999),
                  ("worldboss", 7800000, 7899999), ("hidden", 299000, 299999)]
COUNTER_TAGS = {"1015": "status", "1016": "attack", "1017": "defense"}
_INVISIBLE_DESC_CHARS = str.maketrans("", "", "\u200b\u200c\u200d\ufeff")
_TARGET_WORDS = (
    "自己", "自身", "敌方", "对方", "双方", "己方", "我方",
    "场下", "全队", "队伍", "对手",
)


def desc_key(text: str | None) -> str:
    """比较描述是否仅差零宽字符/空白（客户端文本常见格式化噪声）。"""
    return "".join((text or "").translate(_INVISIBLE_DESC_CHARS).split())


def desc_target_key(text: str | None) -> tuple[tuple[str, int], ...]:
    """描述中的目标词计数；用于判断文本改动是否改变施法对象语义。"""
    clean = (text or "").translate(_INVISIBLE_DESC_CHARS)
    return tuple((w, clean.count(w)) for w in _TARGET_WORDS if clean.count(w))


def load(name: str) -> dict:
    return json.loads((SRC / f"{name}.json").read_text(encoding="utf-8"))["RocoDataRows"]


def main() -> int:
    sk = load("SKILL_CONF")
    eff = load("EFFECT_CONF")
    buf = load("BUFF_CONF")
    bb = load("BUFFBASE_CONF")
    bt = load("BATTLE_TYPE_CONF")
    buff_types = load("BUFF_TYPE") if (SRC / "BUFF_TYPE.json").exists() else {}
    pvp = json.loads((SRC / "PVP_CONF.json").read_text(encoding="utf-8"))["RocoDataRows"] \
        if (SRC / "PVP_CONF.json").exists() else {}
    battle_conf = load("BATTLE_CONF") if (SRC / "BATTLE_CONF.json").exists() else {}

    # 等级回退源：当前版 skill_result 已不含 buff_group_level（schema 移除），
    # 共享技能的等级从 aoe 快照同技能同 effect_id 引用回填（怒火等 desc 数值可交叉验证）
    aoe_sk = json.loads((ROOT / "data" / "raw" / "aoe" / "BinData" / "SKILL_CONF.json")
                        .read_text(encoding="utf-8"))["RocoDataRows"]
    legacy_levels: dict[tuple[str, str], int] = {}
    for k, s in aoe_sk.items():
        for sr in s.get("skill_result") or []:
            eid = sr.get("effect_id")
            lv = sr.get("buff_group_level")
            if eid and lv:
                legacy_levels[(k, str(eid))] = int(lv)

    # 目标类型回退源：当前版 skill_result 同样移除了 result_target_type。
    # 仅当 aoe 快照与当前版的 desc 和 skill_result 序列（effect_id/cast_moment）
    # 完全一致时，才按引用序号回填；描述/序列变动的一律不回填，避免旧版目标污染。
    # 官方实证（aoe BinData）：7160200 甜心续航的 4 条引用依次为
    # [2(敌方), 1(自己), 1(自己), 2(敌方)]，与 desc「自己和敌方获得萌化」一致。
    # order40 监视族已有专门运行时（守护者/海象冰屋/天光等），aoe 快照的
    # result_target_type=5（UNDER_ALLY）会让监视载体落到场下而脱离现有入口结算，
    # 因此 order40 buff 不回填 target，维持原有专门路径。
    order40_buffs: set[str] = set()
    for _bid, _bdef in buf.items():
        if any(int((bb.get(str(x)) or {}).get("buffbase_order") or 0) == 40
               for x in (_bdef.get("buff_base_ids") or [])):
            order40_buffs.add(str(_bid))

    legacy_targets: dict[str, list[int | None]] = {}
    for k, s in aoe_sk.items():
        cur_s = sk.get(k)
        if not cur_s:
            continue
        same_desc = desc_key(cur_s.get("desc")) == desc_key(s.get("desc"))
        _cur_tgt = desc_target_key(cur_s.get("desc"))
        same_targets = bool(_cur_tgt) and _cur_tgt == desc_target_key(s.get("desc"))
        if not (same_desc or same_targets):
            continue
        a_refs = s.get("skill_result") or []
        c_refs = cur_s.get("skill_result") or []
        if len(a_refs) != len(c_refs):
            continue
        if any((ar.get("effect_id"), ar.get("cast_moment"))
               != (cr.get("effect_id"), cr.get("cast_moment"))
               for ar, cr in zip(a_refs, c_refs)):
            continue
        rts = [None if str(ar.get("effect_id")) in order40_buffs
               else ar.get("result_target_type") for ar in a_refs]
        if any(rt is not None for rt in rts):
            legacy_targets[str(k)] = rts

    codes = (yaml.safe_load((OUT / "element_codes.yaml").read_text(encoding="utf-8")) or {}).get("codes", {})
    dam2zh = {int(k): v.get("zh") for k, v in codes.items() if isinstance(v, dict) and v.get("zh")}

    # ---- skills.json ----
    skills = []
    for k, s in sk.items():
        sid = str(s["id"])
        etype = s.get("skill_dam_type")
        # 类别判别字段 = damage_type（与 aoe 转换器一致；当前版实证：
        # dt=2×物伤245 / dt=3×魔伤167 / dt=1×无伤 / dt=4×防御）
        dtype = s.get("damage_type")
        skills.append({
            "skill_id": sid,
            "name_zh": s.get("name") or "",
            "description": s.get("desc") or "",
            "element_code": etype,
            "element": dam2zh.get(etype),
            "category": DAMAGE_CATEGORY.get(dtype),
            "category_code": dtype,
            "power_params": list(s.get("dam_para") or []),
            "energy_cost": int((s.get("energy_cost") or [0])[0]),
            "priority_raw": s.get("skill_priority"),
            "accuracy_bp": None,          # hit_para 已从当前版 schema 移除
            "target_code": s.get("target_type"),
            "target_count": None,
            "cooldown_rounds": list(s.get("cd_round") or [0, 0]),
            "damage_rule": s.get("damage_rule"),
            "Skill_Type": s.get("Skill_Type"),
            "skill_feature": s.get("skill_feature"),
            "effects": [e for e in (
                normalize_effect(
                    sr, eff, buf,
                    legacy_levels.get((sid, str(sr.get("effect_id"))))
                    if sr.get("effect_id") else None,
                    (legacy_targets.get(sid) or [])[i]
                    if i < len(legacy_targets.get(sid) or []) else None,
                )
                for i, sr in enumerate(s.get("skill_result") or [])) if e],
            "priority": (s.get("skill_priority") - 5) if s.get("skill_priority") is not None else None,
            "evidence": "E0",
            "raw": s,
        })
    write("skills.json", {"schema_version": 2, "source": "当前版本 BinData 解码（OBB schema，E0）",
                          "counts": {"rows": len(skills)}, "skills": skills})

    # ---- features.json ----
    def in_feature_range(i: int) -> str | None:
        for cat, lo, hi in FEATURE_RANGES:
            if lo <= i <= hi:
                return cat
        return None

    features = []
    fcounts: dict[str, int] = {}
    for s in skills:
        cat = in_feature_range(int(s["skill_id"]))
        if not cat:
            continue
        e = {k: s.get(k) for k in ("skill_id", "name_zh", "description", "element_code", "element",
                                   "category", "category_code", "power_params", "energy_cost",
                                   "priority_raw", "accuracy_bp", "target_code", "target_count",
                                   "cooldown_rounds", "damage_rule", "effects", "evidence", "raw")}
        e["feature_id"] = e.pop("skill_id")
        e["category_official"] = cat
        features.append(e)
        fcounts[cat] = fcounts.get(cat, 0) + 1
    write("features.json", {
        "schema_version": 2,
        "source": "当前版本 SKILL_CONF 特性行（OBB schema，E0）",
        "evidence": "E0",
        "note": "特性=官方 SKILL_CONF 被动行（energy_cost=0, type=2, target_type=9）。"
                "cast_moment/result_target_type 语义见术语表；数值走 EFFECT.effect_param（结构化）。",
        "id_ranges": {cat: [lo, hi] for cat, lo, hi in FEATURE_RANGES},
        "counts": fcounts,
        "features": features,
    })

    # ---- effects.json（保留官方字段：type/effect_param 为 Unit B 数值层）----
    write("effects.json", {"schema_version": 2, "source": "当前版本 EFFECT_CONF（E0）",
                           "note": "当前版无 is_special（aoe 专属）；数值在 effect_param。",
                           "counts": {"rows": len(eff)}, "effects": eff})

    # ---- buffs.json / buff_bases.json ----
    # 极性轴 = BUFF_CONF.type（官方 BUFF_TYPE）；type_id 是业务子类，不是极性。
    buffs = {}
    for k, b in buf.items():
        row = dict(b)
        type_code = str(row.get("type")) if row.get("type") is not None else ""
        row["polarity"] = BUFF_TYPE_POLARITY.get(type_code, "neutral")
        desc = str((buff_types.get(type_code) or {}).get("buff_type_desc") or "")
        if desc:
            row["buff_type"] = desc
        buffs[k] = row
    write("buffs.json", {"schema_version": 2, "source": "当前版本 BUFF_CONF（E0）",
                         "note": "polarity 由 BUFF_CONF.type + BUFF_TYPE_CONF 映射："
                                 "1增益/2减益/3其他/4印记/5特性(按中性处理)。"
                                 "type_id 是业务子类，不当极性使用。",
                         "counts": {"rows": len(buffs)}, "buffs": buffs})
    write("buff_bases.json", {"schema_version": 2, "source": "当前版本 BUFFBASE_CONF（E0）",
                              "counts": {"rows": len(bb)}, "buff_bases": bb})

    # ---- skill_meta.json（应对配对 + Skill_Type，从当前版重生成）----
    by_name: dict[str, list[str]] = {}
    for k, s in sk.items():
        by_name.setdefault(str(s.get("name")), []).append(k)
    meta = {}
    n_var = n_paired = 0
    for k, s in sk.items():
        m = {}
        if s.get("Skill_Type") is not None:
            m["skill_type"] = s.get("Skill_Type")
        if s.get("skill_feature") is not None:
            m["skill_feature"] = s.get("skill_feature")
        name = str(s.get("name") or "")
        desc = str(s.get("desc") or "")
        if name.startswith("应对！"):
            n_var += 1
            bases = [x for x in by_name.get(name[3:], []) if x != k]
            if bases:
                n_paired += 1
                m["is_counter_variant"] = True
                m["base_id"] = bases[0]
        tags = sorted({COUNTER_TAGS[t] for t in COUNTER_TAGS if f"<desc_id={t}>" in desc})
        if tags:
            m["counter_types"] = tags
        if m:
            meta[k] = m
    write("skill_meta.json", {"schema_version": 2, "source": "当前版本 SKILL_CONF（E0）",
                              "note": "应对配对：'应对！X'↔'X' 同名；counter_types 来自官方 desc 标签。",
                              "counts": {"counter_variants": n_var, "paired": n_paired},
                              "skills": meta})

    # ---- battle_modes.json（模式 profile：Unit D 数据层）----
    modes = []
    for k, p in sorted(pvp.items(), key=lambda x: int(x[0])):
        bc = battle_conf.get(str(p.get("battle_config"))) or {}
        modes.append({
            "pvp_mode_id": k,
            "name_zh": p.get("name"),
            "team_num": p.get("team_num"),
            "battle_config_id": p.get("battle_config"),
            "battle": {
                "max_round": bc.get("max_round"),
                "player_available_hp": bc.get("role_available_HP"),
                "enemy_available_hp": bc.get("rival_available_HP"),
                "can_switch": bool(bc.get("can_changepet")),
                "can_escape": bool(bc.get("can_escape")),
                # BATTLE_CONF 无 can_useitem_or_not 字段：PVP 不放道具
                "can_use_item": bool(bc.get("can_useitem_or_not", False)),
                # 选择超时用 round_pet_timeout（BATTLE_CONF 实测 35）
                "round_select_timeout": (bc.get("round_select_timeout")
                                         or bc.get("round_pet_timeout")),
                "is_mark_close": bool(bc.get("is_mark_close", False)),
            },
            "raw": p,
        })
    battle_types = [{"battle_type": int(k), "name_zh": t.get("name"), "raw": t}
                    for k, t in sorted(bt.items(), key=lambda x: int(x[0]))]
    write("battle_modes.json", {
        "schema_version": 2, "source": "当前版本 BATTLE_TYPE_CONF + PVP_CONF + BATTLE_CONF（E0）",
        "note": "modes=模式 profile（引擎按 profile 初始化，build_db 兼容格式）；"
                "battle_types=官方 33 战斗类型全表。can_use_item：BATTLE_CONF 无 "
                "can_useitem_or_not 字段 → false；round_select_timeout 回退 "
                "round_pet_timeout=35。",
        "counts": {"battle_types": len(battle_types), "modes": len(modes)},
        "modes": modes, "battle_types": battle_types,
    })

    # ---- pvp_skill_bans.json（排位赛 pet×skill 禁用，PVP_RANK_SKILL_BAN_CONF）----
    bans_path = SRC / "PVP_RANK_SKILL_BAN_CONF.json"
    if bans_path.exists():
        bans_rows = json.loads(bans_path.read_text(encoding="utf-8")).get("RocoDataRows") or {}
        grouped: dict[str, dict[str, list[str]]] = {}
        for row in bans_rows.values():
            if int(row.get("is_open") or 0) != 1:
                continue
            gid = str(row.get("skill_ban_group_id") or 1)
            pb_id = str(row.get("pet_base_id") or "")
            if not pb_id:
                continue
            skills_banned = [str(x) for x in (row.get("skill_id") or [])]
            if not skills_banned:
                continue
            bucket = grouped.setdefault(gid, {}).setdefault(pb_id, [])
            for sid in skills_banned:
                if sid not in bucket:
                    bucket.append(sid)
    # ---- pvp_random_pets.json（命运对决随机精灵池，PVP_RANDOM_PET_LIBRARY_CONF）----
    rpets_path = SRC / "PVP_RANDOM_PET_LIBRARY_CONF.json"
    if rpets_path.exists():
        rpet_rows = json.loads(rpets_path.read_text(encoding="utf-8")).get("RocoDataRows") or {}
        rpets = {}
        for k, row in rpet_rows.items():
            pid = str(row.get("id") or k)
            rpets[pid] = {"pet_type": row.get("pet_type"),
                          "level": row.get("level")}
        write("pvp_random_pets.json", {
            "schema_version": 1,
            "source": "当前版本 PVP_RANDOM_PET_LIBRARY_CONF（E0）",
            "note": "命运对决 2001/9001 的随机精灵池；pet_type/level 原样保留。",
            "counts": {"rows": len(rpets)},
            "pets": rpets,
        })

        write("pvp_skill_bans.json", {
            "schema_version": 1,
            "source": "当前版本 PVP_RANK_SKILL_BAN_CONF（E0）",
            "note": "排位模式 5001 的 pvp_rank_is_open_limit_pet_skill=1 时启用；"
                    "skill_ban_group_id=1，is_open=1 的行生效。",
            "counts": {"rows": len(bans_rows),
                       "groups": len(grouped),
                       "ban_pairs": sum(len(v) for g in grouped.values()
                                        for v in g.values())},
            "bans": grouped,
        })

    print(f"迁移完成: skills={len(skills)} features={len(features)}({fcounts}) "
          f"effects={len(eff)} buffs={len(buffs)} bases={len(bb)} "
          f"meta={len(meta)}(应对配对 {n_paired}/{n_var}) "
          f"pvp_profiles={sum(1 for m in modes if m.get('battle_config_id'))}")
    return 0


def normalize_effect(sr: dict, eff: dict, buf: dict,
                     legacy_level: int | None = None,
                     legacy_target: int | None = None) -> dict:
    eid = sr.get("effect_id")
    if not eid:
        return {}
    e = str(eid)
    kind = "buff" if e in buf else ("effect" if e in eff else "unknown")
    # 等级：当前版 skill_result 无 buff_group_level → aoe 快照回退（desc 可交叉验证）
    level = sr.get("buff_group_level") or legacy_level
    # 目标：当前版同样无 result_target_type → 仅在 desc + 序列完全一致时回退
    target = sr.get("result_target_type")
    if target is None:
        target = legacy_target
    out = {"effect_id": eid, "kind": kind, "cast_moment": sr.get("cast_moment"),
           "target": target,
           "success_rate_bp": sr.get("success_rate"), "level": level}
    return {k: v for k, v in out.items() if v is not None}


def write(name: str, doc: dict) -> None:
    (OUT / name).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
