"""Vídeo de prueba con GPS como el de una cámara de coche Novatek (Viofo A119S y muchas otras)."""
import struct
from pathlib import Path

from visorpericial.services.repair import boxes


def add_gps(src: Path, out: Path, points: list[tuple[int, float, float, float]], valid: str = "A") -> Path:
    """`points`: (segundo del día, latitud, longitud, km/h). Una caja «freeGPS» por punto y su tabla en «moov»."""
    d = src.read_bytes()
    parts = {k: (p, a, e) for k, p, a, e in boxes(d, 0, len(d))}
    p, a, e = parts[b"moov"]
    assert e == len(d), "el índice tiene que estar al final"

    def ddmm(v):
        v = abs(v)
        return int(v) * 100 + (v - int(v)) * 60

    data, table = b"", b""
    base = e + 16 + 8 * len(points)
    for sec, lat, lon, kmh in points:
        body = struct.pack("<48x6I", sec // 3600, sec // 60 % 60, sec % 60, 20, 12, 31) + (
            valid + ("N" if lat >= 0 else "S") + ("E" if lon >= 0 else "W")).encode() + b"\0"
        body += struct.pack("<4f", ddmm(lat), ddmm(lon), kmh / 1.852, 0.0)
        block = struct.pack(">I", 256) + b"freeGPS " + struct.pack("<I", 0x4C) + body[16:]
        block = block.ljust(256, b"\0")
        table += struct.pack(">II", base + len(data), 256)
        data += block
    gps = struct.pack(">I4sII", 16 + len(table), b"gps ", 0x101, len(points)) + table
    moov = struct.pack(">I4s", e - p + len(gps), b"moov") + gps + d[a:e]
    out.write_bytes(d[:p] + moov + data)
    return out
