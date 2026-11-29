# NOTICE / 第三方数据与授权说明

本文件说明 `roco-arena` 仓库中**不属于项目原创代码**的内容及其授权边界。
`LICENSE` 中的 MIT 许可证只覆盖项目贡献者原创的源代码与文档。

## 1. 游戏数据与协议样本

- `data/raw/current_version/`、`data/raw/aoe/`、`data/game/official/`、
  `data/protocol/`、`data/raw/nrc.db` 等目录包含《洛克王国：世界》的客户端表、
  解包数据、技能/宠物描述与协议抓包样本。
- 游戏名称、角色、技能、文本、美术与数据版权归**腾讯 / 魔方工作室**及相应权利人所有。
- 这些内容仅用于**互操作研究、机制验证与本地仿真**，不随 MIT 许可证授权，
  也不构成对游戏数据的再许可。公开分发或商业使用前，请自行确认权利与授权。
- `data/protocol/` 中的样例已做匿名化：玩家 UID、昵称、对局 ID 与设备信息
  均替换为占位符；原始抓包文件不入库。

## 2. 第三方开源数据

| 来源 | 许可证 | 在本仓库中的使用 |
|---|---|---|
| [aoe-top/rocom.aoe.top](https://github.com/aoe-top/rocom.aoe.top) | MIT | `data/raw/aoe/` 官方包派生表（Pets/moves/PETBASE/SKILL 等） |
| [ColinHong10/NRC_AI](https://github.com/ColinHong10/NRC_AI) | MIT | `data/raw/nrc.db` 社区整理的精灵/技能对照（E3，仅作补充） |

上述项目的原始许可证与版权声明归其作者所有；本仓库对派生数据的整理、
字段映射与规范化产物由项目贡献者完成。

## 3. 仅引用、未复制的内容

| 来源 | 授权情况 | 使用方式 |
|---|---|---|
| [BiliGame Wiki 游戏描述图鉴](https://wiki.biligame.com/nrc/游戏描述图鉴) | 文字 CC BY-SA 4.0 | 引用游戏内原文事实；转载/再分发需保留署名与相同方式共享 |
| [RocoKingdomTools](https://rocokingdomtools.dev/) | 站点声明禁止复制/再利用/训练 AI | 仅提炼事实并链接，不复制原文或表格 |
| [whoisnian/rocom-parse](https://github.com/whoisnian/rocom-parse) | 未声明许可证 | 仅参考公开协议事实与架构，不复制代码 |
| [yuzeis/Roco-Kingdom-Protocol-Parser](https://github.com/yuzeis/Roco-Kingdom-Protocol-Parser) | AGPL-3.0-only | 仅参考 opcode 候选，不复制代码 |
| [AofeiLi-code/rocom-data](https://github.com/AofeiLi-code/rocom-data) | 未声明许可证 | 仅参考思路，不复制代码或数据 |

## 4. 免责声明

本项目与腾讯、魔方工作室及上述第三方项目无隶属或背书关系。
项目按“现状”提供，不保证数据或规则的完整性、准确性或适用于特定目的。
如权利人认为某部分内容不应分发，请通过仓库 Issue 联系，我们会及时处理。
