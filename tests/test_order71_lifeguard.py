"""order 71 场下回合末触发：救生员 200373 / 自发电 200168（2026-12-18 热更新增）。

官方 desc（E0）：
  200373 救生员「回合结束时，若场上的己方精灵处于水系环境且生命低于50%，
          自己立即替换该精灵。」
  200168 自发电「在场下时回合结束时攻击提升10%；在场上时，回合结束时攻击降低30%。」

官方数据链（E0）：
  200373 → buff 20710040 → base 2071004（order71, trigger_type 7）
    [20390060],[4]（4 = 场上的己方精灵）
    → buff 20390060 → base 2039006（order39：[5] 水系条件）→ payload effect 1043014
    → 1043014（order43：[5000]=50% 阈值，below → buff 20480171，scope 1）
    → 20480171 → base 2048017（order48，[6] 自己立即替换）
  200168 → buff 20710020 → base 2071002（order71）[20010010, 20010020],[0]（0 = 自己）
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)

FILLER = "7020360"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, ability=None, hp=600, max_hp=600):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        ability_id=ability,
        base_stats=StatBlock(hp=max_hp, atk=100, defense=100, spatk=100,
                             spdef=100, speed=50),
        hp=hp, max_hp=max_hp, energy=10, max_energy=10,
        move_slots=[MoveSlot(data.moves[FILLER], 0)],
    )


def _battle(data, team_a, team_b=None):
    st = BattleState(battle_id="t71", mode_id="1001")
    st.sides["player"] = SideState("player", "A", team_a, 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", team_b or [_mk(data, "b")], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def _lifeguard_setup(data, active_hp=240):
    """场上己方 HP 40%（<50%），场下 3831 带 200373 救生员。"""
    active = _mk(data, "active", hp=active_hp)
    holder = _mk(data, "holder", ability="200373")
    return active, holder, _battle(data, [active, holder])


def test_lifeguard_swaps_in_water_environment(data):
    active, holder, (st, eng) = _lifeguard_setup(data)
    st.field.environments = {"水"}
    eng._turn_end()
    assert st.sides["player"].active is holder
    ev = [e for e in st.events if e.get("kind") == "order71_lifeguard_switch"]
    assert len(ev) == 1
    assert ev[0]["from"] == "active" and ev[0]["to"] == "holder"


def test_lifeguard_swaps_in_rain(data):
    active, holder, (st, eng) = _lifeguard_setup(data)
    st.field.weather = "rain"
    eng._turn_end()
    assert st.sides["player"].active is holder


def test_lifeguard_requires_hp_below_half(data):
    active, holder, (st, eng) = _lifeguard_setup(data, active_hp=306)   # 51%（不低于50%）
    st.field.environments = {"水"}
    eng._turn_end()
    assert st.sides["player"].active is active
    assert not any(e.get("kind") == "order71_lifeguard_switch" for e in st.events)


def test_lifeguard_requires_water_environment(data):
    active, holder, (st, eng) = _lifeguard_setup(data)
    st.field.environments = {"火"}
    eng._turn_end()
    assert st.sides["player"].active is active


def test_lifeguard_does_not_trigger_when_active(data):
    """救生员本人在场上（无场下持有者）→ 不替换。"""
    active = _mk(data, "active", ability="200373", hp=240)
    st, eng = _battle(data, [active])
    st.field.environments = {"水"}
    eng._turn_end()
    assert st.sides["player"].active is active
    assert not any(e.get("kind") == "order71_lifeguard_switch" for e in st.events)


def test_self_power_bench_attack_up_10pct(data):
    """自发电 200168 场下：回合末物攻/魔攻 +10%（目标码 0 = 自己）。"""
    active = _mk(data, "active")
    holder = _mk(data, "holder", ability="200168")
    st, eng = _battle(data, [active, holder])
    eng._turn_end()
    assert abs(holder.stages.get("atk", 0) - 0.1) < 1e-9
    assert abs(holder.stages.get("spatk", 0) - 0.1) < 1e-9
    # 场上队友不应该被加成
    assert abs(active.stages.get("atk", 0)) < 1e-9
