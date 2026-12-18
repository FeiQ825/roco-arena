"""order 17 目标码=2（敌方）+ order 39 霞光梦境 + order 42 每 N 层转化。

2026-12 修复的玩家可达特性（E0 desc 锚定）：
- 200189 吸积盘「回合结束时，敌方获得2层星陨印记」→ base 2017083
  [20940010, 20940010],[10000],[2]（第 3 组 2 = 敌方；重复 id = 层数）
- 200158 毒蘑菇「回合结束时，偷取敌方场上所有精灵1能量」→ 1018001，目标敌方
- 200187 蚀刻「回合结束时，敌方每2层中毒转化为1层中毒印记」→ 1042005
  [20070010, 20070010],[20070011]（源列表重复 2 次 = 每 2 层）
- 200339 幸福铃音「天气为霞光梦境时，回合结束时敌方获得3层寄生」→ 2039003
  order39 条件码 16（霞光梦境）→ 2017385 [20050010×3],[10000],[2]
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buffs as bm

FILLER = "7020360"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, ability=None, energy=10, hp=600):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=hp, atk=100, defense=100, spatk=100,
                             spdef=100, speed=50),
        hp=hp, max_hp=hp, energy=energy, max_energy=10,
        move_slots=[MoveSlot(data.moves[FILLER], 0)],
    )


def _battle(data, a, b):
    st = BattleState(battle_id="te", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def _buffs(pet):
    return {b.buff_id: b.stacks for b in pet.active_buffs}


def test_star_fall_mark_goes_to_enemy_two_layers(data):
    """吸积盘 200189：敌方获得 2 层星陨印记，自己不获得。"""
    a = _mk(data, "a", "200189")
    b = _mk(data, "b")
    st, eng = _battle(data, a, b)
    eng._turn_end()
    assert _buffs(b).get("20940010") == 2
    assert "20940010" not in _buffs(a)


def test_same_mark_stacks_instead_of_self_replace(data):
    """同一个印记再次施加 → 叠层（星陨印记 2 层），不同印记仍新替旧。"""
    a = _mk(data, "a")
    b = _mk(data, "b")
    st, eng = _battle(data, a, b)
    mark = data.buffs["20210040"]          # 风起印记（positive）
    base = data.buff_bases[str(mark["buff_base_ids"][0])]
    bm.apply_buff(b, mark, base, stacks=1)
    bm.apply_buff(b, mark, base, stacks=1)
    assert _buffs(b).get("20210040") == 2


def test_mushroom_steals_enemy_energy(data):
    """毒蘑菇 200158：回合结束偷敌方 1 能量。"""
    a = _mk(data, "a", "200158", energy=10)
    b = _mk(data, "b", energy=10)
    st, eng = _battle(data, a, b)
    eng._turn_end()
    assert b.energy == 9 and a.energy == 10


def test_etch_converts_every_two_poison_to_one_mark(data):
    """蚀刻 200187：敌方 3 层中毒 → 消耗 2 层，留 1 层中毒 + 1 层中毒印记。"""
    a = _mk(data, "a", "200187")
    b = _mk(data, "b")
    st, eng = _battle(data, a, b)
    bm.apply_buff(b, data.buffs["20070010"], data.buff_bases["2007001"], stacks=3)
    eng._turn_end()
    got = _buffs(b)
    assert got.get("20070010") == 1
    assert got.get("20070011") == 1
    assert "20070011" not in _buffs(a)


def test_aurora_dream_grants_enemy_three_parasite(data):
    """幸福铃音 200339：霞光梦境天气 → 回合末敌方 3 层寄生。"""
    a = _mk(data, "a", "200339")
    b = _mk(data, "b")
    st, eng = _battle(data, a, b)
    st.field.weather = "aurora_dream"
    eng._apply_weather_buffs()
    eng._turn_end()
    assert _buffs(b).get("20050010") == 3
    assert "20050010" not in _buffs(a)


def test_happiness_bell_not_triggered_by_rain(data):
    """幸福铃音只认霞光梦境，雨天不触发。"""
    a = _mk(data, "a", "200339")
    b = _mk(data, "b")
    st, eng = _battle(data, a, b)
    st.field.weather = "rain"
    eng._apply_weather_buffs()
    eng._turn_end()
    assert "20050010" not in _buffs(b)
    assert "20173850" not in _buffs(a)


def test_self_power_active_penalty_30pct(data):
    """自发电 200168 在场上：回合末物攻/魔攻 -30%。"""
    a = _mk(data, "a", "200168")
    b = _mk(data, "b")
    st, eng = _battle(data, a, b)
    eng._turn_end()
    assert abs(a.stages.get("atk", 0) + 0.3) < 1e-9
    assert abs(a.stages.get("spatk", 0) + 0.3) < 1e-9
