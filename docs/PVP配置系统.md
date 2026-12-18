# PVP 配置系统

## 1. 目录与锁定规则

```
configs/pvp/
  config0_official.yaml   # 官方 PVP 基准：locked: true，禁止修改/删除
  example_custom.yaml     # 示例自定义配置
```

- `config0_official` 是“百分百真实 PVP”口径：60 级、5 星、50 回合、
  换人占本回合指令、力竭强制换人由玩家选择、玩家魔法仅 3 个已发布共鸣魔法、
  防御类技能不可连续两回合使用（`turn.defense_no_repeat`）。
- 自定义配置复制 `example_custom.yaml` 改 `id`/`locked: false` 即可；
  `locked: true` 的配置 API/CLI 都拒绝修改和删除。
- `extends: config0_official` 继承官方基准，再覆盖任意字段（示例配置已使用）。
- `overrides` 支持点路径自由覆盖：
  ```yaml
  overrides:
    magic.wish_uses: 5
    turn.max_turns: 80
    my_plugin.threshold: 123
  ```
- 引擎通过 `config_id` 选择配置；未传时默认 `config0_official`。

## 2. 配置分区

| 分区 | 字段 | 作用 |
|---|---|---|
| `team` | `level` / `star` / `growth_level` | 开局前校验；int 或 `[min,max]`；`null` = 不强制 |
| `turn` | `max_turns` / `switch_ends_turn` / `forced_switch_selection` / `can_switch` / `can_escape` / `can_use_item` / `defense_no_repeat` | 回合与换人流程；`defense_no_repeat` 禁止连续两回合使用防御类技能（Skill_Type=3） |
| `damage` | `crit_enabled` / `accuracy_enabled` / `stab` | 伤害模型开关 |
| `status` | `typed_damage` | 状态伤害是否走系别出口（官方抓包中毒 tick `dam_type=0`，config0=false） |
| `energy` | `gather_amount` / `initial` / `max` | 聚能量/初始能量 |
| `order` | `tie_weights` | 同速权重（默认 [3,2]） |
| `marks` | `max_positive` / `max_negative` | 印记上限 |
| `magic` | `allowed` / `allow_unreleased` / `wish_uses` / `wish_cooldown` | 玩家魔法准入与次数 |
| `features` | 自由字段 | 特性/形态开关，插件可读 |
| `plugins` | `[模块名]` | 加载 `roco_arena.pvp.plugins.<name>` |

未知分区/字段不会被丢弃，保留在 `PVPConfig.data` 里，插件可用
`config.get("my_section.key")` 读取。这样新增规则可以先用配置承载，
稳定后再下沉到引擎模块。

## 3. 插件机制

```yaml
plugins: [my_plugin]
```

`roco_arena/pvp/plugins/my_plugin.py` 在 import 时可：
- 调用 `roco_arena.pvp.config.register_plugin("my_plugin", obj)` 注册扩展对象；
- 读取同一份配置的任意字段；
- 通过引擎现有注册表（`effect_registry` / `damage.DAMAGE_RULE_HANDLERS`）
  注册效果或伤害规则。

`PVPConfig.load_plugins()` 在配置加载时执行 import，返回插件对象列表。

## 4. API / CLI

```bash
curl /api/pvp-configs
curl /api/pvp-configs/config0_official
curl -X POST /api/pvp-configs -H 'content-type: application/json' -d @my.yaml.json
curl -X DELETE /api/pvp-configs/my_config
```

```bash
.venv/bin/python -m roco_arena config list
.venv/bin/python -m roco_arena config show config0_official
.venv/bin/python -m roco_arena config save my_config.json
.venv/bin/python -m roco_arena config delete my_config
```

建队入口也可以带 `config_id`（自定义配置允许未发布魔法时，建队/开局同源）：

```json
POST /api/teams/generate
{"seed":1,"size":6,"magic_skill":"7010060","config_id":"example_custom"}
```

战斗入口：

```json
POST /api/battles
{"team_a": "t-...", "team_b": "t-...", "mode": "6001",
 "seed": 1, "config_id": "config0_official"}
```

## 5. 引擎接入点

- `BattleEngine(..., pvp_config=cfg)`：回合上限、换人结束、强制换人选择、
  伤害开关、玩家魔法准入。
- `BattleService.start`：读取 `config_id`、校验队伍等级/星级/成长、校验魔法池，
  并把 `config_id` 写入战斗/回放。
- `SideState.magic_uses/magic_cooldown`：愿力强化 2 次/冷却 3 回合。
- `SideState.forced_switch_pending`：力竭后进入 `forced_switch` 阶段，只接受
  switch；换人完成不消耗回合。

## 6. 新增配置的推荐流程

1. 复制 `configs/pvp/example_custom.yaml`；
2. 改 `id`、`name`，保持 `locked: false`；
3. 只改需要的分区，其余继承默认；
4. 先跑 `pytest -q` 和 `audit_all.py --check`；
5. 用回放/抓包系统对局验证，再决定是否把规则下沉为引擎代码。
