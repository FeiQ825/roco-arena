from __future__ import annotations

import pytest

from roco_arena.engine import (
    BattleEngine, BattleState, CombatantState, DamageContext, EngineData,
    FieldState, MoveDef, MoveSlot, SideState, StatBlock,
)

IDS = {
    "zhua": "7020360",      # 抓挠：普通 物攻 35 耗能0 先手0
    "xianfa": "7020970",    # 先发制人：先手+1
    "houfa": "7021020",     # 后发制人：先手-1
    "sugar": "7160150",     # 砂糖弹球：rule 35 体重差档位
    "pojin": None,          # 迫近攻击按名字取
    "qishi": None,          # 骑士裁决按名字取（rule 41）
}


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def stats(hp=200, atk=100, defense=100, spatk=100, spdef=100, speed=100) -> StatBlock:
    return StatBlock(hp=hp, atk=atk, defense=defense, spatk=spatk,
                     spdef=spdef, speed=speed)


def make_combatant(data: EngineData, instance_id: str, name: str, elements: list[str],
                   move_ids: list[str], st: StatBlock | None = None,
                   weight: float | None = None, energy: int = 10) -> CombatantState:
    st = st or stats()
    slots = [MoveSlot(data.moves[mid], i) for i, mid in enumerate(move_ids)]
    c = CombatantState(
        instance_id=instance_id, species_id=instance_id, name=name, level=60,
        elements=elements, base_stats=st, weight_kg=weight,
        hp=st.hp, max_hp=st.hp, energy=energy, max_energy=10,
        move_slots=slots,
    )
    return c


def make_state(data: EngineData, player_moves: list[str], opp_moves: list[str],
               player_elements=("普通",), opp_elements=("普通",),
               player_speed=100, opp_speed=100) -> BattleState:
    p = make_combatant(data, "p1", "玩家宠", list(player_elements), player_moves,
                       stats(speed=player_speed))
    p2 = make_combatant(data, "p2", "玩家备", list(player_elements), player_moves,
                        stats(speed=player_speed))
    o = make_combatant(data, "o1", "对手宠", list(opp_elements), opp_moves,
                       stats(speed=opp_speed))
    o2 = make_combatant(data, "o2", "对手备", list(opp_elements), opp_moves,
                        stats(speed=opp_speed))
    st = BattleState(battle_id="test", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "玩家", [p, p2], 0, 4)
    st.sides["opponent"] = SideState("opponent", "对手", [o, o2], 0, 4)
    return st


def move_action(side_actions):
    for a in side_actions:
        if a.kind == "move":
            return a
    return side_actions[0]


def gather_action(side_actions):
    for a in side_actions:
        if a.kind == "gather":
            return a
    return side_actions[0]


def switch_action(side_actions, slot):
    for a in side_actions:
        if a.kind == "switch" and a.switch_slot == slot:
            return a
    raise AssertionError("no switch action")


def run_until_finished(engine, player_pick, opp_pick, max_steps=200):
    steps = 0
    while not engine.state.finished and steps < max_steps:
        pa = player_pick(engine, "player")
        oa = opp_pick(engine, "opponent")
        engine.step(pa, oa)
        steps += 1
    assert engine.state.finished
    return steps


# ---------------- 确定性 / 基线 ----------------
def test_determinism_same_seed_same_hash(data):
    def battle(seed):
        st = make_state(data, [IDS["zhua"]], [IDS["zhua"]])
        eng = BattleEngine(st, data, seed=seed)
        run_until_finished(
            eng,
            lambda e, s: move_action(e.legal_actions(s)),
            lambda e, s: move_action(e.legal_actions(s)),
        )
        return eng.state.winner, eng.state.turn, eng.state.state_hash()

    assert battle(7) == battle(7)


def test_basic_pvp_damage_and_mp(data):
    st = make_state(data, [IDS["zhua"]], [IDS["zhua"]])
    eng = BattleEngine(st, data, seed=1)
    before_hp = st.sides["opponent"].active.hp
    eng.step(move_action(eng.legal_actions("player")), gather_action(eng.legal_actions("opponent")))
    assert st.sides["opponent"].active.hp < before_hp
    ev = [e for e in st.events if e["kind"] == "damage_dealt"]
    assert ev and ev[0]["amount"] >= 1


# ---------------- 先手 / 应对 ----------------
def test_priority_beats_speed(data):
    # 玩家速度低但用先手+1，应先出手
    st = make_state(data, [IDS["xianfa"]], [IDS["zhua"]], player_speed=50, opp_speed=200)
    eng = BattleEngine(st, data, seed=2)
    order = []
    orig = eng.log

    def spy(event):
        if event.get("kind") == "move_used":
            order.append(event["side"])
        orig(event)

    eng.log = spy
    eng.step(move_action(eng.legal_actions("player")), move_action(eng.legal_actions("opponent")))
    assert order[0] == "player"


def test_negative_priority_loses_speed(data):
    st = make_state(data, [IDS["houfa"]], [IDS["zhua"]], player_speed=300, opp_speed=50)
    eng = BattleEngine(st, data, seed=3)
    order = []
    orig = eng.log

    def spy(event):
        if event.get("kind") == "move_used":
            order.append(event["side"])
        orig(event)

    eng.log = spy
    eng.step(move_action(eng.legal_actions("player")), move_action(eng.legal_actions("opponent")))
    assert order[0] == "opponent"


# ---------------- 换人不结束回合（E2 实测） ----------------
def test_switch_does_not_end_turn(data):
    st = make_state(data, [IDS["zhua"]], [IDS["zhua"]])
    eng = BattleEngine(st, data, seed=4)
    new_hp = st.sides["player"].team[1].hp
    eng.step(switch_action(eng.legal_actions("player"), 1),
             move_action(eng.legal_actions("opponent")))
    assert st.sides["player"].active.instance_id == "p2"
    kinds = [e["kind"] for e in st.events]
    assert "switch_out" in kinds and "switch_in" in kinds
    moves = [e for e in st.events if e["kind"] == "move_used"]
    assert any(e.get("side") == "opponent" for e in moves)   # 对手出手
    assert not any(e.get("side") == "player" for e in moves)  # 未带技能的换人不行动
    assert st.sides["player"].active.hp < new_hp              # 打在新精灵身上


# ---------------- 能量 ----------------
def test_gather_energy_active_choice(data):
    st = make_state(data, [IDS["houfa"]], [IDS["zhua"]])
    eng = BattleEngine(st, data, seed=5)
    player = st.sides["player"].active
    player.energy = 0

    legal = eng.legal_actions("player")
    kinds = {a.kind for a in legal}
    # 能量不足的技能不该出现在合法动作里
    move_ids = {a.move_slot for a in legal if a.kind == "move"}
    for slot in player.move_slots:
        if slot.move.energy_cost > player.energy:
            assert slot.slot_index not in move_ids, f"energy_cost={slot.move.energy_cost} > energy={player.energy}"
    # 聚能和换人始终可选
    assert "gather" in kinds
    assert "switch" in kinds

    # 玩家选择聚能 → +5
    eng.step(gather_action(legal), gather_action(eng.legal_actions("opponent")))
    assert player.energy == 5

    # 聚能后能量 5 ≥ 后发制人 3 → 技能可选了
    legal2 = eng.legal_actions("player")
    move_slots = {a.move_slot for a in legal2 if a.kind == "move"}
    assert 0 in move_slots  # 后发制人在槽 0


# ---------------- 生命格 / 胜负 ----------------
def test_mp_loss_and_win(data):
    big = MoveDef(
        skill_id="test_big", name_zh="测试重击", element="普通", category="physical",
        power_params=[5000], energy_cost=0, priority=0, accuracy_bp=10000,
        target_code=1, damage_rule=None, effects=[],
    )
    data.moves["test_big"] = big
    data.moves_by_name["测试重击"] = big
    st = make_state(data, ["test_big"], [IDS["zhua"]])
    eng = BattleEngine(st, data, seed=6)

    winner = None
    for _ in range(20):
        pa = move_action(eng.legal_actions("player"))
        oa = move_action(eng.legal_actions("opponent")) if not st.sides["opponent"].all_fainted() else None
        if oa is None:
            break
        winner = eng.step(pa, oa)
        if winner:
            break
    assert winner == "player"
    # 队伍只有 2 只：全灭判负先于魔力归零（available_hp 还剩 2）
    assert st.sides["opponent"].available_hp == 2
    faints = [e for e in st.events if e["kind"] == "faint" and e["side"] == "opponent"]
    mp = [e for e in st.events if e["kind"] == "mp_lost" and e["side"] == "opponent"]
    assert len(faints) == 2 and len(mp) == 2


# ---------------- 特殊公式 ----------------
def test_damage_rule_weight_tiers(data):
    sugar = data.moves[IDS["sugar"]]
    a = make_combatant(data, "a", "A", ["萌"], [IDS["sugar"]], weight=60.0)
    d = make_combatant(data, "d", "D", ["普通"], [IDS["zhua"]], weight=10.0)
    slot = a.move_slots[0]
    ctx = DamageContext(attacker=a, defender=d, move=sugar, slot=slot,
                        field=FieldState(), data=data, rng=None)
    from roco_arena.engine.damage import DamageModel
    dm = DamageModel(data, {"damage": {}})
    out = dm.compute(ctx)
    assert out.power == 80.0  # 体重差 50 → 30–60 档 → 80


def test_damage_rule_energy_total_cost(data):
    qishi = data.moves_by_name.get("骑士裁决")
    assert qishi is not None and qishi.damage_rule == 41
    d = make_combatant(data, "d", "D", ["普通"], ["7020360"])
    d.move_slots[0].move = data.moves["7020360"]  # 耗能 0
    extra = MoveDef(
        skill_id="t1", name_zh="耗能2", element="普通", category="physical",
        power_params=[10], energy_cost=2, priority=0, accuracy_bp=10000,
        target_code=1, damage_rule=None, effects=[],
    )
    d.move_slots.append(MoveSlot(extra, 1))
    a = make_combatant(data, "a", "A", ["普通"], [qishi.skill_id])
    slot = a.move_slots[0]
    ctx = DamageContext(attacker=a, defender=d, move=qishi, slot=slot,
                        field=FieldState(), data=data, rng=None)
    from roco_arena.engine.damage import DamageModel
    out = DamageModel(data, {"damage": {}}).compute(ctx)
    assert out.power == 30.0  # 敌方总能耗 (0+2) × 15


def test_damage_rule_per_use_growth(data):
    pojin = data.moves_by_name.get("迫近攻击")
    assert pojin is not None and pojin.damage_rule == 13
    a = make_combatant(data, "a", "A", ["普通"], [pojin.skill_id])
    slot = a.move_slots[0]
    slot.use_count = 2
    d = make_combatant(data, "d", "D", ["普通"], [IDS["zhua"]])
    ctx = DamageContext(attacker=a, defender=d, move=pojin, slot=slot,
                        field=FieldState(), data=data, rng=None)
    from roco_arena.engine.damage import DamageModel
    out = DamageModel(data, {"damage": {}}).compute(ctx)
    assert out.power == 180.0  # 90 + 45×2


# ---------------- 状态 / 天气 ----------------
def test_status_ticks_poison_burn_charge_freeze(data):
    from roco_arena.engine.turn import BattleEngine as BE
    st = make_state(data, [IDS["zhua"]], [IDS["zhua"]])
    eng = BattleEngine(st, data, seed=8)
    p = st.sides["player"].active
    p.max_hp = 100
    p.hp = 100
    p.apply_status("poison", 2)   # 3%×2 = 6
    p.apply_status("burn", 4)     # 2%×4 = 8，之后层数减半→2
    p.apply_status("charge", 2)   # 官方 20011586：2 层→25%，消耗 2 层
    eng._turn_end()
    assert p.hp == 100 - 6 - 8 - 25
    assert p.statuses["burn"] == 2
    assert p.statuses["charge"] == 0


def test_freeze_lethal_threshold(data):
    st = make_state(data, [IDS["zhua"]], [IDS["zhua"]])
    eng = BattleEngine(st, data, seed=9)
    p = st.sides["player"].active
    p.max_hp = 100
    p.hp = 4
    p.apply_status("freeze", 1)   # 5% = 5，4 < 5 → 力竭
    eng._turn_end()
    assert p.fainted


def test_weather_rain_and_sandstorm(data):
    # 雨天：水系威力 ×1.75
    water = MoveDef(
        skill_id="t_water", name_zh="测试水", element="水", category="magic",
        power_params=[100], energy_cost=2, priority=0, accuracy_bp=10000,
        target_code=1, damage_rule=None, effects=[],
    )
    ground = MoveDef(
        skill_id="t_ground", name_zh="测试地", element="地", category="physical",
        power_params=[100], energy_cost=5, priority=0, accuracy_bp=10000,
        target_code=1, damage_rule=None, effects=[],
    )
    data.moves["t_water"] = water
    data.moves["t_ground"] = ground
    a = make_combatant(data, "a", "A", ["水"], ["t_water"])
    d = make_combatant(data, "d", "D", ["火"], [IDS["zhua"]])
    field = FieldState(weather="rain", weather_turns=8)
    from roco_arena.engine.damage import DamageModel
    dm = DamageModel(data, {"damage": {}})
    dm.rules["_runtime_weather"] = "rain"
    ctx = DamageContext(attacker=a, defender=d, move=water, slot=a.move_slots[0],
                        field=field, data=data, rng=None)
    rainy = dm.compute(ctx)
    dm.rules["_runtime_weather"] = None
    dry = dm.compute(ctx)
    assert abs(rainy.weather_mult - 1.75) < 1e-9
    assert rainy.damage == int(dry.damage * 1.75)

    # 沙暴：地系能耗减半
    ground = MoveDef(
        skill_id="t_ground", name_zh="测试地", element="地", category="physical",
        power_params=[100], energy_cost=5, priority=0, accuracy_bp=10000,
        target_code=1, damage_rule=None, effects=[],
    )
    st = make_state(data, ["t_ground"], [IDS["zhua"]])
    eng = BattleEngine(st, data, seed=10)
    st.field.weather = "sandstorm"
    st.field.weather_turns = 8
    cost = eng._energy_cost(st.sides["player"].active, ground)
    assert cost == 2  # floor(5/2)


def test_weather_end_turn_applies_status(data):
    st = make_state(data, [IDS["zhua"]], [IDS["zhua"]])
    eng = BattleEngine(st, data, seed=11)
    st.field.weather = "snowstorm"
    st.field.weather_turns = 8
    eng._weather_end_turn()
    p = st.sides["player"].active
    o = st.sides["opponent"].active
    assert p.statuses.get("freeze") == 2
    assert o.statuses.get("freeze") == 2
