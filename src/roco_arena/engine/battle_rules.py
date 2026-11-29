"""官方 BATTLE_RULE_CONF（首领战斗规则）运行时。

数据链（E0）：
    EFFECT_CONF order25 (ET_CHANGE_FIELD) params[0]
      → BATTLE_RULE_CONF.id（10020–10026 = 诡计多端/养分汲取/奇思妙想/
        电光火石/入梦/噩梦/梦魇，273 行）
      → 规则标题/描述/buff 列表

注意：SKILL_CONF 799 段“电系地表/火系地表”是测试文案，引用的是这些
规则 id，不是地表元素。规则 buff 由首领初始化挂载；order25 只记录当前
战场规则，不重复施加 buff。

扩展方式：新规则只需出现在 `official/battle_rules_official.json`，
本模块不需要改代码。
"""

from __future__ import annotations

import re
from typing import Any

_TAG_RE = re.compile(r"<[^>]+>")


def strip_tags(text: Any) -> str:
    """去掉官方文本里的 `<span ...>`/`</>` 富文本标签。"""
    return _TAG_RE.sub("", str(text or ""))


def apply_battle_rule(ctx: Any, rule_id: str) -> bool:
    """把战场规则切到 rule_id；返回是否命中官方表。"""
    rid = str(rule_id)
    rules = getattr(ctx.data, "battle_rule_conf", None) or {}
    rule = rules.get(rid)
    field = getattr(getattr(ctx, "state", None), "field", None)
    if rule and field is not None:
        field.environments.add(f"battle_rule:{rid}")
        ctx.log({"kind": "battle_rule_changed",
                 "rule_id": rid,
                 "title": strip_tags(rule.get("title")),
                 "desc": strip_tags(rule.get("desc")),
                 "target": rule.get("target"),
                 "buffs": rule.get("buff"),
                 "evidence": "E0 BATTLE_RULE_CONF；order25 params[0]=rule id"})
        return True
    ctx.log({"kind": "battle_rule_unknown", "rule_id": rid})
    return False
