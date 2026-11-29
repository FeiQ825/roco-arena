# 协议参考文件（来自外部资产目录 $ROCO_EXTERNAL_DATA/protocol/）

| 文件 | 内容 | 用途 |
|---|---|---|
| all_pb_parsed.json | 游戏 all.pb（FileDescriptorSet）解析结果：75 个 proto 文件、5229 条消息/枚举 | opcode→消息结构、字段校验 |
| protocmd_strings.txt | ProtoCMD.luac 字符串：opcode ↔ 消息名映射 | 给 protocol 模块的 opcode 命名 |
| protoenum_strings.txt | 枚举定义（含 SkillDamType 系别枚举） | 系别代码/战斗枚举解码 |
| protomessage_strings.txt | 消息结构字符串 | 字段语义对照 |

来源：手机 APK 内 `ScriptC/` Lua 与 all.pb，由同目录 AI 提取（2026-11-28）。
