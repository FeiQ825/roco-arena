# PVP 规则与实现状态

## 1. 官方规则（可复现证据）

| 项 | 规则 | 证据 |
|---|---|---|
| 等级 | 60 | `BATTLE_GLOBAL_CONFIG.battle_pvp_level=60`（E0） |
| 星级/成长 | 5 星、成长 0 | PVP 平衡配置 + 社区实测（E2） |
| 性格 | 正向 +20%，负向 −10% | `NATURE_CONF` positive 1000+200/星、negative 1000（E0） |
| 队伍 | 标准 6 只；极速对决 3 只 | `PVP_CONF.team_num`（E0） |
| 同链限制 | 每条进化链 1 只 | 官方规则 + `PET_EVOLUTION_CONF`（E0/E2） |
| 生命格 | 标准 4/4；6001=3/3 | `BATTLE_CONF.role/rival_available_HP`（E0） |
| 回合上限 | 50 | `BATTLE_CONF.max_round`（E0） |
| 换人 | 换人占本回合指令（不再出招）；对手照常行动；迅捷入场自动释放 | 客户端 `BattleManager` 指令互斥 + desc_id=1005（E0） |
| 行动顺序 | 先手度 > 应对成功 > 速度；完全同值走权重 | 官方文本 + `battle_Random_speed=[3,2]`（E0） |
| 同速 | 权重 3:2 | `BATTLE_GLOBAL_CONFIG.battle_Random_speed`（E0 字段；映射方向见未解事项） |
| 应对 | 应对成功必定先手，技能转为应对变体 | 官方文本 + 179/179 配对（E0） |
| 逃跑 | 允许 | `BATTLE_CONF.can_escape=1`（E0） |
| 道具 | PVP 不开放 | `BATTLE_CONF` 无 `can_useitem_or_not`；规范化为 false |
| 印记关闭 | 无字段；规范化为 false | `BATTLE_CONF` 无 `is_mark_close` |

10 个 PVP 模式（2026-12-18 热更新增 7001/8001/9001/10001 四个 3v3 模式）：

| mode | 名称 | 队伍 | 生命格 |
|---|---|---:|---:|
| 1001 | 闪耀大赛 | 6 | 4 |
| 2001 | 命运对决 | 6 | 4 |
| 3001 | 激流对决 | 6 | 4 |
| 4001 | 虫虫对决 | 6 | 4 |
| 5001 | 闪耀大赛（排位） | 6 | 4 |
| 6001 | 极速对决 | 3 | 3 |
| 7001 | 极速对决（首领血脉） | 3 | 2 |
| 8001 | 极速对决（魔力猫/水灵/火神） | 3 | 2 |
| 9001 | 命运对决（随机 3 只） | 3 | 2 |
| 10001 | 奇异对决（奇异/污染血脉） | 3 | 2 |

## 2. 引擎已实现（玩家口径）

- 伤害常量/公式、克制、本系强化、天气、护盾、减伤、damage_rule 插件。
- 应对检测（名称配对 + 行动类别 + 变体执行 + 应对成功先手）。
- 蓄力/释放/免疫离场/免蓄层/怨力反击；打断/眩晕；脱离/返场。
- 状态：中毒/灼烧/寄生/冻结（含斩杀线）/引电/萌化等；回合末 tick。
- 天气 5 种 + 改天气/延长/重置；印记 528 行官方 type=4 + 换人搬运；
  正/负印记各 1（`max_positive/max_negative`，新替旧），`is_mark_close` 关闭印记。
- 玩家魔法：队伍级 `magic_skill`/`magic_uses`，每场限次；官方玩家池 3 个（BAG_ITEM_CONF.is_release：光合治愈/愿力强化/进化之力）；
  愿力强化 2 次/冷却 3 回合；进化之力目标限首领血脉（19）且在 1041001 可进化表内；
  API `magic_skill` + `GET /api/player-magics`。未发布/剧情魔法在引擎层也拒绝。
- 面板：PETBASE 公式 + talent 0-50 + PVP effort（HP100/其余50）；协议 panel 覆盖优先。
- 队伍联动：系别计数、行动历史、携带技能、力竭计数。
- Buff 族：89 个 schema 声明；order 1/11/17/21/23/32/35/40/64/73/92/107/108/115/117/120/142/143/155 等有运行时。
- 模式：team_num 强制、can_switch/can_escape/flee、同速权重、双方同时换人/应对、
  传动回合开始、面板公式进生产。

覆盖数字以 `data/game/official/player_gaps.json` 为准：**629 精灵 / 609/609 技能 / 251 特性 / 89 族**。

## 3. 仍然不精确/未覆盖

| 项 | 状态 | 影响 |
|---|---|---|
| 同速权重方向 | `[3,2]` 按 side_a/side_b 顺序使用；官方未给方向字段 | 可能左右侧偏置，事件 `speed_tie` 可复核 |
| 双方同时应对/换人 | 双方效果都生效，顺序按速度/同速权重；官方无并列字段 | 入场钩子顺序是引擎定案 |
| 传动方向/环绕 | 向下、末尾环绕 | E3 假设，有 desc 支持方向 |
| order40 其他子模式 | 仅守护者（200109）子模式实现 | 其他 order40 特征按各自条件运行时/待补 |
| 环境 | order25 field id 无 FIELD_CONF 映射 | 依赖“水系环境”的族不触发 |
| 50 回合判定 | 剩余魔力（`available_hp`）→ 全队剩余 HP 之和 → 平局；事件 `turn_limit_judgement` | 规则来自用户口径；`BATTLE_CONF` 仍无字段 |
| `damage_percent_limit` | 语义与协议样本冲突，未接 | 只接了 `skill_damage_max` |
| 首领化/生成池 | 自动队只选 459 个有 NRC 映射的合法形态 | 约 100 个首领形态需变身流程 |
| 全表 81 个 partial | 全部为非玩家段（boss/测试/剧情） | 不影响玩家 PVP；见 `full_coverage.summary` |

## 4. 覆盖率口径

- **玩家**：`legal_petbase=1`（563）+ 首领形态（136）= 629 形态；609/609 技能、251/251 特性。
- **全表**：2094 技能；2013 ok、81 partial；81 个均不在玩家池。
- `ok` 只表示引擎跑该行没有未解析事件，不证明语义与 desc 完全一致；
  语义回归见 `tests/test_damage_rule_semantics.py`、`tests/test_effect_layer_audit.py` 等。
