"""Protocol parsing: pcap → TCP streams → GCP frames → AES plaintext → protobuf.

Verified against a real 2026-11-28 PVP capture (see docs/协议与面板.md):
* session key arrives in ``0x1002 ACK`` ``HEAD.extend[2:18]``
* ``0x4013 DATA`` uses AES-128-CBC with **embedded IV** (``body[:16]``);
  the other two candidate IV modes from community docs are implemented as
  fallbacks but never matched real traffic
* s2c plaintext: ``[2:4] opcode``, ``[4:6] = 0x55aa``, ``[6:10] seq``, ``[10:] protobuf``
* c2s plaintext: ``[6:8] opcode``, body from offset 14
"""

from .pcap import read_tcp_streams
from .gcp import deframe, extract_session_keys, decrypt_data, GcpFrame
from .pbwire import parse_fields, varint
from .battle import BattleCapture, decode_battle

__all__ = [
    "read_tcp_streams", "deframe", "extract_session_keys", "decrypt_data",
    "GcpFrame", "parse_fields", "varint", "BattleCapture", "decode_battle",
]
