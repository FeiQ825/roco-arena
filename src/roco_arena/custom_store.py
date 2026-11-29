"""Persist user-added moves/species outside the generated DB.

``data/roco.db`` is rebuilt by ``build-db``; anything created through the web UI
is also appended here, so a rebuild can re-import it. Teams stay in the DB only
for now (they are session data, not game data).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .config import ROOT


def _dir() -> Path:
    return Path(os.environ.get("ROCO_ARENA_CUSTOM_DIR", str(ROOT / "data" / "custom")))


def _path(kind: str) -> Path:
    if kind not in {"moves", "species"}:
        raise ValueError(f"unknown custom kind: {kind}")
    return _dir() / f"{kind}.json"


def load(kind: str) -> list[dict[str, Any]]:
    p = _path(kind)
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def append(kind: str, item: dict[str, Any]) -> None:
    """Insert or replace by id, then atomically write the file."""
    p = _path(kind)
    p.parent.mkdir(parents=True, exist_ok=True)
    items = {x.get("id"): x for x in load(kind) if x.get("id")}
    items[item["id"]] = item
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(list(items.values()), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(p)
