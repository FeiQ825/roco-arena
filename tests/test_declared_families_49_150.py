"""二次检查补测二：order 49/63/68/89/102/142/150 的行为断言。

锚点（E0 desc / 官方结构）：
- 49 降灵/棘刺：param[1]=1 → 给敌方印记 payload（降灵 2049002 → effect 1019011）
- 63 静态监视 buff（冰钻/心灵洞悉）；68 改为事件监听（技能 carrier 见 test_order68_skill_carriers.py）
- 89 血脉索引：模式 1 + 18 个血脉槽，blood=19（首领）→ 20010855
- 102 萌化：param[0]=1 → 给敌方萌化 payload（示弱 → 20010791/20172280）
- 142 自身 payload：超级糖果 2142001 → 20640890
- 150 吹散：选择分支（choices.yaml 7021190）——A 驱散敌方增益 / B 驱散双方 1 层印记
"""

from __future__ import annotations

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine import buff_orders as bo
from roco_arena.engine import buffs as bm
from roco_arena.engine.state import Action

FILLER = "7020360"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _mk(data, iid, moves=None, blood=None):
    return CombatantState(
        instance_id=iid, species_id="3001", name=iid, level=60, elements=[],
        blood_id=blood,
        base_stats=StatBlock(hp=600, atk=100, defense=100, spatk=100, spdef=100, speed=50),
        hp=600, max_hp=600, energy=10,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves or [FILLER])],
    )


def _apply(data, target, bid, stacks=1):
    bdef = data.buffs[bid]
    base = data.buff_bases[str(bdef["buff_base_ids"][0])]
    return bm.apply_buff(target, bdef, base, stacks=stacks)


def _battle(data, a, b):
    st = BattleState(battle_id="t2c", mode_id="1001")
    st.sides["player"] = SideState("player", "A", [a], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


# ---------------- order 49 ----------------

def test_mark_payload_on_hit(data):
    a = _mk(data, "a")
    _apply(data, a, "20490020")          # 降灵
    assert bo.order49_mark_payloads(data, a) == ["1019011"]


# ---------------- order 63 / 68 ----------------

def test_watched_payload_63(data):
    a = _mk(data, "a")
    b = _mk(data, "b")
    _apply(data, a, "20630040")          # 心灵洞悉
    assert bo.watched_payloads(data, a, b) == []      # 目标没有 watched 印记
    _apply(data, b, "20210040")          # 风起印记（在 watched 列表里）
    assert bo.watched_payloads(data, a, b) == ["20940010"]


def test_watched_payload_68_is_event_triggered(data):
    """order68 不再是静态「目标已有 buff」判定，而是技能 carrier 事件监听。"""
    a = _mk(data, "a")
    b = _mk(data, "b")
    _apply(data, a, "20680190")          # 冷冻技能 carrier（order68）
    _apply(data, b, "20580010")          # 冻结
    assert bo.watched_payloads(data, a, b) == []
    rules = bo.order68_move_rules(data, a)
    assert rules and "20580010" in rules[0]["watch"]
    assert "20680200" in rules[0]["payloads"]


# ---------------- order 89 ----------------

def test_blood_index_buff(data):
    a = _mk(data, "a", blood="19")       # 首领血脉（参数第 19 槽）
    _apply(data, a, "20890070")
    assert bo.blood_index_buffs(data, a) == ["20010855"]
    plain = _mk(data, "p", blood="2")
    _apply(data, plain, "20890070")
    assert bo.blood_index_buffs(data, plain) == []    # 槽位为 0 → 无 buff


# ---------------- order 102 ----------------

def test_moe_payload(data):
    a = _mk(data, "a")
    _apply(data, a, "21020010")          # 示弱
    assert bo.order102_moe_payloads(data, a) == ["20010791", "20172280"]


# ---------------- order 142 ----------------

def test_self_payload(data):
    a = _mk(data, "a")
    _apply(data, a, "21420010")          # 超级糖果
    assert bo.self_payloads(data, a) == ["20640890"]


# ---------------- order 150（吹散选择分支） ----------------

def test_blow_away_branch_a_dispels_positive(data):
    a = _mk(data, "a", ["7021190"])
    b = _mk(data, "b")
    st, eng = _battle(data, a, b)
    _apply(data, b, "20010010", stacks=2)             # 敌方物攻+
    eng.step(Action("move", move_slot=0, choice=0), Action("gather"))
    assert bm.get_buff(b, "20010010") is None
    assert any(e.get("kind") == "choice_effect" for e in st.events)


def test_blow_away_branch_b_dispels_one_mark_each(data):
    a = _mk(data, "a", ["7021190"])
    b = _mk(data, "b")
    st, eng = _battle(data, a, b)
    _apply(data, a, "20210040", stacks=2)
    _apply(data, b, "20210040", stacks=2)
    eng.step(Action("move", move_slot=0, choice=1), Action("gather"))
    assert bm.get_buff(a, "20210040").stacks == 1
    assert bm.get_buff(b, "20210040").stacks == 1
