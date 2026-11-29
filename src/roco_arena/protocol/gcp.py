"""GCP (tsf4g) framing, session key extraction, AES-CBC decryption.

HEAD.base layout (21 bytes, big-endian) — verified against real traffic:
    0-1  magic 0x3366
    2-3  head_version
    4-6  body_version
    6-7  command (0x1002 ACK / 0x4013 DATA / 0x9001 heartbeat / ...)
    8    flag (0=uplink, 1=downlink)
    9-12 sequence
    13-16 hdr_len (HEAD total, base + extend)
    17-20 body_len
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Dict, List, Optional

from Crypto.Cipher import AES

MAGIC = b"\x33\x66"
FIXED_HDR = 21
CMD_ACK = 0x1002
CMD_DATA = 0x4013


@dataclass
class GcpFrame:
    command: int
    flag: int
    sequence: int
    hdr_len: int
    extend: bytes
    body: bytes

    @property
    def is_data(self) -> bool:
        return self.command == CMD_DATA


def deframe(buf: bytes | bytearray) -> List[GcpFrame]:
    """Scan a byte stream for GCP frames (magic-resync, no TCP reassembly)."""
    frames: List[GcpFrame] = []
    p = 0
    n = len(buf)
    while p + FIXED_HDR <= n:
        if buf[p:p+2] != MAGIC:
            p += 1
            continue
        cmd = struct.unpack(">H", buf[p+6:p+8])[0]
        hdr_len = struct.unpack(">I", buf[p+13:p+17])[0]
        body_len = struct.unpack(">I", buf[p+17:p+21])[0]
        if hdr_len < FIXED_HDR or hdr_len > 512 or body_len > 8_000_000:
            p += 1
            continue
        total = hdr_len + body_len
        if p + total > n:
            break  # trailing partial frame
        flag = buf[p+8]
        seq = struct.unpack(">I", buf[p+9:p+13])[0]
        extend = bytes(buf[p+FIXED_HDR:p+hdr_len])
        body = bytes(buf[p+hdr_len:p+total])
        frames.append(GcpFrame(cmd, flag, seq, hdr_len, extend, body))
        p += total
    return frames


def extract_session_keys(frames: List[GcpFrame]) -> Dict[str, bytes]:
    """Return ``{"<server_ip-ish label>": key}`` — key = HEAD.extend[2:18]."""
    keys: Dict[str, bytes] = {}
    for f in frames:
        if f.command == CMD_ACK and len(f.extend) >= 18:
            keys.setdefault("ack", f.extend[2:18])
    return keys


def decrypt_data(body: bytes, key: bytes) -> Optional[tuple[str, bytes]]:
    """Try the three candidate IV modes; return (mode, plaintext) or None.

    Real traffic (2026-11-28) matched ``embedded_iv`` exclusively.
    """
    if len(body) < 32 or len(body) % 16:
        return None
    candidates = (
        ("embedded_iv", body[:16], body[16:]),
        ("fixed_zero", b"\x00" * 16, body),
        ("fixed_0_15", bytes(range(16)), body),
    )
    for name, iv, ct in candidates:
        try:
            pt = AES.new(key, AES.MODE_CBC, iv).decrypt(ct)
        except ValueError:
            continue
        return name, pt
    return None


def decrypt_streams(streams: Dict[str, bytearray], key: bytes) -> Dict[str, List[tuple[int, bytes]]]:
    """Decrypt all DATA frames per stream.

    Returns ``{stream_key: [(opcode, protobuf_bytes), ...]}``.
    s2c plaintext layout: [2:4] opcode, [4:6] 0x55aa, [6:10] seq, [10:] payload.
    c2s plaintext layout: [6:8] opcode, payload from 14.
    """
    out: Dict[str, List[tuple[int, bytes]]] = {}
    for stream_key, buf in streams.items():
        direction = stream_key.split("|")[0]
        msgs: List[tuple[int, bytes]] = []
        for frame in deframe(bytes(buf)):
            if not frame.is_data:
                continue
            r = decrypt_data(frame.body, key)
            if not r:
                continue
            _, pt = r
            if direction == "s2c":
                if len(pt) >= 10 and pt[4:6] == b"\x55\xaa":
                    op = struct.unpack(">H", pt[2:4])[0]
                    msgs.append((op, pt[10:]))
            else:
                if len(pt) >= 14:
                    op = struct.unpack(">H", pt[6:8])[0]
                    msgs.append((op, pt[14:]))
        out[stream_key] = msgs
    return out
