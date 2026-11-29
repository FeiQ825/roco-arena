"""数据导入脚本共用工具。

约定：
* 官方原始表在 `data/raw/current_version/<NAME>.json`，结构为
  `{"RocoDataRows": {...}}`；
* 规范化产物写 `data/game/official/<name>.json`，必须带 `source` 与 `counts`；
* 所有导入脚本只做“映射”，不猜语义；冲突写进产物 notes/conflicts。

新增导入脚本时复用这里的 `load_table` / `dump_official`，不要重复
路径拼接与 JSON 读写。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CV = ROOT / "data" / "raw" / "current_version"
OFF = ROOT / "data" / "game" / "official"


def load_table(name: str) -> dict[str, Any]:
    """读当前版本官方表（name 不带 .json），返回 RocoDataRows。"""
    path = CV / f"{name}.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    return doc.get("RocoDataRows", doc)


def dump_json(path: Path, payload: Any) -> Path:
    """通用 JSON 落盘（自动建目录）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n",
                    encoding="utf-8")
    return path


def dump_yaml(path: Path, payload: Any) -> Path:
    """通用 YAML 落盘（保留字段顺序、宽行）。"""
    import yaml
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(payload, allow_unicode=True, sort_keys=False, width=1000),
        encoding="utf-8")
    return path


def dump_official(name: str, payload: dict[str, Any]) -> Path:
    """写 official 产物（name 可带 .json）；返回路径。"""
    path = OFF / (name if name.endswith(".json") else f"{name}.json")
    dump_json(path, payload)
    try:
        shown = path.relative_to(ROOT)
    except ValueError:
        shown = path
    print(f"wrote {shown}")
    return path
