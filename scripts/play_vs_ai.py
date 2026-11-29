"""交互对战：你操控一方，AI（期望伤害策略）操控另一方。

用法：python3 scripts/play_vs_ai.py
- 精灵自选：输入名字关键词或 ID，全图鉴（1315 形态）搜索；直接回车用推荐
- 技能自选：每只精灵从官方技能池（PetSkillIndex）里自选 4 个；回车自动配招
- 特性自动生效：species_id → PETBASE.pet_feature（官方特性行）

输入约定（战斗内）：[0-3] 技能  [s1-s5] 换上场队伍序号  [g] 聚能
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine.state import Action

# 无预设队：全图鉴自由组队（815 个可用形态）

_RESOURCE = None


def _resources():
    """一次性加载搜索用资源：技能池索引 / 系别表。"""
    global _RESOURCE
    if _RESOURCE is None:
        idx = json.loads((ROOT / "data" / "raw" / "aoe" / "PetSkillIndex.json")
                         .read_text(encoding="utf-8"))
        pools = {str(e["pet_id"]): [str(x) for x in e.get("move_pool_ids") or []]
                 + [str(x) for x in e.get("move_stone_ids") or []]
                 for e in idx.get("entries", [])}
        elem = json.loads((ROOT / "data" / "game" / "official" / "pet_elements.json")
                          .read_text(encoding="utf-8"))["elements"]
        _RESOURCE = (pools, elem)
    return _RESOURCE


def usable_pets(data: EngineData) -> list[str]:
    """玩家可用形态：有官方技能池 + legal_petbase=1 + 非模板。

    legal_petbase（官方字段，E0）标出玩家可获得形态；不过滤会把野生小怪
    （种族极低，面板 HP 个位数）也放进来。
    """
    pools, _ = _resources()
    out = []
    for pid, row in data.petbase.items():
        if pid not in pools:
            continue
        nm = row.get("name") or ""
        if "模板" in nm or "测试" in nm or "BUFF" in nm:
            continue
        if pid.startswith("99") or len(pid) > 7:   # 测试/内部段
            continue
        if str(row.get("legal_petbase") or "") != "1":
            continue
        out.append(pid)
    return sorted(out)


def list_all(data: EngineData, page_size: int = 40) -> None:
    """列出全部可用形态（分页），按 ID 排序展示名字/系别。"""
    ids = usable_pets(data)
    _, elem = _resources()
    total = len(ids)
    page = 0
    while True:
        start = page * page_size
        chunk = ids[start:start + page_size]
        print(f"\n--- 全部可用形态 {total} 只（第 {page+1} 页，{start+1}-{start+len(chunk)}）---")
        for pid in chunk:
            row = data.petbase.get(pid) or {}
            els = "/".join(elem.get(pid) or []) or "无"
            print(f"  {pid:>8} {row.get('name', ''):<10} [{els}]")
        if start + page_size >= total:
            print("（已到末尾）")
            return
        cmd = input("回车=下一页  q=退出列表: ").strip().lower()
        if cmd == "q":
            return
        page += 1


def search_pets(data: EngineData, query: str) -> list[tuple[str, dict]]:
    """在「玩家可用形态」内搜索：ID 精确/前缀 或 名字子串。"""
    pools_q = query.strip()
    allowed = set(usable_pets(data))
    hits = []
    for pid, row in data.petbase.items():
        if pid not in allowed:
            continue
        if pools_q == pid or (pools_q.isdigit() and pid.startswith(pools_q)) \
                or (pools_q and pools_q in (row.get("name") or "")):
            hits.append((pid, row))
    hits.sort(key=lambda x: x[0])
    return hits[:12]


def print_move_row(n: int, mv) -> None:
    parts = [f"{mv.element or '无':<2}", (mv.category or "?")[:8]]
    pw = (mv.power_params or [0])[0]
    if pw:
        parts.append(f"威力{pw}")
    if len(mv.power_params) > 1:
        parts.append(f"威力段{mv.power_params[1]}")
    parts.append(f"能耗{mv.energy_cost}")
    if mv.damage_rule:
        parts.append(f"规则{mv.damage_rule}")
    if mv.effects:
        parts.append(f"效果x{len(mv.effects)}")
    if mv.counter_variant:
        parts.append("可应对")
    print(f"   [{n}] {mv.name_zh:<10} {'|'.join(str(p) for p in parts)}")


def choose_moves(data: EngineData, pid: str, name: str) -> list:
    """从官方技能池自选 4 个技能。"""
    pools, _ = _resources()
    pool = [x for x in pools.get(pid, []) if x in data.moves]
    if not pool:
        return [next(iter(data.moves.keys()))]   # 返回 skill_id（str），非 MoveDef
    print(f"  {name} 技能池（{len(pool)} 个，选 4 个；回车=自动配招）：")
    for i, sid in enumerate(pool):
        print_move_row(i, data.moves[sid])
    while True:
        raw = input("  选技能（逗号分隔编号，如 0,2,5,7）: ").strip()
        if not raw:
            return auto_moves(data, pool)
        try:
            picks = [pool[int(x)] for x in raw.replace("，", ",").split(",")]
        except (ValueError, IndexError):
            print("  编号无效，重选")
            continue
        if not 1 <= len(picks) <= 4:
            print("  需要选 1~4 个（不足自动补齐）")
            continue
        picks = auto_moves(data, pool, prefer=picks)
        return picks[:4]


def auto_moves(data: EngineData, pool: list[str], prefer: list[str] | None = None) -> list:
    """自动配招：优先高威力攻击技（×本系加成），补 1 个变化/守护技。"""
    picks = [p for p in (prefer or []) if p in pool]
    rest = [x for x in pool if x not in picks]
    mv = data.moves
    if len(picks) < 4:
        attacks = sorted(
            rest, key=lambda s: (mv[s].base_power()
                                 * (1.25 if mv[s].element else 1.0)),
            reverse=True)
        picks += attacks[:4 - len(picks)]
        rest = [x for x in rest if x not in picks]
    if len(picks) < 4:
        util = [x for x in rest if not mv[x].is_attack()]
        picks += (util + rest)[:4 - len(picks)]
    # 保底：至少 1 个攻击技，否则 AI 会一直聚能打不出伤害
    if not any(mv[x].is_attack() for x in picks):
        atk = sorted(pool, key=lambda s: -mv[s].base_power())[:1]
        picks = (atk + picks)[:4]
    return picks


def choose_pet(data: EngineData, nth: int, fallback: str) -> str:
    """选一只精灵：全图鉴，名字/ID 搜索；ls=列全部 r=随机 回车=随机。"""
    import random
    ids = usable_pets(data)
    while True:
        raw = input(f"精灵 {nth}/6（名字/ID｜ls=列全部｜r=随机｜回车=随机）: ").strip()
        if raw.lower() == "ls":
            list_all(data)
            continue
        if raw.lower() == "r" or not raw:
            return random.choice(ids)
        hits = search_pets(data, raw)
        if not hits:
            print("  没有匹配的精灵，换个词")
            continue
        if len(hits) == 1 or raw == hits[0][0]:
            return hits[0][0]
        _, elem = _resources()
        for i, (pid, row) in enumerate(hits):
            els = "/".join(elem.get(pid) or []) or "无"
            print(f"   [{i}] {pid}  {row.get('name')}  [{els}]")
        pick = input("  选编号: ").strip()
        if pick.isdigit() and int(pick) < len(hits):
            return hits[int(pick)][0]


def build_pet(data, pid: str, move_ids: list[str]) -> CombatantState:
    row = data.petbase[pid]
    _, elem_map = _resources()
    els = elem_map.get(pid) or []
    # 兼容 str(skill_id) 与 MoveDef 两种输入
    mv: list = []
    for x in move_ids:
        if isinstance(x, str) and x in data.moves:
            mv.append(data.moves[x])
        elif hasattr(x, "skill_id"):
            mv.append(x)
    moves = mv[:4]
    if not moves:
        moves = [next(iter(data.moves.values()))]
    # 面板公式（协议校准，engine/panel.py）：种族 + 等级 60 + 天赋/努力 0
    from roco_arena.engine.panel import panel_from_petbase
    panel = panel_from_petbase(row, level=60)
    hp = panel["hp"]
    return CombatantState(
        instance_id=f"p{pid}", species_id=pid, name=row.get("name") or pid,
        level=60, elements=els,
        base_stats=StatBlock(hp=hp, atk=panel["attack"],
                             defense=panel["defense"],
                             spatk=panel["special_attack"],
                             spdef=panel["special_defense"],
                             speed=panel["speed"]),
        hp=hp, max_hp=hp, energy=6, max_energy=int(row.get("max_energy") or 10),
        consume_role_hp=int(row.get("consume_role_hp") or 1),
        move_slots=[MoveSlot(m, i) for i, m in enumerate(moves)],
    )


def build_team(data: EngineData, ids: list[str], label: str, interactive: bool) -> list:
    """组建一方队伍：interactive 时逐只选精灵+技能；否则自动配招。"""
    team = []
    print(f"\n=== {label} 组队 ===")
    for n, pid in enumerate(ids, 1):
        row = data.petbase.get(pid) or {}
        if interactive:
            pid = choose_pet(data, n, pid)
        name = (data.petbase.get(pid) or {}).get("name") or pid
        if interactive:
            moves = choose_moves(data, pid, name)
        else:
            pools, _ = _resources()
            moves = auto_moves(data, [x for x in pools.get(pid, [])
                                      if x in data.moves])
        team.append(build_pet(data, pid, moves))
    return team


def disp(data, instance_id: str) -> str:
    """instance_id（p3005）→ 官方精灵名，日志可读。"""
    pid = instance_id[1:] if instance_id.startswith("p") else instance_id
    row = data.petbase.get(pid) or {}
    return row.get("name") or instance_id


def ai_choose(engine: BattleEngine, side: str) -> Action:
    st = engine.state
    me = st.sides[side]
    foe = st.sides[st.opponent_of(side)]
    legal = engine.legal_actions(side)
    moves = [a for a in legal if a.is_move]
    best, best_score = None, -1.0
    for a in moves:
        slot = next((s for s in me.active.move_slots if s.slot_index == a.move_slot), None)
        if slot is None:
            continue
        power = (slot.move.power_params or [0])[0]
        tm = engine.data.type_chart.multiplier(slot.move.element, foe.active.elements)
        score = power * tm
        if score > best_score and me.active.energy >= engine._energy_cost(me.active, slot.move):
            best, best_score = a, score
    if best is None:
        return next((a for a in legal if a.kind == "gather"), Action("wait"))
    return best


def show(engine: BattleEngine, side: str, data) -> None:
    st = engine.state
    me = st.sides[side]
    foe = st.sides[st.opponent_of(side)]
    a, f = me.active, foe.active
    ah = max(0, a.hp)
    fh = max(0, f.hp)
    print(f"\n┌ 你的 {a.name}  HP {ah}/{a.max_hp}  能量 {a.energy}/{a.max_energy}"
          f"  [{'/'.join(a.elements) or '无系别'}]")
    if f.hp <= 0:
        print(f"└ 敌方 {f.name}  HP 0/{f.max_hp}（力竭）")
    else:
        print(f"└ 敌方 {f.name}  HP {fh}/{f.max_hp}  能量 {f.energy}")
    print("  行动：")
    for s in a.move_slots:
        mv = s.move
        cost = engine._energy_cost(a, mv)
        cd = a.cooldowns.get(s.slot_index, 0)
        afford = "✓" if a.energy >= cost and cd <= 0 else "✗"
        print(f"    [{s.slot_index}] {mv.name_zh:<8} 威力{(mv.power_params or [0])[0]:>4} "
              f"能耗{cost} {'冷却中' if cd > 0 else ''}{afford}"
              f"  [{mv.element or '无'}|{mv.category}]")
    # 换人序号 = 队伍位次（与 legal_actions 的 switch_slot 一致）
    for i, c in enumerate(me.team):
        if c is not a and c.is_alive():
            print(f"    [s{i}] 换上 {c.name} HP {max(0, c.hp)}/{c.max_hp}")
    print("    [g] 聚能")


def pick_action(engine: BattleEngine, side: str) -> Action:
    legal = engine.legal_actions(side)
    while True:
        raw = input("  你的选择: ").strip().lower()
        if raw == "g":
            if any(a.kind == "gather" for a in legal):
                return Action("gather")
        if raw.startswith("s") and raw[1:].isdigit():
            n = int(raw[1:])
            for a in legal:
                if a.is_switch and a.switch_slot == n:
                    return a
        if raw.isdigit():
            n = int(raw)
            for a in legal:
                if a.is_move and a.move_slot == n:
                    return a
            for a in legal:
                if a.is_switch and a.switch_slot == n:
                    return a
        print("  无效输入，重选")


def main() -> int:
    data = EngineData.load()
    rng = random.Random()
    ids_all = usable_pets(data)
    print(f"=== 组队：全图鉴 {len(ids_all)} 只可用形态（无预设）===")
    print("每只都可以搜名字/ID；ls 列全部；r 或回车随机；player 全随机直接输 all")
    first = input("全随机输 all，否则回车逐只选: ").strip()
    if first.lower() == "all":
        team_u = build_team(data, [rng.choice(ids_all) for _ in range(6)],
                            "你的队伍", interactive=False)
    else:
        # 6 只都走统一入口（支持 ls 列全部 / r 随机 / 名字搜索）
        team_u = build_team(data, [rng.choice(ids_all) for _ in range(6)],
                            "你的队伍", interactive=True)

    # AI：全图鉴随机 6 只（名字去重，避免同种多形态）
    seen: set[str] = set()
    ids_ai: list[str] = []
    while len(ids_ai) < 6:
        pid = rng.choice(ids_all)
        nm = (data.petbase.get(pid) or {}).get("name") or pid
        if nm in seen:
            continue
        seen.add(nm)
        ids_ai.append(pid)
    team_a = build_team(data, ids_ai, "AI 队伍", interactive=False)

    st = BattleState(battle_id="vs-ai", mode_id="1001")
    st.sides["player"] = SideState("player", "你", team_u, 0, 4)
    st.sides["opponent"] = SideState("opponent", "AI", team_a, 0, 4)
    st.field = FieldState()
    engine = BattleEngine(st, data, seed=rng.randrange(10000))
    engine.battle_start()
    print("\n=== 战斗开始（你=player，AI=opponent）===\n")

    while not st.finished and st.turn <= engine.max_turns:
        show(engine, "player", data)
        ua = pick_action(engine, "player")
        aa = ai_choose(engine, "opponent")
        n0 = len(st.events)
        engine.step(ua, aa)
        for e in st.events[n0:]:
            k = e.get("kind")
            if k == "damage_dealt":
                print(f"  → {disp(data, e['target'])} 受 {e['amount']} 伤害"
                      f"（克制x{e['type_mult']}）")
            elif k == "heal":
                print(f"  + {disp(data, e['target'])} 回复 {e['amount']}")
            elif k == "faint":
                print(f"  ✖ 力竭：{disp(data, e['instance_id'])}")
            elif k == "star_fall_trigger":
                print(f"  ★ 星陨触发：消耗 {e['stacks_consumed']} 层")
            elif k == "star_fall_grant":
                print(f"  ★ 星陨 +{e['stacks']} 层")
            elif k == "counter_success":
                print(f"  ⚔ 应对成功 [{e['side']}]")
            elif k == "buff_applied":
                print(f"  ◆ {disp(data, e['target'])} 获得 [{e['name']}] x{e['stacks']}")
            elif k == "stat_changed":
                zh = e.get("attr_zh") or e["stat"]
                print(f"  ▲ {disp(data, e['target'])} {zh} {e['delta']:+.0%}")
            elif k == "switch_in" or k == "switch":
                print(f"  ⇄ 换人 → {e.get('instance_id') or e}")
        if st.finished:
            break

    print(f"\n=== 战斗结束：胜方={st.winner}（{st.turn} 回合）===")
    (ROOT / "data" / "vs_ai_battle_log.json").write_text(
        json.dumps({"turns": st.turn, "winner": st.winner, "events": st.events},
                   ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
