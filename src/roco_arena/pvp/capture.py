"""抓包系统：读取 pcap / 已解码 module JSON，转成回放事实。

定位：
* PVP 引擎的“外部真实对局”来源，用于校准推断项（同速方向/混合克制/传动环绕等）；
* 抓包本身不直接跑引擎；需要模拟时由调用方把 `team_spec`（如果抓包包含
  队伍/面板）交给 BattleService，实现“抓包系统调用 PVP 引擎”；
* 产物可直接落到回放系统（format=roco-arena-replay），便于对比。

支持：
* `.pcap`：复用 `roco_arena.protocol.decode_battle`；
* `.json`：`data/protocol/battle_*_module.json` 的 `{summary, events}`。
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..config import ROOT

CAPTURE_DIR = ROOT / "data" / "protocol"


class CaptureService:
    def __init__(self, capture_dir: Path | None = None):
        self.dir = Path(capture_dir or CAPTURE_DIR)

    def load(self, path: str | Path) -> dict[str, Any]:
        p = Path(path)
        if not p.is_absolute() and not p.exists():
            p = self.dir / p
        if not p.exists():
            raise ValueError(f"抓包文件不存在: {p}")
        if p.suffix.lower() in (".pcap", ".cap"):
            from ..protocol import decode_battle, read_tcp_streams
            streams = read_tcp_streams(p, port=8195)
            cap = decode_battle(streams)
            return {"pcap": str(p), "summary": cap.summary(),
                    "events": cap.events}
        doc = json.loads(p.read_text(encoding="utf-8"))
        if "events" not in doc:
            raise ValueError("JSON 抓包缺少 events")
        return doc

    @staticmethod
    def facts(doc: dict[str, Any]) -> dict[str, Any]:
        events = doc.get("events") or []
        counts: dict[str, int] = {}
        damages = []
        for e in events:
            typ = str(e.get("type") or e.get("kind") or "?")
            counts[typ] = counts.get(typ, 0) + 1
            if typ == "damage":
                damages.append({k: e.get(k) for k in
                                ("source_id", "dam_type", "restraint_type",
                                 "is_critical", "is_hit", "target_id")})
        return {
            "pcap": doc.get("pcap"),
            "summary": doc.get("summary") or {},
            "event_counts": counts,
            "damage_samples": damages[:20],
        }


    def run_engine(self, conn, path: str | Path, *, team_a: str, team_b: str,
                   mode: str = "6001", config_id: str = "config0_official",
                   seed: int | None = None) -> dict:
        """抓包系统调用 PVP 引擎：用抓包 battle_id 派生可复现 seed，跑一局。

        注意：抓包文件不含完整双方队伍/面板时，队伍由调用方提供；本方法只负责
        把抓包作为“对局来源/seed/配置”接入引擎，输出可直接与抓包回放对比。
        """
        doc = self.load(path)
        summary = doc.get("summary") or {}
        if seed is None:
            raw = summary.get("battle_id") or 0
            try:
                seed = int(raw) % 1_000_000
            except (TypeError, ValueError):
                seed = 0
        from ..services import BattleService
        return BattleService(conn).start({
            "team_a": team_a, "team_b": team_b, "mode": mode,
            "seed": int(seed), "config_id": config_id,
        })

    def to_replay(self, path: str | Path, *,
                  replay_id: str | None = None) -> dict[str, Any]:
        """抓包 → 回放文件（单局；无队伍时 team_a/team_b 为空）。"""
        doc = self.load(path)
        events = doc.get("events") or []
        summary = doc.get("summary") or {}
        rid = replay_id or "cap-" + uuid.uuid4().hex[:10]
        replay = {
            "format": "roco-arena-replay",
            "version": 1,
            "replay_id": rid,
            "name": f"抓包 {Path(path).name}",
            "created_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "config_id": "capture",
            "mode": "capture",
            "seed": None,
            "team_a": None,
            "team_b": None,
            "battles": [{
                "index": 0,
                "battle_id": str(summary.get("battle_id") or rid),
                "seed": None,
                "config_id": "capture",
                "mode": "capture",
                "winner": None,
                "turns": summary.get("rounds_observed"),
                "state_hash": None,
                "events": events,
            }],
        }
        return replay
