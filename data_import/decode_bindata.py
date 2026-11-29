"""RocoBinData 解码器:把当前版本解包的 .bytes 配置表解码为 JSON。

按 CUE4Parse FRocoBinData(GameTypes/RocoKingdomWorld)的磁盘格式独立实现。
格式事实(来自 FRocoBinData.cs 的磁盘布局与 bin2json 的行为对照,均为格式事实):

- magic 0x53DF17BE。
- 三种形态由所在目录决定(格式本身无类型标记):
    BinLocalize/            → 本地化串表,footer 28B,产出 {"LocalizationStrings": {id: str}}
    BinData/                → 定长表,footer 56B,无 data table(行直接顺序排)
    BinDataCompressed/      → 压缩表,footer 68B,行由 data table 间接寻址
- 表尾(footer)为一段紧凑字段(小端):
    BinDataCompressed(68B): data_section_offset(i64) data_section_length(i64)
        entries_count(i32) struct_size(i64) data_table_offset(i64) data_table_entries_count(i32)
        constants_table_offset(i64) constants_table_entries_count(i32)
        constants_section_offset(i64) constants_section_length(i64)
    BinData(56B): 同上去掉 data_table 两项。
    BinLocalize(28B): constants_table_offset(i64) constants_table_entries_count(i32)
        constants_section_offset(i64) constants_section_length(i64)
- 表项(FRocoBinTable): Index(u32) Length(i32) Offset(i64),16 字节。
- 行数据:按 schema(BinConf/<名>.non,明文 JSON)读。行首 flags 位图 ceil(字段数/8) 字节,
  MSB 优先,位=0 表示该字段缺省、跳过;位=1 按字段类型读。
- 共享数据在常量区(constants):EString/EArray/EStruct 字段存 i32 引用(1-based),
  查 constants_table[引用-1] 得 (offset,length),跳过去读。
- ELocalizedString: i32 引用串表 id(1-based),在 BinLocalize/dev_CN/<名>.bytes 里查文本;
  没有配套串表时保留原始 id(负数/缺表原样保留,便于追溯)。
- 用法:
    python data_import/decode_bindata.py <解包根> [--out 输出目录] [--tables 名1,名2]
    解包根需含 <根>/NRC/Content/ScriptC/Data/Bin/{BinConf,BinDataCompressed,BinLocalize}
    默认输出到 <root>/decoded_current/<表名>.json
"""
from __future__ import annotations

import argparse
import json
import math
import struct
import sys
from pathlib import Path

MAGIC = 0x53DF17BE
FOOTER_SIZES = {"BinDataCompressed": 68, "BinData": 56, "BinLocalize": 28}


class TruncatedBin(ValueError):
    """只有数据段、没有表尾的残件,解不了也不算失败。"""


class _Reader:
    """FArchive 等价的小端定长读取。"""

    def __init__(self, data: bytes):
        self.data = data
        self.pos = 0
        self.length = len(data)

    def seek(self, pos: int) -> None:
        self.pos = pos

    def take(self, n: int) -> bytes:
        b = self.data[self.pos:self.pos + n]
        self.pos += n
        return b

    def _rd(self, fmt: str, size: int):
        v = struct.unpack_from(fmt, self.data, self.pos)[0]
        self.pos += size
        return v

    def u32(self) -> int: return self._rd("<I", 4)
    def i32(self) -> int: return self._rd("<i", 4)
    def u64(self) -> int: return self._rd("<Q", 8)
    def i64(self) -> int: return self._rd("<q", 8)
    def f32(self) -> float: return round(self._rd("<f", 4), 6)
    def byte(self) -> int:
        v = self.data[self.pos]
        self.pos += 1
        return v


def _read_table(r: _Reader, count: int) -> list[tuple[int, int, int]]:
    """FRocoBinTable: Index(u32) + Length(i32) + Offset(i64)。"""
    return [(r.u32(), r.i32(), r.i64()) for _ in range(count)]


def _footer(r: _Reader, t: str) -> dict:
    f = dict.fromkeys(
        ("data_section_offset", "data_section_length", "entries_count", "struct_size",
         "data_table_offset", "data_table_entries_count", "constants_table_offset",
         "constants_table_entries_count", "constants_section_offset", "constants_section_length"), 0)
    if t == "BinDataCompressed":
        f["data_section_offset"] = r.i64(); f["data_section_length"] = r.i64()
        f["entries_count"] = r.i32(); f["struct_size"] = r.i64()
        f["data_table_offset"] = r.i64(); f["data_table_entries_count"] = r.i32()
        f["constants_table_offset"] = r.i64(); f["constants_table_entries_count"] = r.i32()
        f["constants_section_offset"] = r.i64(); f["constants_section_length"] = r.i64()
    elif t == "BinData":
        f["data_section_offset"] = r.i64(); f["data_section_length"] = r.i64()
        f["entries_count"] = r.i32(); f["struct_size"] = r.i64()
        f["constants_table_offset"] = r.i64(); f["constants_table_entries_count"] = r.i32()
        f["constants_section_offset"] = r.i64(); f["constants_section_length"] = r.i64()
    elif t == "BinLocalize":
        f["constants_table_offset"] = r.i64(); f["constants_table_entries_count"] = r.i32()
        f["constants_section_offset"] = r.i64(); f["constants_section_length"] = r.i64()
    return f


class RocoBin:
    """单个 RocoBinData 文件的解码。"""

    def __init__(self, data: bytes, schema: dict | None, bin_type: str,
                 loc: "RocoBin | None" = None):
        r = _Reader(data)
        self.rows: dict[str, object] = {}
        self.loc_strings: dict[int, str] = {}
        self._const: list[tuple[int, int, int]] = []
        self._r = r

        if r.u32() != MAGIC:
            raise ValueError(f"magic 不符: {data[:4].hex()}")

        r.seek(r.length - FOOTER_SIZES[bin_type])
        f = _footer(r, bin_type)
        if any(not 0 <= f[k] < r.length for k in
               ("data_section_offset", "data_table_offset",
                "constants_table_offset", "constants_section_offset")):
            raise TruncatedBin("无表尾:文件只有数据段")
        # 全零 footer 不一定是合法表：有行/表项就必须有非零偏移
        if f["data_table_entries_count"] > 0 and f["data_table_offset"] <= 0:
            raise TruncatedBin("表项数>0 但 data_table_offset=0（疑似全零 footer）")
        if f["entries_count"] > 0 and f["data_section_offset"] <= 0:
            raise TruncatedBin("行数>0 但 data_section_offset=0（疑似全零 footer）")

        if f["constants_table_offset"] > 0:
            r.seek(f["constants_table_offset"])
            self._const = _read_table(r, f["constants_table_entries_count"])

        if bin_type == "BinLocalize":
            for i in range(f["constants_table_entries_count"]):
                _, length, offset = self._const[i]
                if length == 0:
                    continue
                r.seek(offset)
                self.loc_strings[i + 1] = r.take(length).decode("utf-8")
            return

        if bin_type == "BinDataCompressed":
            data_table = []
            if f["data_table_offset"] > 0:
                r.seek(f["data_table_offset"])
                data_table = _read_table(r, f["data_table_entries_count"])
            if not data_table:
                return
            r.seek(f["data_section_offset"])
            key = (schema or {}).get("UniqueKey") or "id"
            for i, (_, length, offset) in enumerate(data_table):
                if length == 0:
                    continue
                if offset != r.pos:
                    r.seek(offset)
                row = self._struct(schema, loc)
                self.rows[str(row.get(key, f"Unknown_{i}"))] = row
        else:  # BinData 定长表:行按 struct_size 顺序排,CUE4Parse 同样解不出行
            return

    # ---- 行内字段 ----
    def _string(self) -> str:
        r = self._r
        idx = r.u32()
        if idx == 0:
            return ""
        _, length, offset = self._const[idx - 1]
        saved = r.pos
        r.seek(offset)
        s = r.take(length).decode("utf-8")
        r.pos = saved
        return s

    def _array(self, prop: dict, loc, is_dynamic: bool):
        r = self._r
        ref = r.i32()
        if ref <= 0:
            return []
        _, length, offset = self._const[ref - 1]
        saved = r.pos
        r.seek(offset)
        elem_size = prop["Size"] if is_dynamic else 4
        out = [self._property(prop, loc) for _ in range(length // elem_size)]
        r.pos = saved
        return out

    def _property(self, prop: dict, loc):
        r = self._r
        t = prop["Type"]
        if t == "EUint32": return r.u32()
        if t == "EInt32": return r.i32()
        if t == "EInt64": return r.i64()
        if t == "EUint64": return r.u64()
        if t == "EFloat": return r.f32()
        if t == "EBool": return r.byte() != 0
        if t == "EString": return self._string()
        if t == "EStruct": return self._nested(prop["Struct"], loc)
        if t == "ELocalizedString":
            idx = r.i32()
            # 没有配套串表时保留原始 id(便于与 aoe/其他来源对 id 追溯),不伪装成空串
            if loc and idx in loc.loc_strings:
                return loc.loc_strings[idx]
            return idx
        raise ValueError(f"未知类型: {t}")

    def _struct(self, schema: dict, loc) -> dict:
        r = self._r
        props = schema["Properties"]
        flags = r.take(math.ceil(len(props) / 8))
        row: dict = {}
        for j, prop in enumerate(props):
            if not (flags[j // 8] & (1 << (7 - (j % 8)))):  # MSB 优先,0=缺省跳过
                continue
            dyn = prop.get("DynamicArray", False)
            if dyn or prop.get("ArrayDim") is not None:
                row[prop["Name"]] = self._array(prop, loc, dyn)
            else:
                row[prop["Name"]] = self._property(prop, loc)
        return row

    def _nested(self, schema: dict, loc) -> dict:
        r = self._r
        ref = r.i32()
        if ref <= 0:
            return {}
        _, _, offset = self._const[ref - 1]
        saved = r.pos
        r.seek(offset)
        row = self._struct(schema, loc)
        r.pos = saved
        return row


def classify(path: Path) -> str:
    p = str(path).replace("\\", "/")
    if "/BinLocalize/" in p:
        return "BinLocalize"
    if path.parent.name == "BinData":
        return "BinData"
    return "BinDataCompressed"


def is_rocobin(path: Path) -> bool:
    try:
        with open(path, "rb") as fh:
            return struct.unpack("<I", fh.read(4))[0] == MAGIC
    except (OSError, struct.error):
        return False


def decode(path: Path, bin_root: Path) -> dict:
    """解码单个 .bytes;串表/压缩表按需挂 BinConf schema 与 dev_CN 串表。"""
    data = path.read_bytes()
    bin_type = classify(path)
    if bin_type == "BinLocalize":
        return {"LocalizationStrings": RocoBin(data, None, bin_type).loc_strings}

    name = path.stem
    schema_path = bin_root / "BinConf" / f"{name}.non"
    if not schema_path.exists():
        raise FileNotFoundError(f"缺 schema: {schema_path}")
    schema = json.loads(schema_path.read_text(encoding="utf-8"))

    loc = None
    loc_path = bin_root / "BinLocalize" / "dev_CN" / f"{name}.bytes"
    if loc_path.exists():
        loc = RocoBin(loc_path.read_bytes(), None, "BinLocalize")
    return {"RocoDataRows": RocoBin(data, schema, bin_type, loc).rows}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="解码 RocoBinData .bytes → JSON")
    ap.add_argument("root", type=Path, help="解包根(含 NRC/Content/ScriptC/Data/Bin)")
    ap.add_argument("--out", type=Path, default=None, help="输出目录(默认 <root>/decoded_current)")
    ap.add_argument("--tables", default="", help="只解这些表(逗号分隔);默认全部有 schema 的")
    args = ap.parse_args(argv)

    bin_root = args.root / "NRC" / "Content" / "ScriptC" / "Data" / "Bin"
    if not bin_root.is_dir():
        # 允许直接传 Bin 根
        if (args.root / "BinConf").is_dir():
            bin_root = args.root
        else:
            sys.exit(f"找不到 Bin 根: {args.root}")
    out_dir = args.out or (args.root / "decoded_current")
    out_dir.mkdir(parents=True, exist_ok=True)

    only = {t.strip() for t in args.tables.split(",") if t.strip()}
    data_dir = bin_root / "BinDataCompressed"
    # 定长 BinData 目前没有解码实现：出现时必须显式告警，不能静默产出空表
    _raw_dir = bin_root / "BinData"
    if _raw_dir.is_dir() and any(_raw_dir.glob("*.bytes")):
        print("  !  发现 BinData 定长表：当前解码器未实现该分支（会跳过）")
    targets = []
    for f in sorted(data_dir.glob("*.bytes")):
        # 只跳过 ROW 变体（BinDataCompressed_ROW）；旧条件 "ROW" in stem 会误伤
        # GROW_*/THROW_*（子串含 ROW），导致 7 张表从未解码
        if "_ROW" in f.stem or not is_rocobin(f):
            continue
        if only and f.stem not in only:
            continue
        if (bin_root / "BinConf" / f"{f.stem}.non").exists():
            targets.append(f)

    ok, fails = 0, []
    for f in targets:
        try:
            result = decode(f, bin_root)
            dst = out_dir / f"{f.stem}.json"
            dst.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n",
                           encoding="utf-8")
            rows = result.get("RocoDataRows", {})
            print(f"  ok  {f.stem:<44} {len(rows)} 行")
            ok += 1
        except TruncatedBin as e:
            fails.append((f.stem, f"残件: {e}"))
        except Exception as e:  # 单表失败不拖累其余
            fails.append((f.stem, f"{type(e).__name__}: {e}"))

    for name, err in fails:
        print(f"  失败 {name}: {err}", file=sys.stderr)
    # 串表一并落盘(供后续表间引用)
    loc_dir = bin_root / "BinLocalize" / "dev_CN"
    loc_ok = 0
    if loc_dir.is_dir():
        for f in sorted(loc_dir.glob("*.bytes")):
            if not is_rocobin(f):
                continue
            try:
                result = decode(f, bin_root)
                (out_dir / "_loc" / f"{f.stem}.json").parent.mkdir(parents=True, exist_ok=True)
                (out_dir / "_loc" / f"{f.stem}.json").write_text(
                    json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
                loc_ok += 1
            except Exception as e:
                print(f"  串表失败 {f.stem}: {e}", file=sys.stderr)
    print(f"-> {out_dir}  表 {ok}/{len(targets)},串表 {loc_ok},失败 {len(fails)}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
