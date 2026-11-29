"""PVP 配置插件包。

插件模块在配置 `plugins: [name]` 中声明；加载时 import `roco_arena.pvp.plugins.<name>`。
模块可在 import 时调用 `roco_arena.pvp.config.register_plugin` 注册扩展对象，
引擎通过 `PVPConfig.load_plugins()` 获取。
"""
