"""把 tcpdump -i any 写出的 Linux SLL2(linktype 276) pcap 转成 Ethernet(linktype 1),
供 gopacket 系工具(如 rocom-parse pcapdump)读取。SLL2 头 20 字节:
protocol(2BE,0x0800=IPv4) reserved(2) ifindex(4) pkttype(2) addr_len(2) addr(8)。
IPv6(0x86DD)/ARP 等按 EtherType 原样映射。用法:
    python data_import/sll2_to_eth.py in.pcap out.pcap
"""
import struct
import sys


def convert(src: str, dst: str) -> int:
    data = open(src, "rb").read()
    magic, _, _, tz, sig, snap, link = struct.unpack_from("<IHHiIII", data, 0)
    if link != 276:
        sys.exit(f"输入不是 SLL2(276): linktype={link}")
    out = bytearray(struct.pack("<IHHiIII", magic, 2, 4, tz, sig, snap, 1))
    n = 0
    off = 24
    while off + 16 <= len(data):
        ts_s, ts_us, incl, orig = struct.unpack_from("<IIII", data, off)
        if incl == 0 or off + 16 + incl > len(data):
            break
        pkt = data[off + 16:off + 16 + incl]
        if len(pkt) >= 20 and struct.unpack_from(">H", pkt, 0)[0] in (0x0800, 0x86DD, 0x0806):
            eth = b"\x00" * 6 + b"\x00" * 6 + pkt[0:2] + pkt[20:]
        else:
            eth = b"\x00" * 14 + pkt  # 非 IP 包保守原样塞(保留长度)
        out += struct.pack("<IIII", ts_s, ts_us, len(eth), orig)
        out += eth
        n += 1
        off += 16 + incl
    open(dst, "wb").write(out)
    return n


if __name__ == "__main__":
    print(convert(sys.argv[1], sys.argv[2]), "包转换完成 ->", sys.argv[2])
