# rocom.aoe.top 数据快照

来源：https://github.com/aoe-top/rocom.aoe.top （MIT License）
抓取日期：2026-11-27

| 文件 | 说明 |
|---|---|
| Pets.json | 1065 个形态（886 species_id，613 implemented），含六维/系别/体重身高/育种 |
| moves.json | 475 个技能，含系别/类别/威力/耗能/中文描述 |
| personalities.json | 30 种官方性格，含六维 ±% |
| types.json | 19 个属性条目（含 Leader），与 Wiki 单系表存在冲突，暂不替换 |
| PetSkillIndex.json | 每只精灵的 move_pool_ids / move_stone_ids |
| PETBASE_CONF.json | 解包表：种族值、特性 id、进化 id、体重身高、max_energy=10 等 |
| SKILL_CONF.json | 解包表：能耗/威力参数/结果效果/优先级/命中参数 |
| PET_EVOLUTION_CONF.json | 进化链（petbase_id / stage / level） |
| PET_TALENT_CONF.json | 特长/天赋（非战斗特性） |
| PET_BLOOD_CONF.json | 血脉表 |

## 用途

- 作为**主数据源候选**：官方数据包派生，比 NRC 社区 DB 准。
- 与 `data/game/`、NRC DB 对比后，再决定替换哪些表。
- MIT：可再分发，保留本说明与来源链接。

## 注意

- `types.json` 的 `vulnerable_to` / `resistant_to` 与 Wiki 单系表冲突（例如普通系），不要直接替换 Wiki 表。
- `SKILL_CONF.json` 的 `skill_result/effect_id` 还需要 effect 表才能完整解释。
- 这是数据包派生，不是官方 API；证据等级按 E2 处理，直到与真实协议/实测对上。
