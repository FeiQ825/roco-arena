"""契约的形状 200137（effect 1070001 / order 70）入场按咕噜球档位施加。

E2 锚点：data/protocol/battle_1128_module.json 组 6：
    skill_cast 20013700 → effect_trigger 1070001 → buff_change 20011551
默认（无咕噜球输入）档位 = 第 1 档 → 20011551。
2/3 档来自 E0 参数组位：1070001 组 0/1/3 = 20011551/20011552/20011553
（对应 1/2/3 倍五维 +5% 的 5/10/15 条 order1 base）。
"""

from __future__ import annotations

import pytest

from roco_arena.engine import EngineData
from tests.helpers import make_pet, make_battle


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _battle_with_feature(data, tier: int | None = None):
    a = make_pet(data, "3398", "a", ["7020360"], ability_id="200137")
    if tier is not None:
        a.ability_state["ball_tier"] = tier
    b = make_pet(data, "3001", "b", ["7020360"])
    return a, make_battle(data, a, b)


def test_contract_shape_default_tier_matches_protocol_sample(data):
    """默认档：入场即获 20011551（E2 协议样本组 6）。"""
    a, (st, eng) = _battle_with_feature(data)
    ids = [x.buff_id for x in a.active_buffs]
    assert "20011551" in ids
    assert "20011552" not in ids and "20011553" not in ids
    events = [e for e in st.events if e.get("kind") == "ball_tier_payload"]
    assert events and events[-1]["tier"] == 1
    assert events[-1]["payload"] == "20011551"
    assert events[-1]["effect_id"] == "1070001"


@pytest.mark.parametrize("tier,expected", [(2, "20011552"), (3, "20011553")])
def test_contract_shape_higher_tiers_use_nonzero_groups(data, tier, expected):
    """组 2/4 是 0 占位：2/3 档应取组 1/3 的 20011552/20011553，不是 0。"""
    a, (st, eng) = _battle_with_feature(data, tier=tier)
    ids = [x.buff_id for x in a.active_buffs]
    assert expected in ids
    ev = [e for e in st.events if e.get("kind") == "ball_tier_payload"][-1]
    assert ev["tier"] == tier and ev["payload"] == expected


def test_contract_shape_applies_only_expected_tier_on_reentry(data):
    """再次入场仍按同一档位施加，不叠加越档 buff。"""
    a, (st, eng) = _battle_with_feature(data, tier=2)
    eng.features.on_enter("player")
    tiers = {b.buff_id for b in a.active_buffs if str(b.buff_id).startswith("2001155")}
    assert tiers == {"20011552"}
