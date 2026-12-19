"""PVP 设计补全回归：随机技能、23/24 血脉、order98、伤害上限、同速方向。"""

from __future__ import annotations

import random
import sqlite3

import pytest

from roco_arena.engine import EngineData
from roco_arena.engine.damage import DamageContext, DamageModel
from roco_arena.engine.state import Action
from roco_arena.services import TeamService, ValidationError
from tests.helpers import make_battle, make_pet


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _conn(db_file):
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    return conn


def _species_by_pb(data, pb: str) -> str:
    for sid, row in data.species_petbase_map.items():
        if str(row.get("petbase_id") or "") == str(pb):
            return str(sid)
    raise AssertionError(f"no species mapping for petbase {pb}")


def test_random_modes_assign_official_random_skill_roster(db_file, data):
    conn = _conn(db_file)
    svc = TeamService(conn, data)
    random_pool = {str(x) for x in data.pvp_random_skills}
    for mid, size in (("2001", 6), ("9001", 3)):
        first = svc.generate(seed=77, size=size, mode=mid)
        second = svc.generate(seed=77, size=size, mode=mid)
        for m1, m2 in zip(first["members"], second["members"]):
            moves = [str(x) for x in m1["moves"]]
            assert len(moves) == 4 and len(set(moves)) == 4
            assert set(moves) <= random_pool
            assert moves == list(m2["moves"]), "同 seed 随机技能应可复现"
    assert len(data.pvp_random_skill_pools) == 61
    assert set(data.pvp_random_skill_library) == {"15", "16", "22", "25"}


def test_special_bloodlines_23_24_skill_assembly(db_file, data):
    conn = _conn(db_file)
    svc = TeamService(conn, data)
    random_pool = {str(x) for x in data.pvp_random_skills}
    seen = set()
    for seed in range(1, 12):
        team = svc.generate(seed=seed, size=3, mode="10001")
        for m in team["members"]:
            blood = int(m.get("bloodline_id") or 0)
            seen.add(blood)
            pb = str((data.species_petbase_map.get(str(m["species_id"])) or {})
                     .get("petbase_id") or "")
            moves = [str(x) for x in m["moves"]]
            assert len(moves) == 4 and len(set(moves)) == 4
            if blood == 23:
                assert set(moves) <= random_pool
            else:
                assert blood == 24
                own = {str(x) for x in
                       (data.pet_skill_pools or {}).get(pb, [])}
                outside = [x for x in moves if x not in own]
                assert len(outside) == 1, (pb, moves, outside)
                assert outside[0] in random_pool
    assert seen == {23, 24}, seen

    # 手动建队同口径：23 必须 4 个随机池技能；24 最多 1 个池外随机技能。
    pb = "3001"
    sid = _species_by_pb(data, pb)
    own = [str(x) for x in data.pet_skill_pools[pb]]
    own_nonrandom = [x for x in own if x not in random_pool]
    outside_random = [x for x in sorted(random_pool) if x not in set(own)]
    assert len(own_nonrandom) >= 1 and len(outside_random) >= 2

    ok23 = svc.create({"name": "23-ok", "members": [{
        "species_id": sid, "bloodline_id": 23,
        "moves": outside_random[:4],
    }]})
    assert len(ok23["members"][0]["moves"]) == 4
    bad23_moves = own_nonrandom[:1]
    for _sid in own:
        if _sid not in bad23_moves:
            bad23_moves.append(_sid)
        if len(bad23_moves) == 4:
            break
    with pytest.raises(ValidationError, match="污染血脉"):
        svc.create({"name": "23-bad", "members": [{
            "species_id": sid, "bloodline_id": 23,
            "moves": bad23_moves,
        }]})

    ok24_moves = own[:3] + [outside_random[0]]
    ok24 = svc.create({"name": "24-ok", "members": [{
        "species_id": sid, "bloodline_id": 24,
        "moves": ok24_moves,
    }]})
    assert len(ok24["members"][0]["moves"]) == 4
    with pytest.raises(ValidationError, match="最多携带 1 个"):
        svc.create({"name": "24-bad", "members": [{
            "species_id": sid, "bloodline_id": 24,
            "moves": own[:2] + outside_random[:2],
        }]})


def _dmg(data, eng, st, attacker, defender):
    ctx = DamageContext(
        attacker=attacker, defender=defender,
        move=attacker.move_slots[0].move,
        slot=attacker.move_slots[0], field=st.field,
        data=data, rng=eng.rng, enemy_team=[attacker], first_strike=True)
    return eng.damage_model.compute(ctx).damage


def test_order98_complete_polarization_resists_carried_element(data):
    a = make_pet(data, "5001", "a", ["7020360"], ability_id="280010", hp=5000)
    b = make_pet(data, "3001", "b", ["7020360"], hp=5000)
    st, eng = make_battle(data, a, b)
    eng.step(Action("move", move_slot=0), Action("move", move_slot=0))
    ids = {x.buff_id for x in a.active_buffs}
    assert "20980010" in ids  # 普通系标记（携带普通系技能）

    with_buff = _dmg(data, eng, st, b, a)
    a0 = make_pet(data, "5001", "a0", ["7020360"], ability_id="280010", hp=5000)
    b0 = make_pet(data, "3001", "b0", ["7020360"], hp=5000)
    st0, eng0 = make_battle(data, a0, b0)
    baseline = _dmg(data, eng0, st0, b0, a0)
    assert baseline > 0 and abs(with_buff / baseline - 0.5) < 0.03

    # 非携带系别（火）不受普通系 order98 标记影响
    bf = make_pet(data, "3001", "bf", ["7040180"], hp=5000)
    bf0 = make_pet(data, "3001", "bf0", ["7040180"], hp=5000)
    dmg_fire_buff = _dmg(data, eng, st, bf, a)
    dmg_fire_base = _dmg(data, eng0, st0, bf0, a0)
    assert dmg_fire_base > 0 and abs(dmg_fire_buff / dmg_fire_base - 1.0) < 0.03


def test_damage_percent_limit_caps_offensive_multiplier(data):
    model = DamageModel(data, {})
    raw, boosted = 100.0, 2500.0
    # 未限制口径：1000% 上限
    assert model._apply_damage_percent_limit(raw, boosted) == 1000.0
    old = data.global_config.get("damage_percent_limit")
    data.global_config["damage_percent_limit"] = {"num": 100}
    try:
        assert model._apply_damage_percent_limit(raw, boosted) == 100.0
        assert model._apply_damage_percent_limit(raw, 80.0) == 80.0
    finally:
        if old is None:
            data.global_config.pop("damage_percent_limit", None)
        else:
            data.global_config["damage_percent_limit"] = old


def test_tie_weights_fixed_to_player_and_deterministic(data):
    p = make_pet(data, "3001", "p", ["7020360"], hp=5000)
    o = make_pet(data, "3001", "o", ["7020360"], hp=5000)
    st, eng = make_battle(data, p, o, seed=123)
    assert eng.tie_weights == [3, 2]
    assert eng._tie_weights_for_sides("player", "opponent") == (3, 2)
    assert eng._tie_weights_for_sides("opponent", "player") == (2, 3)
    first_a = eng._tie_break_first("player", "opponent")
    first_b = eng._tie_break_first("opponent", "player")
    assert first_a in ("player", "opponent")
    assert first_b in ("player", "opponent")
    assert st is not None


def test_both_switch_event_records_design_tiebreak(data):
    p1 = make_pet(data, "3001", "p1", ["7020360"], hp=5000)
    p2 = make_pet(data, "3001", "p2", ["7020360"], hp=5000)
    o1 = make_pet(data, "3001", "o1", ["7020360"], hp=5000)
    o2 = make_pet(data, "3001", "o2", ["7020360"], hp=5000)
    from roco_arena.engine import BattleState, BattleEngine, FieldState, SideState
    st = BattleState(battle_id="t-switch", mode_id="1001", seed=7)
    st.sides["player"] = SideState("player", "A", [p1, p2], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [o1, o2], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=7)
    eng.battle_start()
    eng.step(Action("switch", switch_slot=1), Action("switch", switch_slot=1))
    ev = next(e for e in st.events if e.get("kind") == "switch_both")
    assert "player=3/opponent=2" in str(ev.get("design") or "")


def test_effect_1093001_triggers_star_fall_mark(data):
    """7190521 引力偏转的 order19 payload（1093001）应触发目标星陨标记而非 unresolved。"""
    from roco_arena.engine import buffs as bm
    from roco_arena.engine.effects import EffectContext, EffectResolver
    from roco_arena.engine.state import FieldState

    u = make_pet(data, "3001", "u", ["7020360"], hp=5000)
    t = make_pet(data, "3001", "t", ["7020360"], hp=5000)
    bdef = data.buffs["20940010"]
    base = data.buff_bases[str(bdef["buff_base_ids"][0])]
    bm.apply_buff(t, bdef, base, stacks=3)
    logs = []
    ctx = EffectContext(
        user=u, target=t, move=data.moves["7020360"], slot=u.move_slots[0],
        field=FieldState(), data=data, rng=None, log=logs.append, state=None)
    EffectResolver().resolve(ctx, [{"effect_id": "1093001"}], moment=None)
    assert bm.get_buff(t, "20940010") is None
    assert any(e.get("kind") == "star_fall_trigger"
               and e.get("stacks_consumed") == 3 for e in logs)
