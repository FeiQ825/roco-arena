"""cm=24 技能载体里的 order17 预载 payload（分光 / 水波术 / 抛石）。

- 分光 7060280：20173640(tt=None) 入场展开 18 条 1023xxx（队伍存在该系 →
  挂标记 20011630..47）；20401150(order40 监视标记) 仅使用后挂。
- 水波术 7050300：20172340(tt=7) 回合末展开 20640660（7050300 威力+20）。
- 抛石 7080170：20172360(tt=7) 回合末展开 20640680（7080170 能耗-5）。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import BattleEngine, BattleState, EngineData, FieldState, SideState
from roco_arena.engine import buff_orders as bo
from roco_arena.engine import buffs as bm
from roco_arena.engine.state import Action
from tests.helpers import make_pet


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _battle(data, team_a, team_b):
    st = BattleState(battle_id="pre17", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "A", list(team_a), 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", list(team_b), 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_fenguang_prelude_marks_team_elements(data):
    a = make_pet(data, "3001", "a", ["7060280"], hp=5000, elements=["火"])
    mate = make_pet(data, "3002", "m", ["7020360"], hp=5000, elements=["水"])
    f = make_pet(data, "3005", "f", ["7020360"], hp=5000, elements=["草"])
    st, eng = _battle(data, [a, mate], [f])
    ids = {x.buff_id for x in a.active_buffs}
    assert "20173640" in ids          # 技能载体
    assert "20011632" in ids          # 火（code 4）标记
    assert "20011633" in ids          # 水（code 5）标记
    assert "20011631" not in ids      # 草（code 3）不在己方队伍


def test_water_wave_7050300_turn_end_power_20(data):
    a = make_pet(data, "3001", "a", ["7050300"], hp=5000)
    b = make_pet(data, "3002", "b", ["7020360"], hp=5000)
    st, eng = _battle(data, [a], [b])
    assert bm.get_buff(a, "20172340") is not None
    eng.step(Action("gather"), Action("gather"))
    assert bm.get_buff(a, "20640660") is not None
    assert bo.skill_power_add(data, a, data.moves["7050300"]) == 20


def test_throw_stone_7080170_turn_end_cost_minus_5(data):
    a = make_pet(data, "3001", "a", ["7080170"], hp=5000)
    b = make_pet(data, "3002", "b", ["7020360"], hp=5000)
    st, eng = _battle(data, [a], [b])
    assert bm.get_buff(a, "20172360") is not None
    eng.step(Action("gather"), Action("gather"))
    assert bm.get_buff(a, "20640680") is not None
    assert bo.skill_cost_add(data, a, data.moves["7080170"]) == -5
