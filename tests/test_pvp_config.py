"""PVP 配置系统与力竭强制换人选择阶段。"""

from __future__ import annotations

from pathlib import Path

import pytest

from roco_arena.engine import EngineData
from roco_arena.engine.state import Action, BattleState, FieldState, SideState
from roco_arena.engine.turn import BattleEngine
from roco_arena.pvp.config import load_config, list_configs
from tests.helpers import make_pet, make_battle


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def test_config0_is_locked_official():
    cfg = load_config("config0_official")
    assert cfg.locked
    assert cfg.get("team.level") == 60
    assert cfg.get("team.star") == 5
    assert cfg.get("turn.forced_switch_selection") is True
    assert cfg.get("damage.crit_enabled") is False
    assert cfg.get("magic.allowed") == ["7010010", "7010020", "7010070"]
    ids = {c.id for c in list_configs()}
    assert "config0_official" in ids and "example_custom" in ids


def test_config_magic_gate(data):
    official = load_config("config0_official")
    custom = load_config("example_custom")
    assert official.magic_allowed(data, "7010010")
    assert not official.magic_allowed(data, "7010060")
    assert custom.magic_allowed(data, "7010060")   # allow_unreleased: true


def test_forced_switch_selection_phase(data):
    a = make_pet(data, "3006", "a0", ["7020360"], hp=50)
    b = make_pet(data, "3004", "a1", ["7020360"], hp=100)
    foe = make_pet(data, "3002", "e", ["7020360"], hp=100)
    st = BattleState("forced", "1001")
    st.sides["player"] = SideState("player", "A", [a, b], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [foe], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1, pvp_config=load_config("config0_official"))
    eng.battle_start()
    a.hp = 0
    a.fainted = True
    eng._check_side_faints("player")
    assert st.sides["player"].forced_switch_pending is True
    acts = eng.legal_actions("player")
    assert acts and all(x.kind == "switch" for x in acts)
    turn_before = st.turn
    eng.step(Action("switch", switch_slot=1), Action("gather"))
    assert st.sides["player"].active.instance_id == "a1"
    assert st.sides["player"].forced_switch_pending is False
    assert st.turn == turn_before       # 强制换人不消耗回合
    assert any(x.kind == "move" for x in eng.legal_actions("player"))


def test_legacy_engine_keeps_auto_switch(data):
    a = make_pet(data, "3006", "a0", ["7020360"], hp=50)
    b = make_pet(data, "3004", "a1", ["7020360"], hp=100)
    foe = make_pet(data, "3002", "e", ["7020360"], hp=100)
    st = BattleState("legacy", "1001")
    st.sides["player"] = SideState("player", "A", [a, b], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [foe], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=1)
    eng.battle_start()
    a.hp = 0
    a.fainted = True
    eng._check_side_faints("player")
    assert st.sides["player"].active.instance_id == "a1"


def test_config0_cannot_be_overwritten():
    from roco_arena.pvp.config import save_config
    with pytest.raises(ValueError):
        save_config({"id": "config0_official", "name": "hack"})


def test_battle_rejects_non_config_level(db_file):
    import sqlite3
    from roco_arena.services import BattleService, TeamService, ValidationError
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    try:
        ts = TeamService(conn)
        a = ts.generate(41, 3, "A")
        b = ts.generate(42, 3, "B")
        for tid in (a["team_id"], b["team_id"]):
            conn.execute("UPDATE spirit_instances SET level=50 WHERE instance_id LIKE ?",
                         (f"{tid}-%",))
        conn.commit()
        with pytest.raises(ValidationError):
            BattleService(conn).start({"team_a": a["team_id"], "team_b": b["team_id"],
                                       "mode": "6001", "seed": 1})
        # 自定义示例配置允许 50 级
        out = BattleService(conn).start({"team_a": a["team_id"], "team_b": b["team_id"],
                                         "mode": "6001", "seed": 1,
                                         "config_id": "example_custom"})
        assert out["config_id"] == "example_custom"
    finally:
        conn.close()


def test_pvp_config_api_create_and_delete(client):
    rows = client.get("/api/pvp-configs").json()
    assert any(r["id"] == "config0_official" and r["locked"] for r in rows)
    # API 不得返回本机绝对路径（会泄露用户名/目录结构）。
    assert all(not Path(r["path"]).is_absolute() for r in rows if r.get("path"))
    cfg = client.get("/api/pvp-configs/config0_official").json()
    doc = cfg["data"]
    doc["id"] = "api_custom_test"
    doc["name"] = "API 临时配置"
    r = client.post("/api/pvp-configs", json=doc)
    assert r.status_code == 201, r.text
    try:
        assert client.get("/api/pvp-configs/api_custom_test").status_code == 200
        assert client.delete("/api/pvp-configs/api_custom_test").status_code == 204
    finally:
        try:
            client.delete("/api/pvp-configs/api_custom_test")
        except Exception:
            pass


def test_custom_config_can_enable_unreleased_magic(db_file):
    """示例配置 allow_unreleased：噩梦纠缠可建队，并自动配污染血脉。"""
    import sqlite3
    from roco_arena.services import TeamService
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    try:
        team = TeamService(conn).generate(
            71, 3, "custom", magic_skill="7010060", config_id="example_custom")
        rules = conn.execute("SELECT rules_json FROM teams WHERE team_id=?",
                             (team["team_id"],)).fetchone()[0]
        assert "7010060" in rules and "example_custom" in rules
        bloods = [str(r[0]) for r in conn.execute(
            "SELECT bloodline_id FROM spirit_instances WHERE instance_id LIKE ?",
            (f"{team['team_id']}-%",))]
        assert "23" in bloods
    finally:
        conn.close()


def test_config_extends_and_overrides():
    from roco_arena.pvp.config import load_config, save_config, delete_config
    cfg_id = "extends_test_tmp"
    try:
        save_config({
            "id": cfg_id, "name": "继承测试", "extends": "config0_official",
            "overrides": {"turn.max_turns": 77, "magic.wish_uses": 5},
        })
        c = load_config(cfg_id)
        assert c.get("turn.max_turns") == 77
        assert c.get("magic.wish_uses") == 5
        assert c.get("team.level") == 60          # 继承自 config0
        assert c.locked is False
    finally:
        try:
            delete_config(cfg_id)
        except Exception:
            pass
