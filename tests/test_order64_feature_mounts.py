"""order64 特性静态引用必须由 on_enter 即时挂载，保证 _strength_rows 可见。

覆盖全部特性行中的 order64 buff 引用（当前 22 个特性 / 40 条引用）；
若未来引入 trigger_type 或非即时挂载路径，本测试会显式暴露缺口。
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

import pytest

from roco_arena.engine import EngineData
from tests.helpers import make_battle, make_pet

ROOT = Path(__file__).resolve().parents[1]
SPECIES = "3097"
PLAIN = "7020360"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _order64_feature_refs() -> dict[str, list[str]]:
    feats = json.loads((ROOT / "data/game/official/features.json")
                       .read_text(encoding="utf-8"))["features"]
    buffs = json.loads((ROOT / "data/game/official/buffs.json")
                       .read_text(encoding="utf-8"))["buffs"]
    bases = json.loads((ROOT / "data/game/official/buff_bases.json")
                       .read_text(encoding="utf-8"))["buff_bases"]
    grouped: dict[str, list[str]] = defaultdict(list)
    for feat in feats:
        fid = str(feat.get("feature_id") or feat.get("skill_id") or "")
        for ref in feat.get("effects") or []:
            bid = str(ref.get("effect_id") or "")
            bdef = buffs.get(bid)
            if not bdef:
                continue
            if any((bases.get(str(x)) or {}).get("buffbase_order") == 64
                   for x in bdef.get("buff_base_ids") or []):
                grouped[fid].append(bid)
    return dict(grouped)


def test_all_order64_feature_refs_mounted_on_enter(data):
    grouped = _order64_feature_refs()
    assert len(grouped) >= 20                 # 防误删/表结构漂移
    for fid, bids in grouped.items():
        a = make_pet(data, SPECIES, "a", [PLAIN], hp=5000, energy=10,
                     ability_id=fid)
        b = make_pet(data, SPECIES, "b", [PLAIN], hp=5000, energy=10)
        make_battle(data, a, b)
        active = {x.buff_id for x in a.active_buffs}
        missing = [bid for bid in bids if bid not in active]
        assert not missing, f"feature {fid} order64 refs not mounted: {missing}"
