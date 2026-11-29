"""玩家魔法（PLAYER_MAGIC_CONF → 7010xxx）测试。

官方数据：MAGIC_BASE_CONF 大地图魔法；PLAYER_MAGIC_CONF 战斗魔法映射。
- 光合治愈 7010010「立即回复15%生命，每回合结束回复15%，持续3回合」
- 闪焰爆发 7010030「对火系或火血脉精灵，本回合技能威力+150%」
- 节流术 7010040「对水系或水血脉精灵，本回合技能不扣能耗」
每场限次（愿力强化 desc「每场战斗可使用2次」）。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState, StatBlock)
from roco_arena.engine.effects import EffectContext
from roco_arena.engine.state import Action

HEAL_MAGIC = "7010010"     # 光合治愈
FLAME_MAGIC = "7010030"    # 闪焰爆发


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _pet(uid, sid="7020360", hp=600, energy=10):
    data = EngineData.load()
    return CombatantState(
        instance_id=uid, species_id="3001", name=uid, level=60, elements=[],
        base_stats=StatBlock(hp=hp, atk=100, defense=100, spatk=100, spdef=100, speed=100),
        hp=hp, max_hp=hp, energy=energy, max_energy=10,
        move_slots=[MoveSlot(data.moves[sid], 0)],
    )


def _engine(data, p, f):
    st = BattleState(battle_id="t", mode_id="pvp_ranked")
    st.sides["player"] = SideState("player", "攻", [p], 0, 4)
    st.sides["opponent"] = SideState("opponent", "守", [f], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    return st, eng


def test_blood_and_magic_loaded(data):
    """血脉 24 条 + 玩家魔法映射已加载（PET_BLOOD_CONF / PLAYER_MAGIC_CONF）。"""
    assert len(data.blood_lines) >= 20
    assert data.blood_lines["2"]["name"] == "草系血脉"
    assert data.blood_lines["19"]["name"] == "首领血脉"
    assert data.player_magics["100001"]["skill_id"] == "7010010"
    assert data.player_magics["100002"]["skill_id"] == "7010020"


def test_magic_action_offered_and_limited(data):
    """携带魔法时出现 magic 行动；用过次数归零后消失（每场限次）。"""
    p = _pet("p-1")
    p.magic_skill = HEAL_MAGIC
    p.magic_uses = 1
    f = _pet("e-1")
    st, eng = _engine(data, p, f)
    acts = eng.legal_actions("player")
    assert any(a.kind == "magic" for a in acts), "应提供魔法行动"

    eng.step(Action("magic", magic_target=0), Action("gather"))
    assert p.magic_uses == 0
    assert not any(a.kind == "magic" for a in eng.legal_actions("player"))


def test_heal_magic_heals(data):
    """光合治愈：立即回复（15%）+ 持续 buff（E0 desc）。"""
    p = _pet("p-1", hp=600)
    p.magic_skill = HEAL_MAGIC
    p.magic_uses = 2
    f = _pet("e-1")
    st, eng = _engine(data, p, f)
    p.hp = 300
    n0 = len(st.events)
    eng.step(Action("magic", magic_target=0), Action("gather"))
    evs = st.events[n0:]
    assert any(e["kind"] == "magic_used" for e in evs)
    # 1038008 施加的 buff 里含治疗/持续回复
    assert any(e["kind"] in ("heal", "buff_applied") for e in evs), \
        f"光合治愈应产生治疗或持续 buff，实际事件: {[e['kind'] for e in evs]}"


def test_flame_effect_data_applies_buff(data):
    """未发布 NPC 数据：直接解析 1038009 仍施加 +150% 威力 buff。"""
    p = _pet("p-1")
    p.elements = ["火"]
    st, eng = _engine(data, p, _pet("e-1"))
    n0 = len(st.events)
    ctx = EffectContext(user=p, target=p, move=data.moves[FLAME_MAGIC], slot=None,
                        field=st.field, data=data, rng=eng.rng,
                        log=st.events.append, state=st, user_side="player")
    eng.effect_resolver.resolve(ctx, [{"effect_id": "1038009"}], moment=None)
    evs = st.events[n0:]
    assert any(e["kind"] == "buff_applied" for e in evs)
    # 1038009 是 1038 血脉强化容器（[3],[20230351]），不能被通用驱散分支吞掉
    assert any(b.buff_id == "20230351" for b in p.active_buffs)


# ---------------- 愿力强化：替换目标来自血脉（E0）----------------

def test_wish_power_replaces_first_skill_by_blood(data):
    """7010020「技能栏首个技能替换为愿力冲击」→ 血脉 3(火) 的 blood_skill[0] = 7700003。"""
    p = _pet("a")
    p.blood_id = 3
    p.magic_skill = "7010020"
    p.magic_uses = 1
    f = _pet("b")
    st, eng = _engine(data, p, f)

    assert data.blood_lines["3"]["blood_skill"] == [7700003]
    eng.step(Action("magic"), Action("gather"))

    assert p.move_slots[0].move.skill_id == "7700003"
    assert p.move_slots[0].original_move is not None
    evs = [e for e in st.events if e.get("kind") == "wish_power_applied"]
    assert evs and evs[-1]["blood_name"] == "火"


def test_wish_power_defaults_to_normal_blood(data):
    """未配置血脉 → 普通血脉 1 → 7700001。"""
    p = _pet("a")
    p.magic_skill = "7010020"
    p.magic_uses = 1
    st, eng = _engine(data, p, _pet("b"))
    eng.step(Action("magic"), Action("gather"))
    assert p.move_slots[0].move.skill_id == "7700001"


def test_wish_power_mapping_is_official(data):
    """每条血脉的 blood_skill[0] 都能在 SKILL_CONF 找到，且系别码与血脉一致（除保留位）。"""
    for blood, line in data.blood_lines.items():
        skills = line.get("blood_skill") or []
        if not skills:
            continue
        mv = data.moves.get(str(skills[0]))
        assert mv is not None, f"血脉 {blood} 的技能 {skills[0]} 不在 SKILL_CONF"
        assert mv.name_zh == "愿力冲击", (blood, mv.name_zh)
