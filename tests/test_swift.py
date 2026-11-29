"""迅捷（desc_id=1005）与 order 77 授予族。

官方原文（目标.md §3.5）：换人结束本回合，**迅捷是特例**——主动换人入场时，
自动使用第一个能量满足要求且带迅捷的技能。

order 77 结构 `[系别码],[0],[0],[槽位模式],[槽位值/-N 或 条件],[阈值],[类型],[payload],[目标码],[flag]`：
- 翼轴 200234   第1位技能获得迅捷（payload 1051001）+ 传动1（21150010，未接）
- 快锤 200129   携带的能耗<3 的技能获得迅捷（thr=2 → 能耗≤2）
- 暴食 200173   龙系技能（系别码 10）获得迅捷
- 贪心算法 200171 第1位技能获得传动1 + 使用后使敌方 6 层灼烧（后两条未接）→ 族为 partial
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine.panel import panel_from_petbase
from roco_arena.engine.state import Action

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


@pytest.fixture(scope="module")
def pools() -> dict[str, list[str]]:
    idx = json.loads((ROOT / "data/raw/aoe/PetSkillIndex.json").read_text(encoding="utf-8"))
    return {str(e["pet_id"]): [str(x) for x in (e.get("move_pool_ids") or [])]
            for e in idx.get("entries", [])}


def _build(data, pools, pid, moves=None, iid=None):
    row = data.petbase[pid]
    panel = panel_from_petbase(row, level=60)
    ms = moves or [m for m in pools.get(pid, []) if m in data.moves][:4]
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


def _switch_in(data, pools, pid, moves):
    """把 pid 换上场，返回 (是否触发迅捷, 触发事件)。"""
    lead = _build(data, pools, "3001", iid="lead")
    me = _build(data, pools, pid, moves=moves, iid="me")
    foe = _build(data, pools, "3002", iid="foe")
    st = BattleState(battle_id="t77", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [lead, me], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [foe], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    n0 = len(st.events)
    eng.step(Action("switch", switch_slot=1), Action("gather"))
    evs = [e for e in st.events[n0:] if e.get("kind") == "swift_trigger"]
    me._engine_ref = eng          # noqa: SLF001 测试用：保留引擎引用（特性 buff 已挂载）
    return bool(evs), (evs[0] if evs else None), me


# ---------------- 基础：官方 1051xxx 标记 ----------------

def test_native_swift_move_fires_on_switch(data, pools):
    """翼击 7150080 自带 1051xxx → 换人入场自动使用（能量 10→7）。"""
    ok, ev, _me = _switch_in(data, pools, "3058", ["7150080", "7020360"])
    assert ok and ev["name_zh"] == "翼击"


def test_non_swift_move_does_not_fire(data, pools):
    """普通技能不触发迅捷。"""
    ok, _, _me = _switch_in(data, pools, "3058", ["7020360"])
    assert ok is False


# ---------------- order 77 授予 ----------------

def test_kuai_chui_grants_to_cheap_move(data, pools):
    """快锤 200129：能耗 0 的技能获得迅捷。"""
    ok, ev, _me = _switch_in(data, pools, "3069", ["7020630"])       # 魔法增效 cost 0
    assert ok and ev["name_zh"] == "魔法增效"


def test_kuai_chui_skips_expensive_move(data, pools):
    """快锤只给 <3 能耗：藤绞 cost 4 不获得迅捷。"""
    ok, _, _me = _switch_in(data, pools, "3069", ["7030200"])
    assert ok is False


def test_yi_zhou_grants_to_first_slot(data, pools):
    """翼轴 200234：1 号位技能获得迅捷（第2位的技能不算）。"""
    ok, ev, _me = _switch_in(data, pools, "3484", ["7020360", "7030200"])
    assert ok and ev["slot"] == 0 and ev["name_zh"] == "抓挠"


def test_baoshi_grants_to_dragon_move(data, pools):
    """暴食 200173：龙系技能获得迅捷。"""
    ok, ev, _me = _switch_in(data, pools, "3209", ["7100170"])       # 龙吟
    assert ok and ev["name_zh"] == "龙吟"


def test_baoshi_skips_non_dragon(data, pools):
    ok, _, _me = _switch_in(data, pools, "3209", ["7030200"])        # 藤绞（草）
    assert ok is False


# ---------------- 参数直读 ----------------

def test_grant_reads_official_params(data, pools):
    """族参数字段自证：快锤 (cond=1,thr=2)，翼轴 (slot_mode=1, -1)，暴食 (elem=10)。"""
    _, _, kuai = _switch_in(data, pools, "3069", ["7020630"])
    cheap = data.moves["7020630"]
    assert bo.order77_grants_swift(data, kuai, cheap, slot_no=0) is True

    _, _, yi = _switch_in(data, pools, "3484", ["7020360"])
    assert bo.order77_grants_swift(data, yi, data.moves["7030200"], slot_no=0) is True
    assert bo.order77_grants_swift(data, yi, data.moves["7030200"], slot_no=1) is False

    _, _, bao = _switch_in(data, pools, "3209", ["7100170"])
    assert bo.order77_grants_swift(data, bao, data.moves["7100170"], slot_no=0) is True
    assert bo.order77_grants_swift(data, bao, data.moves["7030200"], slot_no=0) is False
