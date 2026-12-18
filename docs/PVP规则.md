# PVP 规则与实现状态

## 1. 官方规则（可复现证据）

| 项 | 规则 | 证据 |
|---|---|---|
| 等级 | 60 | `BATTLE_GLOBAL_CONFIG.battle_pvp_level=60`（E0） |
| 星级/成长 | 5 星、成长 0 | PVP 平衡配置 + 社区实测（E2） |
| 性格 | 正向 +20%，负向 −10% | `NATURE_CONF` positive 1000+200/星、negative 1000（E0） |
| 队伍 | 标准 6 只；极速对决 3 只 | `PVP_CONF.team_num`（E0） |
| 同链限制 | 每条进化链 1 只 | 官方规则 + `PET_EVOLUTION_CONF`（E0/E2） |
| 生命格 | 标准 4/4；6001=3/3；7001/8001/9001/10001=2/2 | `BATTLE_CONF.role/rival_available_HP`（E0） |
| 回合上限 | 50 | `BATTLE_CONF.max_round`（E0） |
| 换人 | 换人占本回合指令（不再出招）；对手照常行动；迅捷入场自动释放 | 客户端 `BattleManager` 指令互斥 + desc_id=1005（E0） |
| 行动顺序 | 先手度 > 应对成功 > 速度；完全同值走权重 | 官方文本 + `battle_Random_speed=[3,2]`（E0） |
| 同速 | 权重 3:2 | `BATTLE_GLOBAL_CONFIG.battle_Random_speed`（E0 字段；映射方向见未解事项） |
| 应对 | 应对成功必定先手，技能转为应对变体 | 官方文本 + 179/179 配对（E0） |
| 逃跑 | 允许 | `BATTLE_CONF.can_escape=1`（E0） |
| 连续防御限制 | 上回合使用过防御类技能（`Skill_Type=3`）的精灵，本回合无法再选防御类技能 | `PVP_MATCH_TIPS_CONF[4]` 官方文本 |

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

模式阵容限制（`PVP_CONF.rule_list` / `des`，E0）：7001 全员首领血脉 + 181 池；
8001 至少 1 只来自 13 只御三家池、其余 2 只不限（`rule_num=1`；客户端
`UMG_Pet_TeamReplace_C.lua` 达到匹配数后忽略 rule_list）；10001 全员血脉 23/24；
**3001 激流对决全队必须有水系**；
**4001 虫虫对决全队必须有虫系**；9001/1001–6001 无额外限制。
命运对决 **2001 / 9001** 的随机精灵从官方 `PVP_RANDOM_PET_LIBRARY_CONF`（176 池）抽取。
排位模式 **5001** 开启 `pvp_rank_is_open_limit_pet_skill=1`：`PVP_RANK_SKILL_BAN_CONF`
（如 水蓝蓝/波波拉/水灵 禁带 润泽 `7050220`；火羽/烈钻鸟/长尾火鸟 禁带 幽灵爆发 `7170170`）。
同一模式还开启 `pvp_rank_is_open_limit_fantastic=1`：血脉 23（污染）/ 24（奇异）的精灵
若在 4 个装备技能中携带自身血脉技能（客户端 `PNSS_PET_BLOOD`），匹配入口直接拒绝，
官方提示「队伍中有精灵携带奇异技能，将无法进行匹配」（`Error_Code_2631`）。

## 2. 引擎已实现（玩家口径）

- 伤害常量/公式、克制、本系强化、天气、护盾、减伤、damage_rule 插件。
- 应对检测（名称配对 + 行动类别 + 变体执行 + 应对成功先手）。
- 蓄力/释放/免疫离场/免蓄层/怨力反击；打断/眩晕；脱离/返场。
- 状态：中毒/灼烧/寄生/冻结（含斩杀线）/引电/萌化等；回合末 tick。
- 天气 5 种 + 改天气/延长/重置；印记 528 行官方 type=4 + 换人搬运；
  正/负印记各 1（`max_positive/max_negative`，新替旧），`is_mark_close` 关闭印记。
- 技能子集释放（order33 / ER_USEALL）：疾风连袭 `7150320` 释放自己释放过的迅捷技能，
  能耗 = 其能耗之和的二分之一 + 每次使用后 +1；`_run_force_casts` 按栏位顺序免费额外释放，
  保留主技能回合元数据。
- 玩家魔法：队伍级 `magic_skill`/`magic_uses`，每场限次；官方玩家池 3 个（BAG_ITEM_CONF.is_release：光合治愈/愿力强化/进化之力）；
  愿力强化 2 次/冷却 3 回合；进化之力目标限首领血脉（19）且在 1041001 可进化表内；
  API `magic_skill` + `GET /api/player-magics`。未发布/剧情魔法在引擎层也拒绝。
- 面板：PETBASE 公式 + talent 0-50 + PVP effort（HP100/其余50）；协议 panel 覆盖优先。
- 队伍联动：系别计数、行动历史、携带技能、力竭计数。
- Buff 族：89 个 schema 声明；order 1/11/17/21/23/32/35/40/64/68/73/92/107/108/115/117/120/142/143/155 等有运行时；order64 op1 支持平加/万分比/倍率三模式，order160 条件 payload 支持热成像/冷光源，order93 kind4 支持双联脉冲使用次数+1、超负荷敌方能耗+1 及 group9 effect payload（专注力/全神贯注）。
- 技能 carrier：cast_moment=24 的状态载体在入场挂载（orders 6/17/19/35/40/53/64/67/68/73/89/93/100/132/142/151/160；order17 中 tt=None 的入场展开、tt=7 的回合末展开；order64 scope=1 按 1–4 号位匹配；order150 选择分支与 order151 累计回复另有路径；117/52/43 等消费端自读 move.effects 不重复挂）。order68 按事件通知（冻结/中毒/减益/偷能/蓄力）驱动计数，覆盖冷冻、恋恋不舍、灵扰、深红龙击、画龙点睛、投毒。
- 模式：team_num 强制、can_switch/can_escape/flee、同速权重、双方同时换人/应对、
  传动回合开始、面板公式进生产。
- 模式阵容限制：`mode_rules` 读取 `PVP_CONF.rule_list` + `rule_num`（rule1 精灵池 /
  rule3 血脉；至少 `rule_num` 只同时满足全部 rule_list 限制）与 3001/4001 官方
  描述系别限制（水/虫）、排位 5001 的 pet×skill 禁用；`TeamService.generate`
  先保证 `rule_num` 个匹配位，再填剩余位；`BattleService.start` 按**单队**再次
  校验（不合并双方计数），不满足返回 400。排位 5001 另按官方
  `IsBanFantasticSkillInRankPvp` 拦截 23/24 血脉精灵携带血脉技能（`PNSS_PET_BLOOD`）。
- 普通 1..18 系血脉只能携带与当前血脉对应的 `blood_skill_<系别>`；19..22
  （首领/巨兽/黑魔法/异核）不从该池装配；自动队与手动建队均按
  `pet_blood_skills` 映射过滤，23/24 特殊血脉维持原口径待专门规则。
- 防御类技能连续使用限制：`config0_official.turn.defense_no_repeat=true`；
  `legal_actions` 过滤 + `_execute_action` 拦截（事件 `defense_blocked`），
  换人/普通行动后解除（`last_turn_category`）。

覆盖数字以 `data/game/official/player_gaps.json` 为准：**629 精灵 / 609/609 技能 / 251 特性 / 89 族**。

## 3. 仍然不精确/未覆盖

| 项 | 状态 | 影响 |
|---|---|---|
| 同速权重方向 | `[3,2]` 按 side_a/side_b 顺序使用；官方未给方向字段 | 可能左右侧偏置，事件 `speed_tie` 可复核 |
| 双方同时应对/换人 | 双方效果都生效，顺序按速度/同速权重；官方无并列字段 | 入场钩子顺序是引擎定案 |
| 传动方向/环绕 | 向下、末尾环绕 | E3 假设，有 desc 支持方向 |
| order40 子模式 | target=1 天气、target=2 自身计数（未来可期/冷冻/恋恋不舍等）/海象冻结累计/守护者入场、target=4 敌方层数已实现；cond [1,0] 存在条件的通用化仍待补 | 投毒 7120310 +25、量子涨落 7190500「无星陨印记→+3层」已按 desc 落地；其他 cond[1,0] 走专门运行时 |
| order68 特性同族 | 技能 carrier + 毒牙（mode=2 敌方减益）已事件化；洄游/游弋/傲慢/威慑/抓到你了/捉迷藏仍由 charge.yaml / interrupt / 特性专项逻辑处理 | 功能可用，但同族未完全统一到 order68_notify |
| 环境 | order25 field id 无 FIELD_CONF 映射 | 依赖“水系环境”的族不触发 |
| 50 回合判定 | 剩余魔力（`available_hp`）→ 全队剩余 HP 之和 → 平局；事件 `turn_limit_judgement` | 规则来自用户口径；`BATTLE_CONF` 仍无字段 |
| `damage_percent_limit` | 语义与协议样本冲突，未接 | 只接了 `skill_damage_max` |
| 首领化/生成池 | 自动队只选 459 个有 NRC 映射的合法形态 | 约 100 个首领形态需变身流程 |
| 全表 78 个 partial | 全部为非玩家段（boss/测试/剧情） | 不影响玩家 PVP；见 `full_coverage.summary` |

## 4. 覆盖率口径

- **玩家**：`legal_petbase=1`（563）+ 首领形态（136）= 629 形态；609/609 技能、251/251 特性。
- **全表**：2094 技能；2016 ok、78 partial；78 个均不在玩家池。
- `ok` 只表示引擎跑该行没有未解析事件，不证明语义与 desc 完全一致；
  语义回归见 `tests/test_damage_rule_semantics.py`、`tests/test_effect_layer_audit.py` 等。
