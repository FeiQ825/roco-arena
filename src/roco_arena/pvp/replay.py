"""PVP 回放系统：多局系列文件、读取/跳转/导出。

文件格式（JSON，可跨版本扩展）：

    {
      "format": "roco-arena-replay",
      "version": 1,
      "replay_id": "r-...",
      "name": "...",
      "created_at": "...",
      "config_id": "config0_official",
      "mode": "6001",
      "seed": 1,
      "team_a": {...TeamService.get...},
      "team_b": {...},
      "battles": [
        {"index": 0, "battle_id": "...", "seed": 1,
         "config_id": "...", "winner": "...", "turns": 50,
         "state_hash": "...", "events": [...]}
      ]
    }

一个文件可包含 N 局（系列赛）。API/UI 可以按 index 跳转、导出单局。
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .. import repositories as repo
from ..config import ROOT

REPLAY_DIR = ROOT / "data" / "replays"
EXPORT_DIR = REPLAY_DIR / "exports"
FORMAT = "roco-arena-replay"
VERSION = 1


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _safe_id(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", str(value)):
        raise ValueError(f"非法回放 id: {value!r}")
    return str(value)


def _read(path: Path) -> dict[str, Any]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    if doc.get("format") != FORMAT:
        raise ValueError(f"不是 roco-arena 回放文件: {path.name}")
    return doc


def _write(path: Path, doc: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n",
                    encoding="utf-8")


class ReplayService:
    def __init__(self, conn, replay_dir: Path | None = None):
        self.conn = conn
        self.dir = Path(replay_dir or REPLAY_DIR)
        self.export_dir = self.dir / "exports"

    # ---------- 从数据库导出 ----------
    def _battle_payload(self, battle_id: str, index: int) -> dict[str, Any]:
        b = repo.battle_get(self.conn, battle_id)
        if not b:
            raise ValueError(f"未知对局: {battle_id}")
        events = []
        for row in repo.battle_events_get(self.conn, battle_id):
            events.append(row.get("payload") or {})
        result = b.get("result") or {}
        return {
            "index": index,
            "battle_id": battle_id,
            "seed": b.get("seed"),
            "config_id": result.get("config_id", "config0_official"),
            "mode": b.get("mode"),
            "winner": b.get("winner"),
            "turns": b.get("turns"),
            "state_hash": result.get("state_hash"),
            "events_count": len(events),
            "events": events,
        }

    def export_battles(self, battle_ids: list[str], *, name: str | None = None,
                       replay_id: str | None = None) -> dict[str, Any]:
        if not battle_ids:
            raise ValueError("至少需要一局 battle_id")
        first = repo.battle_get(self.conn, battle_ids[0])
        if not first:
            raise ValueError(f"未知对局: {battle_ids[0]}")
        team_a = repo.team_get(self.conn, first.get("team_a") or "")
        team_b = repo.team_get(self.conn, first.get("team_b") or "")
        result = first.get("result") or {}
        rid = _safe_id(replay_id or "r-" + uuid.uuid4().hex[:10])
        doc = {
            "format": FORMAT,
            "version": VERSION,
            "replay_id": rid,
            "name": name or f"回放 {rid}",
            "created_at": _now(),
            "config_id": result.get("config_id", "config0_official"),
            "mode": first.get("mode"),
            "seed": first.get("seed"),
            "team_a": team_a,
            "team_b": team_b,
            "battles": [self._battle_payload(bid, i)
                        for i, bid in enumerate(battle_ids)],
        }
        _write(self.dir / f"{rid}.json", doc)
        return self.summary(doc)

    def export_battle(self, battle_id: str, *, name: str | None = None) -> dict:
        return self.export_battles([battle_id], name=name)

    # ---------- 读取 ----------
    @staticmethod
    def summary(doc: dict[str, Any]) -> dict[str, Any]:
        return {
            "replay_id": doc.get("replay_id"),
            "name": doc.get("name"),
            "created_at": doc.get("created_at"),
            "config_id": doc.get("config_id"),
            "mode": doc.get("mode"),
            "seed": doc.get("seed"),
            "battle_count": len(doc.get("battles") or []),
            "teams": {
                "team_a": (doc.get("team_a") or {}).get("team_id"),
                "team_b": (doc.get("team_b") or {}).get("team_id"),
            },
        }

    def list(self) -> list[dict[str, Any]]:
        self.dir.mkdir(parents=True, exist_ok=True)
        out = []
        for path in sorted(self.dir.glob("*.json"), reverse=True):
            try:
                out.append(self.summary(_read(path)))
            except Exception:
                continue
        return out

    def load(self, replay_id: str) -> dict[str, Any]:
        rid = _safe_id(replay_id)
        for base in (self.dir, self.export_dir):
            path = base / f"{rid}.json"
            if path.exists():
                return _read(path)
        raise ValueError(f"未知回放: {replay_id}")

    def meta(self, replay_id: str) -> dict[str, Any]:
        return self.summary(self.load(replay_id))

    def battle_at(self, replay_id: str, index: int) -> dict[str, Any]:
        doc = self.load(replay_id)
        battles = doc.get("battles") or []
        if index < 0:
            index += len(battles)
        if not 0 <= index < len(battles):
            raise ValueError(f"对局序号越界: {index} / {len(battles)}")
        return battles[index]

    def export_single(self, replay_id: str, index: int) -> Path:
        """导出单局为独立回放文件（可分享/再次导入）。"""
        doc = self.load(replay_id)
        battle = self.battle_at(replay_id, index)
        single = {
            **{k: v for k, v in doc.items() if k != "battles"},
            "replay_id": _safe_id(f"{replay_id}-b{index + 1}"),
            "name": f"{doc.get('name') or replay_id} · 第 {index + 1} 局",
            "created_at": _now(),
            "battles": [{**battle, "index": 0}],
        }
        self.export_dir.mkdir(parents=True, exist_ok=True)
        path = self.export_dir / f"{single['replay_id']}.json"
        _write(path, single)
        return path

    def import_doc(self, doc: dict[str, Any], *, replay_id: str | None = None) -> dict:
        if doc.get("format") != FORMAT:
            raise ValueError("不是 roco-arena 回放格式")
        rid = _safe_id(replay_id or doc.get("replay_id") or "r-" + uuid.uuid4().hex[:10])
        doc = {**doc, "replay_id": rid}
        _write(self.dir / f"{rid}.json", doc)
        return self.summary(doc)

    # ---------- 系列赛 ----------
    def create_series(self, *, team_a: str, team_b: str, mode: str = "6001",
                      seed: int = 1, count: int = 1,
                      config_id: str = "config0_official",
                      name: str | None = None) -> dict:
        """调用 PVP 引擎连打 N 局，再打包成一个多局回放文件。"""
        if not 1 <= int(count) <= 20:
            raise ValueError("count 必须在 1..20")
        from ..services import BattleService
        svc = BattleService(self.conn)
        ids = []
        for i in range(int(count)):
            s = svc.start({"team_a": team_a, "team_b": team_b, "mode": mode,
                           "seed": int(seed) + i, "config_id": config_id})
            ids.append(s["battle_id"])
        return self.export_battles(ids, name=name or f"系列赛 {len(ids)} 局")
