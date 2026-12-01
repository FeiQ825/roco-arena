# roco-arena

[![CI](https://github.com/FeiQ825/roco-arena/actions/workflows/ci.yml/badge.svg)](https://github.com/FeiQ825/roco-arena/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB.svg)](https://www.python.org/)

《洛克王国：世界》PVP/PVE 的本地 1:1 仿真引擎：官方数据驱动、同 seed 可复现、
生产对局走同一套 `BattleEngine`。

> A local, data-driven battle simulator for *Roco Kingdom: World*: reproducible
> 1:1 PvP/PvE engine, SQLite data layer, FastAPI service, and browser UI.

![本地 Web：精灵图鉴、面板与技能表](docs/assets/web-species.png)

**一个进程**：SQLite 静态/个体库 + FastAPI + 本地 Web + CLI；
协议、数据解码、战斗引擎都是同一进程里的模块。

> 状态：研究预览（0.2.x）。数据与机制仍在持续核对，未实现/未验证的部分
> 明确记录在 [docs/未解事项.md](docs/未解事项.md)，不把推测写成默认规则。

**测试基线：以 `pytest -q` 实际输出为准** —— 当前：
**733 passed, 1 skipped**。

## 覆盖率（两套口径）

| 口径 | 精灵 | 技能 | 特性 | 说明 |
|---|---|---|---|---|
| **玩家口径**（普池 + 首领形态） | **629** | **608/608** | **251/251** | 已声明族 88；runtime 缺口 0 |
| 玩家额外（不在 PetSkillIndex） | — | 220/220 | — | 217 个 legal 精灵特性 + 5 个首领形态技能 |
| 全表 | 1,315 形态 | ok 2010 / partial 81 | ok 597 / partial 0 | 81 个 partial（全部 nonplayer） |

> 数字以 `data/game/official/player_gaps.json`、`data/full_coverage.json`
> 与 [docs/状态快照.md](docs/状态快照.md) 为准；README 不手抄明细。

- 全表 81 个 partial：780/799/200/288/700/788/790/298/707/715/718 段，
  boss/测试/剧情技能；玩家技能子集与 220 个玩家额外项全部 ok。
- 首领形态计入玩家口径（首领血脉+首领信物变身），但自动队初始只取 `legal_petbase=1`。

## 部署前置条件

| 需要 | 说明 |
|---|---|
| Git 或 ZIP | 用于获取仓库；没有 Git 可下载 ZIP 解压 |
| Python 3.12+ 或 [uv](https://docs.astral.sh/uv/) | `bootstrap.py` 优先用 uv，uv 可自动安装 Python 3.12 |
| 首次联网 | 从 PyPI 安装依赖（pydantic/FastAPI/numpy/gymnasium 等） |
| 磁盘约 250 MB | 仓库约 71 MB + `.venv` 约 69 MB + SQLite 约 13 MB |

**不需要额外数据**：游戏表、技能/特性产物、匿名协议样例都在仓库内；
不需要游戏客户端、OBB/pak、外置盘、已有 `roco.db` 或 pcap。
只有“重新解码官方表”才需要 `$ROCO_EXTERNAL_DATA`，只有“解析自己的抓包”才需要 pcap。

macOS 已实测；Linux 由 CI 覆盖。Windows 使用纯 Python/pathlib 路径，bootstrap
会走 `.venv\Scripts\python.exe`，但暂未纳入 CI 矩阵。

## 快速开始

要求 Python 3.12+。克隆后一条命令完成虚拟环境、依赖和数据库：

```bash
cd roco-arena
python3 scripts/bootstrap.py

.venv/bin/python -m roco_arena serve --port 8765   # http://127.0.0.1:8765/
```

机器上只有 `uv`、没有可用的 Python 3.12 时：

```bash
uv run --python 3.12 python scripts/bootstrap.py --test
```

`bootstrap.py` 会创建 `.venv`（有 `uv` 优先用 `uv`）、安装 `.[dev]`、调用
`roco_arena setup` 建库并打印计数；加 `--test` 会顺带跑全量测试。
Windows 用 `python scripts/bootstrap.py`，并把 `.venv/bin/python` 换成
`.venv\Scripts\python.exe`。

`serve` 和 CLI 在首次运行、数据库缺失或 `schema_version` 过期时会自动重建
`data/roco.db`（约 1 秒），不需要手动 `build-db`。CI/只读环境可设
`ROCO_ARENA_NO_AUTO_BUILD=1` 关闭隐式构建。

手动流程（与一键脚本等价）：

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/python -m roco_arena setup       # 建库/校验；--force 强制重建
.venv/bin/python -m roco_arena serve --port 8765
.venv/bin/python -m pytest -q
```

不想用 `uv` 时：

```bash
python3.12 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m roco_arena setup
```

## 现在能做什么

- **战斗引擎**：回合流水线、先手度/应对/速度/同速权重、伤害公式（官方常量）、
  面板公式（`engine/panel.py`，31/36 精确、其余 ≤1）、效果解析、Buff 族、
  特性触发、天气/状态/印记、生命格胜负、50 回合上限。
- **PVP 模式**：6 个官方模式；`team_num` 强制（1001=6、6001=3）；
  `can_switch`/`can_escape` 接入；逃跑合法但 AI 不主动逃；传动在回合开始。
- **PVP 配置**：`configs/pvp/config0_official.yaml` 锁死真实 PVP 基线；
  玩家可新建配置、继承/覆盖、挂插件；引擎按配置文件运行。
  详见 [docs/PVP配置系统.md](docs/PVP配置系统.md)。
- **回放/抓包**：多局回放文件、跳转、导出、系列赛；pcap/JSON 抓包 → 事实/回放/引擎。
  详见 [docs/回放与抓包.md](docs/回放与抓包.md)。
- **生产队伍**：`TeamService.generate` 只用 `legal_petbase=1` + `LEVEL_SKILL_CONF` 技能池，
  官方进化链去重，4 技能，性格从 30 种官方性格随机。
- **协议**：pcap → GCP → protobuf → 战斗事件；Enter 己方六维/性格/血脉已解析并进 `realvsim`；
  383 条战斗消息字段名（`data/protocol/refs/battle_schema.json`）。
- **数据**：当前版本 29 张核心表 + aoe 25 张对照表；官方产物 60 个文件；
  NRC 461 只作为 E3 对照。

## 主要命令

```bash
.venv/bin/python -m roco_arena setup          # 建库/校验（--force 强制重建）
.venv/bin/python -m roco_arena build-db       # 强制重建
.venv/bin/python -m roco_arena serve --port 8765
.venv/bin/python -m roco_arena summary
.venv/bin/python -m roco_arena team generate --seed 7 --size 6
.venv/bin/python -m roco_arena bench --battles 10
.venv/bin/python -m roco_arena protocol-parse <pcap>

.venv/bin/python data_import/audit_player_gaps.py
.venv/bin/python data_import/audit_full_coverage.py
.venv/bin/python data_import/audit_all.py --check
.venv/bin/python -m pytest -q
```

## 文档

- [docs/README.md](docs/README.md)：文档入口与口径
- [docs/事实源.md](docs/事实源.md)：唯一事实源、当前快照、证据等级
- [docs/数据与解码.md](docs/数据与解码.md)：表计数、ID 空间、导入链
- [docs/架构与扩展.md](docs/架构与扩展.md)：模块职责、扩展步骤、ID 空间、常量表
- [docs/引擎与机制.md](docs/引擎与机制.md)：流水线、伤害/面板、效果、Buff 族
- [docs/PVP规则.md](docs/PVP规则.md)：官方规则与实现对照
- [docs/PVP配置系统.md](docs/PVP配置系统.md)：config0 锁死、自定义配置、插件
- [docs/回放与抓包.md](docs/回放与抓包.md)：多局回放、跳转/导出、系列赛、抓包
- [docs/协议与面板.md](docs/协议与面板.md)：opcode、Enter 面板、realvsim
- [docs/运行与验收.md](docs/运行与验收.md)：命令、审计、性能
- [docs/交接.md](docs/交接.md)：接手流程与常见坑
- [docs/未解事项.md](docs/未解事项.md)：仍未解决且有证据边界的事项

## 目录

```
data/raw/current_version/  当前版本 29 张核心表
data/raw/aoe/BinData/      aoe 25 张对照表
data/game/official/        60 个规范化产物
data/game/                 系别/克制/性格/旧版 NRC 对照
data/protocol/             协议 replay/refs（样例已匿名化）
data/replays/              回放文件（运行时，不入库）
configs/pvp/               PVP 配置（config0 锁死 + 自定义）
data_import/               解码/导入/审计/建库
src/roco_arena/            app/services/engine/protocol/core/agents/pvp
web/                       原生 HTML/JS
docs/                      事实源、机制、协议、验收
```

## 环境变量（可选）

| 变量 | 作用 |
|---|---|
| `ROCO_ARENA_ROOT` | 仓库根目录（默认源码树/当前目录） |
| `ROCO_ARENA_DB` | SQLite 路径（默认 `data/roco.db`） |
| `ROCO_ARENA_DATA` / `ROCO_ARENA_WEB` | 数据/前端目录覆盖 |
| `ROCO_EXTERNAL_DATA` | 外部解包/Lua/pak 资产根目录；不设也能跑仓库内数据 |

## 分享/迁移

```bash
scripts/export_clean_repo.sh dist/roco-arena-clean.tar.gz
```

导出包不含 `.git`、`.venv`、`data/device`、`data/replays`、`data/roco.db`、
自对弈运行日志，可在其他机器解压后按“快速开始”运行。外部资产用
`ROCO_EXTERNAL_DATA` 指向。发布到公开渠道时请直接使用本仓库的干净历史，
不要另外打包本地 `.git`。

## 隐私

- 仓库内协议样例已匿名化：玩家 UID、昵称、对局 ID、设备序列号均替换为占位符；
  原始 pcap 与设备目录不入库。
- 发现仍可识别个人的信息，请开 Issue 或私下联系维护者，我们会删除并清理历史。

## 贡献

见 [CONTRIBUTING.md](CONTRIBUTING.md)：环境、测试门禁、代码/数据规范、隐私红线、
分支与 PR 流程。新增机制优先走“数据表 + 解释器 + 配置/插件”，不要把具体技能
硬编码进回合主干。

## 许可证与第三方数据

- 项目原创代码与文档：**MIT**，见 [LICENSE](LICENSE)。
- `data/` 下的游戏数据、协议样本与第三方资料**不在 MIT 范围内**：
  《洛克王国：世界》相关版权归腾讯/魔方工作室及相应权利人；
  aoe-top 与 NRC_AI 数据遵循各自 MIT 许可；BiliGame Wiki 文字为 CC BY-SA 4.0；
  RocoKingdomTools 等仅引用事实与链接。完整边界见 [NOTICE.md](NOTICE.md)。
- 本项目与腾讯、魔方工作室及上述第三方项目无隶属或背书关系。

## 测试与审计

```bash
.venv/bin/python -m pytest -q                     # 单元/集成/API
.venv/bin/python data_import/audit_all.py --check # 19 个数据产物同步
```

CI 在每次 push/PR 时运行 `pytest -q`（`.github/workflows/ci.yml`）。
