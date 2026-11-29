#!/usr/bin/env python3
"""Build a Real-vs-Sim initial state from a battle pcap.

Uses ``roco_arena.protocol`` to decode the capture, then joins the extracted
creature/team ids against ``data/game/official/petbase.json`` so the engine can
reconstruct the fight. Enter.init_info.player_team 逐只下发己方六维面板/性格/血脉；
对手的 HP/速度/防御在 Enter team、perform、finish 里下发，攻/特攻/特防用官方公式补。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from roco_arena.core.opponent_panel import opponent_panel
from roco_arena.protocol import decode_battle, read_tcp_streams

ROOT = Path(__file__).resolve().parents[1]
PETBASE = ROOT / "data" / "game" / "official" / "petbase.json"
_ROWS: dict | None = None


def _petbase_row(petbase_id: int) -> dict:
    global _ROWS
    if _ROWS is None:
        _ROWS = json.loads(PETBASE.read_text(encoding="utf-8"))["rows"]
    return _ROWS.get(str(petbase_id)) or {}


def petbase_info(petbase_id: int) -> dict:
    rows = json.loads(PETBASE.read_text(encoding="utf-8"))["rows"]
    row = rows.get(str(petbase_id)) or {}
    return {
        "petbase_id": petbase_id,
        "name": row.get("name"),
        "base_stats": {
            "hp": row.get("hp_max_race"),
            "atk": row.get("phy_attack_race"),
            "spatk": row.get("spe_attack_race"),
            "defense": row.get("phy_defence_race"),
            "spdef": row.get("spe_defence_race"),
            "speed": row.get("speed_race"),
        },
        "elements": row.get("skill_dam_type"),
        "ability_id": row.get("pet_feature"),
        "max_energy": row.get("max_energy"),
        "evidence": "E2 (aoe BinData PETBASE_CONF)",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pcap")
    parser.add_argument("--out", default=str(ROOT / "data" / "protocol" / "realvsim_latest.json"))
    args = parser.parse_args()

    streams = read_tcp_streams(args.pcap, port=8195)
    cap = decode_battle(streams)

    # creature_refresh 里有 uid/name/petbase/hp/level —— 已登场的精灵
    seen: dict[int, dict] = {}
    for e in cap.events:
        if e.get("type") != "creature_refresh":
            continue
        for d in e.get("details", []):
            if d.get("type") != "creature_refresh":
                continue
            uid = d.get("uid")
            if uid is None:
                continue
            seen[uid] = {
                "uid": uid,
                "name": d.get("name"),
                "petbase_id": d.get("petbase_id") or d.get("petbase_id2"),
                "level": d.get("level"),
                "hp_seen": d.get("hp"),
                "source": "creature_refresh(32块)",
            }
    # 伤害事件补充出手方/受击方 uid
    for e in cap.events:
        if e.get("type") == "damage":
            uid = e.get("target_uid")
            if uid and uid not in seen:
                seen[uid] = {"uid": uid, "source": "damage_target(37块)", "petbase_id": None}

    known_ids = sorted({v["petbase_id"] for v in seen.values() if v.get("petbase_id")})
    opponent_known = [p for p in cap.opponent_team if p in known_ids] or cap.opponent_team

    def ind_for(pb):
        return cap.individuals.get(str(pb)) or {}

    def pid_for(pb, side="player"):
        for pid, base in cap.pet_id_to_petbase.items():
            if int(base) == int(pb) and cap.pet_id_side.get(pid) == side:
                return pid
        return None

    def opponent_unit_for(pb, owner_id=None):
        pid = pid_for(pb, "opponent")
        if pid is not None and pid in cap.opponent_units:
            return cap.opponent_units[pid]
        for unit in cap.opponent_units.values():
            if int(unit.get("petbase_id") or 0) != int(pb):
                continue
            if owner_id is None or unit.get("owner_id") == owner_id:
                return unit
        return {}

    def opponent_member(pb):
        """对手：HP/速度/防御用协议真值，攻/特攻/特防用官方公式（talent=0）。"""
        ind = ind_for(pb)
        unit = opponent_unit_for(pb)
        level = unit.get("level") or ind.get("level") or 60
        nature = unit.get("nature") or ind.get("nature")
        panel, source = opponent_panel(
            _petbase_row(pb), level, nature,
            max_hp=unit.get("max_hp"), speed=unit.get("speed"),
            defense=unit.get("defense"))
        return {
            **petbase_info(pb),
            "panel": panel,
            "panel_source": source,
            "max_hp": panel["hp"],
            "hp": unit.get("hp"),
            "speed": panel["speed"],
            "defense": panel["defense"],
            "talent": None,
            "effort": "pvp_default(HP100/其他50)",
            "nature": nature,
            "blood_id": unit.get("blood_id") or ind.get("blood_id"),
            "moves": "unknown(对手技能未下发)",
            "individual": {
                "level": level, "star": 5, "growth_level": 0,
                "aptitude": "max_allowed_by_talent(E0)",
                "panel": panel,
                "panel_source": source,
                "talent": None,
                "effort": "pvp_default(HP100/其他50)",
                "nature": nature,
                "blood_id": unit.get("blood_id") or ind.get("blood_id"),
                "moves": "unknown(对手技能未下发)",
            },
        }

    opp_uid = next((u.get("uid") for u in cap.opponent_units.values()
                    if u.get("uid")), None)
    finish_opp = [u for u in cap.finish_units
                  if opp_uid is not None and u.get("player_uid") == opp_uid]
    roster_by_pb = {int(r["petbase_id"]): r for r in cap.finish_rosters
                    if r.get("petbase_id")}

    def opponent_from_finish(fu):
        """finish 1.8 的 6 只：补全 petbase / 最大HP / 剩余HP / 伤害。"""
        pb = int(fu["petbase_id"])
        unit = opponent_unit_for(pb, fu.get("owner_id"))
        nature = unit.get("nature")
        level = fu.get("level") or unit.get("level") or 60
        panel, source = opponent_panel(
            _petbase_row(pb), level, nature,
            max_hp=fu.get("hp_max"), speed=unit.get("speed"),
            defense=unit.get("defense"))
        member = opponent_member(pb)
        roster = roster_by_pb.get(pb) or {}
        moves = [str(x) for x in (roster.get("equipped") or []) if x]
        member.update({
            "panel": panel,
            "panel_source": source,
            "max_hp": panel["hp"],
            "hp": fu.get("hp_left"),
            "speed": panel["speed"],
            "defense": panel["defense"],
            "nature": nature,
            "damage": fu.get("damage"),
            "alive": fu.get("alive"),
            "owner_id": fu.get("owner_id"),
        })
        if moves:
            member["moves"] = moves
        member["individual"].update({
            "panel": panel, "panel_source": source, "level": level,
            "nature": nature,
        })
        if moves:
            member["individual"]["moves"] = moves
        return member

    state = {
        "battle_id": cap.battle_id,
        "battle_cfg_id": cap.battle_cfg_id,
        "available_hp": cap.available_hp,
        "rounds": cap.rounds,
        "players": cap.players,
        "magic_skill": cap.magic_skill,
        "teams": {
            "team_a": {
                "owner": next((p["name"] for p in cap.players), None),
                "members": ([opponent_from_finish(u) for u in finish_opp]
                            if finish_opp
                            else [opponent_member(p) for p in cap.opponent_team]),
                "note": "对手：finish 1.8 优先（6 只 petbase/最大HP/剩余HP/伤害）；"
                        "速度/防御来自 Enter 已登场单位，未登场的用公式；"
                        "攻/特攻/特防用官方公式（talent=0，不取平均）",
            },
            "team_b": {
                "members": [
                    {**petbase_info(pb),
                     "panel": ind_for(pb).get("panel"),
                     "talent": ind_for(pb).get("talent"),
                     "effort": ind_for(pb).get("effort"),
                     "nature": ind_for(pb).get("nature"),
                     "blood_id": ind_for(pb).get("blood_id"),
                     "moves": cap.pet_skills.get(pid_for(pb), []),
                     "individual": {
                        "level": ind_for(pb).get("level") or 60,
                        "star": 5, "growth_level": 0,
                        "aptitude": "max_allowed_by_talent(E0)",
                        "panel": ind_for(pb).get("panel"),
                        "talent": ind_for(pb).get("talent"),
                        "effort": ind_for(pb).get("effort"),
                        "nature": ind_for(pb).get("nature"),
                        "blood_id": ind_for(pb).get("blood_id"),
                        "moves": cap.pet_skills.get(pid_for(pb), []),
                    }} for pb in (cap.player_team or
                                  [v["petbase_id"] for v in seen.values()
                                   if v.get("petbase_id")])
                ],
                "note": "Enter.player_team 己方 6 只（panel/nature/blood 有则填）；"
                        "creature_refresh 的 uid/hp 另行进入 hp_timeline",
            },
        },
        "hp_timeline": {
            str(uid): [
                {"turn": i, "hp": d.get("hp_seen")}
                for i, e in enumerate(cap.events)
                for d in e.get("details", [])
                if d.get("type") == "creature_refresh" and d.get("uid") == uid
            ] for uid, v in seen.items()
        },
        "form_changes": cap.form_changes,
        "damage_events": [
            {"turn": cap.rounds[min(i, len(cap.rounds) - 1)] if cap.rounds else None,
             "target_uid": e.get("target_uid"), "skill_id": e.get("skill_id"),
             "value": e.get("value"), "partial": True}
            for i, e in enumerate(cap.events) if e.get("type") == "damage"
        ],
        "gaps": [
            "己方六维/性格/血脉来自 Enter.attribute_info；"
            "对手 HP/速度/防御来自 Enter team/perform/finish，攻/特攻/特防用公式（talent=0）",
            "己方 4 技能已从 round_start[35].pet_skill 解出；对手技能仍未下发",
            "finish 1.8 已解出每只 petbase/最大HP/剩余HP/伤害/玩家 uid",
            "damage 37 块只有少量样本；大部分伤害走 32 块 HP 刷新",
        ],
    }

    known_ids  # noqa
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(state, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {out}")
    print(json.dumps({
        "battle_id": state["battle_id"], "cfg": state["battle_cfg_id"],
        "rounds": len(state["rounds"]), "players": [p.get("name") for p in state["players"]],
        "opponent_team": state["teams"]["team_a"]["members"][0]["petbase_id"] if state["teams"]["team_a"]["members"] else None,
        "creatures_seen": list(seen.keys()),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
