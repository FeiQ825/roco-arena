"""示例插件：证明配置 `plugins: [example_plugin]` 可加载并注册扩展对象。

真实插件可以：
* 在这里 import 并调用 `roco_arena.engine.effect_registry.register_effect_handler`；
* 或调用 `roco_arena.engine.damage.DAMAGE_RULE_HANDLERS[...] = fn`；
* 通过 `config` 读取 `configs/pvp/*.yaml` 的自定义分区。
"""

from ..config import register_plugin

register_plugin("example_plugin", {
    "name": "example_plugin",
    "description": "示例插件：不改变战斗，只注册一个可查询对象",
})
