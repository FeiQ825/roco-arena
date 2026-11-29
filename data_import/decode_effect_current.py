"""当前版本 EFFECT_CONF 结构化解码（schema 反推实验的固化产出）。

已验证的结构事实（E2，1395/1395 行数学校验）：
- flags 位图 2 字节（schema ≥10 属性）；每个置位属性恒 4 字节（无 EBool/内联数组）
- prop0 = 行 id（100xxxx 段 342 行为被动效果；8 位数为常规效果）
- prop4 = 效果名文本（常量区 UTF-8，如 1005010 = "恢复"）
- prop5/8/9 = 常量区数组，元素为 UI 文案串表 id（LOCALIZATION_CONF，如"技能调整"）
- aoe 旧版字段序与当前版不对应（prop1≠effect_order、prop2≠is_special）——字段语义映射未完
- 数值载荷不在 EFFECT_CONF 行内（服务端公式/描述锚定），本表解出的是效果定义与文案

用法：python3 data_import/decode_effect_current.py <Bin根或解包根> [--out 输出目录]
"""

from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

MAGIC = 0x53DF17BE
KEYS = ["data_section_offset", "data_section_length", "entries_count", "struct_size",
        "data_table_offset", "data_table_entries_count", "constants_table_offset",
        "constants_table_entries_count", "constants_section_offset", "constants_section_length"]


def main() -> int:
    root = Path(sys.argv[1])
    bin_root = root / "NRC" / "Content" / "ScriptC" / "Data" / "Bin"
    if not bin_root.is_dir():
        bin_root = root
    out_dir = root / "decoded_current"
    data = (bin_root / "BinDataCompressed" / "EFFECT_CONF.bytes").read_bytes()
    assert struct.unpack_from("<I", data)[0] == MAGIC
    f = dict(zip(KEYS, struct.unpack_from("<qqiqqiqiqq", data, len(data) - 68)))

    consts = [struct.unpack_from("<Iiq", data, f["constants_table_offset"] + i * 16)
              for i in range(f["constants_table_entries_count"])]

    def const_blob(ref: int) -> bytes:
        if not (1 <= ref <= len(consts)):
            return b""
        _, length, off = consts[ref - 1]
        return data[off:off + length]

    rows = []
    for i in range(f["data_table_entries_count"]):
        _, length, off = struct.unpack_from("<Iiq", data, f["data_table_offset"] + i * 16)
        flags = data[off:off + 2]
        pos = off + 2
        props: dict[str, object] = {}
        used = 0
        for j in range(16):
            if not ((flags[j // 8] >> (7 - (j % 8))) & 1):
                continue
            used += 1
            v = struct.unpack_from("<I", data, pos)[0]
            pos += 4
            key = f"prop{j}"
            if j == 0:
                props["id"] = v
            elif j == 4:
                props["name_text"] = const_blob(v).decode("utf-8", "replace")
            else:
                props[key] = v
        assert pos == off + length, f"行结构校验失败 @ row {i}"
        rows.append(props)

    doc = {
        "schema_version": 1,
        "source": "当前版本 EFFECT_CONF.bytes 结构化解码（schema 反推实验，E2）",
        "note": "结构 1395/1395 行校验通过；字段语义映射未完（prop1/2/8/9 待 aoe 对照）。"
                "数值载荷不在本表——服务端公式，引擎走描述锚定（feature_impl.yaml）。",
        "counts": {
            "rows": len(rows),
            "passive_100xxxx": sum(1 for r in rows if 1000000 <= r["id"] <= 1009999),
        },
        "rows": rows,
    }
    dst = out_dir / "EFFECT_CONF_current_structural.json"
    dst.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"EFFECT_CONF 结构化解码: {len(rows)} 行 "
          f"(被动 100xxxx: {doc['counts']['passive_100xxxx']}) → {dst}")
    names = [r for r in rows if r.get("name_text")]
    print(f"含文本名行: {len(names)}, 样例: {[(r['id'], r['name_text']) for r in names[:8]]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
