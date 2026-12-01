"""隐私占位符门禁：仓库内协议样例只能出现约定的匿名值。

仓库里的 `data/protocol/` 是真实对局解析产物。README/CONTRIBUTING/NOTICE 都声明
已匿名化（UID 用 `100000001` 一类占位符，昵称用 `玩家A/玩家B`）。这道门禁把声明
变成可执行的检查：将来谁误把真实抓包丢进来，测试会直接失败。

真实 UID/玩家 ID 是 9-10 位数字；占位符固定为 `1000000xx` / `9000000xx` 段。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / "data" / "protocol"

# 结构化字段：caster_uin / role_uin / uid / target_uid / player_id / role_id / openid…
ID_KEY = re.compile(r"(^|_)(uin|uid)$|openid|open_id|player_id|role_id", re.I)
PLACEHOLDER_ID = re.compile(r"(1000000\d{2}|9000000\d{2})")
# 文本样例的 name 行（不含 name_src）
NAME_LINE = re.compile(r'^\s*name\s*:\s*"([^"]*)"', re.M)
ALLOWED_NICKNAMES = {"玩家A", "玩家B", "水灵"}


def _walk(node, path=()):
    if isinstance(node, dict):
        for key, value in node.items():
            yield from _walk(value, path + (str(key),))
    elif isinstance(node, list):
        for i, value in enumerate(node):
            yield from _walk(value, path + (str(i),))
    else:
        yield path, node


@pytest.mark.parametrize("path", sorted(PROTOCOL.rglob("*.json")),
                         ids=lambda p: p.name)
def test_protocol_ids_are_placeholders(path: Path):
    doc = json.loads(path.read_text(encoding="utf-8"))
    bad = []
    for keys, value in _walk(doc):
        if not keys or not ID_KEY.search(keys[-1]):
            continue
        if isinstance(value, bool) or not isinstance(value, (int, str)):
            continue
        text = str(value)
        if text and not PLACEHOLDER_ID.fullmatch(text):
            bad.append(".".join(keys))
    assert not bad, f"{path.name} 含非占位符账号编号字段: {bad[:5]}"


def test_enter_nicknames_are_placeholders():
    text = (PROTOCOL / "replays" / "pvp_25round_enter.txt").read_text(encoding="utf-8")
    names = set(NAME_LINE.findall(text))
    assert names, "样例里应有 name 行"
    assert names <= ALLOWED_NICKNAMES, f"出现未约定的昵称: {sorted(names - ALLOWED_NICKNAMES)}"
