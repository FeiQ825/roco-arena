# 自定义数据（历史兼容）

`moves.json` / `species.json` 是早期 Web“添加数据”功能的落盘位置。
对应写入接口（`POST /api/moves`、`POST /api/species`）已随旧 NRC 数据链路一起删除，
Web 现在只读官方 PETBASE（`/api/dex`）。

这两个文件保留**只为了不丢已有数据**：

- `moves.json`：自定义技能数组，每项含 `id/name_zh/element/category/power/energy_cost/effects/power_formula/tags`。
- `species.json`：自定义精灵数组，每项含 `id/name_zh/elements/base_stats/move_pool`。

`python -m roco_arena build-db --force` 仍会在导入官方数据后回灌这两个文件；
自定义数据标 `is_custom=1 / source=user / evidence=E4`，不覆盖官方数据。
文件损坏时构建会直接报错，不会静默清空。
