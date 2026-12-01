"""PVP 配置系统：config0 官方基准 + 玩家可编辑配置。

设计目标（用户要求）：
* config0_official 锁死，百分百官方 PVP 口径，不能修改/删除；
* 玩家可以新建/复制自定义配置，引擎按配置运行；
* 配置分区（team/turn/damage/status/magic/features/plugins），未知键保留给插件；
* 插件通过 `plugins: [模块名]` 加载，模块可读写配置、注册扩展点。

文件目录：configs/pvp/*.yaml。`locked: true` 的配置只读。
"""

from __future__ import annotations

import copy
import importlib
import re
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from ..config import ROOT

CONFIG_DIR = ROOT / "configs" / "pvp"
DEFAULT_CONFIG_ID = "config0_official"
# 配置 id 即文件名（<id>.yaml）：首字符字母数字，其后允许 ._-
# 不允许纯点号（".."），更不允许路径分隔符。
_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")

# 代码内兜底；config0 文件是权威，缺失时仍能启动
_DEFAULTS: dict[str, Any] = {
    "schema_version": 1,
    "id": "legacy",
    "name": "兼容默认（非官方）",
    "locked": False,
    "team": {"level": None, "star": None, "growth_level": None},
    "turn": {
        "max_turns": 50,
        "switch_ends_turn": False,
        "forced_switch_selection": False,
        "can_switch": True,
        "can_escape": True,
        "can_use_item": False,
    },
    "damage": {"crit_enabled": False, "accuracy_enabled": False, "stab": 1.0},
    "status": {"typed_damage": False},
    "magic": {"allowed": [], "allow_unreleased": False},
    "features": {},
    "plugins": [],
}

_PLUGIN_REGISTRY: dict[str, Any] = {}


def register_plugin(name: str, obj: Any) -> None:
    """插件注册（模块 import 时调用；同一名字后注册覆盖）。"""
    _PLUGIN_REGISTRY[name] = obj


def plugin(name: str) -> Any:
    return _PLUGIN_REGISTRY.get(name)


@dataclass
class PVPConfig:
    id: str
    name: str
    locked: bool
    schema_version: int
    data: dict[str, Any] = field(default_factory=dict)
    path: Path | None = None
    plugins: list[str] = field(default_factory=list)

    def get(self, dotted: str, default: Any = None) -> Any:
        cur: Any = self.data
        for key in dotted.split("."):
            if not isinstance(cur, dict) or key not in cur:
                return default
            cur = cur[key]
        return cur

    def section(self, name: str) -> dict[str, Any]:
        val = self.data.get(name)
        return val if isinstance(val, dict) else {}

    def as_dict(self) -> dict[str, Any]:
        return copy.deepcopy(self.data)

    def magic_allowed(self, data, skill_id: str | int | None) -> bool:
        """配置层的玩家魔法准入；默认仍要求官方 is_release。"""
        if not skill_id:
            return False
        allowed = {str(x) for x in (self.get("magic.allowed") or [])}
        if str(skill_id) in allowed:
            return True
        if self.get("magic.allow_unreleased", False):
            return True
        from ..engine import player_magic as pm
        return pm.is_selectable(data, skill_id)


    def team_ok(self, field: str, value: int) -> bool:
        """team.level/star/growth_level：支持 int / [min,max] / {min,max}。"""
        rule = self.get(f"team.{field}")
        if rule is None:
            return True
        if isinstance(rule, int):
            return int(value) == rule
        if isinstance(rule, (list, tuple)) and len(rule) >= 2:
            return int(rule[0]) <= int(value) <= int(rule[1])
        if isinstance(rule, dict):
            lo = rule.get("min", rule.get("gte"))
            hi = rule.get("max", rule.get("lte"))
            if lo is not None and int(value) < int(lo):
                return False
            if hi is not None and int(value) > int(hi):
                return False
            return True
        return True

    def load_plugins(self) -> list[Any]:
        out = []
        for name in self.plugins:
            if name in _PLUGIN_REGISTRY:
                out.append(_PLUGIN_REGISTRY[name])
                continue
            mod = importlib.import_module(f"roco_arena.pvp.plugins.{name}")
            out.append(mod)
        return out


def _read(path: Path) -> dict[str, Any]:
    doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(doc, dict):
        raise ValueError(f"PVP 配置必须是对象: {path}")
    return doc


def _deep_merge(base: dict[str, Any], child: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for key, val in (child or {}).items():
        if isinstance(val, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], val)
        else:
            out[key] = copy.deepcopy(val)
    return out


def _set_dotted(doc: dict[str, Any], dotted: str, value: Any) -> None:
    cur = doc
    parts = [p for p in str(dotted).split(".") if p]
    for key in parts[:-1]:
        cur = cur.setdefault(key, {})
    if parts:
        cur[parts[-1]] = value


def _normalize(doc: dict[str, Any], path: Path | None = None,
               _chain: tuple[str, ...] = ()) -> PVPConfig:
    doc = copy.deepcopy(doc)
    base_id = doc.pop("extends", None)
    if base_id:
        # extends 链成环（自引用 / A→B→A）会无限递归到 RecursionError；
        # 保存时就会 400，读取时给出可定位的错误而不是 500。
        own = str(doc.get("id") or "<unnamed>")
        chain = _chain + (own,)
        if str(base_id) in chain:
            raise ValueError("PVP 配置 extends 成环: " + " -> ".join(chain + (str(base_id),)))
        base = load_config(str(base_id), _chain=chain).as_dict()
        merged = _deep_merge(base, doc)
    else:
        merged = _deep_merge(_DEFAULTS, doc)
    # 自由覆盖：overrides 支持点路径，例如 "magic.wish_uses": 5
    for dotted, value in (merged.pop("overrides", {}) or {}).items():
        _set_dotted(merged, dotted, value)
    cid = str(merged.get("id") or "").strip()
    if not cid:
        raise ValueError("PVP 配置缺少 id")
    cfg = PVPConfig(
        id=cid,
        name=str(merged.get("name") or cid),
        locked=bool(merged.get("locked")),
        schema_version=int(merged.get("schema_version") or 1),
        data=merged,
        path=path,
        plugins=[str(x) for x in (merged.get("plugins") or [])],
    )
    cfg.load_plugins()
    return cfg


def list_configs() -> list[PVPConfig]:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    out = []
    for path in sorted(CONFIG_DIR.glob("*.yaml")):
        try:
            out.append(_normalize(_read(path), path))
        except Exception as exc:      # noqa: BLE001 —— 单个坏文件不该拖垮整个列表
            # 但也不能无声消失：服务器日志里要能看到是哪个文件、为什么。
            warnings.warn(f"PVP 配置 {path.name} 解析失败，已跳过: {exc}",
                          stacklevel=2)
            continue
    return out


def load_config(config_id: str | None = None, *, _chain: tuple[str, ...] = ()) -> PVPConfig:
    want = str(config_id or DEFAULT_CONFIG_ID)
    if not _ID_RE.fullmatch(want):
        raise ValueError(f"非法 PVP 配置 id: {want}")
    path = CONFIG_DIR / f"{want}.yaml"
    if path.exists():
        return _normalize(_read(path), path, _chain=_chain)
    if want == DEFAULT_CONFIG_ID:
        return _normalize({**_DEFAULTS, "id": DEFAULT_CONFIG_ID,
                           "name": "官方 PVP 基准（内置兜底）", "locked": True})
    raise ValueError(f"未知 PVP 配置: {want}")


def save_config(doc: dict[str, Any], *, config_id: str | None = None) -> PVPConfig:
    """新建/覆盖自定义配置；locked 配置拒绝修改。"""
    data = copy.deepcopy(doc)
    cid = str(config_id or data.get("id") or "").strip()
    if not cid:
        raise ValueError("配置缺少 id")
    if not _ID_RE.fullmatch(cid):
        raise ValueError("配置 id 须以字母数字开头，只允许字母数字/._-，最长 64")
    path = CONFIG_DIR / f"{cid}.yaml"
    if path.exists():
        existing = _normalize(_read(path), path)
        if existing.locked:
            raise ValueError(f"配置 {cid} 已锁定，不能修改")
    data["id"] = cid
    data.setdefault("schema_version", 1)
    data["locked"] = False
    # 先校验再落盘：extends 成环 / 语法错误在写文件前就拒绝，否则会留下一个
    # 一读就 RecursionError 的毒配置（之后列接口 500、用它开战也 500）。
    cfg = _normalize(data, path)
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
                    encoding="utf-8")
    return cfg


def delete_config(config_id: str) -> None:
    cid = str(config_id)
    if not _ID_RE.fullmatch(cid):
        raise ValueError(f"非法 PVP 配置 id: {cid}")
    path = CONFIG_DIR / f"{cid}.yaml"
    if not path.exists():
        raise ValueError(f"未知 PVP 配置: {cid}")
    cfg = _normalize(_read(path), path)
    if cfg.locked:
        raise ValueError(f"配置 {cid} 已锁定，不能删除")
    path.unlink()
