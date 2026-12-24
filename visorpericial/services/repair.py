"""Reparar vídeos MP4 y MOV sin índice (0.16.0).

Un MP4 lleva al final (a veces al principio) un índice, «moov», que dice qué códec usa y dónde está cada fotograma. Si la
cámara se apaga de golpe o la copia se corta, el índice no llega a escribirse y ningún programa abre el archivo, aunque el
vídeo esté dentro. Aquí se vuelve a hacer:

- Si el índice existe pero está fuera de sitio, se usa el que escribió la cámara: tiempos exactos.
- Si no existe, se recorren los datos fotograma a fotograma y se crea uno nuevo. Hace falta saber cómo graba la cámara:
  se toma de otro vídeo sano suyo («referencia») o, si no lo hay, de los datos que algunas cámaras repiten dentro del
  propio vídeo (entonces no se recupera el sonido y hay que indicar la frecuencia).

Los bytes de imagen y sonido se copian tal cual. El original solo se lee. Los tiempos se reconstruyen con la cadencia de
la referencia y la copia lo lleva anotado (dvr.TIMES_TAG), como las de los grabadores."""
from __future__ import annotations

import mmap
import os
import re
import shutil
import struct
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .aac import Sizer, rate_index_of

EXTS = (".mp4", ".mov", ".m4v", ".3gp", ".qt")
_TOP = {b"ftyp", b"moov", b"mdat", b"free", b"skip", b"wide", b"moof", b"styp", b"sidx", b"uuid", b"pnot", b"udta"}
_CONTAINERS = {b"moov", b"trak", b"mdia", b"minf", b"stbl", b"edts", b"udta"}
MAX_NAL = 32 << 20
_PCM = {b"sowt": 2, b"twos": 2, b"raw ": 1, b"in24": 3, b"alaw": 1, b"ulaw": 1, b"lpcm": 0, b"ipcm": 0}


class NotRepairable(RuntimeError):
    pass


# --------------------------------------------------------------------------- cajas

def boxes(d, start: int, end: int):
    """(tipo, inicio, inicio del contenido, final) de cada caja; se detiene en la primera que no es creíble."""
    p = start
    while p + 8 <= end:
        size, kind = struct.unpack_from(">I4s", d, p)
        head = 8
        if size == 1 and p + 16 <= end:
            size, head = struct.unpack_from(">Q", d, p + 8)[0], 16
        elif size == 0:
            size = end - p
        if size < head or p + size > end:
            return
        yield kind, p, p + head, p + size
        p += size


def _child(d, box, *names):
    """(inicio del contenido, final) de la caja anidada `names` dentro de `box`, o None."""
    for name in names:
        box = next(((a, e) for k, _p, a, e in boxes(d, *box) if k == name), None)
        if box is None:
            return None
    return box


def _box(kind: bytes, *parts: bytes) -> bytes:
    body = b"".join(parts)
    return struct.pack(">I4s", 8 + len(body), kind) + body


def _full(kind: bytes, *parts: bytes, version: int = 0, flags: int = 0) -> bytes:
    return _box(kind, struct.pack(">I", version << 24 | flags), *parts)


def looks_mp4(head: bytes) -> bool:
    return head[4:8] in _TOP


# --------------------------------------------------------------------------- lectura de bits

class _Bits:
    def __init__(self, nal: bytes):
        self.b = nal.replace(b"\0\0\3", b"\0\0")
        self.v, self.n, self.p = int.from_bytes(self.b, "big"), len(self.b) * 8, 0

    def u(self, n: int) -> int:
        self.p += n
        if self.p > self.n:
            raise ValueError
        return self.v >> (self.n - self.p) & ((1 << n) - 1)

    def ue(self) -> int:
        z = 0
        while not self.u(1):
            z += 1
            if z > 31:
                raise ValueError
        return (1 << z) - 1 + (self.u(z) if z else 0)

    def se(self) -> int:
        k = self.ue()
        return (k + 1) // 2 if k & 1 else -(k // 2)


def _skip_scaling(b: _Bits, n: int):
    last = nxt = 8
    for _ in range(n):
        if nxt:
            nxt = (last + b.se() + 256) % 256
        last = nxt or last


def _h264_sps(nal: bytes) -> dict:
    b = _Bits(nal[1:])
    profile = b.u(8)
    b.u(16)
    s = {"id": b.ue(), "colour_plane": 0}
    chroma = 1
    if profile in (100, 110, 122, 244, 44, 83, 86, 118, 128, 138, 139, 134):
        chroma = b.ue()
        if chroma == 3:
            s["colour_plane"] = b.u(1)
        b.ue(), b.ue(), b.u(1)
        if b.u(1):
            for i in range(8 if chroma != 3 else 12):
                if b.u(1):
                    _skip_scaling(b, 16 if i < 6 else 64)
    s["frame_num"] = b.ue() + 4
    s["poc_type"] = b.ue()
    if s["poc_type"] == 0:
        s["poc_lsb"] = b.ue() + 4
    elif s["poc_type"] == 1:
        b.u(1), b.se(), b.se()
        for _ in range(b.ue()):
            b.se()
    b.ue(), b.u(1)
    w, h = b.ue() + 1, b.ue() + 1
    s["frame_only"] = b.u(1)
    if not s["frame_only"]:
        b.u(1)
    b.u(1)
    crop = [0, 0, 0, 0]
    if b.u(1):
        crop = [b.ue() for _ in range(4)]
    cx, cy = (2, 2) if chroma == 1 else (2, 1) if chroma == 2 else (1, 1)
    rows = 2 - s["frame_only"]
    s["w"] = w * 16 - (crop[0] + crop[1]) * cx
    s["h"] = h * 16 * rows - (crop[2] + crop[3]) * cy * rows
    s["mbs"] = w * h * rows
    try:  # frecuencia, si la declara
        if b.u(1):
            if b.u(1) and b.u(8) == 255:
                b.u(32)
            if b.u(1):
                b.u(1)
            if b.u(1):
                b.u(4)
                if b.u(1):
                    b.u(24)
            if b.u(1):
                b.ue(), b.ue()
            if b.u(1):
                tick, scale = b.u(32), b.u(32)
                if tick and 1 <= scale / tick / 2 <= 300:
                    s["fps"] = scale / tick / 2
    except ValueError:
        pass
    return s


def _hevc_sps(nal: bytes) -> dict:
    b = _Bits(nal[2:])
    b.u(4)
    layers = b.u(3)
    b.u(1)
    ptl = [b.u(8) for _ in range(12)]
    flags = [(b.u(1), b.u(1)) for _ in range(layers)]
    if layers:
        b.u(2 * (8 - layers))
    for prof, lev in flags:
        b.u(88 * prof + 8 * lev)
    s = {"id": b.ue(), "ptl": bytes(ptl), "layers": layers, "colour_plane": 0}
    s["chroma"] = b.ue()
    if s["chroma"] == 3:
        s["colour_plane"] = b.u(1)
    w, h = b.ue(), b.ue()
    crop = [b.ue() for _ in range(4)] if b.u(1) else [0, 0, 0, 0]
    cx, cy = {1: (2, 2), 2: (2, 1)}.get(s["chroma"], (1, 1))
    s["w"], s["h"] = w - (crop[0] + crop[1]) * cx, h - (crop[2] + crop[3]) * cy
    s["bits"] = (b.ue(), b.ue())
    s["poc_lsb"] = b.ue() + 4
    return s


class VideoCodec:
    """Reconoce los trozos (NAL) de H.264 o H.265 y dice a qué fotograma pertenecen."""

    def __init__(self, hevc: bool, length_size: int = 4):
        self.hevc, self.ls = hevc, length_size
        self.sps: dict[int, dict] = {}
        self.pps: dict[int, dict] = {}
        self.raw: dict[tuple[int, int], bytes] = {}   # (tipo, id) -> NAL, tal como se leyó por primera vez

    def add_params(self, nal: bytes) -> bool:
        """Apunta un SPS, PPS o VPS. False si no se entiende."""
        try:
            if self.hevc:
                t = nal[0] >> 1 & 63
                if t == 33:
                    s = _hevc_sps(nal)
                    if s["id"] > 15 or not 16 <= s["w"] <= 16384 or not 16 <= s["h"] <= 16384 or s["poc_lsb"] > 16:
                        return False
                    self.sps[s["id"]] = s
                    self.raw.setdefault((33, s["id"]), nal)
                elif t == 34:
                    b = _Bits(nal[2:])
                    pid, sid = b.ue(), b.ue()
                    if pid > 63 or sid > 15:
                        return False
                    self.pps[pid] = {"sps": sid, "dependent": b.u(1), "output": b.u(1), "extra": b.u(3)}
                    self.raw.setdefault((34, pid), nal)
                elif t == 32:
                    self.raw.setdefault((32, nal[2] >> 4), nal)
            else:
                t = nal[0] & 31
                if t == 7:
                    s = _h264_sps(nal)
                    if s["id"] > 31 or not 16 <= s["w"] <= 16384 or not 16 <= s["h"] <= 16384 or s["poc_type"] > 2 \
                            or s["frame_num"] > 16 or s.get("poc_lsb", 4) > 16:
                        return False
                    self.sps[s["id"]] = s
                    self.raw.setdefault((7, s["id"]), nal)
                elif t == 8:
                    b = _Bits(nal[1:])
                    pid, sid = b.ue(), b.ue()
                    if pid > 255 or sid > 31:
                        return False
                    b.u(1)
                    self.pps[pid] = {"sps": sid, "pic_order": b.u(1)}
                    self.raw.setdefault((8, pid), nal)
            return True
        except (ValueError, IndexError):
            return False

    def nal(self, d, p: int, end: int, learn: bool = False) -> tuple[int, dict] | None:
        """(final, datos) del NAL cuya longitud empieza en p; None si ahí no hay uno creíble."""
        a = p + self.ls
        if a + 3 > end:
            return None
        n = int.from_bytes(d[p:a], "big")
        if n < 2 or n > MAX_NAL or a + n > end:
            return None
        head = bytes(d[a:a + min(n, 40)])
        info = self._hevc(head, n) if self.hevc else self._h264(head, n)
        if info is None:
            return None
        if info["params"]:
            if n > 1024:
                return None
            nal = bytes(d[a:a + n])
            if learn:
                if not self.add_params(nal):
                    return None
            elif not VideoCodec(self.hevc).add_params(nal):
                return None
        return a + n, info

    def _h264(self, h: bytes, n: int) -> dict | None:
        ref, t = h[0] >> 5, h[0] & 31
        if h[0] & 0x80 or t not in (1, 5, 6, 7, 8, 9, 10, 11, 12):
            return None
        out = {"params": t in (7, 8), "slice": False, "first": False, "key": False, "poc": None, "tail": t in (10, 11, 12)}
        if t in (6, 9, 10, 11, 12):
            if ref or (t == 9 and (n != 2 or h[1] & 0x1F != 0x10)) or (t == 6 and (n > 1 << 18 or h[1] > 206)):
                return None
            return out
        if t in (7, 8):
            return out if ref else None
        if t == 5 and not ref or n < 4:
            return None
        try:
            b = _Bits(h[1:])
            first, kind, pid = b.ue(), b.ue(), b.ue()
            pps = self.pps.get(pid)
            s = self.sps.get(pps["sps"]) if pps else None
            if kind > 9 or s is None or first >= s["mbs"] or (t == 5 and kind % 5 not in (2, 4)):
                return None
            if s["colour_plane"]:
                b.u(2)
            num, field_, bottom = b.u(s["frame_num"]), 0, 0
            if not s["frame_only"]:
                field_ = b.u(1)
                bottom = b.u(1) if field_ else 0
            if t == 5:
                if b.ue() > 65535:
                    return None
            poc = b.u(s["poc_lsb"]) if s["poc_type"] == 0 else None
        except (ValueError, KeyError):
            return None
        out.update(slice=True, first=first == 0, at=first, key=t == 5, reset=t == 5, poc=poc, bits=s.get("poc_lsb"),
                   field=(num, bottom) if field_ else None)
        return out

    def _hevc(self, h: bytes, n: int) -> dict | None:
        t, layer, tid = h[0] >> 1 & 63, (h[0] & 1) << 5 | h[1] >> 3, h[1] & 7
        if h[0] & 0x80 or layer or not tid or not (t <= 9 or 16 <= t <= 21 or 32 <= t <= 40):
            return None
        out = {"params": t in (32, 33, 34), "slice": False, "first": False, "key": False, "poc": None,
               "tail": t in (36, 37, 38, 40)}
        if t >= 32:
            if t == 35 and (n != 3 or h[2] & 0x1F != 0x10):
                return None
            return None if t in (39, 40) and n > 1 << 18 else out
        if n < 6:
            return None
        try:
            b = _Bits(h[2:])
            first = b.u(1)
            irap = t >= 16
            if irap:
                b.u(1)
            pps = self.pps.get(b.ue())
            s = self.sps.get(pps["sps"]) if pps else None
            if s is None or (irap and tid != 1):
                return None
            poc = None
            if first:
                b.u(pps["extra"])
                if b.ue() > 2:
                    return None
                if pps["output"]:
                    b.u(1)
                if s["colour_plane"]:
                    b.u(2)
                poc = 0 if t in (19, 20) else b.u(s["poc_lsb"])
        except (ValueError, KeyError):
            return None
        out.update(slice=True, first=bool(first), key=irap, reset=t in (19, 20), poc=poc, bits=s["poc_lsb"], field=None)
        return out


# --------------------------------------------------------------------------- referencia

@dataclass
class Track:
    kind: str                 # vide / soun / otro
    fourcc: bytes
    entry: bytes = b""        # descripción del códec, tal como la escribió la cámara (stsd)
    scale: int = 1000
    delta: int = 0            # duración más repetida de una muestra
    steady: bool = True       # ¿todas duran lo mismo?
    mean: float = 0.0
    matrix: bytes = b""
    samples: list[tuple[int, int]] = field(default_factory=list)   # (posición, bytes): solo del principio
    chunks: list[tuple[int, int]] = field(default_factory=list)
    reorder: bool = False
    size: int = 0             # tamaño fijo de muestra (PCM)
    channels: int = 0
    skip: int = 0             # muestras iniciales que no se reproducen (relleno del códec de audio)


def _tables(d, stbl, limit: int = 20000) -> tuple[list[tuple[int, int]], list[tuple[int, int]], int]:
    """(muestras, trozos, tamaño fijo) de una pista."""
    a, _ = _child(d, stbl, b"stsz")
    fixed, count = struct.unpack_from(">II", d, a + 4)
    sizes = None if fixed else struct.unpack_from(f">{min(count, limit)}I", d, a + 12)
    co = _child(d, stbl, b"stco")
    if co:
        n = min(struct.unpack_from(">I", d, co[0] + 4)[0], limit)
        offs = struct.unpack_from(f">{n}I", d, co[0] + 8)
    else:
        co = _child(d, stbl, b"co64")
        n = min(struct.unpack_from(">I", d, co[0] + 4)[0], limit)
        offs = struct.unpack_from(f">{n}Q", d, co[0] + 8)
    a, _ = _child(d, stbl, b"stsc")
    n = struct.unpack_from(">I", d, a + 4)[0]
    rows = [struct.unpack_from(">III", d, a + 8 + 12 * i) for i in range(n)]
    samples, chunks, i, r = [], [], 0, 0
    for c, off in enumerate(offs, 1):
        while r + 1 < len(rows) and rows[r + 1][0] <= c:
            r += 1
        per = rows[r][1]
        if sizes is None:
            chunks.append((off, per * fixed))
            i += per
            continue
        p = off
        for _ in range(per):
            if i >= len(sizes):
                return samples, chunks, 0
            samples.append((p, sizes[i]))
            p += sizes[i]
            i += 1
        chunks.append((off, p - off))
    return samples, chunks, fixed


def read_tracks(path: str) -> list[Track]:
    """Pistas de un MP4 o MOV sano."""
    with open(path, "rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as d:
        moov = _child(d, (0, len(d)), b"moov")
        if not moov:
            raise NotRepairable(f"«{Path(path).name}» no sirve de referencia: tampoco tiene índice.")
        out = []
        for k, _p, a, e in boxes(d, *moov):
            if k != b"trak":
                continue
            try:
                out.append(_read_track(d, (a, e)))
            except (TypeError, struct.error, IndexError):
                continue
        return out


def _read_track(d, trak) -> Track:
    hd = _child(d, trak, b"mdia", b"hdlr")
    stbl = _child(d, trak, b"mdia", b"minf", b"stbl")
    sd = _child(d, stbl, b"stsd")
    entry = bytes(d[sd[0] + 8:sd[0] + 8 + struct.unpack_from(">I", d, sd[0] + 8)[0]])
    kind = bytes(d[hd[0] + 8:hd[0] + 12]).decode("latin-1")
    t = Track(kind if kind in ("vide", "soun") else "otro", entry[4:8], entry)
    m = _child(d, trak, b"mdia", b"mdhd")[0]
    t.scale = struct.unpack_from(">I", d, m + (20 if d[m] else 12))[0] or 1000
    tk = _child(d, trak, b"tkhd")[0]
    t.matrix = bytes(d[tk + (52 if d[tk] else 40):tk + (88 if d[tk] else 76)])
    a = _child(d, stbl, b"stts")[0]
    n = struct.unpack_from(">I", d, a + 4)[0]
    rows = [struct.unpack_from(">II", d, a + 8 + 8 * i) for i in range(n)]
    total = sum(c for c, _ in rows)
    if total:
        times = Counter()
        for c, v in rows:
            times[v] += c
        t.delta, most = times.most_common(1)[0]
        t.mean = sum(c * v for c, v in rows) / total
        t.steady = most >= 0.98 * total or total < 3
    t.samples, t.chunks, t.size = _tables(d, stbl)
    t.reorder = _child(d, stbl, b"ctts") is not None
    el = _child(d, trak, b"edts", b"elst")
    if el:
        for i in range(struct.unpack_from(">I", d, el[0] + 4)[0]):
            at = struct.unpack_from(">q", d, el[0] + 16 + 20 * i)[0] if d[el[0]] else \
                struct.unpack_from(">i", d, el[0] + 12 + 12 * i)[0]
            if at >= 0:
                t.skip = at
                break
    if t.kind == "soun" and len(entry) >= 36:
        t.channels = struct.unpack_from(">H", entry, 24)[0]
    return t


def _config(entry: bytes, kind: bytes, skip: int) -> bytes | None:
    """Contenido de la caja de configuración (avcC, hvcC, esds) de una descripción de códec."""
    p = entry.find(kind, skip)
    if p < 4:
        return None
    n = struct.unpack_from(">I", entry, p - 4)[0]
    return entry[p + 4:p - 4 + n]


def codec_of(track: Track) -> VideoCodec | None:
    """Reconocedor de vídeo a partir de la descripción de la pista."""
    c = _config(track.entry, b"avcC", 86)
    if c and len(c) > 6:
        v, p = VideoCodec(False, (c[4] & 3) + 1), 5
        for mask in (31, 255):
            n = c[p] & mask
            p += 1
            for _ in range(n):
                size = struct.unpack_from(">H", c, p)[0]
                v.add_params(c[p + 2:p + 2 + size])
                p += 2 + size
        return v
    c = _config(track.entry, b"hvcC", 86)
    if c and len(c) > 22:
        v, p = VideoCodec(True, (c[21] & 3) + 1), 23
        for _ in range(c[22]):
            n = struct.unpack_from(">H", c, p + 1)[0]
            p += 3
            for _ in range(n):
                size = struct.unpack_from(">H", c, p)[0]
                v.add_params(c[p + 2:p + 2 + size])
                p += 2 + size
        return v
    return None


def _aac_config(entry: bytes) -> bytes | None:
    c = _config(entry, b"esds", 8)
    if not c:
        return None
    # descriptores: 3 (ES) > 4 (decodificador) > 5 (configuración); las longitudes ocupan de 1 a 4 bytes
    def size(p):
        n = 0
        for _ in range(4):
            n = n << 7 | c[p] & 127
            p += 1
            if not c[p - 1] & 128:
                break
        return n, p
    try:
        p = 4
        if c[p] == 3:
            _n, p = size(p + 1)
            flags = c[p + 2]
            p += 3 + 2 * (flags >> 7) + (1 + c[p + 3] if flags & 64 else 0) + 2 * (flags >> 5 & 1)
        if c[p] == 4:
            _n, p = size(p + 1)
            p += 13
        if c[p] == 5:
            n, p = size(p + 1)
            return c[p:p + n]
    except IndexError:
        pass
    return None


# --------------------------------------------------------------------------- diagnóstico

@dataclass
class Damage:
    """Qué le pasa al archivo."""
    kind: str                       # «indice» (está, pero fuera de sitio) o «sin_indice»
    moov: tuple[int, int] | None = None
    own_params: bool = False        # ¿lleva dentro la descripción de su vídeo? (se puede sin referencia)
    fps: float | None = None
    codec: str = ""


_MOOV = re.compile(rb"moov[\x00-\xff]{4}mvhd", re.S)


def _find_moov(d) -> tuple[int, int] | None:
    """Índice completo en cualquier parte del archivo (la caja de datos puede llevar mal su tamaño)."""
    for m in _MOOV.finditer(d):
        p = m.start() - 4
        if p < 0:
            continue
        n = struct.unpack_from(">I", d, p)[0]
        if n < 200 or p + n > len(d):
            continue
        kinds = [k for k, *_ in boxes(d, p + 8, p + n)]
        if b"trak" in kinds:
            return p, p + n
    return None


_PARAMS = {
    # SPS precedido de su longitud (4 bytes), con un perfil de los que existen
    False: re.compile(rb"\x00\x00[\x00-\x03][\x08-\xff]([\x67\x27\x47][\x42\x4d\x58\x64\x6e\x7a][\x00-\xff]{2})", re.S),
    True: re.compile(rb"\x00\x00[\x00-\x03][\x08-\xff](\x40\x01\x0c)", re.S),
}
_SCAN = 64 << 20


def _own_codec(d) -> tuple[VideoCodec, int] | None:
    """Reconocedor sacado de los datos que el propio vídeo repite, y dónde empiezan."""
    for hevc, rx in _PARAMS.items():
        for m in rx.finditer(d, 0, min(len(d), _SCAN)):
            v, p = VideoCodec(hevc), m.start()
            for _ in range(6):
                r = v.nal(d, p, len(d), learn=True)
                if not r:
                    break
                p = r[0]
                if r[1]["slice"]:
                    break
            if v.sps and v.pps and r and r[1]["slice"]:
                return v, m.start()
    return None


def diagnose(path: str) -> Damage | None:
    """None si no es un MP4 o MOV al que le falte el índice."""
    size = os.path.getsize(path)
    if size < 64:
        return None
    with open(path, "rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as d:
        if not looks_mp4(d[:8]):
            return None
        tops = [k for k, *_ in boxes(d, 0, len(d))]
        if b"moov" in tops or b"moof" in tops:
            return None  # índice en su sitio: si no se abre, es por otra cosa
        moov = _find_moov(d)
        if moov:
            return Damage("indice", moov)
        own = _own_codec(d)
        if not own:
            return Damage("sin_indice")
        fps = next((s["fps"] for s in own[0].sps.values() if s.get("fps")), None)
        return Damage("sin_indice", None, True, fps, "H.265" if own[0].hevc else "H.264")


def suggest_reference(path: str, limit: int = 40) -> str | None:
    """Otro vídeo sano de la misma carpeta que parezca de la misma cámara (el de fecha más próxima)."""
    p = Path(path)
    try:
        with open(p, "rb") as fh:
            brand = fh.read(12)[4:12]
        when = p.stat().st_mtime
        near = sorted((f for f in p.parent.iterdir() if f.suffix.lower() == p.suffix.lower() and f != p and f.is_file()),
                      key=lambda f: abs(f.stat().st_mtime - when))
    except OSError:
        return None
    for f in near[:limit]:
        try:
            with open(f, "rb") as fh:
                if fh.read(12)[4:12] == brand and is_reference(str(f)):
                    return str(f)
        except OSError:
            continue
    return None


def is_reference(path: str) -> bool:
    try:
        return any(t.kind == "vide" and t.samples and codec_of(t) for t in read_tracks(path))
    except (OSError, ValueError, RuntimeError, struct.error, IndexError, TypeError):
        return False


# --------------------------------------------------------------------------- recorrido de los datos

@dataclass
class Found:
    frames: list[tuple[int, int]] = field(default_factory=list)     # (posición, bytes)
    keys: list[int] = field(default_factory=list)
    pocs: list[tuple[int, int] | None] = field(default_factory=list)
    audio: list[tuple[int, int]] = field(default_factory=list)      # AAC: fotogramas; PCM: trozos
    lost: int = 0
    holes: int = 0


def _layout(tracks: list[Track], video: Track, audio: Track | None) -> tuple[Counter, Counter, bool]:
    """Cómo intercala la cámara las pistas, medido en la referencia: distancia entre el final de un trozo reconocible
    (vídeo o AAC) y el principio del siguiente, distancia del vídeo al audio, y si hay más pistas (datos de la cámara)
    entre medias."""
    vid = [(p, n, 0) for p, n in video.samples]
    aud = [(p, n, 1) for p, n in audio.chunks] if audio else []
    gaps, starts = Counter(), Counter()
    seen = sorted(vid + aud) if audio and not audio.size else sorted(vid)
    for (p, n, _k), (q, _m, _j) in zip(seen, seen[1:]):
        if q >= p + n:
            gaps[q - p - n] += 1
    both = sorted(vid + aud)
    for (p, n, k), (q, _m, j) in zip(both, both[1:]):
        if not k and j and q >= p + n:
            starts[q - p - n] += 1
    return gaps, starts, any(t.kind == "otro" and t.chunks for t in tracks)


def _walk(d, start: int, codec: VideoCodec, sizer: Sizer | None, pcm: Track | None, gaps: Counter, starts: Counter,
          others: bool, progress=None, cancelled=None) -> Found:
    end, p = len(d), start
    out = Found()
    au = None            # fotograma en curso: [inicio, final, tiene imagen, clave, poc, campo, primer bloque]
    epoch, prev_poc, msb = 0, 0, 0
    jumps = [g for g, _n in gaps.most_common(16)]
    if 0 not in jumps:
        jumps.append(0)
    steps = 0

    def close():
        nonlocal au, epoch, prev_poc, msb
        if au and au[2]:
            if au[3]:
                out.keys.append(len(out.frames))
            out.frames.append((au[0], au[1] - au[0]))
            if au[4] is None:
                out.pocs.append(None)
            else:
                poc, bits, reset = au[4]
                if reset:
                    epoch, msb, prev_poc = epoch + 1, 0, 0
                top = 1 << bits
                if poc < prev_poc and prev_poc - poc >= top // 2:
                    msb += top
                elif poc > prev_poc and poc - prev_poc > top // 2:
                    msb -= top
                prev_poc = poc
                out.pocs.append((epoch, msb + poc))
        au = None

    def unit(q: int) -> tuple[int, bool] | None:
        """(final, ¿es vídeo?) del trozo reconocible que empieza en q."""
        r = codec.nal(d, q, end)
        if r:
            return r[0], True
        n = sizer.size(d, q, end) if sizer else 0
        return (q + n, False) if n else None

    def chain(q: int, depth: int) -> bool:
        """¿Empieza en q una cadena de `depth` trozos reconocibles, con los huecos que deja esta cámara? Uno suelto puede
        ser casualidad; varios seguidos, no."""
        u = unit(q)
        if not u:
            return False
        if depth <= 1 or u[0] + 65536 > end:  # cerca del final puede no haber más
            return True
        nxt = [0] + jumps if u[1] else jumps
        return any(u[0] + g < end and chain(u[0] + g, depth - 1) for g in nxt)

    while p + 8 < end:
        steps += 1
        if steps % 2000 == 0:
            if cancelled and cancelled():
                raise RuntimeError("Operación cancelada")
            if progress:
                progress((p - start) / max(1, end - start))
        r = codec.nal(d, p, end, learn=True)
        if r and au and au[2] and r[1]["slice"] and not r[1]["first"] and r[1].get("at", au[6] + 1) <= au[6]:
            r = None  # los trozos de un fotograma van de arriba abajo: esto son datos que se le parecen
        if r:
            q, n = r
            second = bool(au and au[2] and n["slice"] and n["first"] and n["field"] and au[5]
                          and au[5][0] == n["field"][0] and au[5][1] != n["field"][1])
            if au and au[2] and not second and (n["first"] or not (n["slice"] or n["tail"])):
                close()
            if au is None:
                au = [p, q, False, False, None, None, 0]
            au[1] = q
            au[6] = n.get("at", au[6])
            if n["slice"]:
                if not au[2]:
                    au[3] = n["key"]
                    au[4] = None if n["poc"] is None else (n["poc"], n["bits"], n["reset"])
                    au[5] = n["field"]
                elif second:
                    au[5] = None
                au[2] = True
            p = q
            continue
        # no es vídeo: el fotograma en curso ha terminado. Se prueba con las distancias de la referencia
        close()
        q = next((p + g for g in jumps if p + g < end and chain(p + g, 2)), None)
        if q is None:
            q = _resync(d, p + 1, end, codec, chain)
            if q is None:
                q = end
            if not (pcm and not others):
                out.lost += q - p
                out.holes += 1
        if pcm:
            _pcm_piece(out, pcm, p, q, others, starts)
        elif sizer and q < end:
            while not codec.nal(d, q, end) and (n := sizer.size(d, q, end)):
                out.audio.append((q, n))
                q += n
                if jumps[0]:  # la cámara separa los trozos: el siguiente se busca a la distancia de siempre
                    break
        p = q
    close()
    return out


def _pcm_piece(out: Found, pcm: Track, a: int, b: int, others: bool, starts: Counter):
    block = max(1, pcm.size)
    n = b - a
    if others:  # hay más pistas en el hueco: solo se toma lo que ocupa un trozo de audio en la referencia
        usual = Counter(s for _p, s in pcm.chunks).most_common(1)
        off = starts.most_common(1)[0][0] if starts else 0
        n, a = min(n - off, usual[0][0] if usual else 0), a + off
    n -= n % block
    if n > 0:
        out.audio.append((a, n))


def _resync(d, p: int, end: int, codec: VideoCodec, chain) -> int | None:
    """Siguiente posición en la que vuelve a haber vídeo tras una zona que no se entiende."""
    if codec.hevc:
        heads = rb"[\x00-\x13\x20-\x2b\x40-\x51]\x01"
    else:
        heads = rb"[\x01\x21\x41\x61\x25\x45\x65\x06\x09\x67\x27\x47\x68\x28\x48]"
    rx = re.compile(rb"(?=\x00[\x00-\x1f][\x00-\xff]{%d}%s)" % (codec.ls - 2, heads), re.S) if codec.ls == 4 else \
        re.compile(rb"(?=[\x00-\xff]{%d}%s)" % (codec.ls, heads), re.S)
    for m in rx.finditer(d, p, end):
        if codec.nal(d, m.start(), end) and chain(m.start(), 3):
            return m.start()
    return None


# --------------------------------------------------------------------------- índice nuevo

def _stts(deltas) -> bytes:
    rows: list[list[int]] = []
    for v in deltas:
        if rows and rows[-1][1] == v:
            rows[-1][0] += 1
        else:
            rows.append([1, v])
    return struct.pack(">I", len(rows)) + b"".join(struct.pack(">II", *r) for r in rows)


def _trak(tid: int, kind: str, entry: bytes, scale: int, n: int, deltas: list[int], sizes: bytes, offsets: list[int],
          stsc: bytes, matrix: bytes, wh: tuple[int, int], keys: list[int] | None = None, ctts: list[int] | None = None,
          shift: int = 0) -> bytes:
    dur = sum(deltas)
    ms = round(dur * 1000 / scale)
    video = kind == "vide"
    stbl = [_full(b"stsd", struct.pack(">I", 1), entry), _full(b"stts", _stts(deltas))]
    if ctts:
        stbl.append(_full(b"ctts", _stts(ctts)))
    if keys is not None and len(keys) < n:
        stbl.append(_full(b"stss", struct.pack(f">I{len(keys)}I", len(keys), *(k + 1 for k in keys))))
    stbl += [_full(b"stsc", stsc), _full(b"stsz", sizes),
             _full(b"co64", struct.pack(f">I{len(offsets)}Q", len(offsets), *offsets))]
    head = _full(b"vmhd", bytes(8), flags=1) if video else _full(b"smhd", bytes(4))
    dref = _full(b"dref", struct.pack(">I", 1), _full(b"url ", flags=1))
    mdia = _box(b"mdia", _full(b"mdhd", struct.pack(">IIIIHH", 0, 0, scale, dur & 0xFFFFFFFF, 0x55C4, 0)),
                _full(b"hdlr", struct.pack(">I4s12x", 0, kind.encode()), b"VisorPericial\0"),
                _box(b"minf", head, _box(b"dinf", dref), _box(b"stbl", *stbl)))
    tkhd = _full(b"tkhd", struct.pack(">IIIII8xHHHH", 0, 0, tid, 0, ms, 0, 0, 0 if video else 0x100, 0),
                 matrix or struct.pack(">9I", 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000),
                 struct.pack(">II", wh[0] << 16, wh[1] << 16), flags=3)
    edts = _box(b"edts", _full(b"elst", struct.pack(">IIiHH", 1, ms, shift, 1, 0))) if shift else b""
    return _box(b"trak", tkhd, edts, mdia)


def _composition(pocs: list) -> tuple[list[int], int] | None:
    """(retraso de cada fotograma, retraso inicial) en fotogramas, según el orden en que se muestran."""
    if not pocs or any(x is None for x in pocs):
        return None
    order = sorted(range(len(pocs)), key=lambda i: (pocs[i], i))
    if all(a == b for a, b in enumerate(order)):
        return None
    rank = [0] * len(order)
    for r, i in enumerate(order):
        rank[i] = r
    shift = max(i - r for i, r in enumerate(rank))
    if shift > 32:
        return None  # orden imposible: datos dañados
    return [r - i + shift for i, r in enumerate(rank)], shift


def _missing(pocs: list) -> int:
    """Fotogramas que faltan, según el número de orden que el códec da a cada uno."""
    groups: dict[int, list[int]] = {}
    for x in pocs:
        if x is not None:
            groups.setdefault(x[0], []).append(x[1])
    total = 0
    for g in groups.values():
        g.sort()
        steps = [b - a for a, b in zip(g, g[1:]) if b > a]
        if steps:
            step = Counter(steps).most_common(1)[0][0]
            total += sum(v // step - 1 for v in steps if v > step and not v % step)
    return total


def _guess_aac(d, p: int, codec: VideoCodec) -> Sizer | None:
    """Sin referencia no se sabe cómo es el sonido, pero si es AAC se puede reconocer (y saltar) por sus datos."""
    end, tries = len(d), 0
    while tries < 40:
        r = codec.nal(d, p, end)
        if r:
            p = r[0]
            continue
        tries += 1
        for rate in (3, 5, 6, 8, 11, 0, 2):
            s, q, n = Sizer(rate), p, 0
            while (z := s.size(d, q, end)):
                q, n = q + z, n + 1
                if codec.nal(d, q, end):
                    return s
        return None
    return None


def _entry_from(v: VideoCodec) -> tuple[bytes, int, int]:
    """Descripción del códec hecha con los datos que repite el propio vídeo."""
    s = next(iter(v.sps.values()))
    sets = lambda t: [x for (k, _i), x in sorted(v.raw.items()) if k == t]  # noqa: E731
    unit = lambda x: struct.pack(">H", len(x)) + x  # noqa: E731
    if v.hevc:
        arrays = b"".join(struct.pack(">BH", 0x80 | t, len(sets(t))) + b"".join(map(unit, sets(t)))
                          for t in (32, 33, 34) if sets(t))
        cfg = b"\1" + s["ptl"] + struct.pack(">HBBBBHB", 0xF000, 0xFC, 0xFC | s["chroma"], 0xF8 | s["bits"][0],
                                             0xF8 | s["bits"][1], 0, (s["layers"] + 1) << 3 | 4 | 3)
        cfg += bytes([sum(1 for t in (32, 33, 34) if sets(t))]) + arrays
        kind, conf = b"hvc1", _box(b"hvcC", cfg)
    else:
        sps, pps = sets(7), sets(8)
        cfg = b"\1" + sps[0][1:4] + b"\xff" + bytes([0xE0 | len(sps)]) + b"".join(map(unit, sps)) + bytes([len(pps)]) + \
            b"".join(map(unit, pps))
        if sps[0][1] in (100, 110, 122, 144):
            cfg += b"\xfd\xf8\xf8\0"
        kind, conf = b"avc1", _box(b"avcC", cfg)
    body = struct.pack(">6xH16xHHIIIH32xHh", 1, s["w"], s["h"], 0x480000, 0x480000, 0, 1, 24, -1)
    return _box(kind, body, conf), s["w"], s["h"]


# --------------------------------------------------------------------------- reparación

@dataclass
class Plan:
    """Lo necesario para leer el archivo con FFmpeg: una cabecera que se pone delante, sin tocar el original."""
    header: bytes
    notes: list[str]
    exact_times: bool = False
    frames: int = 0
    seconds: float = 0.0
    audio: bool = False
    pcm: bool = False
    lost: int = 0


def _wrap(moov_for, size: int) -> bytes:
    """ftyp + índice + cabecera de datos que abarca el archivo original entero. `moov_for(inicio)` da el índice cuando
    los datos empiezan en `inicio`."""
    ftyp = _box(b"ftyp", b"qt  ", struct.pack(">I", 0x200), b"qt  isomavc1")
    n = len(ftyp) + len(moov_for(0)) + 16
    return ftyp + moov_for(n) + struct.pack(">I4sQ", 1, b"mdat", size + 16)


def _shift_moov(raw: bytes, shift: int) -> bytes:
    """El índice original con las posiciones corridas `shift` bytes."""
    def walk(kind: bytes, a: int, e: int) -> bytes:
        if kind in _CONTAINERS:
            return _box(kind, *(walk(k, b, f) for k, _p, b, f in boxes(raw, a, e)))
        if kind in (b"stco", b"co64"):
            n = struct.unpack_from(">I", raw, a + 4)[0]
            offs = struct.unpack_from(f">{n}{'I' if kind == b'stco' else 'Q'}", raw, a + 8)
            return _full(b"co64", struct.pack(f">I{n}Q", n, *(o + shift for o in offs)))
        return _box(kind, raw[a:e])
    return walk(b"moov", 8, len(raw))


def plan(path: str, damage: Damage, reference: str | None = None, fps: float | None = None, progress=None,
         cancelled=None) -> Plan:
    size = os.path.getsize(path)
    with open(path, "rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as d:
        if damage.kind == "indice":
            raw = bytes(d[damage.moov[0]:damage.moov[1]])
            return Plan(_wrap(lambda n: _shift_moov(raw, n), size),
                        ["El índice que escribió la cámara estaba en el archivo, fuera de su sitio, y se ha usado tal cual: "
                         "los tiempos son los originales."], True)
        notes: list[str] = []
        audio = pcm = sizer = None
        silent = False
        gaps, starts, others = Counter(), Counter(), False
        if reference:
            tracks = read_tracks(reference)
            video = next((t for t in tracks if t.kind == "vide" and codec_of(t)), None)
            if not video:
                raise NotRepairable(f"«{Path(reference).name}» no sirve de referencia: su vídeo no es H.264 ni H.265.")
            codec = codec_of(video)
            audio = next((t for t in tracks if t.kind == "soun"), None)
            if audio:
                conf = _aac_config(audio.entry) if audio.fourcc == b"mp4a" else None
                what = rate_index_of(conf) if conf else None
                if what and what[0] in (2, 5, 29) and what[1] < 13:
                    sizer = Sizer(what[1])
                elif audio.fourcc in _PCM and audio.size:
                    pcm = audio
                    if audio.size == 1 and audio.fourcc not in (b"raw ", b"alaw", b"ulaw"):
                        audio = pcm = None
                if not (sizer or pcm):
                    notes.append("El sonido usa un formato que no se puede recuperar sin índice: la copia va sin sonido.")
                    audio = None
            gaps, starts, others = _layout(tracks, video, audio)
            entry, wh, matrix = video.entry, struct.unpack_from(">HH", video.entry, 32), video.matrix
            own = _own_codec(d) if damage.own_params else None
            if own and own[0].hevc != codec.hevc:
                raise NotRepairable(f"El vídeo de referencia no es {damage.codec}, como el que se quiere reparar. Elija otro "
                                    "de la misma cámara y con los mismos ajustes.")
            if own and any(codec.raw.get(k) != x for k, x in own[0].raw.items()):
                # la descripción que lleva el propio vídeo manda sobre la de la referencia
                codec = own[0]
                entry, *wh2 = _entry_from(codec)
                if tuple(wh2) != tuple(wh):
                    notes.append(f"El vídeo de referencia mide {wh[0]}×{wh[1]} y este {wh2[0]}×{wh2[1]}: la cámara no tenía los "
                                 "mismos ajustes, y la frecuencia puede no ser la misma. Compruebe los tiempos.")
                wh = tuple(wh2)
        else:
            own = _own_codec(d)
            if not own:
                raise NotRepairable("Este archivo no lleva dentro la descripción de su vídeo. Elija como referencia otro "
                                    "vídeo que sí se abra, grabado con la misma cámara y los mismos ajustes.")
            codec, first = own
            sizer = _guess_aac(d, first, codec)  # solo para saltar el sonido
            silent = True
            entry = b""
            matrix = b""
            video = None
            notes.append("Reparado sin vídeo de referencia: la copia no lleva sonido, si lo había.")
        start = _data_start(d)
        found = _walk(d, start, codec, sizer, pcm, gaps, starts, others, progress, cancelled)
        if silent:
            found.audio.clear()
        n = len(found.frames)
        if n < 2 or not found.keys:
            raise NotRepairable("No se ha encontrado vídeo que se pueda recuperar dentro del archivo." + (
                " Pruebe con otro vídeo de referencia de la misma cámara, grabado con los mismos ajustes (tamaño, "
                "frecuencia y códec)." if reference else ""))
        if not video:
            entry, *wh = _entry_from(codec)
        # lo anterior al primer fotograma clave no se puede ver
        k0 = found.keys[0]
        if k0:
            notes.append(f"Se han dejado fuera {k0} fotogramas del principio, anteriores al primer fotograma clave.")
            found.frames, found.pocs = found.frames[k0:], found.pocs[k0:]
            found.keys = [k - k0 for k in found.keys]
            n -= k0

        missing = _missing(found.pocs)
        if missing > max(20, n // 4):
            raise NotRepairable(f"Solo se han encontrado {n} fotogramas y faltan al menos {missing}: los tiempos no serían "
                                "fiables. " + ("Pruebe con otro vídeo de referencia." if reference else "Elija como "
                                "referencia otro vídeo de la misma cámara que sí se abra."))
        if missing and any("no tenía los mismos ajustes" in x for x in notes):
            raise NotRepairable("El vídeo de referencia no se grabó con los mismos ajustes y con él no salen todos los "
                                "fotogramas. Elija otro de la misma cámara, con el mismo tamaño y frecuencia.")
        if missing:
            notes.append(f"Faltan al menos {missing} fotogramas en zonas dañadas: detrás de cada hueco los tiempos van "
                         "adelantados.")
        a_secs, a_scale, a_delta = 0.0, 0, 0
        if sizer and found.audio:
            a_scale, a_delta = audio.scale, audio.delta or 1024
            a_secs = len(found.audio) * a_delta / a_scale
        elif pcm and found.audio:
            a_scale = audio.scale
            a_secs = sum(x for _p, x in found.audio) / audio.size / a_scale

        # cadencia: la de la referencia; si la cámara graba a frecuencia variable, la media que da el sonido
        if video:
            scale, step = video.scale, video.mean if not video.steady else float(video.delta)
            rate = scale / step
            if fps:
                scale, step, rate = 90000, 90000 / fps, fps
                notes.append(f"Frecuencia indicada a mano: {fps:g} fps.")
            elif not video.steady:
                if a_secs > 1 and not found.holes:
                    rate = n / a_secs
                    step = scale / rate
                    notes.append(f"La cámara graba a frecuencia variable: se ha usado la media que da la duración del sonido "
                                 f"({rate:.3f} fps). El tiempo entre dos fotogramas concretos no es exacto.")
                else:
                    notes.append(f"La cámara graba a frecuencia variable: se ha usado la media de la referencia "
                                 f"({rate:.3f} fps). El tiempo entre dos fotogramas concretos no es exacto.")
            else:
                notes.append(f"Frecuencia tomada del vídeo de referencia: {rate:.3f} fps.")
        else:
            rate = fps or damage.fps or 30.0
            scale, step = 90000, 90000 / rate
            notes.append(f"Tiempos no fiables: se ha supuesto {rate:g} fps, porque el archivo no lo dice de forma segura.")
        secs = n / rate
        if a_secs and abs(a_secs - secs) > max(0.5, 0.02 * secs):
            notes.append(f"El vídeo dura {secs:.2f} s y el sonido {a_secs:.2f} s: puede faltar algún trozo o la frecuencia "
                         "no ser la misma que en la referencia. Compruebe la sincronía.")
        elif a_secs and video and not fps and not missing:
            notes.append("La duración del sonido coincide con la del vídeo, lo que confirma la frecuencia.")
        if found.lost > 65536:
            notes.append(f"{found.lost:,} bytes del archivo no se han podido interpretar (datos de la cámara o zonas "
                         "dañadas).".replace(",", "."))

        marks = [round(i * step) for i in range(n + 1)]
        deltas = [b - a for a, b in zip(marks, marks[1:])]
        comp = _composition(found.pocs) if not video or video.reorder else None
        ctts, shift = None, 0
        if comp:
            # posición exacta de cada fotograma mostrado, no «retraso × duración media»: así no se acumulan redondeos
            ctts = [marks[min(i + c, n)] - marks[i] if i + c <= n else round(c * step) for i, c in enumerate(comp[0])]
            shift = marks[comp[1]]
        sizes = struct.pack(f">II{n}I", 0, n, *(s for _p, s in found.frames))
        one = struct.pack(">IIII", 1, 1, 1, 1)

        def moov_for(base: int) -> bytes:
            traks = [_trak(1, "vide", entry, scale, n, deltas, sizes, [p + base for p, _s in found.frames], one, matrix,
                           (wh[0], wh[1]), found.keys, ctts, shift)]
            if a_secs:
                offs = [p + base for p, _s in found.audio]
                if sizer:
                    m = len(found.audio)
                    traks.append(_trak(2, "soun", audio.entry, a_scale, m, [a_delta] * m,
                                       struct.pack(f">II{m}I", 0, m, *(s for _p, s in found.audio)), offs, one, b"", (0, 0),
                                       shift=min(audio.skip, 8 * a_delta)))
                else:
                    per = [s // audio.size for _p, s in found.audio]
                    rows = [(i + 1, c, 1) for i, c in enumerate(per) if not i or per[i - 1] != c]
                    stsc = struct.pack(">I", len(rows)) + b"".join(struct.pack(">III", *r) for r in rows)
                    traks.append(_trak(2, "soun", audio.entry, a_scale, sum(per), [1] * sum(per),
                                       struct.pack(">II", audio.size, sum(per)), offs, stsc, b"", (0, 0)))
            mvhd = _full(b"mvhd", struct.pack(">IIIIIH10x", 0, 0, 1000, round(max(secs, a_secs) * 1000), 0x10000, 0x100),
                         struct.pack(">9I", 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000), bytes(24),
                         struct.pack(">I", 3))
            return _box(b"moov", mvhd, *traks)

        return Plan(_wrap(moov_for, size), notes, False, n, secs, bool(a_secs), bool(pcm and a_secs), found.lost)


def _data_start(d) -> int:
    """Dónde empiezan los datos: tras la cabecera de «mdat» si está, o tras la última caja entera."""
    p = 0
    for k, _p, a, e in boxes(d, 0, len(d)):
        if k == b"mdat":
            return a
        p = e
    if d[p + 4:p + 8] == b"mdat":
        return p + (16 if struct.unpack_from(">I", d, p)[0] == 1 else 8)
    m = d.find(b"mdat", 0, min(len(d), 1 << 20))
    return m + 4 if m >= 0 else p


def repair(path: str, out: Path, damage: Damage, reference: str | None = None, fps: float | None = None,
           progress=None, cancelled=None):
    """Crea la copia reparada. Los datos se copian sin recodificar."""
    from .. import operations as ops
    from . import dvr
    if "|" in str(path):
        raise NotRepairable("El nombre del archivo o de su carpeta lleva el carácter «|». Cópielo a otra carpeta.")
    size = os.path.getsize(path)
    dvr._need_space(Path(out).parent, size)
    part = (lambda a, b: (lambda v: progress(a + (b - a) * v))) if progress else (lambda a, b: None)
    pl = plan(path, damage, reference, fps, part(0, 0.6), cancelled)
    work = ops._private_dir()
    try:
        head = work / "indice.bin"
        head.write_bytes(pl.header)
        text = "vídeo reparado. " + " ".join(pl.notes)
        tags = dvr._tags(text) if not pl.exact_times else dvr._tags(text)[:2]
        warn: list[str] = []
        if damage.kind == "indice":
            maps = ["-map", "0:v:0", "-map", "0:a?"]
        else:
            maps = ["-map", "0"]
        cmd = ops.run_ffmpeg(["-i", f"concat:{head}|{path}"] + maps + ["-c", "copy", "-movflags",
                             "+faststart+use_metadata_tags"] + tags + [str(out)], pl.seconds or None, part(0.6, 1),
                             cancelled, validate=lambda p: warn.append(_check(str(p), bool(reference))))
        cmd = [f"concat:<índice reconstruido>|{path}" if c.startswith("concat:") else c for c in cmd]
        pl.notes += [w for w in warn if w]
        return ops.Result([str(out)], cmd, "\n".join(pl.notes)), pl
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _check(path: str, reference: bool) -> str:
    from . import dvr
    try:
        return dvr._check_picture(path)
    except RuntimeError as e:
        raise NotRepairable("Se han encontrado los fotogramas, pero la imagen sale ilegible. No se ha guardado ninguna "
                            "copia. " + ("El vídeo de referencia debe ser de la misma cámara y con los mismos ajustes: "
                                         "pruebe con otro." if reference else
                                         "Pruebe a elegir como referencia otro vídeo de la misma cámara.")) from e
