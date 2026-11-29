"""Battle message decoding: decrypted opcodes → structured battle events.

Field numbers below were verified against the 2026-11-28 PVP capture
(docs/协议与面板.md). Fields marked ``partial`` are observed-but-unconfirmed;
they are kept raw and never used as engine defaults.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field as dfield
from typing import Any, Dict, List, Optional

from .gcp import decrypt_streams, deframe, extract_session_keys
from .pbwire import find_blocks, parse_fields

OP_ENTER = 0x1316
OP_ROUND_START = 0x131A
OP_ROUND_FLOW = 0x1312
OP_SKILL_DECLARE = 0x1322
OP_PERFORM = 0x1324
OP_FINISH = 0x132C
OP_PVP_PERFORM = 0x13FC
OP_PRE_PLAY = 0x13F3
OP_REFRESH = 0x13F4

OPCODE_NAMES = {
    OP_ENTER: "battle_enter",
    OP_ROUND_START: "round_start",
    OP_ROUND_FLOW: "round_flow",
    OP_SKILL_DECLARE: "skill_declare",
    OP_PERFORM: "perform",
    OP_FINISH: "finish",
    OP_PVP_PERFORM: "pvp_perform",
    OP_PRE_PLAY: "pre_play",
    OP_REFRESH: "refresh",
}

# perform 的 action type 见下方 PERFORM_TYPES（真实抓包校准；旧 ACTION_TYPES 已删）
@dataclass
class BattleCapture:
    battle_id: Optional[int] = None
    battle_cfg_id: Optional[int] = None
    available_hp: Optional[int] = None          # BATTLE_CONF.role_available_HP（实测 4/4）
    keys: Dict[str, bytes] = dfield(default_factory=dict)
    players: List[Dict[str, Any]] = dfield(default_factory=list)
    seen_monster_ids: List[int] = dfield(default_factory=list)  # finish 1.8 的 petbase 列表
    rounds: List[int] = dfield(default_factory=list)
    events: List[Dict[str, Any]] = dfield(default_factory=list)  # typed timeline
    raw_events: List[Dict[str, Any]] = dfield(default_factory=list)
    # Enter.init_info.player_team 里逐只下发的个体数据（petbase_id → 六维/性格/血脉）
    individuals: Dict[str, Dict[str, Any]] = dfield(default_factory=dict)
    panels: Dict[str, Dict[str, int]] = dfield(default_factory=dict)
    magic_skill: Optional[int] = None
    player_team: List[int] = dfield(default_factory=list)
    opponent_team: List[int] = dfield(default_factory=list)
    # battle_data_update：pet_id → 4 个已装备技能（skill_id），来自 round_start[35].pet_skill
    pet_skills: Dict[int, List[str]] = dfield(default_factory=dict)
    pet_id_to_petbase: Dict[int, int] = dfield(default_factory=dict)
    pet_id_side: Dict[int, str] = dfield(default_factory=dict)
    # 对手已登场单位（观战 Enter team field2 / 6.20.3）：
    # pet_id → max_hp / hp / speed / defense / petbase / nature / blood / level
    opponent_units: Dict[int, Dict[str, Any]] = dfield(default_factory=dict)
    # finish 1.8：双方每只的结算数据（petbase / 最大HP / 剩余HP / 伤害 / 存活）
    finish_units: List[Dict[str, Any]] = dfield(default_factory=list)
    # finish 1.5.7：对手 6 只的完整技能池 + 装备槽位（1-4 = 已装备 4 技能）
    finish_rosters: List[Dict[str, Any]] = dfield(default_factory=list)
    # perform type24 change_model：pet_id / from / to（形态切换，realvsim 回放用）
    form_changes: List[Dict[str, Any]] = dfield(default_factory=list)

    def summary(self) -> Dict[str, Any]:
        counts: Dict[str, int] = {}
        for e in self.events:
            counts[e["type"]] = counts.get(e["type"], 0) + 1
        return {
            "battle_id": self.battle_id,
            "battle_cfg_id": self.battle_cfg_id,
            "available_hp": self.available_hp,
            "rounds_observed": len(self.rounds),
            "round_numbers": self.rounds,
            "seen_monster_ids": self.seen_monster_ids,
            "players": self.players,
            "individuals": len(self.individuals),
            "panels": len(self.panels),
            "magic_skill": self.magic_skill,
            "event_counts": counts,
        }


# BattlePerformType 枚举（all.pb，0 基；实测 type 1/2/9/24 与结构对齐）
PERFORM_TYPES = {
    0: "null", 1: "skill_cast", 2: "buff_change", 3: "buff_trigger", 4: "damage",
    5: "heal", 6: "energy", 7: "death", 8: "revive", 9: "effect_trigger",
    10: "show_letters", 11: "sp_energy_change", 12: "sp_energy_trigger",
    13: "change_pet", 14: "use_item", 15: "idle", 16: "monster_catch_change",
    17: "monster_escape_change", 18: "catch_pet", 19: "skill_state",
    20: "pet_evolution", 21: "skill_aura", 22: "weather_change",
    23: "notify_perform", 24: "change_model", 25: "ai", 26: "cheers_switch",
    27: "pet_escape", 28: "role_skill_cast", 29: "combo_skill",
    30: "cmd_failed", 31: "battler_escape", 32: "battler_heal",
    33: "battler_pvp_perform", 34: "data_update", 35: "battler_task_update",
    36: "supply_pet", 37: "skill_pos_change", 38: "special_move",
    39: "prepare_to_battle",
}

def _norm_skill_id(raw: int) -> int:
    """perform 的技能 id 在 wire 上是 ×100 编码。

    样本：20030000→200300（特性/被动）、713011000→7130110（技能）。
    ``skill_declare`` 同样 ×100，``round_start.pet_skill`` 是 ×1000。
    """
    v = int(raw)
    return v // 100 if v >= 100000 else v


def _decode_perform_item(item_fields: List[Any]) -> Optional[Dict[str, Any]]:
    """Decode one ``BattlePerformInfo`` (perform_info item) with official field names.

    Struct definitions come from all.pb battle_proto.proto
    (data/protocol/refs/battle_schema.json, 383 messages)."""
    scalars: Dict[int, int] = {}
    blocks: Dict[int, List[Dict[int, Any]]] = {}
    for fn, wt, v in item_fields:
        if wt == 0:
            scalars[fn] = v
        elif wt == 2:
            sub, consumed = parse_fields(bytes(v))
            if sub and consumed >= len(v) * 0.8:
                blocks.setdefault(fn, []).append({f: x for f, w, x in sub})
    a_type = scalars.get(1)
    if a_type is None:
        return None
    ev: Dict[str, Any] = {
        "type": PERFORM_TYPES.get(a_type, f"unknown_{a_type}"),
        "type_enum": a_type,
        "group_id": scalars.get(2),
        "exec_index": scalars.get(39),
        "cast_moment": scalars.get(14),
    }

    def named(block_fn: int, names: Dict[int, str]) -> List[Dict[str, Any]]:
        out = []
        for b in blocks.get(block_fn, []):
            d: Dict[str, Any] = {"partial": True}
            for n, src_n in names.items():
                if src_n in b:
                    d[n] = b[src_n]
            out.append(d)
        return out

    if 3 in blocks:   # BattleSkillCast
        ev["type"] = "skill_cast"
        cast = named(3, {"caster_id": 1, "target_id": 2, "skill_id": 3,
                         "restraint_type": 4, "caster_uin": 6})[0]
        if cast.get("skill_id") is not None:
            cast["skill_id"] = _norm_skill_id(cast["skill_id"])
        ev.update(cast)
    if 6 in blocks:   # BattleDamageInfo —— 真实伤害（含暴击/命中标记）
        ev["type"] = "damage"
        dmg = named(6, {"caster_id": 1, "target_id": 2, "source_id": 3,
                        "is_critical": 5, "is_hit": 6, "restraint_type": 7,
                        "has_shield": 8, "dam_type": 9})[0]
        if dmg.get("source_id") is not None:
            dmg["source_id"] = _norm_skill_id(dmg["source_id"])
        ev.update(dmg)
    if 7 in blocks:   # BattleHealInfo
        ev["type"] = "heal"
        ev.update(named(7, {"caster_id": 1, "target_id": 2, "heal_type": 4})[0])
    if 8 in blocks:   # BattleEnergyInfo
        ev["type"] = "energy"
        ev.update(named(8, {"caster_id": 1, "target_id": 2})[0])
    if 9 in blocks:   # BattleDeadInfo
        ev["type"] = "death"
        ev.update(named(9, {"caster_id": 1, "target_id": 2, "dead_type": 3})[0])
    if 4 in blocks:   # BattleBuffChange
        for b in named(4, {"caster_id": 1, "target_id": 2, "buff_id": 3, "change_type": 4}):
            ev.setdefault("details", []).append({"type": "buff_change", **b})
    if 5 in blocks:   # BattleBuffTrigger
        for b in named(5, {"caster_id": 1, "target_id": 2, "buff_id": 3}):
            ev.setdefault("details", []).append({"type": "buff_trigger", **b})
    if 13 in blocks:  # BattleEffectTrigger
        for b in named(13, {"caster_id": 1, "target_id": 2, "effect_id": 3, "result": 5}):
            ev.setdefault("details", []).append({"type": "effect_trigger", **b})
    if 18 in blocks:  # BattleChangePet（换宠）
        ev["type"] = "change_pet"
        ev.update(named(18, {"player_id": 1, "rest_pet_id": 2, "battle_pet_id": 3})[0])
    if 29 in blocks:  # BattleWeatherChange
        ev["type"] = "weather_change"
        wc = named(29, {"skill_id": 1, "weather_id": 2,
                        "weather_expire_round": 5})[0]
        if wc.get("skill_id") is not None:
            wc["skill_id"] = _norm_skill_id(wc["skill_id"])
        ev.update(wc)
    if 32 in blocks:  # BattleChangeModel（变身/模型切换，含面板）
        ev["type"] = "change_model"
        for b in blocks.get(32, []):
            out = {"partial": True}
            if 1 in b: out["pet_id"] = b[1]
            if 2 in b: out["old_base_id"] = b[2]
            if 3 in b and isinstance(b[3], (bytes, bytearray)):
                sub, _ = parse_fields(bytes(b[3]))
                for f2, w2, v2 in sub:
                    if f2 == 2 and w2 == 2:
                        info = {f: x for f, w, x in parse_fields(bytes(v2))[0]}
                        nm = info.get(3)
                        if isinstance(nm, (bytes, bytearray)):
                            try:
                                nm = bytes(nm).decode("utf-8")
                            except UnicodeDecodeError:
                                nm = None
                        out.update({"uid": info.get(2), "name": nm,
                                    "level": info.get(10), "petbase_id": info.get(15)})
            ev.setdefault("details", []).append(out)
    if 37 in blocks:  # BattleRoleSkillCast（魔法师技能，如能量瓶）
        role_cast = named(37, {"caster_uin": 1, "skill_id": 2, "pet_id": 3})
        ev.setdefault("details", []).extend(role_cast)
        if role_cast:
            # 顶层没有 BattleSkillCast 时，把 details 的施法者/技能提升上来，
            # 否则消费方只读顶层 caster_id/skill_id 会丢这条行动。
            d = role_cast[0]
            if ev.get("caster_id") is None and d.get("pet_id") is not None:
                ev["caster_id"] = d["pet_id"]
            if ev.get("skill_id") is None and d.get("skill_id") is not None:
                ev["skill_id"] = _norm_skill_id(d["skill_id"])
    if 12 in blocks:  # BattleSyncData —— pet_sync_info 是逐次 HP/伤害/能量结算
        sync = []
        for b in blocks.get(12, []):
            for f2, v2 in b.items():
                if isinstance(v2, (bytes, bytearray)):
                    sub, _ = parse_fields(bytes(v2))
                    d = {f: x for f, w, x in sub if w == 0}
                    if f2 == 2:  # pet_sync_info
                        def _signed(v):
                            if v is not None and v > 2**63:
                                v -= 2**64
                            return v
                        sync.append({
                            "pet_id": d.get(1),
                            "hp_change": _signed(d.get(2)), "hp_result": d.get(3),
                            "shield_change": _signed(d.get(6)),
                            "attr_change": _signed(d.get(9)), "attr_result": d.get(10),
                            "original_damage": d.get(11),
                            "damage_change": _signed(d.get(12)), "damage_result": d.get(13),
                            "buff_id": d.get(14),
                            "buff_stack_change": _signed(d.get(15)),
                            "energy_change": _signed(d.get(25)), "energy_result": d.get(26),
                                                    })
                    elif f2 == 1:  # role_sync_info
                        sync.append({"role_uin": d.get(1),
                                     "role_energy_change": d.get(2), "role_energy_result": d.get(3),
                                     "item_id": d.get(4), "hp_change": d.get(8), "hp_result": d.get(9)})
        if sync:
            ev["type"] = ev["type"] if ev["type"] != "unknown_0" else "sync"
            ev["sync"] = sync
    return ev


# Enter.player_team.pets[i].battle_common_pet_info.attribute_info
# 1=hp / 2=attack / 3=special_attack / 4=defense / 5=special_defense / 6=speed
# 每维：1=total_race / 2=talent / 3=base_value / 4=effort_exp / 5=effort_lv /
#       6=effort_add / 7=talent_add_value
ENTER_ATTR_ORDER = {
    1: "hp", 2: "attack", 3: "special_attack",
    4: "defense", 5: "special_defense", 6: "speed",
}


def _parse_enter_pet(blob: bytes) -> Optional[Dict[str, Any]]:
    """解析一只 Enter 精灵：petbase_id / level / nature / blood_id / 六维面板。"""
    fields, _ = parse_fields(blob)
    inner = next((v for f, w, v in fields
                  if f == 1 and w == 2 and isinstance(v, (bytes, bytearray))), None)
    common = next((v for f, w, v in fields
                   if f == 2 and w == 2 and isinstance(v, (bytes, bytearray))), None)
    if common is None:
        return None
    c = {f: x for f, w, x in parse_fields(bytes(common))[0] if w == 0}
    petbase = c.get(15) or c.get(42)
    if not petbase:
        return None
    out: Dict[str, Any] = {
        "petbase_id": int(petbase),
        "level": c.get(10),
        "nature": c.get(7),
        "blood_id": c.get(47),
        "panel": {},
        "talent": {},
        "effort": {},
    }
    if inner is not None:
        i = {f: x for f, w, x in parse_fields(bytes(inner))[0] if w == 0}
        out["pet_id"] = i.get(1)
        out["pos"] = i.get(2)
    attr = next((v for f, w, v in parse_fields(bytes(common))[0]
                 if f == 14 and w == 2 and isinstance(v, (bytes, bytearray))), None)
    if attr is not None:
        for f, w, v in parse_fields(bytes(attr))[0]:
            key = ENTER_ATTR_ORDER.get(f)
            if not key or w != 2 or not isinstance(v, (bytes, bytearray)):
                continue
            d = {f2: x for f2, w2, x in parse_fields(bytes(v))[0] if w2 == 0}
            if d.get(3) is not None:
                out["panel"][key] = int(d[3])
            if d.get(2) is not None:
                out["talent"][key] = int(d[2])
            if d.get(6) is not None:
                out["effort"][key] = int(d[6])
    return out


def _parse_opponent_unit(blob: bytes) -> Optional[Dict[str, Any]]:
    """解析对手一只精灵的战斗状态（Enter team field2 / 观战 6.20.3）。

    结构（2026-11-29 观战抓包）：
      field1 状态：1=pet_id、6=97 项数组（[1]=最大 HP、[25]=当前 HP）、
                   21=owner、22=petbase、71=速度、72=防御、91=等级
      field2 个体：2=owner、7=nature、10=level、15=petbase、47=blood
    对手的攻/特攻/特防不在下发行列（数组 [2..6] 全 0），由引擎公式估算。
    """
    fields, _ = parse_fields(blob)
    state = next((bytes(v) for f, w, v in fields
                  if f == 1 and w == 2 and isinstance(v, (bytes, bytearray))), None)
    common = next((bytes(v) for f, w, v in fields
                   if f == 2 and w == 2 and isinstance(v, (bytes, bytearray))), None)
    if state is None and common is None:
        return None
    out: Dict[str, Any] = {}
    if state is not None:
        q = parse_fields(state)[0]
        d = {f: v for f, w, v in q if w == 0 and f != 6}
        vals = [v for f, w, v in q if f == 6 and w == 0]
        out.update({
            "pet_id": d.get(1),
            "owner_id": d.get(21),
            "petbase_id": d.get(22),
            "speed": d.get(71),
            "defense": d.get(72),
            "level": d.get(91),
            "max_hp": vals[1] if len(vals) > 1 else None,
            "hp": vals[25] if len(vals) > 25 else None,
        })
    if common is not None:
        c = {f: v for f, w, v in parse_fields(common)[0] if w == 0}
        out.setdefault("petbase_id", c.get(15) or c.get(42))
        out.setdefault("level", c.get(10))
        out["nature"] = c.get(7)
        out["blood_id"] = c.get(47)
    if not out.get("petbase_id") and not out.get("pet_id"):
        return None
    return out


def _parse_opponent_units_620(sub6: list, cap: BattleCapture) -> None:
    """观战 Enter ``6.20``：对手已登场单位列表（1=uid，3=repeated unit）。"""
    blob = next((bytes(v) for f, w, v in sub6
                 if f == 20 and w == 2 and isinstance(v, (bytes, bytearray))), None)
    if blob is None:
        return
    q = parse_fields(blob)[0]
    uid = next((v for f, w, v in q if f == 1 and w == 0), None)
    for f, w, v in q:
        if f != 3 or w != 2 or not isinstance(v, (bytes, bytearray)):
            continue
        unit = _parse_opponent_unit(bytes(v))
        if not unit:
            continue
        unit["uid"] = uid
        pid = unit.get("pet_id")
        if pid is not None:
            cap.opponent_units[int(pid)] = unit
            if unit.get("petbase_id"):
                cap.pet_id_to_petbase[int(pid)] = int(unit["petbase_id"])
                cap.pet_id_side[int(pid)] = "opponent"


def _parse_finish_units(fields: List[Any]) -> List[Dict[str, Any]]:
    """finish ``1.8``：每只精灵的结算数据。

    字段（2026-11-29 观战抓包）：
      2=结果（0 力竭 / 3 存活）、3=等级、4=伤害、8/9/10=标志、
      11=owner、12=petbase、13=玩家 uid、19=剩余 HP、20=最大 HP。
    """
    f1 = next((bytes(v) for f, w, v in fields
               if f == 1 and w == 2 and isinstance(v, (bytes, bytearray))), None)
    if f1 is None:
        return []
    out: List[Dict[str, Any]] = []
    for f, w, v in parse_fields(f1)[0]:
        if f != 8 or w != 2 or not isinstance(v, (bytes, bytearray)):
            continue
        d = {k: x for k, ww, x in parse_fields(bytes(v))[0] if ww == 0}
        out.append({
            "alive": d.get(2),
            "level": d.get(3),
            "damage": d.get(4),
            "flags": [d.get(8), d.get(9), d.get(10)],
            "owner_id": d.get(11),
            "petbase_id": d.get(12),
            "player_uid": d.get(13),
            "hp_left": d.get(19),
            "hp_max": d.get(20),
        })
    return out


def _parse_finish_rosters(fields: List[Any]) -> List[Dict[str, Any]]:
    """finish ``1.5.7``：一方的 6 只精灵 + 完整技能池 + 装备槽位。

    结构（2026-11-29 观战抓包，最大 finish 11638B）：
      1.5.7.2=精灵实例 uid、1.5.7.10=等级、1.5.7.15/42=petbase、
      1.5.7.12=技能列表（每条 1=skill_id、2=类型、5=槽位）。
    槽位 1–4 = 已装备的 4 个技能；12/13 = 特性/默认技；0 = 未装备。
    """
    f1 = next((bytes(v) for f, w, v in fields
               if f == 1 and w == 2 and isinstance(v, (bytes, bytearray))), None)
    if f1 is None:
        return []
    q1 = parse_fields(f1)[0]
    f5 = next((bytes(v) for f, w, v in q1
               if f == 5 and w == 2 and isinstance(v, (bytes, bytearray))), None)
    if f5 is None:
        return []
    out: List[Dict[str, Any]] = []
    for f, w, v in parse_fields(f5)[0]:
        if f != 7 or w != 2 or not isinstance(v, (bytes, bytearray)):
            continue
        q = parse_fields(bytes(v))[0]
        d = {k: x for k, ww, x in q if ww == 0}
        f12 = next((bytes(x) for k, ww, x in q
                    if k == 12 and ww == 2 and isinstance(x, (bytes, bytearray))), None)
        skills: List[Dict[str, Any]] = []
        equipped: Dict[int, int] = {}
        if f12 is not None:
            for k, ww, x in parse_fields(f12)[0]:
                if k != 1 or ww != 2:
                    continue
                sd = {a: c for a, b, c in parse_fields(bytes(x))[0] if b == 0}
                sid = sd.get(1)
                if sid is None:
                    continue
                slot = sd.get(5)
                skills.append({"skill_id": sid, "slot": slot, "kind": sd.get(2)})
                if slot in (1, 2, 3, 4):
                    equipped[int(slot)] = int(sid)
        out.append({
            "uid": d.get(2),
            "petbase_id": d.get(15) or d.get(42),
            "level": d.get(10),
            "equipped": [equipped.get(i) for i in (1, 2, 3, 4)],
            "skills": skills,
        })
    return out


def _parse_enter_team(blob: bytes, side: str, cap: BattleCapture) -> None:
    """解析 init_info.player_team（field5=己方，field6=对手）。"""
    fields, _ = parse_fields(blob)
    pets: List[Dict[str, Any]] = []
    for f, w, v in fields:
        if f == 2 and w == 2 and isinstance(v, (bytes, bytearray)):
            pet = _parse_enter_pet(bytes(v))
            if not pet:
                continue
            pets.append(pet)
            if side == "opponent":
                unit = _parse_opponent_unit(bytes(v))
                if unit and unit.get("pet_id") is not None:
                    cap.opponent_units[int(unit["pet_id"])] = unit
                    if unit.get("petbase_id"):
                        cap.pet_id_to_petbase[int(unit["pet_id"])] = int(unit["petbase_id"])
                        cap.pet_id_side[int(unit["pet_id"])] = "opponent"
            key = str(pet["petbase_id"])
            old = cap.individuals.get(key) or {}
            if old.get("panel") and not pet.get("panel"):
                # 对手 player_team 没有 attribute_info，不能覆盖己方已解析的面板
                for k in ("panel", "talent", "effort"):
                    pet[k] = old.get(k) or pet.get(k)
            cap.individuals[key] = pet
            if pet["panel"]:
                cap.panels[key] = dict(pet["panel"])
            team = cap.player_team if side == "player" else cap.opponent_team
            if int(pet["petbase_id"]) not in team:
                team.append(int(pet["petbase_id"]))
            if pet.get("pet_id"):
                cap.pet_id_to_petbase[int(pet["pet_id"])] = int(pet["petbase_id"])
                cap.pet_id_side[int(pet["pet_id"])] = side
        elif f == 6 and w == 2 and side == "player":
            # player_team.magic_skill_info { skill_id, last_cast_round, state, ... }
            m = {f2: x for f2, w2, x in parse_fields(bytes(v))[0] if w2 == 0}
            if m.get(1):
                cap.magic_skill = int(m[1])
    cap.events.append({"type": f"enter_team_{side}", "pets": pets,
                       "partial": side == "opponent"})


def _parse_round_start(pb: bytes, cap: BattleCapture) -> None:
    """round_start.perform_cmd（field3）→ perform_info[type=35].data_update.pet_skill。

    BattleDataUpdate:
      1=uin / 2=battler / 3=pet / 4=item / 5=role_magic / 7=pet_skill / 8=other
    BattlePetSkillUpdateInfo: 1=pet_id / 2=skills
    每个 skill: 1=skill_id(x1000) / 3=type（1=已装备，2/4/7=特性/默认技）
    """
    top, _ = parse_fields(pb)
    cmd = next((v for f, w, v in top
                if f == 3 and w == 2 and isinstance(v, (bytes, bytearray))), None)
    if cmd is None:
        return
    for f, w, v in parse_fields(bytes(cmd))[0]:
        if f != 2 or w != 2 or not isinstance(v, (bytes, bytearray)):
            continue
        info = {f2: x for f2, w2, x in parse_fields(bytes(v))[0] if w2 == 2}
        du_blob = info.get(44)
        if not isinstance(du_blob, (bytes, bytearray)):
            continue
        du = {f2: x for f2, w2, x in parse_fields(bytes(du_blob))[0]}
        ps = du.get(7)
        if not isinstance(ps, (bytes, bytearray)):
            continue
        ps_fields = parse_fields(bytes(ps))[0]
        pet_id = next((x for f2, w2, x in ps_fields if f2 == 1 and w2 == 0), None)
        if not pet_id:
            continue
        moves: List[str] = []
        for sf, sw, sv in ps_fields:
            if sf != 2 or sw != 2 or not isinstance(sv, (bytes, bytearray)):
                continue
            sk = {f2: x for f2, w2, x in parse_fields(bytes(sv))[0] if w2 == 0}
            sid = sk.get(1)
            if not sid or int(sk.get(3) or 0) != 1:
                continue
            sid = int(sid)
            if sid >= 1000 and sid % 1000 == 0:
                sid //= 1000
            moves.append(str(sid))
        if moves:
            cap.pet_skills[int(pet_id)] = moves[:4]


def decode_battle(streams: Dict[str, bytearray], key: Optional[bytes] = None,
                  stream_filter: str = "s2c") -> BattleCapture:
    """Decode a captured battle from TCP streams.

    VPN/代理会让同一逻辑流出现在 tun0 和 wlan0 两条连接里（内容近似重复），
    所以 s2c 只扫描**消息数最多的一条流**；需要对照两条流时在外部自行处理。
    """
    cap = BattleCapture()
    frames_all: List[Any] = []
    for skey, buf in streams.items():
        frames_all.extend(deframe(bytes(buf)))
    cap.keys = extract_session_keys(frames_all)
    if key is None:
        key = next(iter(cap.keys.values()), None)
    if key is None:
        return cap

    from .gcp import decrypt_streams
    # 只解密目标方向的流，选消息数最多的一条（规避 VPN 双流重复）
    candidates: Dict[str, List[tuple[int, bytes]]] = {}
    for skey, buf in streams.items():
        if not skey.startswith(stream_filter):
            continue
        msgs = decrypt_streams({skey: bytes(buf)}, key)[skey]
        candidates[skey] = msgs
    if not candidates:
        return cap
    best_key = max(candidates, key=lambda k: len(candidates[k]))
    msgs = candidates[best_key]

    for op, pb in msgs:
        name = OPCODE_NAMES.get(op)
        if name is None:
            continue
        fields, _ = parse_fields(pb)
        cap.raw_events.append({"opcode": hex(op), "name": name,
                               "fields": [[f, w, (v.hex() if isinstance(v, bytes) else v)]
                                          for f, w, v in fields]})
        if op == OP_ENTER:
            # 新一局：队伍/对手单位/技能不跨局复用（同一 pcap 可含多局）
            cap.opponent_units = {}
            cap.opponent_team = []
            cap.player_team = []
            cap.pet_skills = {}
            cap.finish_units = []
            cap.finish_rosters = []
            cap.form_changes = []
            # 顶层 field 6 = battle info：{1=battle_id, 2=cfg, 4=available_hp, 5=players, ...}
            top = {f: x for f, w, x in fields}
            if 6 in top and isinstance(top[6], (bytes, bytearray)):
                sub6, _ = parse_fields(bytes(top[6]))
                scal6 = {f: x for f, w, x in sub6 if w == 0}
                if 1 in scal6:
                    cap.battle_id = scal6[1]
                if 2 in scal6:
                    cap.battle_cfg_id = scal6[2]
                if 4 in scal6:
                    cap.available_hp = scal6[4]
                # 6.5 / 6.6 = 己方/对手 player_team：逐只精灵 + 六维面板 + 性格/血脉
                for f6, w6, v6 in sub6:
                    if f6 in (5, 6) and w6 == 2 and isinstance(v6, (bytes, bytearray)):
                        _parse_enter_team(bytes(v6), "player" if f6 == 5 else "opponent", cap)
                # 6.20 = 观战对手已登场单位（HP/速度/防御真值）
                _parse_opponent_units_620(sub6, cap)
                # 6.5 = 双方玩家/精灵清单：{1{1=uid,2=name,14=level,17=宠数,18/19=生命格}, ...}
                p5 = next((x for f, w, x in sub6 if f == 5 and w == 2), None)
                if p5 is not None:
                    s5, _ = parse_fields(bytes(p5))
                    for f, w, x in s5:
                        if f == 1 and w == 2:
                            pl = {f2: x2 for f2, w2, x2 in parse_fields(bytes(x))[0]}
                            uid = pl.get(1)
                            nm = pl.get(2)
                            name = None
                            if isinstance(nm, (bytes, bytearray)):
                                try:
                                    name = bytes(nm).decode("utf-8")
                                except UnicodeDecodeError:
                                    name = None
                            if uid and isinstance(uid, int) and uid > 10000:
                                cap.players.append({
                                    "uid": uid, "name": name,
                                    "level?": pl.get(14), "pet_count?": pl.get(17),
                                    "mp?": (pl.get(18), pl.get(19)),
                                    "partial": True,
                                })
        elif op == OP_ROUND_START:
            # 顶层 field 2 = 回合块：{1=battle_id, 2=round, ...}
            top = {f: x for f, w, x in fields}
            blk = top.get(2)
            if isinstance(blk, (bytes, bytearray)):
                sub, _ = parse_fields(bytes(blk))
                rn = next((x for f, w, x in sub if f == 2 and w == 0), None)
                if rn is not None and (not cap.rounds or cap.rounds[-1] != rn):
                    cap.rounds.append(rn)
                bid = next((x for f, w, x in sub if f == 1 and w == 0), None)
                if bid and cap.battle_id is None:
                    cap.battle_id = bid
            _parse_round_start(pb, cap)
        elif op == OP_PERFORM:
            actions: List[Dict[str, Any]] = []
            for p, wt, v in find_blocks(fields, 1):
                if wt != 2:
                    continue
                sub, _ = parse_fields(bytes(v))
                for f2, w2, v2 in sub:
                    if f2 == 2 and w2 == 2:
                        item = _decode_perform_item(parse_fields(bytes(v2))[0])
                        if item:
                            actions.append(item)
            cap.events.append({"type": "perform", "actions": actions})
            cap.events.extend(actions)  # flat timeline（伤害/状态/刷新可直接过滤）
            # 形态切换（type24 change_model）：pet_id/from/to，realvsim 回放用
            for act in actions:
                if act.get("type_enum") != 24:
                    continue
                for d in (act.get("details") or []):
                    if isinstance(d, dict) and d.get("pet_id") is not None:
                        cap.form_changes.append({
                            "pet_id": d.get("pet_id"),
                            "from": d.get("old_base_id"),
                            "to": d.get("petbase_id"),
                            "uid": d.get("uid"),
                        })
            # 对手当前 HP 实时更新（sync[].hp_result）
            for act in actions:
                for s in (act.get("sync") or []):
                    if not isinstance(s, dict):
                        continue
                    pid = s.get("pet_id")
                    hp = s.get("hp_result")
                    if pid in cap.opponent_units and hp is not None:
                        cap.opponent_units[pid]["hp"] = int(hp)
        elif op == OP_FINISH:
            petbases = []
            result = None
            for fn, wt, v in fields:
                if fn == 3 and wt == 0:
                    petbases.append(v)
                if fn == 19 and wt == 0:
                    result = v
            units = _parse_finish_units(fields)
            if units:
                cap.finish_units = units
                # 真实 finish 顶层 field3 是单个 petbase（如 3013），不是全队；
                # 1.8 才是双方每只的完整列表。
                petbases = sorted({int(u["petbase_id"]) for u in units
                                   if u.get("petbase_id")})
            rosters = _parse_finish_rosters(fields)
            if rosters:
                cap.finish_rosters = rosters
            if petbases:
                cap.seen_monster_ids = petbases
            cap.events.append({"type": "finish", "result?": result,
                               "seen_monster_ids": petbases,
                               "units": units, "partial": True})
        elif op == OP_SKILL_DECLARE:
            sid = None
            for p, wt, v in find_blocks(fields, 2):
                if wt == 2:
                    sub, _ = parse_fields(bytes(v))
                    sx = next((x for f, w, x in sub if f == 1 and w == 0), None)
                    if sx and sx > 100000:
                        sid = sx // 100  # wire carries skill_id_x100
                        break
            if sid:
                cap.events.append({"type": "skill_declare", "skill_id": sid, "partial": True})
        else:
            cap.events.append({"type": name or hex(op), "partial": True})
    return cap
