# 自定义数据

Web“添加数据”或 `POST /api/moves` / `POST /api/species` 写入这里：

- `moves.json`：自定义技能数组，每项含 `id/name_zh/element/category/power/energy_cost/effects/power_formula/tags`。
- `species.json`：自定义精灵数组，每项含 `id/name_zh/elements/base_stats/move_pool`。

`python -m roco_arena build-db --force` 会在导入官方数据后自动回灌这两个文件。
自定义数据标 `is_custom=1 / source=user / evidence=E4`，不覆盖官方数据。
