"""Minimal pcap reader: classic pcap only (tcpdump -w), IPv4 TCP payloads.

Supports link types: EN10MB (1), LINUX_SLL (113), LINUX_SLL2 (276).
Output: ``{session_key: bytearray}`` where session_key is
``"c2s|<server_ip>"`` / ``"s2c|<server_ip>"`` concatenated in arrival order.

Note: no TCP sequence reassembly yet — arrival order worked for real captures;
frames that straddle segments are re-synced by the GCP magic scanner.
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Dict, Tuple


def _parse_ipv4_tcp(pkt: bytes) -> tuple[str, str, int, int, bytes] | None:
    if len(pkt) < 20 or (pkt[0] >> 4) != 4:
        return None
    ihl = (pkt[0] & 0x0F) * 4
    if pkt[9] != 6 or len(pkt) < ihl + 20:
        return None
    src = ".".join(str(b) for b in pkt[12:16])
    dst = ".".join(str(b) for b in pkt[16:20])
    tcp = pkt[ihl:]
    sport, dport = struct.unpack(">HH", tcp[0:4])
    payload = tcp[(tcp[12] >> 4) * 4:]
    return src, dst, sport, dport, payload


def read_tcp_streams(path: Path | str, port: int = 8195) -> Dict[str, bytearray]:
    """Read a pcap file and return per-direction TCP payloads for ``port``."""
    raw = Path(path).read_bytes()
    if len(raw) < 24:
        raise ValueError(f"pcap too small: {len(raw)} bytes")
    magic = raw[:4]
    if magic == b"\xd4\xc3\xb2\xa1":
        endian = "<"  # little-endian, microsecond
    elif magic == b"\xa1\xb2\xc3\xd4":
        endian = ">"
    elif magic in (b"\x4d\x3c\xb2\xa1", b"\xa1\xb2\x3c\x4d"):
        raise ValueError("pcapng not supported; save with tcpdump -w (classic pcap)")
    else:
        raise ValueError(f"not a pcap file: {magic.hex()}")
    # global header: magic(4) major(2) minor(2) thiszone(4) sigfigs(4) snaplen(4) network(4)
    _, _, _, _, _, _, network = struct.unpack(endian + "IHHIIII", raw[0:24])
    streams: Dict[str, bytearray] = {}
    pos = 24
    while pos + 16 <= len(raw):
        _, _, incl, _orig = struct.unpack(endian + "IIII", raw[pos:pos+16])
        pos += 16
        pkt = raw[pos:pos+incl]
        pos += incl
        if len(pkt) < 16:
            continue
        l3: bytes | None = None
        if network == 1:  # Ethernet
            if len(pkt) > 14:
                ethertype = struct.unpack(">H", pkt[12:14])[0]
                off = 14
                while ethertype in (0x8100, 0x88A8) and len(pkt) > off + 4:  # VLAN
                    ethertype = struct.unpack(">H", pkt[off+2:off+4])[0]
                    off += 4
                if ethertype == 0x0800:
                    l3 = pkt[off:]
        elif network == 276:  # LINUX_SLL2
            proto = struct.unpack(">H", pkt[0:2])[0]
            if proto == 0x0800:
                l3 = pkt[20:]
        elif network == 113:  # LINUX_SLL
            proto = struct.unpack(">H", pkt[14:16])[0]
            if proto == 0x0800:
                l3 = pkt[16:]
        elif network == 101:  # RAW
            l3 = pkt
        if l3 is None:
            continue
        parsed = _parse_ipv4_tcp(l3)
        if not parsed:
            continue
        src, dst, sport, dport, payload = parsed
        if port not in (sport, dport) or not payload:
            continue
        key = ("c2s|" + dst) if dport == port else ("s2c|" + src)
        streams.setdefault(key, bytearray()).extend(payload)
    return streams
