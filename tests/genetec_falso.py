"""Escribe grabaciones .g64 como las describe el lector de VLC (modules/demux/g64rtp.c), para las pruebas."""
import struct

TICKS = 0x01D9172C4C2A22D0  # 24/12/2022 00:11:40,797 UTC, el ejemplo de los comentarios de VLC


def nals(annexb: bytes) -> list[bytes]:
    out, i = [], annexb.find(b"\0\0\1")
    while i >= 0:
        j = annexb.find(b"\0\0\1", i + 3)
        out.append(annexb[i + 3:j if j >= 0 else len(annexb)].rstrip(b"\0") if j >= 0 else annexb[i + 3:])
        i = j
    return out


class Rtp:
    def __init__(self, hevc=False, mtu=1400, extension=False):
        self.seq, self.hevc, self.mtu, self.ext = 65000, hevc, mtu, extension

    def packet(self, payload: bytes, ts: int, pt=96, mark=False) -> bytes:
        self.seq = (self.seq + 1) & 0xFFFF
        head = struct.pack(">BBHII", 0x90 if self.ext else 0x80, pt | (0x80 if mark else 0), self.seq, ts & 0xFFFFFFFF, 7)
        return head + (struct.pack(">HH", 0xABAC, 1) + b"1234" if self.ext else b"") + payload

    def picture(self, units: list[bytes], ts: int) -> list[bytes]:
        out, small = [], []
        n = 2 if self.hevc else 1
        for k, u in enumerate(units):
            last = k == len(units) - 1
            if len(u) < 200 and not last:
                small.append(u)  # los parámetros, juntos en un solo paquete
                continue
            if small:
                head = b"\x60\x01" if self.hevc else b"\x78"
                out.append(self.packet(head + b"".join(struct.pack(">H", len(x)) + x for x in small), ts))
                small = []
            if len(u) <= self.mtu:
                out.append(self.packet(u, ts, mark=last))
                continue
            body, kind = u[n:], (u[0] >> 1) & 63 if self.hevc else u[0] & 31
            parts = [body[i:i + self.mtu] for i in range(0, len(body), self.mtu)]
            for i, part in enumerate(parts):
                fu = (0x80 if i == 0 else 0) | (0x40 if i == len(parts) - 1 else 0) | kind
                head = bytes([u[0] & 0x81 | 49 << 1, u[1], fu]) if self.hevc else bytes([u[0] & 0xE0 | 28, fu])
                out.append(self.packet(head + part, ts, mark=last and i == len(parts) - 1))
        return out


def unit(packets: list[bytes], ticks: int, key=False, kind=0x1F) -> bytes:
    body = b"".join(struct.pack(">BBHH", 0, kind, len(p), 0) + p for p in packets)
    size = len(body) + 12
    return struct.pack("<QBI", ticks, 4 if key else 0, size) + packets[0][:11] + b"\x30" + body + struct.pack("<I", size + 13)


def header(title="Cámara 3", version=5) -> bytes:
    def meta(text):
        t = text.encode("utf-16-le")
        return bytes(range(16)) + struct.pack("<I", len(t) // 2) + t
    h = b"Genetec Omnicast Archive  " + str(version).encode()
    h = h.ljust(30, b"\0") + b"\0" * 60 + meta(title)
    if version >= 5:
        h += meta("Archiver") + bytes(48)
    return h + bytes(12 if version >= 5 else 10) + b"\xff" * 4


def ending(index: list[tuple[int, int]]) -> bytes:
    meta = b"\xff" * 8 + struct.pack("<I", 57) + bytes(13) + bytes(57)
    body = b"\xff" * 8 + b"".join(struct.pack("<QQH", t, o, 0) for t, o in index) + b"\0\0"
    return meta + struct.pack("<I", len(meta)) + body + struct.pack("<I", len(body))


def write(path, pictures, hevc=False, audio=(), jitter=0, title="Cámara 3", **kw):
    """`pictures`: (NALs, segundo, ¿clave?). `audio`: trozos de 160 bytes, uno cada 20 ms."""
    r, a = Rtp(hevc, **kw), Rtp()
    events = [(t + (jitter if i % 3 == 1 else 0), "v", u, t, k) for i, (u, t, k) in enumerate(pictures)]
    events += [(i * .02 + .5, "a", x, i, True) for i, x in enumerate(audio)]
    out, index = bytearray(header(title)), []
    for got, what, data, t, key in sorted(events, key=lambda e: e[0]):
        ticks = TICKS + round(got * 1e7)
        if what == "v":
            if key:
                index.append((ticks, len(out)))
            out += unit(r.picture(data, 0xFFFF0000 + round(t * 90000)), ticks, key, 0x3D if hevc else 0x1F)
        else:
            out += unit([a.packet(data, 1000 + 160 * t, pt=0)], ticks, kind=0xD2)
    path.write_bytes(bytes(out) + ending(index))
    return path
