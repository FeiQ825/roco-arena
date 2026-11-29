## 改动内容

<!-- 一句话说明这个 PR 解决什么问题。 -->

## 证据与来源

<!-- 表名/字段/desc_id、官方公告、对局样本或复现命令；数据改动必须写证据等级 E0–E4。 -->

## 测试

```bash
.venv/bin/python -m pytest -q
.venv/bin/python data_import/audit_all.py --check
```

结果：

<!-- 粘贴实际输出摘要，不要只写“通过”。 -->

## 检查清单

- [ ] 已附回归测试（引擎/行为改动必须）
- [ ] 数据产物已用导入/审计脚本重新生成，`audit_all.py --check` 通过
- [ ] 没有提交 `.venv/`、`data/roco.db*`、`data/device/`、回放/自对弈日志或本机路径
- [ ] 样例已匿名化（UID 占位符、昵称 玩家A/玩家B）
- [ ] 文档数字来自产物/命令输出，未手抄
