"""端到端测试：官方 Buff 链路（SKILL_CONF → BUFF_CONF → BUFFBASE → 回合末扣血）。"""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from roco_arena.engine import BattleEngine, BattleState, CombatantState, EngineData, FieldState, MoveDef, MoveSlot, SideState, StatBlock
from roco_arena.engine import buffs as bufmod


def _mk(data, uid, name, hp_panel):
    moves = list(data.moves.values())[:1]
    return CombatantState(
        instance_id=uid, species_id=uid, name=name, level=60, elements=[],
        base_stats=StatBlock(hp=hp_panel, atk=100, defense=100, spatk=100, spdef=100, speed=100),
        hp=hp_panel, max_hp=hp_panel, energy=10, max_energy=10,
        move_slots=[MoveSlot(moves[0], 0)],
    )


def _mk_state(data, a, d):
    st = BattleState(battle_id="test", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "攻方", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "守方", [d], 0, 4)
    return st



def test_buff_poison_end_to_end():
    data = EngineData.load()
    assert "20070010" in data.buffs
    poison = data.buffs["20070010"]
    assert poison["name"] == "中毒"
    assert 2007001 in poison.get("buff_base_ids", [])
    bb = data.buff_bases.get("2007001")
    assert bb is not None
    params = bb.get("buffbase_param", [])
    # params[2] = {params: [300]} → 3%
    flat = [p.get("params", [])[0] for p in params if p.get("params")]
    assert 300 in flat, f"params 应含 300: {flat}"

    a = _mk(data, "a-1", "攻方", 400)
    d = _mk(data, "b-1", "守方", 400)
    state = _mk_state(data, a, d)
    engine = BattleEngine(state, data, seed=1)

    buff_def = data.buffs["20070010"]
    buff_base = data.buff_bases.get("2007001")
    inst = bufmod.apply_buff(d, buff_def, buff_base, stacks=1, source_uid="a-1")
    assert inst is not None and inst.name_zh == "中毒"

    hp_before = d.hp
    engine._turn_end()
    damage = hp_before - d.hp
    expected = int(400 * 0.03)
    assert damage == expected, f"expected {expected}, got {damage}"


def test_buff_burn_decay():
    data = EngineData.load()
    assert "20070020" in data.buffs

    a = _mk(data, "a-1", "攻方", 400)
    d = _mk(data, "b-1", "守方", 400)
    state = _mk_state(data, a, d)
    engine = BattleEngine(state, data, seed=1)

    inst = bufmod.apply_buff(d, data.buffs["20070020"],
                             data.buff_bases.get("2007002"), stacks=4, source_uid="a-1")
    assert inst.stacks == 4

    hp_before = d.hp
    engine._turn_end()
    dmg1 = hp_before - d.hp
    assert inst.stacks == 2  # 衰减一半

    hp_before = d.hp
    engine._turn_end()
    dmg2 = hp_before - d.hp
    assert inst.stacks == 1
    print(f"灼烧: R1 dmg={dmg1}(4层), R2 dmg={dmg2}(2层)")


def test_buff_leech_heals_source():
    data = EngineData.load()
    assert "20050010" in data.buffs
    bb = data.buff_bases.get("2005001")
    flat = [p.get("params", [])[0] for p in bb.get("buffbase_param", []) if p.get("params")]
    assert 200 in flat  # 当前版官方 2%（desc："每回合受到2%伤害，并恢复敌方等量生命值"）

    a = _mk(data, "a-1", "攻方", 400)
    a.hp = 300  # 留回血空间（满血时 heal 上限截断为 0）
    d = _mk(data, "b-1", "守方", 400)
    d.hp = 200
    state = _mk_state(data, a, d)
    engine = BattleEngine(state, data, seed=1)
    bufmod.apply_buff(d, data.buffs["20050010"],
                      data.buff_bases.get("2005001"), stacks=1, source_uid="a-1")

    hp_target_before = d.hp
    hp_source_before = a.hp
    engine._turn_end()
    dmg = hp_target_before - d.hp
    heal = a.hp - hp_source_before
    expected = int(400 * 0.02)
    assert dmg == expected, f"寄生伤害期望 {expected}, got {dmg}"
    assert heal == expected, "来源应回复等量生命"
    print(f"寄生: 目标扣 {dmg}, 来源回 {heal}")


def test_buff_stun_blocks_action():
    data = EngineData.load()
    assert "20060020" in data.buffs
    stun = data.buffs["20060020"]
    assert stun["name"] == "眩晕"
    assert stun.get("desc") == "无法行动。"

    a = _mk(data, "a-1", "攻方", 400)
    d = _mk(data, "b-1", "守方", 400)
    state = _mk_state(data, a, d)
    engine = BattleEngine(state, data, seed=1)
    bufmod.apply_buff(d, data.buffs["20060020"],
                      data.buff_bases.get("2006003"), stacks=1, source_uid="a-1")

    # 眩晕的精灵 legal_actions 只有 wait
    actions = engine.legal_actions("opponent")
    assert all(a.kind != "move" for a in actions)  # 眩晕：不能放技能
