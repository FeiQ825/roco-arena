"""schema-free 扫描：在当前版本 Bin/ 表里定位 100xxxx 段被动效果表。

依据（docs/数据与解码.md，格式事实 E2）：
- BinDataCompressed footer 68B → data_table_offset/entries_count 给出行边界
- data_table Index 是序号不是行 id，行 id 在行数据里
- 目标表特征：行 id（或行头数值）密集落在 1000000~1009999（1004117/1004109/1005010 等已知锚点）

用法：python3 data_import/scan_bin_index.py <解包根或Bin根>
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

MAGIC = 0x53DF17BE


def footer_compressed(data: bytes) -> dict:
    keys = ["data_section_offset", "data_section_length", "entries_count", "struct_size",
            "data_table_offset", "data_table_entries_count", "constants_table_offset",
            "constants_table_entries_count", "constants_section_offset", "constants_section_length"]
    return dict(zip(keys, struct.unpack_from("<qqiqqiqiqq", data, len(data) - 68)))


def scan_file(path: Path) -> dict | None:
    data = path.read_bytes()
    if len(data) < 100 or struct.unpack_from("<I", data)[0] != MAGIC:
        return None
    try:
        f = footer_compressed(data)
    except struct.error:
        return None
    n = f["data_table_entries_count"]
    if not (0 < f["data_table_offset"] < len(data) - 68 and 0 < n < 200000):
        return None
    rows = []
    for i in range(n):
        _, length, off = struct.unpack_from("<Iiq", data, f["data_table_offset"] + i * 16)
        if 0 < length <= 65536 and 0 <= off < len(data):
            rows.append((off, length))
    if len(rows) < max(10, n // 2):
        return None
    # 行头扫描：每行前 16 字节里出现 100xxxx 段 u32（LE）的行数
    hits = 0
    anchor_rows: list[int] = []
    for off, length in rows:
        head = data[off:off + min(16, length)]
        found = False
        for j in range(0, max(1, len(head) - 3)):
            v = struct.unpack_from("<I", head, j)[0]
            if 1000000 <= v <= 1009999:
                found = True
                break
        if found:
            hits += 1
            if len(anchor_rows) < 6:
                anchor_rows.append(rows.index((off, length)) if False else off)
    return {"name": path.stem, "rows": len(rows), "hits": hits}


def main() -> int:
    root = Path(sys.argv[1])
    bin_root = root / "NRC" / "Content" / "ScriptC" / "Data" / "Bin"
    if not bin_root.is_dir():
        bin_root = root
    results = []
    names = []
    for sub in ("BinDataCompressed", "BinData"):
        d = bin_root / sub
        if not d.is_dir():
            continue
        for p in sorted(d.glob("*.bytes")):
            if "ROW" in p.stem:
                continue
            names.append(f"{sub}/{p.stem}")
            r = scan_file(p)
            if r:
                r["dir"] = sub
                results.append(r)
    print(f"表总数: {len(names)}")
    results.sort(key=lambda x: (-x["hits"], -x["rows"]))
    print("\n== 100xxxx 行头密度 Top15 ==")
    print(f"{'表名':<44} {'行数':>7} {'命中行':>7}")
    for r in results[:15]:
        print(f"{r['name']:<44} {r['rows']:>7} {r['hits']:>7}")
    print("\n== 全部表名 ==")
    for n in names:
        print(" ", n)
    return 0


if __name__ == "__main__":
    sys.exit(main())
