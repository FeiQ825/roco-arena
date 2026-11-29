"""order25 ET_CHANGE_FIELD = 首领战斗规则（BATTLE_RULE_CONF），不是地表元素。

官方链（E0）：
  7990010「电系地表」→ effect 1025003 → params[0]=10024
  BATTLE_RULE_CONF[10024] = 入梦（战斗开始 6 回合后全属性 +20%）
"""

from __future__ import annotations

import pytest

from roco_arena.engine import EngineData
from roco_arena.engine.effects import EffectContext
from tests.helpers import make_pet, make_battle


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def test_order25_maps_to_official_battle_rule(data):
    assert data.battle_rule_conf["10024"]["title"].strip().startswith("<span")
    a = make_pet(data, "3006", "a", ["7990010"])
    b = make_pet(data, "3002", "b", ["7020360"])
    st, eng = make_battle(data, a, b)
    # 7990010 的 effect cast_moment=10（回合末）；这里直接验证 order25 的语义映射
    ctx = EffectContext(user=a, target=b, move=data.moves["7990010"], slot=None,
                        field=st.field, data=data, rng=eng.rng, log=st.events.append,
                        state=st, user_side="player")
    eng.effect_resolver.resolve(ctx, [{"effect_id": "1025003"}], moment=None)

    ev = [e for e in st.events if e.get("kind") == "battle_rule_changed"]
    assert len(ev) == 1
    assert ev[0]["rule_id"] == "10024"
    assert ev[0]["title"] == "入梦"
    assert "battle_rule:10024" in st.field.environments
