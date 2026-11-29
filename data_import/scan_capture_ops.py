"""扫描抓包：opcode 统计 + 定位“完整精灵数据”结构。

用途：对手 panel / 技能在新场景（匹配预览、观战、结算）抓包后，先跑这个脚本
定位承载 `attribute_info` 六维的 opcode，再决定是否接入 `protocol/battle.py`。

用法::

    python3 data_import/scan_capture_ops.py PCAP
    python3 data_import/scan_capture_ops.py PCAP --op 0x1346
    python3 data_import/scan_capture_ops.py PCAP --find-attr
    python3 data_import/scan_capture_ops.py PCAP --find-varint 7050250

真实抓包只读本地，不要把 pcap 或含昵称/账号的转储提交到仓库。
"""

from __future__ import annotations

import argparse
import collections
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from roco_arena.protocol import read_tcp_streams  # noqa: E402
from roco_arena.protocol.battle import OPCODE_NAMES  # noqa: E402
from roco_arena.protocol.gcp import (decrypt_streams, deframe,  # noqa: E402
                                     extract_session_keys)
from roco_arena.protocol.pbwire import parse_fields  # noqa: E402

Field = Tuple[int, int, object]


def iter_s2c(path: str) -> Iterable[Tuple[int, bytes]]:
    """返回解密后的 s2c 消息（只取消息数最多的一条流，规避 VPN 双流重复）。"""
    streams = read_tcp_streams(path)
    frames = []
    for buf in streams.values():
        frames.extend(deframe(bytes(buf)))
    keys = extract_session_keys(frames)
    if not keys:
        return
    key = next(iter(keys.values()))
    best: Optional[Tuple[str, List[Tuple[int, bytes]]]] = None
    for skey, buf in streams.items():
        if not skey.startswith("s2c"):
            continue
        msgs = decrypt_streams({skey: bytes(buf)}, key)[skey]
        if best is None or len(msgs) > len(best[1]):
            best = (skey, msgs)
    if best is None:
        return
    for op, pb in best[1]:
        yield op, bytes(pb)


def cmd_stats(msgs: List[Tuple[int, bytes]]) -> None:
    counts = collections.Counter(op for op, _ in msgs)
    lengths: Dict[int, List[int]] = collections.defaultdict(list)
    for op, pb in msgs:
        lengths[op].append(len(pb))
    for op, n in counts.most_common():
        ls = lengths[op]
        name = OPCODE_NAMES.get(op, "?")
        print(f"{op:#06x} {name:15s} n={n:5d} len {min(ls)}..{max(ls)}")


def _fields(data: bytes) -> List[Field]:
    try:
        return parse_fields(data)[0]
    except Exception:
        return []


def _attr_six(data: bytes) -> Optional[List[Dict[int, int]]]:
    """识别 attribute_info：6 个子消息，每维含 1=race / 2=talent / 3=base / 6=effort。"""
    subs = [bytes(v) for f, w, v in _fields(data) if w == 2]
    if len(subs) != 6:
        return None
    out: List[Dict[int, int]] = []
    for sub in subs:
        d = {f: v for f, w, v in _fields(sub) if w == 0}
        if not all(k in d for k in (1, 2, 3, 6)):
            return None
        if not (1 <= int(d[3]) <= 2000):  # base_value 合理区间
            return None
        out.append({k: int(v) for k, v in d.items() if isinstance(v, int)})
    return out


def _walk_attr(data: bytes, op: int, idx: int, path: str = "", depth: int = 0) -> None:
    if depth > 6:
        return
    for f, w, v in _fields(data):
        if w != 2:
            continue
        b = bytes(v)
        if len(b) < 8 or len(b) > 20000:
            continue
        p = f"{path}.{f}" if path else str(f)
        six = _attr_six(b)
        if six is not None:
            flat = [f"{d.get(1)}/{d.get(2)}/{d.get(3)}/{d.get(6)}" for d in six]
            print(f"msg#{idx} op={op:#06x} path={p} panel=" + " ".join(flat))
        _walk_attr(b, op, idx, p, depth + 1)


def cmd_find_attr(msgs: List[Tuple[int, bytes]]) -> None:
    for i, (op, pb) in enumerate(msgs):
        _walk_attr(pb, op, i)


def _walk_varint(data: bytes, op: int, idx: int, want: set, path: str = "", depth: int = 0) -> None:
    if depth > 8:
        return
    for f, w, v in _fields(data):
        if w == 0 and isinstance(v, int) and v in want:
            print(f"msg#{idx} op={op:#06x} path={path}.{f} value={v}")
        elif w == 2:
            b = bytes(v)
            if 2 <= len(b) <= 20000:
                p = f"{path}.{f}" if path else str(f)
                _walk_varint(b, op, idx, want, p, depth + 1)


def cmd_find_varint(msgs: List[Tuple[int, bytes]], want: set) -> None:
    for i, (op, pb) in enumerate(msgs):
        _walk_varint(pb, op, i, want)


def cmd_dump_1346(pb: bytes) -> None:
    """0x1346：批量精灵数据；field4 是 repeated group。"""
    top = {f: v for f, w, v in _fields(pb) if w == 0}
    print(f"top={top}")
    f4 = next((bytes(v) for f, w, v in _fields(pb) if f == 4 and w == 2), b"")
    groups = [bytes(v) for f, w, v in _fields(f4) if w == 2]
    for i, g in enumerate(groups):
        fields = _fields(g)
        d = {f: v for f, w, v in fields if w == 0}
        skills: List[int] = []
        f12 = next((bytes(v) for f, w, v in fields if f == 12 and w == 2), b"")
        for _, w2, v2 in _fields(f12):
            if w2 != 2:
                continue
            sub = {f: v for f, w, v in _fields(bytes(v2)) if w == 0}
            if isinstance(sub.get(1), int):
                skills.append(sub[1])
        f14 = next((bytes(v) for f, w, v in fields if f == 14 and w == 2), b"")
        six = _attr_six(f14) if f14 else None
        panel = ""
        if six:
            panel = " ".join(f"{d.get(3)}" for d in six)
        print(f" {i:2d} petbase={d.get(15) or d.get(42)} lv={d.get(10)} "
              f"nature={d.get(7)} blood={d.get(47)} skills={skills[:6]} "
              f"panel={panel}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("pcap")
    ap.add_argument("--op", help="只处理该 opcode，如 0x1346")
    ap.add_argument("--find-attr", action="store_true", help="找含六维 attribute_info 的包")
    ap.add_argument("--find-varint", help="找包含该数值的字段（逗号分隔）")
    args = ap.parse_args()

    msgs = list(iter_s2c(args.pcap))
    if not msgs:
        raise SystemExit("没有可解密的 s2c 消息")
    if args.find_attr:
        cmd_find_attr(msgs)
        return
    if args.find_varint:
        want = {int(x, 0) for x in args.find_varint.split(",")}
        cmd_find_varint(msgs, want)
        return
    if args.op:
        op = int(args.op, 0)
        for op2, pb in msgs:
            if op2 == op:
                if op == 0x1346:
                    cmd_dump_1346(pb)
                else:
                    print(f"op={op:#06x} len={len(pb)}")
        return
    cmd_stats(msgs)


if __name__ == "__main__":
    main()
