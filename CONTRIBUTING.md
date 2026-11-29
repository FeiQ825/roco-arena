# 贡献指南

`roco-arena` 是《洛克王国：世界》PVP/PVE 的本地仿真引擎。项目以**官方数据驱动**、
**同 seed 可复现**、**生产路径与测试共用同一引擎**为基本约束。

参与前请先读：

1. `docs/事实源.md`：权威产物、证据等级、当前快照；
2. `docs/架构与扩展.md`：分层、模块职责、扩展点；
3. `docs/引擎与机制.md`：回合流水线、伤害/面板、效果与 Buff 族；
4. `docs/交接.md`：常见坑与接手流程。

## 1. 开发环境

要求 Python 3.12+。

```bash
git clone https://github.com/FeiQ825/roco-arena.git
cd roco-arena

python3 scripts/bootstrap.py        # venv + 依赖 + 建库
python3 scripts/bootstrap.py --test # 再跑全量测试
```

也可以手动：

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/python -m roco_arena setup
.venv/bin/python -m pytest -q
```

启动本地 Web：

```bash
.venv/bin/python -m roco_arena serve --port 8765
# http://127.0.0.1:8765/
```

`serve`/CLI 在数据库缺失或 `schema_version` 过期时会自动重建
`data/roco.db`；CI/只读环境可设 `ROCO_ARENA_NO_AUTO_BUILD=1` 关闭。

仓库只保留可复现的数据与代码；`data/device/`、`data/roco.db`、`data/replays/`
等本机或可再生成内容不入库。

## 2. 提交前门禁

每次提交前必须全绿：

```bash
.venv/bin/python -m pytest -q
.venv/bin/python data_import/audit_all.py --check
```

- `pytest` 失败不得用 `skip` 掩盖；无法复现的用例要在测试内写明原因。
- 改动引擎行为必须附带回归测试（复现该行为的断言），只改文档不算完成。
- 改动数据产物后，跑对应 `data_import/import_*.py` / `audit_*.py`，并让
  `audit_all.py --check` 通过。
- 不要手改 `docs/状态快照.md`、`docs/机制缺口明细.md`、`docs/覆盖率审计.md`
  等自动生成文档；改生成脚本并重新生成。

## 3. 代码规范

- 遵循现有模块边界：`engine/` 不反向依赖 `services.py`、数据库或 Web 层。
- 新机制优先走**数据表 + 解释器 + 配置/插件**，不要把具体技能或数值硬编码进
  `turn.py` 主干。
- 变量、函数、ID、常量使用可自解释的命名；无法自解释的数字必须注释
  “含义 + 来源（表名/字段/desc_id）+ 关联”。
- 新增 effect order 放 `engine/effect_orders.py`；新增 effect_id 特例放
  `engine/effect_extras.py` 并用 `@register_effect_handler` 注册；新增 Buff 族
  优先写 `data/game/official/buff_family_schemas.yaml`。
- 新增伤害规则在 `engine/damage.py` 注册到 `DAMAGE_RULE_HANDLERS`；未实现的规则
  必须保留 `unsupported_rule` 事件，不能静默当普通技能。
- 修改 `BattleState` / `SideState` 字段时同步检查 `clone()` 深拷贝与
  `state_hash` 的可复现性；禁止用 `id(obj)` 作为战斗实例键。

## 4. 数据纪律

证据等级：

| 等级 | 含义 | 使用 |
|---|---|---|
| E0 | 客户端表/枚举/官方文本 | 默认规则 |
| E1 | 官方公告/客服 | 默认规则 |
| E2 | 多源一致或可复现实测 | 可实现，注明样本 |
| E3 | 单源逆向/社区拟合 | 只作候选，可配置 |
| E4 | 无证据假设 | 不写成默认，记入 `docs/未解事项.md` |

- 官方数据优先：当前版本 OBB 解包表 > aoe 快照 > 协议抓包 > 本地资源解析 > 社区数据。
- 不猜、不拟合：没有证据的机制宁可留空并标注 E4，不要编造效果或数值。
- 新增数据表时：`data_import/import_official_<name>.py` → `data/game/official/<name>.json`
  （保留 `source` / `counts`）→ `EngineData.load()` → 更新 `data/game/sources.json`
  与 `docs/数据与解码.md`。

## 5. 隐私与安全

- 不提交真实玩家 UID、昵称、对局 ID、设备序列号、账号凭证、绝对路径或内网地址。
- 抓包/回放样例必须匿名化：UID 用 `100000001` 一类占位符，昵称用 `玩家A/玩家B`，
  文件名用 `sample_*.pcap`。
- `data/device/`、`data/roco.db*`、`data/replays/`、`data/selfplay_battle_log.json`、
  `.env` 已在 `.gitignore` 中排除；`data/execution_audit.json` 是 `audit_all.py --check`
  的受检产物，需随数据/引擎改动一起提交。
- 发现敏感信息泄露，请先删除本地样例再提交，并在 PR 描述中说明影响范围。

## 6. 分支、提交与 PR

- 从 `main` 开短分支：`feat/<topic>`、`fix/<topic>`、`docs/<topic>`。
- 一个逻辑单元一个提交；提交信息用中文一行摘要 + 空行 + 要点，写清“为什么”。
- 禁止 `git push --force` 到共享分支；禁止提交 `.venv/`、构建产物或本机配置。
- PR 描述请包含：改动内容、证据来源（表名/样本/文档）、测试命令与结果、
  是否有数据产物变更、是否涉及隐私或授权边界。
- 新增依赖需说明用途与许可证；优先使用标准库与现有依赖。

## 7. 许可证

项目原创代码以 MIT 发布（见 `LICENSE`）。`data/` 下的游戏数据、协议样本与第三方
资料不适用 MIT，授权边界见 `NOTICE.md`。提交贡献即表示你同意以 MIT 许可证发布
你原创的部分，并确认未引入与项目许可证不兼容的第三方代码。
