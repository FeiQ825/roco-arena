"""Protobuf wire-level parsing (no schema needed)."""

from __future__ import annotations

from typing import List, Tuple, Union

Field = Tuple[int, int, Union[int, bytes]]


def varint(b: bytes, p: int) -> tuple[int, int]:
    v = s = 0
    while p < len(b):
        c = b[p]
        p += 1
        v |= (c & 0x7F) << s
        if c < 0x80:
            return v, p
        s += 7
        if s > 63:
            raise ValueError("varint too long")
    raise ValueError("unterminated varint")


def parse_fields(b: bytes) -> Tuple[List[Field], int]:
    """Parse protobuf wire fields; returns (fields, bytes_consumed).

    Stops cleanly at the first invalid tag (e.g. tsf4g trailer).
    """
    fields: List[Field] = []
    p = 0
    n = len(b)
    while p < n:
        try:
            tag, p = varint(b, p)
        except ValueError:
            break
        fn, wt = tag >> 3, tag & 7
        if fn == 0 or fn > 200000:
            break
        try:
            if wt == 0:
                v, p = varint(b, p)
            elif wt == 1:
                v = b[p:p+8]
                if len(v) < 8:
                    break
                p += 8
            elif wt == 2:
                ln, p = varint(b, p)
                v = b[p:p+ln]
                if len(v) < ln:
                    break
                p += ln
            elif wt == 5:
                v = b[p:p+4]
                if len(v) < 4:
                    break
                p += 4
            else:
                break
        except ValueError:
            break
        fields.append((fn, wt, v))
    return fields, p


def find_blocks(fields: List[Field], field_number: int, path: str = "") -> List[tuple[str, int, Union[int, bytes]]]:
    """Collect every occurrence of ``field_number`` at any nesting depth."""
    out: List[tuple[str, int, Union[int, bytes]]] = []
    for fn, wt, v in fields:
        p = f"{path}.{fn}" if path else str(fn)
        if fn == field_number:
            out.append((p, wt, v))
        if wt == 2 and isinstance(v, (bytes, bytearray)):
            sub, consumed = parse_fields(bytes(v))
            if sub and consumed >= len(v) * 0.8:
                out.extend(find_blocks(sub, field_number, p + "{}"))
    return out
