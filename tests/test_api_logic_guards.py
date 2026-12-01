"""API / 配置层的逻辑守卫：坏输入必须报错，不能静默换一套规则继续。

每一项都对应一个曾经真实存在的行为（对临时库实测）：
- `POST /api/battles` seed 非数字 → 500（未捕获的 ValueError）
- `POST /api/battles` mode 拼错 → 201，静默按默认模式（闪耀大赛）开打
- PVP 配置 `extends` 自引用/成环 → 500（RecursionError），且毒文件已落盘
- 坏掉的 PVP 配置文件 → 从列表里无声消失
- 配置 id ".." → 被接受，生成 configs/pvp/...yaml
- 自定义 moves.json 损坏 → 下一次新建技能把其余自定义条目全部覆盖掉
"""

from __future__ import annotations

import json

import pytest
import yaml

from roco_arena import custom_store
from roco_arena.pvp import config as pvp_config


def _two_teams(client):
    ta = client.post("/api/teams/generate", json={"seed": 21, "size": 6}).json()
    tb = client.post("/api/teams/generate", json={"seed": 22, "size": 6}).json()
    return ta["team_id"], tb["team_id"]


def test_battle_seed_must_be_an_integer(client):
    ta, tb = _two_teams(client)
    r = client.post("/api/battles", json={"team_a": ta, "team_b": tb, "seed": "abc"})
    assert r.status_code == 400, r.text
    assert "seed" in r.json()["detail"]


def test_battle_unknown_mode_is_rejected(client):
    """模式决定队伍人数/生命格/回合上限；拼错不能静默回退成默认模式。"""
    ta, tb = _two_teams(client)
    r = client.post("/api/battles", json={"team_a": ta, "team_b": tb, "seed": 3,
                                          "mode": "typo-mode"})
    assert r.status_code == 400, r.text
    assert "typo-mode" in r.json()["detail"]


@pytest.mark.parametrize("mode", [None, "pvp_ranked", "ranked"])
def test_battle_default_mode_aliases_still_work(client, mode):
    ta, tb = _two_teams(client)
    body = {"team_a": ta, "team_b": tb, "seed": 3}
    if mode is not None:
        body["mode"] = mode
    r = client.post("/api/battles", json=body)
    assert r.status_code == 201, r.text
    assert r.json()["mode"] == "1001"          # 闪耀大赛


@pytest.fixture
def config_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(pvp_config, "CONFIG_DIR", tmp_path)
    return tmp_path


def test_extends_cycle_is_rejected_before_writing(config_dir):
    with pytest.raises(ValueError, match="成环"):
        pvp_config.save_config({"id": "loop", "extends": "loop", "name": "x"})
    assert not (config_dir / "loop.yaml").exists(), "成环配置不能落盘"

    pvp_config.save_config({"id": "a", "name": "A", "team": {"level": 60}})
    pvp_config.save_config({"id": "b", "extends": "a", "name": "B"})
    pvp_config.save_config({"id": "c", "extends": "b", "name": "C"})
    # c → b → a 合法；再把 a 改成 extends c 就成环（a → c → b → a）
    assert pvp_config.load_config("c").get("team.level") == 60
    with pytest.raises(ValueError, match="成环"):
        pvp_config.save_config({"id": "a", "extends": "c", "name": "A"})
    assert pvp_config.load_config("a").get("team.level") == 60, "拒绝后原文件保持不变"


def test_extends_self_reference_on_read_is_a_400_not_recursion(config_dir):
    (config_dir / "poison.yaml").write_text(
        "id: poison\nextends: poison\n", encoding="utf-8")
    with pytest.raises(ValueError, match="成环"):
        pvp_config.load_config("poison")


def test_broken_config_is_skipped_with_a_warning(config_dir):
    (config_dir / "good.yaml").write_text(yaml.safe_dump({"id": "good", "name": "G"}),
                                          encoding="utf-8")
    (config_dir / "bad.yaml").write_text("id: [unclosed", encoding="utf-8")
    with pytest.warns(UserWarning, match="bad.yaml"):
        rows = pvp_config.list_configs()
    assert [c.id for c in rows] == ["good"]


@pytest.mark.parametrize("cid", ["..", ".", "..."])
def test_dotted_only_config_id_is_rejected(config_dir, cid):
    with pytest.raises(ValueError):
        pvp_config.save_config({"id": cid, "name": "x"})
    assert list(config_dir.iterdir()) == []


def test_config_id_cannot_escape_the_config_dir(config_dir):
    with pytest.raises(ValueError):
        pvp_config.load_config("../example_custom")
    with pytest.raises(ValueError):
        pvp_config.delete_config("../x")


def test_corrupt_custom_store_is_not_overwritten(tmp_path, monkeypatch):
    monkeypatch.setenv("ROCO_ARENA_CUSTOM_DIR", str(tmp_path))
    (tmp_path / "moves.json").write_text('[{"id": "mv-a"}, {"id": "mv-b"', encoding="utf-8")
    # 读路径宽容：当空表，UI 不至于整页报错
    assert custom_store.load("moves") == []
    # 写路径严格：拒绝写入，而不是把文件覆盖成只剩新条目
    with pytest.raises(ValueError, match="损坏"):
        custom_store.append("moves", {"id": "mv-new"})
    assert '"mv-a"' in (tmp_path / "moves.json").read_text(encoding="utf-8")

    (tmp_path / "moves.json").write_text(json.dumps([{"id": "mv-a"}]), encoding="utf-8")
    custom_store.append("moves", {"id": "mv-new"})
    assert [x["id"] for x in custom_store.load("moves")] == ["mv-a", "mv-new"]
