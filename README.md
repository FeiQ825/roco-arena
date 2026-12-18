# roco-arena

[![CI](https://github.com/FeiQ825/roco-arena/actions/workflows/ci.yml/badge.svg)](https://github.com/FeiQ825/roco-arena/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB.svg)](https://www.python.org/)

《洛克王国：世界》PVP/PVE 的本地 1:1 仿真引擎：官方数据驱动，同 seed 可复现，
生产对局走同一套 `BattleEngine`。

> A local, data-driven battle simulator for *Roco Kingdom: World*.

![精灵图鉴：629 只玩家精灵、系别筛选与 60 级面板](docs/assets/web-species.png)

![伤害模拟：双方配置、天气/场地/状态与实时伤害](docs/assets/web-damage.png)

## 快速开始

需要 Python 3.12+（机器上有 `uv` 时会自动用它装 Python）：

```bash
python3 scripts/bootstrap.py
.venv/bin/python -m roco_arena serve --port 8765
```

打开 <http://127.0.0.1:8765/>。首次运行会自动建库，不需要手动 `build-db`。

只有 `uv`、没有 Python 3.12 时：

```bash
uv run --python 3.12 python scripts/bootstrap.py --test
```

## 覆盖

| 口径 | 精灵 | 技能 | 特性 |
|---|---|---|---|
| 玩家（普池 + 首领形态） | 629 | 609/609 | 251/251 |
| 全表 | 1,321 形态 | ok 2016 / partial 78 | ok 598 / partial 0 |

数字以 `data/game/official/player_gaps.json` 与 `data/full_coverage.json` 为准。
78 个 partial 全是 boss/测试/剧情技能，不在玩家池。

## 能做什么

- **战斗引擎**：回合流水线、先手/应对/同速权重、官方伤害与面板公式、
  Buff 族、天气/状态/印记、50 回合上限。
- **PVP**：10 个官方模式（含 2026-12-18 新增的 4 个 3v3 模式）、`team_num` 强制、换人/逃跑/道具规则、
  `config0_official` 锁死基准，自定义配置可继承覆盖。
- **回放与抓包**：多局回放、导出、系列赛；pcap → protobuf → 战斗事件。
- **本地 Web**：精灵图鉴、技能表、**伤害模拟器**（双方配置 + 天气/场地/状态/能力等级，
  实时出伤害、范围与剩余生命）、队伍生成、对局与回放浏览。

## 常用命令

```bash
.venv/bin/python -m roco_arena setup             # 建库/校验
.venv/bin/python -m roco_arena serve             # 本地 Web
.venv/bin/python -m roco_arena summary
.venv/bin/python -m roco_arena team generate --seed 7 --size 6
.venv/bin/python -m roco_arena bench --battles 10
.venv/bin/python data_import/audit_all.py --check
.venv/bin/python -m pytest -q                    # 957 passed, 1 skipped
```

## 文档

- [docs/README.md](docs/README.md)：文档入口
- [docs/事实源.md](docs/事实源.md)：数据口径与证据等级
- [docs/引擎与机制.md](docs/引擎与机制.md)：流水线、伤害、效果、Buff 族
- [docs/未解事项.md](docs/未解事项.md)：仍未解决、不写成默认的规则

## 目录

```
data/raw/        当前版本 + aoe 对照原始表
data/game/       规范化官方产物
data/protocol/   协议样例（已匿名化）
configs/pvp/     PVP 配置
data_import/     解码/导入/审计
src/roco_arena/  引擎、协议、服务、Web
web/             原生 HTML/JS
docs/            规则与实现文档
```

## 隐私

仓库内协议样例已匿名化（UID、昵称、对局 ID 均为占位符），原始 pcap 与设备目录不入库。
`tests/test_privacy_placeholders.py` 会拦住误提交的真实账号数据。

## 许可

原创代码与文档为 MIT，见 [LICENSE](LICENSE)。`data/` 下的游戏数据与第三方资料
不在 MIT 范围内，版权归各自权利人（aoe-top、NRC_AI 为 MIT，BiliGame Wiki 为
CC BY-SA 4.0）；完整边界见 [NOTICE.md](NOTICE.md)。
