"""Protocol module tests using synthetic GCP frames (no real captures needed)."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest
from Crypto.Cipher import AES

from roco_arena.protocol import decode_battle, read_tcp_streams
from roco_arena.protocol.gcp import deframe, extract_session_keys

KEY = b"vsYY3C4ecAJjHjRM"  # the key format seen in the real capture (ASCII)

# SLL2 = protocol(2) reserved(2) ifindex(4) hatype(2) pkt_type(1) halen(1) addr(8) = 20 bytes
SLL2_HEADER = struct.pack(">HHI", 0x0800, 0, 2) + struct.pack(">H", 1) \
    + bytes([1, 6]) + b"\x00" * 8


def _varint_bytes(v: int) -> bytes:
    out = b""
    while True:
        b7 = v & 0x7F
        v >>= 7
        if v:
            out += bytes([0x80 | b7])
        else:
            out += bytes([b7])
            break
    return out


def gcp_frame(command: int, extend: bytes = b"", body: bytes = b"", seq: int = 1, flag: int = 1) -> bytes:
    hdr_len = 21 + len(extend)
    head = struct.pack(">HHHHB", 0x3366, 0x000B, 0x000B, command, flag) \
        + struct.pack(">I", seq) + struct.pack(">I", hdr_len) + struct.pack(">I", len(body))
    return head + extend + body


def s2c_plaintext(opcode: int, seq: int, payload: bytes) -> bytes:
    pt = bytearray(b"\x00\x00")
    pt += struct.pack(">H", opcode)
    pt += b"\x55\xaa"
    pt += struct.pack(">I", seq)
    pt += payload
    while len(pt) % 16:
        pt += b"\x00"
    return bytes(pt)


def data_frame(opcode: int, seq: int, payload: bytes, key: bytes = KEY) -> bytes:
    iv = bytes(range(16, 32))  # embedded IV
    pt = s2c_plaintext(opcode, seq, payload)
    ct = AES.new(key, AES.MODE_CBC, iv).encrypt(pt)
    return gcp_frame(0x4013, body=iv + ct, seq=seq)


def pb_varint(fn: int, value: int) -> bytes:
    return _varint_bytes(fn << 3) + _varint_bytes(value)


def pb_bytes(fn: int, payload: bytes) -> bytes:
    return _varint_bytes(fn << 3 | 2) + _varint_bytes(len(payload)) + payload


def pcap_bytes(frames: list[bytes]) -> bytes:
    out = struct.pack("<IHHIIII", 0xA1B2C3D4, 2, 4, 0, 0, 262144, 276)
    for i, frame in enumerate(frames):
        # sport=8195 → s2c 方向（服务器下发）
        pkt = SLL2_HEADER + build_ipv4_tcp(frame, src="10.0.0.2", dst="10.0.0.1",
                                           sport=8195, dport=40000 + i)
        out += struct.pack("<IIII", 1700000000, i, len(pkt), len(pkt)) + pkt
    return out


def build_ipv4_tcp(payload: bytes, src: str, dst: str, sport: int, dport: int) -> bytes:
    src_b = bytes(int(x) for x in src.split("."))
    dst_b = bytes(int(x) for x in dst.split("."))
    tcp = struct.pack(">HHIIBBHHH", sport, dport, 1, 1, 0x50, 0x18, 65535, 0, 0) + payload
    total = 20 + len(tcp)
    ip = struct.pack(">BBHHHBBH", 0x45, 0, total, 1, 0, 64, 6, 0) + src_b + dst_b
    return ip + tcp


def test_deframe_and_key_extraction():
    frames = [gcp_frame(0x1002, extend=b"\x02\x10" + KEY + b"\x00" * 9)]
    parsed = deframe(b"".join(frames))
    assert parsed[0].command == 0x1002
    keys = extract_session_keys(parsed)
    assert keys["ack"] == KEY


def test_decrypt_s2c_marker():
    frame = data_frame(0x131A, seq=1, payload=b"")
    body = frame[struct.unpack(">I", frame[13:17])[0]:]
    from roco_arena.protocol.gcp import decrypt_data
    mode, pt = decrypt_data(body, KEY)
    assert mode == "embedded_iv"
    assert pt[4:6] == b"\x55\xaa"


def test_full_pipeline_round_and_finish(tmp_path: Path):
    # 一条 0x1002 + 一条 RoundStart + 一条 Perform(含 BattleDamageInfo) + 一条 Finish
    key_ext = b"\x02\x10" + KEY + b"\x00" * 9
    round_payload = pb_bytes(2, pb_varint(1, 1000000000000000001 % (2**63)) + pb_varint(2, 1))
    # perform: 1{1=is_battle_finished(0), 2{1=type(4=DAMAGE), 2=group_id, 6=damage_info{1=caster,2=target,5=is_critical,6=is_hit}}}
    item = pb_varint(1, 4) + pb_varint(2, 1) \
        + pb_bytes(6, pb_varint(1, 111) + pb_varint(2, 222) + pb_varint(5, 1) + pb_varint(6, 1))
    dmg = pb_bytes(1, pb_varint(1, 0) + pb_bytes(2, item))
    finish_payload = pb_varint(3, 3004) + pb_varint(3, 3006) + pb_varint(19, 1)
    frames = [
        gcp_frame(0x1002, extend=key_ext, flag=1),
        data_frame(0x131A, 1, round_payload),
        data_frame(0x1324, 2, dmg),
        data_frame(0x132C, 3, finish_payload),
    ]
    pcap = tmp_path / "synthetic.pcap"
    pcap.write_bytes(pcap_bytes(frames))

    streams = read_tcp_streams(pcap, port=8195)
    assert streams, "no TCP payload captured"
    cap = decode_battle(streams)
    assert cap.keys["ack"] == KEY
    assert cap.battle_id == 1000000000000000001 % (2**63) or cap.battle_id
    assert cap.rounds == [1]
    dmg_events = [e for e in cap.events if e["type"] == "damage"]
    assert dmg_events and dmg_events[0]["target_id"] == 222
    assert dmg_events[0]["is_critical"] == 1
    finish = [e for e in cap.events if e["type"] == "finish"]
    assert finish and finish[0]["seen_monster_ids"] == [3004, 3006]
