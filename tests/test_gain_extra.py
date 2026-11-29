"""order 37 增益层数附加族：赋予 watched buff 时额外 +N 层。

结构 `[监视buff列表],[模式],[数值]`；只有 **模式 0 + 非空监视列表** 有 desc 直证：
- 毒尾 [20070010],0,1    「赋予中毒时会额外叠加1层中毒」
- 加个雪球 [20580010],0,2「使敌方获得冻结时，也会使其获得2层冻结」
模式 1（10000/5000/20000）、模式 3（贮藏），以及监视列表为 0（营养液泡「获得增益时+2」）
都未定，必须不施加。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine.effects import EffectContext
from roco_arena.engine.panel import panel_from_petbase

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


@pytest.fixture(scope="module")
def pools() -> dict[str, list[str]]:
    idx = json.loads((ROOT / "data/raw/aoe/PetSkillIndex.json").read_text(encoding="utf-8"))
    return {str(e["pet_id"]): [str(x) for x in e.get("move_pool_ids") or []]
            for e in idx.get("entries", [])}


def _build(data, pools, pid, iid=None):
    row = data.petbase[pid]
    panel = panel_from_petbase(row, level=60)
    ms = [m for m in pools.get(pid, []) if m in data.moves][:4] or [next(iter(data.moves))]
    return CombatantState(
        instance_id=iid or f"p{pid}", species_id=pid, name=row.get("name") or pid,
        level=60, elements=list((data.pet_elements or {}).get(pid) or []),
        ability_id=str(row.get("pet_feature") or "") or None,
        base_stats=StatBlock(hp=panel["hp"], atk=panel["attack"], defense=panel["defense"],
                             spatk=panel["special_attack"], spdef=panel["special_defense"],
                             speed=panel["speed"]),
        hp=panel["hp"], max_hp=panel["hp"], energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(ms) if m in data.moves],
    )


def _engine(data, a, b):
    st = BattleState(battle_id="t37", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=5)
    eng.battle_start()
    return eng


def test_rule_lookup_ice_holder(data, pools):
    """脆筒甜甜（加个雪球）持有 order 37 [20580010],0,2 → 额外 2 层冻结。"""
    a = _build(data, pools, "3124")
    _engine(data, a, _build(data, pools, "3001", iid="b"))
    assert bo.gain_extra_layers(data, a, "20580010") == 2


def test_extra_layers_applied_when_poisoning(data, pools):
    """附加层数真的进到目标身上：1 层 → 3 层。"""
    a = _build(data, pools, "3124")
    b = _build(data, pools, "3001", iid="b")
    eng = _engine(data, a, b)
    ctx = EffectContext(
        user=a, target=b, move=data.moves.get("7020360"), slot=None,
        field=eng.state.field, data=data, rng=eng.rng, log=eng.log,
        state=eng.state, user_side="player",
    )
    eng.effect_resolver.resolve(ctx, [{"effect_id": "20580010"}], moment=None)
    inst = next((x for x in b.active_buffs if x.buff_id == "20580010"), None)
    assert inst is not None
    assert inst.stacks == 3                      # 基础 1 + 额外 2


def test_no_extra_for_unwatched_buff(data, pools):
    """监视列表外的 buff 不加层（毒尾只增中毒，不增灼烧）。"""
    a = _build(data, pools, "3124")
    _engine(data, a, _build(data, pools, "3001", iid="b"))
    assert bo.gain_extra_layers(data, a, "20070020") == 0      # 灼烧


def test_mode1_and_empty_watch_are_not_applied(data):
    """模式 1 / 空监视列表（营养液泡）→ 不施加（语义未定，不猜）。"""
    assert bo.gain_extra_layers(data, _Stub(), "20010010") == 0


class _Stub:
    """没有 order 37 规则的施法者。"""

    instance_id = "stub"
    active_buffs: list = []
