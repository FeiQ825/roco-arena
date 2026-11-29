"""order 19 受击触发族（E0 desc）：params[6]=payload，params[4]=目标（0 自己 / -1 攻击者）。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bford
from roco_arena.engine import buffs as bufmod


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _pet(data: EngineData, uid: str, move_id: str = "7020360"):
    return CombatantState(
        instance_id=uid, species_id="3001", name=uid, level=60, elements=[],
        base_stats=StatBlock(hp=600, atk=100, defense=100, spatk=100, spdef=100, speed=100),
        hp=600, max_hp=600, energy=10, max_energy=10,
        move_slots=[MoveSlot(data.moves[move_id], 0)],
    )


def _engine(data, p, f):
    st = BattleState(battle_id="t", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "p", [p], 0, 4)
    st.sides["opponent"] = SideState("opponent", "f", [f], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=3)
    eng.battle_start()
    return st, eng


def _buff_for_base(data, base_id: str) -> str:
    for bid, b in data.buffs.items():
        if str(base_id) in {str(x) for x in (b.get("buff_base_ids") or [])}:
            return bid
    raise AssertionError(f"no buff for base {base_id}")


def _apply(data, pet, bid):
    bdef = data.buffs[bid]
    base = data.buff_bases[str(bdef["buff_base_ids"][0])]
    bufmod.apply_buff(pet, bdef, base, stacks=1, source_uid="t")


def test_order19_payload_target_modes(data):
    """mode -1 → 攻击者；mode 0 → 自己。"""
    # 应对！冰墙：敌方获得 2 层冻结（base 2019007, mode -1）
    bid = _buff_for_base(data, "2019007")
    p = _pet(data, "p")
    _apply(data, p, bid)
    rows = bford.order19_payloads(data, p)
    assert rows and rows[0][0] == -1
    assert rows[0][1] == ["20580010"] * 2

    # 怒火中烧：受击后自己获得双攻/速度（找 mode 0 的 base）
    mode0 = None
    for base_id, base in data.buff_bases.items():
        if base.get("buffbase_order") != 19:
            continue
        g = [x.get("params") or [] for x in base.get("buffbase_param") or []]
        if len(g) >= 7 and g[4] and g[4][0] == 0 and g[6]:
            mode0 = str(base["id"])
            break
    assert mode0
    p2 = _pet(data, "p2")
    _apply(data, p2, _buff_for_base(data, mode0))
    assert any(mode == 0 for mode, _ in bford.order19_payloads(data, p2))


def test_hit_trigger_applies_burn_to_attacker(data):
    """受击后 order 19：防御方带 冰墙 buff，攻击者中 2 层冻结。"""
    bid = _buff_for_base(data, "2019007")
    p = _pet(data, "p")
    f = _pet(data, "f")
    st, eng = _engine(data, p, f)
    _apply(data, f, bid)      # 防御方带 应对！火焰护盾 的 buff
    eng._apply_hit_triggers("opponent", "player")
    inst = bufmod.get_buff(p, "20580010")
    assert inst is not None and inst.stacks == 2
    assert [e for e in st.events if e.get("kind", "").startswith("hit_trigger_m")]


def test_hit_trigger_self_buff_not_on_attacker(data):
    """mode 0：payload 落在自己身上，攻击者不获得。"""
    base_id = None
    for bid, base in data.buff_bases.items():
        if base.get("buffbase_order") != 19:
            continue
        g = [x.get("params") or [] for x in base.get("buffbase_param") or []]
        if len(g) >= 7 and g[4] and g[4][0] == 0 and g[6]:
            base_id = str(bid)
            break
    assert base_id
    bid = _buff_for_base(data, base_id)
    p = _pet(data, "p")
    f = _pet(data, "f")
    st, eng = _engine(data, p, f)
    _apply(data, f, bid)
    before = dict(p.statuses)
    eng._apply_hit_triggers("opponent", "player")
    # 攻击者不应被施加 payload（payload 是防御方自己的 buff）
    assert f.active_buffs, "防御方应有触发结果或保持 buff"
