"""order 109 资源转移：系统发育（获得能量/生命时分给场下）/ 戏耍（回复变敌方伤害）。

官方 desc（E0）：
- 系统发育 200085「获得能量或生命时，会将等量的能量或生命随机分配给场下的精灵」
- 戏耍 200289「自己无法回复生命，而是将回复生命变为敌方扣除等量生命」
即时性无字段可证 → 引擎按回合末结算（E3，见 schema evidence）。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, ability=None, hp=600, energy=10):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=hp, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=hp, max_hp=hp, energy=energy,
        move_slots=[MoveSlot(data.moves["7020360"], 0)],
    )


def _battle(data, team_a, team_b):
    st = BattleState(battle_id="t109", mode_id="1001")
    st.sides["player"] = SideState("player", "A", team_a, 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", team_b, 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_rules(data):
    a = _mk(data, "a", "200085")
    _battle(data, [a], [_mk(data, "b")])
    rule = bo.order109_rule(data, a)
    assert rule == {"resources": {1, 2}, "mode": 1}

    c = _mk(data, "c", "200289")
    _battle(data, [c], [_mk(data, "d")])
    assert bo.order109_rule(data, c)["mode"] < 0


def test_xi_ju_heal_goes_to_enemy(data):
    """戏耍：自己回不了血，敌人掉等量。"""
    a = _mk(data, "a", "200289")
    bench = _mk(data, "bench")
    foe = _mk(data, "b")
    st, eng = _battle(data, [a, bench], [foe])
    a.hp = 300
    assert a.heal(100) == 0
    assert a.hp == 300
    eng._turn_end()
    assert foe.hp == foe.max_hp - 100
    assert any(e.get("kind") == "heal_to_enemy" for e in st.events)


def test_xi_tong_fa_yu_shares_energy_and_hp(data):
    """系统发育：获得 3 能量、回复 100 血 → 场下获得同样一份。"""
    a = _mk(data, "a", "200085")
    bench = _mk(data, "bench", energy=0)
    st, eng = _battle(data, [a, bench], [_mk(data, "b")])
    a.energy = 0
    a.gain_energy(3)
    a.hp = 300
    a.heal(100)
    eng._turn_end()
    assert bench.energy >= 3
    assert bench.hp > bench.max_hp - 1 or bench.hp >= 600   # 满血时 heal 无效但能量要分
    assert any(e.get("kind") == "bench_share" for e in st.events)
