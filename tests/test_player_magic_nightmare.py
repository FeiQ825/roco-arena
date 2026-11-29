"""玩家魔法：官方选择池、目标限制与噩梦纠缠（order56 随机技能）。

官方链（E0）：
  BAG_ITEM_CONF.type=7 → PLAYER_MAGIC_CONF → SKILL_CONF 7010xxx
  噩梦纠缠 7010060 → effect 1038018 → buff 20560120（order56）
                                     + buff 20010700（全属性+10%）
  2056012 [2],[7],[4],[1]：同系别同类型随机技能替换 4 个槽位。
  目标：污染血脉（Enum.PetBloodType.PBT_NIGHTMARE=23）。
"""

from __future__ import annotations

import sqlite3

import pytest

from roco_arena.agents.base import Action as AgentAction
from roco_arena.agents.base import AgentDecision
from roco_arena.agents.bridge import observation_from_state, to_engine_action
from roco_arena.engine import EngineData
from roco_arena.engine import player_magic as pm
from roco_arena.engine.effects import EffectContext
from roco_arena.engine.state import Action
from tests.helpers import make_battle, make_pet

NIGHTMARE = "7010060"
HEAL = "7010010"
THROTTLE = "7010040"


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


# ---------------- 官方选择池 ----------------

def test_player_magic_options_are_official(data):
    opts = pm.selectable_options(data)
    ids = {o["skill_id"] for o in opts}
    assert len(opts) == 3
    assert ids == {"7010010", "7010020", "7010070"}
    # 官方 BAG_ITEM_CONF 未发布/剧情魔法不进玩家池
    for sid in ("7010030", "7010040", "7010050", "7010060", "7010075", "7010076"):
        assert sid not in ids
        assert not (pm.option_for(data, sid) or {}).get("selectable")
    row = pm.option_for(data, NIGHTMARE)
    assert row["name_zh"] == "噩梦纠缠"
    assert row["target_rule"] == {"bloodlines": [23]}
    assert pm.requirement_text(data, NIGHTMARE) == "污染血脉"


def test_team_generate_only_accepts_released_magic(db_file):
    from roco_arena.services import TeamService
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    try:
        svc = TeamService(conn)
        team = svc.generate(20261129, 3, "magic", magic_skill="7010070")
        rules = conn.execute("SELECT rules_json FROM teams WHERE team_id=?",
                             (team["team_id"],)).fetchone()[0]
        assert "7010070" in rules
        bloods = [r[0] for r in conn.execute(
            "SELECT bloodline_id FROM spirit_instances WHERE instance_id LIKE ?",
            (f"{team['team_id']}-%",))]
        assert "19" in {str(x) for x in bloods}, "自动队选了进化之力时应带首领血脉目标"
        # 未发布/剧情魔法不在玩家池，建队必须拒绝
        for bad in (NIGHTMARE, "7010030", "7010040", "7010075", "7010076", "7010013"):
            with pytest.raises(Exception):
                svc.generate(20261129, 3, "bad", magic_skill=bad)
    finally:
        conn.close()


def test_api_lists_magic_options(client):
    rows = client.get("/api/player-magics").json()
    assert len(rows) == 3
    ids = {r["skill_id"] for r in rows}
    assert ids == {"7010010", "7010020", "7010070"}
    assert NIGHTMARE not in ids


def test_api_team_generate_passes_magic(client):
    r = client.post("/api/teams/generate",
                    json={"seed": 1, "size": 3, "magic_skill": "7010070"})
    assert r.status_code == 201
    detail = client.get(f"/api/teams/{r.json()['team_id']}").json()
    assert "7010070" in (detail.get("rules_json") or "")


def test_battle_start_rejects_old_invalid_magic(db_file):
    """旧队伍/手改 rules_json 也不能绕过玩家魔法池与目标校验。"""
    import json
    from roco_arena.services import BattleService, TeamService, ValidationError
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    try:
        ts = TeamService(conn)
        a = ts.generate(11, 3, "A")
        b = ts.generate(12, 3, "B")
        svc = BattleService(conn)
        for bad in (NIGHTMARE, "7010030", "7010040"):
            conn.execute("UPDATE teams SET rules_json=? WHERE team_id=?",
                         (json.dumps({"magic_skill": bad}), a["team_id"]))
            conn.commit()
            with pytest.raises(ValidationError):
                svc.start({"team_a": a["team_id"], "team_b": b["team_id"],
                           "mode": "6001", "seed": 1})
        # 进化之力：队伍里没有首领血脉 + 可进化形态 → 拒绝
        conn.execute("UPDATE teams SET rules_json=? WHERE team_id=?",
                     (json.dumps({"magic_skill": "7010070"}), a["team_id"]))
        conn.commit()
        with pytest.raises(ValidationError):
            svc.start({"team_a": a["team_id"], "team_b": b["team_id"],
                       "mode": "6001", "seed": 1})
    finally:
        conn.close()


# ---------------- 未发布魔法：玩家不能用，但数据效果仍在 ----------------

def _nightmare_battle(data, blood_id=23):
    a = make_pet(data, "3006", "a", ["7040150", "7040160", "7040190", "7040200"],
                 elements=["火"])
    a.blood_id = blood_id
    b = make_pet(data, "3002", "b", ["7020360"], elements=["水"])
    st, eng = make_battle(data, a, b)
    st.sides["player"].magic_skill = NIGHTMARE
    st.sides["player"].magic_uses = 1
    return st, eng, a, b


def test_nightmare_cannot_be_used_by_player(data):
    """噩梦纠缠未发布：即使旧队伍/脚本塞进 magic_skill，也不能施放。"""
    st, eng, a, _ = _nightmare_battle(data, blood_id=23)
    assert not [x for x in eng.legal_actions("player") if x.kind == "magic"]
    eng.step(Action("magic", magic_target=0), Action("gather"))
    assert st.sides["player"].magic_uses == 1
    assert any(e.get("kind") == "magic_not_selectable" for e in st.events)


def test_nightmare_effect_data_still_randomizes(data):
    """NPC/黑巫团数据：直接解析 1038018 仍执行 order56 + 全属性+10%。"""
    st, eng, a, _ = _nightmare_battle(data, blood_id=23)
    before = [(s.move.skill_id, s.move.element, s.move.category)
              for s in a.move_slots]
    ctx = EffectContext(user=a, target=a, move=data.moves[NIGHTMARE], slot=None,
                        field=st.field, data=data, rng=eng.rng,
                        log=st.events.append, state=st, user_side="player")
    eng.effect_resolver.resolve(ctx, [{"effect_id": "1038018"}], moment=None)
    after = [(s.move.skill_id, s.move.element, s.move.category)
             for s in a.move_slots]
    assert len(after) == 4
    for (old_id, old_el, old_cat), (new_id, new_el, new_cat) in zip(before, after):
        assert new_el == old_el and new_cat == old_cat
        assert new_id != old_id
    assert {b.buff_id for b in a.active_buffs} >= {"20560120", "20010700"}
    for stat in ("atk", "spatk", "defense", "spdef", "speed"):
        assert a.stages[stat] == pytest.approx(0.10)
    assert any(e.get("kind") == "skills_randomized" for e in st.events)


def test_evolution_requires_evolvable_target(data):
    """进化之力：首领血脉 + 1041001 可进化形态才提供 magic 行动。"""
    good = make_pet(data, "3006", "g", ["7040150"], elements=["火"])
    good.blood_id = 19
    st, eng = make_battle(data, good, make_pet(data, "3002", "e", ["7020360"],
                                               elements=["水"]))
    st.sides["player"].magic_skill = "7010070"
    st.sides["player"].magic_uses = 1
    assert any(x.kind == "magic" or x.magic_target is not None
               for x in eng.legal_actions("player"))

    bad = make_pet(data, "3013", "b", ["7040150"], elements=["火"])
    bad.blood_id = 19
    st2, eng2 = make_battle(data, bad, make_pet(data, "3002", "e2", ["7020360"],
                                                elements=["水"]))
    st2.sides["player"].magic_skill = "7010070"
    st2.sides["player"].magic_uses = 1
    assert not [x for x in eng2.legal_actions("player")
                if x.kind == "magic" or x.magic_target is not None]


# ---------------- 光合治愈 / 节流术 ----------------

def test_heal_magic_immediate_and_one_hot(data):
    p = make_pet(data, "3006", "p", ["7020360"], elements=["火"])
    p.hp = 100
    st, eng = make_battle(data, p, make_pet(data, "3002", "e", ["7020360"],
                                            elements=["水"]))
    st.sides["player"].magic_skill = HEAL
    st.sides["player"].magic_uses = 1
    eng.step(Action("magic", magic_target=0), Action("gather"))
    heals = [e for e in st.events if e.get("kind") == "heal"
             and e.get("effect_id") == "1005015"]
    # 施放时立即 15% + 回合末 HoT 15%；旧实现 triggers+DSL 双结算会变成 3 次
    assert len(heals) == 2
    assert p.hp == 100 + 2 * int(p.max_hp * 0.15)


def test_throttle_effect_data_sets_cost_zero(data):
    """NPC/未发布数据：直接解析 1038010 后 order32 mode2 把能耗设为 0。"""
    w = make_pet(data, "3002", "w", ["7040150"], elements=["水"])
    st, eng = make_battle(data, w, make_pet(data, "3006", "e", ["7020360"],
                                            elements=["火"]))
    before = eng._energy_cost(w, data.moves["7040150"])
    ctx = EffectContext(user=w, target=w, move=data.moves[THROTTLE], slot=None,
                        field=st.field, data=data, rng=eng.rng,
                        log=st.events.append, state=st, user_side="player")
    eng.effect_resolver.resolve(ctx, [{"effect_id": "1038010"}], moment=None)
    assert any(b.buff_id == "20320320" for b in w.active_buffs)
    assert before > 0
    assert eng._energy_cost(w, data.moves["7040150"]) == 0


# ---------------- 魔法 + 技能同回合（官方抓包 perform） ----------------

def test_magic_and_move_same_turn(data):
    a = make_pet(data, "3006", "a", ["7040150"], elements=["火"])
    b = make_pet(data, "3002", "b", ["7020360"], elements=["水"])
    st, eng = make_battle(data, a, b)
    st.sides["player"].magic_skill = HEAL
    st.sides["player"].magic_uses = 1
    acts = eng.legal_actions("player")
    combo = [x for x in acts if x.kind == "move" and x.magic_target == 0]
    assert combo, "应提供「光合治愈 + 技能」组合动作"
    eng.step(combo[0], Action("gather"))
    kinds = [e.get("kind") for e in st.events]
    assert "magic_used" in kinds and "move_used" in kinds
    assert any(buff.buff_id == "20173890" for buff in a.active_buffs)


def test_wish_power_uses_and_cooldown(data):
    """愿力强化：每场 2 次、冷却 3 回合（desc + PLAYER_MAGIC_CONF.round）。"""
    assert pm.uses_of(data, "7010020") == 2
    assert pm.cooldown_of(data, "7010020") == 3
    p = make_pet(data, "3006", "p", ["7020360"], elements=["火"])
    st, eng = make_battle(data, p, make_pet(data, "3002", "e", ["7020360"],
                                            elements=["水"]))
    side = st.sides["player"]
    side.magic_skill = "7010020"
    side.magic_uses = pm.uses_of(data, "7010020")
    side.magic_cooldown = 0
    eng.step(Action("magic", magic_target=0), Action("gather"))
    assert side.magic_uses == 1
    assert side.magic_cooldown == 2          # 3 回合冷却，本回合末先 -1
    assert not [x for x in eng.legal_actions("player")
                if x.kind == "magic" or x.magic_target is not None]
    for _ in range(3):
        eng.step(Action("gather"), Action("gather"))
    assert side.magic_cooldown == 0
    assert [x for x in eng.legal_actions("player")
            if x.kind == "magic" or x.magic_target is not None]


# ---------------- 进化之力：必须作用于被选中的我方 ----------------

def test_evolution_magic_targets_selected_ally(data):
    a = make_pet(data, "3006", "a", ["7040150"], elements=["火"])
    a.blood_id = 19
    b = make_pet(data, "3002", "b", ["7020360"], elements=["水"])
    st, eng = make_battle(data, a, b)
    st.sides["player"].magic_skill = "7010070"
    st.sides["player"].magic_uses = 1
    eng.step(Action("magic", magic_target=0), Action("gather"))
    assert a.species_id == "5002", "进化之力应进化我方目标（3006→首领形态）"
    assert b.species_id == "3002", "不应进化对手"


# ---------------- Agent bridge ----------------

def test_agent_bridge_keeps_magic_target(data):
    from roco_arena.engine.state import BattleState, FieldState, SideState
    a = make_pet(data, "3006", "a", ["7020360"], elements=["火"])
    b = make_pet(data, "3002", "b", ["7020360"], elements=["水"])
    st = BattleState("t", "1001")
    st.sides["player"] = SideState("player", "A", [a, b], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [b], 0, 4)
    st.field = FieldState()
    legal = [Action("magic", magic_target=1), Action("magic", magic_target=0)]
    obs = observation_from_state(st, "player", legal)
    assert [x.magic_target for x in obs.legal_actions] == [1, 0]
    chosen = to_engine_action(
        AgentDecision(action=AgentAction("magic", magic_target=1)), legal)
    assert chosen.magic_target == 1
