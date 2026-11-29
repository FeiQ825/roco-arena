"""effect_id 级扩展处理器注册表。

设计目的：官方 effect 的“特例语义”不要堆进 `turn.py` 或 `effects.py` 的
巨型 if/elif，而是按 effect_id 注册独立处理器，便于单测、替换和扩展。

用法：
    # engine/effect_extras.py
    from .effect_registry import register_effect_handler

    @register_effect_handler("1001030")
    def handle(ctx, ref) -> bool:
        ...            # 返回 True 表示已消费，resolver 不再走通用分派
        return True

注册表在 `engine/__init__` 导入 `effect_extras` 时填充；`EffectResolver.resolve`
对每个 effect_id 先查本表，命中即调用。
"""

from __future__ import annotations

from typing import Any, Callable


# effect_id -> handler(ctx, ref) -> 是否已消费
EFFECT_HANDLERS: dict[str, Callable[[Any, dict[str, Any]], bool]] = {}


def register_effect_handler(effect_id: str):
    """把处理器挂到某个官方 effect_id（字符串，保留前导前缀）。"""
    def deco(fn: Callable[[Any, dict[str, Any]], bool]):
        EFFECT_HANDLERS[str(effect_id)] = fn
        return fn
    return deco
