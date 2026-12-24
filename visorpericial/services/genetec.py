"""Grabaciones exportadas por Genetec Security Center (.g64), 0.16.0.

El formato no está publicado por Genetec. La estructura se conoce por el trabajo de VideoLAN (el lector g64rtp de VLC): tras
una cabecera, el archivo es la sucesión de paquetes RTP tal como los envió la cámara, agrupados por imagen, y cada grupo
lleva la fecha y hora en que lo recibió el sistema. Aquí se rehace el H.264 o H.265 original, sin recodificar, y se le ponen
los tiempos de la propia cámara (los de sus paquetes RTP), que son más exactos que los de recepción.

Los .g64x se leen si llevan dentro una de estas grabaciones sin comprimir. El vídeo cifrado no se puede leer."""
from __future__ import annotations

import mmap
import os
import struct
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

SIGNATURE = b"Genetec"
_HEAD = 25                       # cabecera de cada grupo: fecha (8), marcas (1), tamaño (4) y copia de la cabecera RTP (12)
_NEVER = 0xFFFFFFFFFFFFFFFF
_EPOCH = datetime(1601, 1, 1, tzinfo=timezone.utc)
_MIN, _MAX = 0x01B0000000000000, 0x0200000000000000   # fechas razonables, de 1998 a 2057
RESYNC = 64 << 20                # hasta dónde se busca el siguiente grupo si hay una zona dañada
KEY = 0x04


def when(ticks: int) -> datetime:
    """Los sellos son del reloj de Windows: décimas de microsegundo desde 1601, en hora universal."""
    return _EPOCH + timedelta(microseconds=ticks // 10)


@dataclass
class Info:
    start: int                       # dónde empieza el primer grupo
    codec: str                       # h264 / hevc
    first: datetime
    sequences: int = 1
    title: str = ""
    problems: list[str] = field(default_factory=list)


def _unit(d, p: int) -> tuple[int, int, int] | None:
    """¿Hay un grupo en `p`? Devuelve (fecha, marcas, tamaño). Cada grupo repite su tamaño al final: es la comprobación."""
    if p + _HEAD + 4 > len(d):
        return None
    ts, flags, size = struct.unpack_from("<QBI", d, p)
    end = p + 13 + size
    if not _MIN < ts < _MAX or size < 12 or end + 4 > len(d) or struct.unpack_from("<I", d, end)[0] != size + 13:
        return None
    return ts, flags, size


def _next_unit(d, p: int, limit: int, near: int | None = None) -> int | None:
    """El primer grupo a partir de `p`. El byte alto de una fecha válida es siempre 0x01: solo se prueba donde lo hay."""
    q = d.find(b"\x01", p + 7, limit)
    while q >= 0:
        u = _unit(d, q - 7)
        if u and (near is None or abs(u[0] - near) < 36000000000 * 24):  # un día: otra fecha sería una casualidad
            return q - 7
        q = d.find(b"\x01", q + 1, limit)
    return None


def _packets(d, p: int, size: int):
    """Los paquetes RTP de un grupo: (tipo, datos)."""
    i, end = p + _HEAD, p + 13 + size
    while i + 6 <= end:
        kind, n = d[i + 1], struct.unpack_from(">H", d, i + 2)[0]
        if d[i] != 0 or n < 12 or i + 6 + n > end:
            return
        yield kind, d[i + 6:i + 6 + n]
        i += 6 + n


def _rtp(b: bytes) -> tuple[int, int, int, bytes] | None:
    """(tipo de carga, número de orden, tiempo, carga)."""
    if len(b) < 12 or b[0] >> 6 != 2:
        return None
    seq, ts = struct.unpack_from(">HI", b, 2)
    at, end = 12 + 4 * (b[0] & 15), len(b)
    if b[0] & 0x20:
        if not 0 < b[-1] <= end - at:
            return None
        end -= b[-1]
    if b[0] & 0x10:
        if at + 4 > end:
            return None
        at += 4 + 4 * struct.unpack_from(">H", b, at + 2)[0]
    return (b[1] & 0x7F, seq, ts, b[at:end]) if at < end else None


_AUDIO = {0: "mulaw", 8: "alaw"}      # tipos de carga fijos de RTP


def _codec(payloads: list[bytes]) -> str:
    """H.264 o H.265 según las cabeceras de los paquetes: en H.265 los fragmentos son del tipo 49 y en H.264 del 28."""
    votes = {"h264": 0, "hevc": 0}
    for b in payloads:
        if len(b) < 3 or b[0] & 0x80:
            continue
        a, h = b[0] & 31, (b[0] >> 1) & 63
        if h == 49 and b[1] & 0xF8 == 0 or h in (32, 33, 34, 48) and b[1] == 1:
            votes["hevc"] += 1
        elif a == 28 and b[1] & 0x20 == 0 or a in (1, 5, 7, 8, 24):
            votes["h264"] += 1
    best = max(votes, key=votes.get)
    return best if votes[best] >= max(1, len(payloads) // 2) else ""


class _Nals:
    """Junta los paquetes de una imagen en sus unidades NAL. Un fragmento sin su principio o sin su final se tira."""

    def __init__(self, codec: str):
        self.hevc = codec == "hevc"
        self.part: bytearray | None = None
        self.broken = 0

    def feed(self, b: bytes) -> list[bytes]:
        kind = (b[0] >> 1) & 63 if self.hevc else b[0] & 31
        head = 2 if self.hevc else 1
        if kind == (49 if self.hevc else 28):
            if len(b) <= head + 1:
                return []
            fu = b[head]
            if fu & 0x80:
                self.lost()
                self.part = bytearray(bytes([b[0] & 0x81 | (fu & 63) << 1, b[1]]) if self.hevc else
                                      bytes([b[0] & 0xE0 | fu & 31]))
            if self.part is None:
                return []
            self.part += b[head + 1:]
            if fu & 0x40:
                nal, self.part = bytes(self.part), None
                return [nal]
            return []
        self.lost()
        if kind == (48 if self.hevc else 24):
            out, i = [], head
            while i + 2 <= len(b):
                n = struct.unpack_from(">H", b, i)[0]
                if not n or i + 2 + n > len(b):
                    break
                out.append(bytes(b[i + 2:i + 2 + n]))
                i += 2 + n
            return out
        return [bytes(b)]

    def lost(self):
        if self.part is not None:
            self.broken += 1
            self.part = None


def _is_params(nal: bytes, codec: str) -> bool:
    return (nal[0] >> 1) & 63 == 33 if codec == "hevc" else nal[0] & 31 == 7


def _starts(d, cancelled=None) -> list[int]:
    """Dónde empieza cada grabación: en un .g64 una, al principio; en un .g64x puede haber varias."""
    out, p = [], d.find(SIGNATURE)
    while p >= 0 and len(out) < 256:
        if cancelled and cancelled():
            raise RuntimeError("Operación cancelada")
        first = _next_unit(d, p + 30, min(len(d), p + (1 << 20)))
        if first is None:
            p = d.find(SIGNATURE, p + 7)
            continue
        out.append(first)
        # se salta de grupo en grupo hasta el final de esta grabación
        q = first
        while (u := _unit(d, q)):
            q += 17 + u[2]
        p = d.find(SIGNATURE, q)
    return out


def inspect(d) -> Info | None:
    """¿Es una grabación de Genetec que se pueda leer? Solo mira el principio."""
    p = d.find(SIGNATURE, 0, 1 << 20)
    if p < 0:
        return None
    first = _next_unit(d, p + 30, min(len(d), p + (1 << 20)))
    if first is None:
        return None
    video, q, seen = [], first, 0
    while (u := _unit(d, q)) and seen < 200 and len(video) < 400:
        for _kind, b in _packets(d, q, u[2]):
            r = _rtp(b)
            if r and r[0] not in _AUDIO:
                video.append(r[3])
        q += 17 + u[2]
        seen += 1
    codec = _codec(video)
    return Info(first, codec, when(_unit(d, first)[0])) if codec else None


# ---------------------------------------------------------------------- Matroska mínimo, con el tiempo de cada imagen

def _el(ident: int, body: bytes) -> bytes:
    raw = ident.to_bytes((ident.bit_length() + 7) // 8, "big")
    return raw + (0x0100000000000000 | len(body)).to_bytes(8, "big") + body


def _uint(ident: int, v: int) -> bytes:
    return _el(ident, v.to_bytes(max(1, (v.bit_length() + 7) // 8), "big"))


class _Mkv:
    """Archivo intermedio: FFmpeg lo rehace después. Sirve para darle cada imagen con su hora."""

    def __init__(self, f, codec: str, size: tuple[int, int], audio: str | None):
        self.f = f
        self.base = None
        self.buf = bytearray()
        name = {"h264": b"V_MPEG4/ISO/AVC", "hevc": b"V_MPEGH/ISO/HEVC"}[codec]
        video = _uint(0xD7, 1) + _uint(0x73C5, 1) + _uint(0x83, 1) + _el(0x86, name) + _el(
            0xE0, _uint(0xB0, size[0]) + _uint(0xBA, size[1]))
        tracks = _el(0xAE, video)
        if audio:
            fmt = struct.pack("<HHIIHHH", {"alaw": 6, "mulaw": 7}[audio], 1, 8000, 8000, 1, 8, 0)
            tracks += _el(0xAE, _uint(0xD7, 2) + _uint(0x73C5, 2) + _uint(0x83, 2) + _el(0x86, b"A_MS/ACM") + _el(0x63A2, fmt)
                          + _el(0xE1, _el(0xB5, struct.pack(">d", 8000.0)) + _uint(0x9F, 1) + _uint(0x6264, 8)))
        f.write(_el(0x1A45DFA3, _uint(0x4286, 1) + _uint(0x42F7, 1) + _uint(0x42F2, 4) + _uint(0x42F3, 8)
                    + _el(0x4282, b"matroska") + _uint(0x4287, 4) + _uint(0x4285, 2)))
        f.write(b"\x18\x53\x80\x67\x01\xff\xff\xff\xff\xff\xff\xff")
        f.write(_el(0x1549A966, _uint(0x2AD7B1, 1000000) + _el(0x4D80, b"VP") + _el(0x5741, b"VP")) + _el(0x1654AE6B, tracks))

    def block(self, track: int, t: float, data: bytes, key: bool):
        ms = max(0, round(t * 1000))
        if self.base is None or not -30000 < ms - self.base < 30000 or len(self.buf) > 4 << 20:
            self.flush()
            self.base = ms
        self.buf += _el(0xA3, bytes([0x80 | track]) + struct.pack(">h", ms - self.base) + bytes([0x80 if key else 0]) + data)

    def flush(self):
        if self.buf:
            self.f.write(_el(0x1F43B675, _uint(0xE7, self.base) + bytes(self.buf)))
            self.buf = bytearray()


def _pictures(d, start: int, end: int, codec: str, report: dict, cancelled=None):
    """Cada imagen, o trozo de sonido, en su orden: («v» o tipo de audio, fecha de recepción, tiempo RTP, datos, clave)."""
    p, nals, last_seq = start, _Nals(codec), {}
    pending: list[bytes] = []
    last_ts = None
    while True:
        u = _unit(d, p) if p < end else None
        if u is None:
            # lo que sigue al vídeo son los índices, con la fecha a unos; si no, es una zona dañada
            if p + 12 > end:
                return
            if struct.unpack_from("<Q", d, p)[0] == _NEVER:
                q = _next_unit(d, p + 8, min(end, p + (4 << 20)), last_ts)
                if q is None:
                    return
                p = q
                continue
            q = _next_unit(d, p + 1, min(end, p + RESYNC), last_ts)
            if q is None:
                report["cola"] = end - p
                return
            report["saltado"] = report.get("saltado", 0) + q - p
            p = q
            continue
        ts, flags, size = u
        last_ts = ts
        if cancelled and report.get("grupos", 0) % 500 == 0 and cancelled():
            raise RuntimeError("Operación cancelada")
        report["grupos"] = report.get("grupos", 0) + 1
        stamp = None
        for _kind, b in _packets(d, p, size):
            r = _rtp(b)
            if r is None:
                report["malos"] = report.get("malos", 0) + 1
                continue
            pt, seq, rtp, payload = r
            line = pt if pt in _AUDIO else "v"
            if line in last_seq and seq != (last_seq[line] + 1) & 0xFFFF:
                gap = (seq - last_seq[line] - 1) & 0xFFFF
                if gap < 0x8000:
                    report["perdidos"] = report.get("perdidos", 0) + gap
            last_seq[line] = seq
            if pt in _AUDIO:
                yield _AUDIO[pt], ts, rtp, payload, True
                continue
            stamp = rtp
            pending += nals.feed(payload)
        if stamp is not None and pending:
            key = bool(flags & KEY) or any(_is_params(n, codec) for n in pending)
            yield "v", ts, stamp, b"".join(b"\0\0\0\1" + n for n in pending), key
            pending = []
        p += 17 + size
        report["leido"] = p


def _clock(times: list[tuple[int, int]], rate: int) -> tuple[list[float], bool]:
    """Segundos de cada imagen. Los del reloj de la cámara (RTP) si concuerdan con los de recepción; si no, estos últimos."""
    if not times:
        return [], True
    t0 = times[0][0]
    got = [(a - t0) / 1e7 for a, _b in times]
    out, total, prev = [], 0, times[0][1]
    for _a, b in times:
        step = (b - prev) & 0xFFFFFFFF
        total += step - (1 << 32) if step >> 31 else step
        prev = b
        out.append(total / rate)
    shift = sorted(o - g for o, g in zip(out, got))[len(out) // 2]
    if all(abs(o - g - shift) < 2.0 for o, g in zip(out, got)):
        return out, True
    return [max(0.0, g) for g in got], False


def convert(path: str, out: Path, found, progress=None, cancelled=None):
    """Copia MKV sin recodificar, con el tiempo de cada imagen. Si hay varias grabaciones dentro, un archivo por cada una."""
    import shutil

    from .. import operations as ops
    from .dvr import _check_picture, _need_space
    size = os.path.getsize(path)
    work = ops._private_dir()
    outputs, commands, notes = [], [], []
    try:
        _need_space(work, size)
        _need_space(Path(out).parent, size)
        with open(path, "rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as d:
            starts = _starts(d, cancelled) or [found.offset]
            for n, start in enumerate(starts):
                end = d.rfind(SIGNATURE, start, starts[n + 1]) if n + 1 < len(starts) else len(d)
                dest = Path(out) if n == 0 else ops.unique_path(Path(out).with_name(f"{Path(out).stem}_{n + 1}{Path(out).suffix}"))
                label = f"Grabación {n + 1}: " if len(starts) > 1 else ""
                sub = (lambda v, n=n: progress((n + v) / len(starts))) if progress else None
                try:
                    cmd, more = _one(d, start, end, dest, work, Path(path).name, sub, cancelled, ops, _check_picture)
                except RuntimeError as e:
                    if len(starts) == 1 or (cancelled and cancelled()):
                        raise
                    notes.append(f"{label}no se ha podido leer ({e})")
                    continue
                outputs.append(str(dest))
                commands.append(" ".join(cmd))
                notes += [label + x for x in more]
        if not outputs:
            raise RuntimeError("No se ha podido leer ninguna de las grabaciones que hay en el archivo.")
        return ops.Result(outputs, " ; ".join(commands), "\n".join(notes))
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _one(d, start: int, end: int, out: Path, work: Path, name: str, progress, cancelled, ops, check):
    ts0 = _unit(d, start)[0]
    sample, q = [], start
    while (u := _unit(d, q)) and len(sample) < 400 and q < start + (32 << 20):
        sample += [r[3] for _k, b in _packets(d, q, u[2]) if (r := _rtp(b)) and r[0] not in _AUDIO]
        q += 17 + u[2]
    codec = _codec(sample)
    if not codec:
        raise RuntimeError("no lleva vídeo H.264 ni H.265, o está cifrado")
    # primera vuelta: tiempos; segunda: datos. Así no hay que tener la grabación en memoria.
    report: dict = {}
    video, audio, sound, extra = [], [], None, 0
    begun = False
    for kind, ts, rtp, data, key in _pictures(d, start, end, codec, report, cancelled):
        if kind == "v":
            begun = begun or key
            if begun:
                video.append((ts, rtp))
            else:
                extra += 1
        elif sound in (None, kind):
            sound = kind
            audio.append((ts, rtp))
    if not video:
        raise RuntimeError("no se ha encontrado ninguna imagen completa")
    times, camera = _clock(video, 90000)
    atimes, _ok = _clock(audio, 8000)
    shift = (audio[0][0] - video[0][0]) / 1e7 if audio else 0.0
    tmp = work / "genetec.mkv"
    iv = ia = 0
    begun = False
    span = max(1, end - start)
    with open(tmp, "wb") as f:
        mkv = _Mkv(f, codec, (16, 16), sound)
        seen: dict = {}
        for kind, _ts, _rtp_ts, data, key in _pictures(d, start, end, codec, seen, cancelled):
            if kind == "v":
                begun = begun or key
                if begun:
                    mkv.block(1, times[iv], data, key)
                    iv += 1
            elif kind == sound:
                if atimes[ia] + shift >= 0:
                    mkv.block(2, atimes[ia] + shift, data, True)
                ia += 1
            if progress and iv % 200 == 0:
                progress(.7 * (seen.get("leido", start) - start) / span)
        mkv.flush()
    a, b = when(video[0][0]), when(video[-1][0])
    notes = [f"Grabada del {a:%d/%m/%Y %H:%M:%S.%f}"[:-3] + f" al {b:%d/%m/%Y %H:%M:%S.%f}"[:-3] + " (hora universal, UTC, según "
             "el sistema Genetec que la recibió).",
             "Cada imagen conserva el tiempo que le puso la cámara." if camera else
             "Los tiempos de la cámara no son coherentes: cada imagen lleva el momento en que la recibió el sistema."]
    if extra:
        notes.append(f"Se han dejado fuera {extra} imágenes del principio, anteriores al primer fotograma clave: no se pueden ver.")
    if report.get("perdidos"):
        notes.append(f"Faltan {report['perdidos']} paquetes que no llegaron al sistema: puede haber imágenes dañadas.")
    if report.get("saltado") or report.get("cola"):
        notes.append(f"{report.get('saltado', 0) + report.get('cola', 0)} bytes del archivo no se han podido interpretar.")
    warn: list[str] = []
    text = "Copia sin recodificar hecha con Visor Pericial: grabación de Genetec. " + " ".join(notes)
    args = ["-i", str(tmp), "-map", "0:v:0"] + (["-map", "0:a:0"] if sound else []) + \
        ["-c", "copy", "-metadata", f"comment={text}", "-metadata", f"creation_time={a:%Y-%m-%dT%H:%M:%S.%fZ}", str(out)]
    cmd = ops.run_ffmpeg(args, times[-1], (lambda v: progress(.7 + .3 * v)) if progress else None, cancelled,
                         validate=lambda p: warn.append(check(str(p))))
    notes += [w for w in warn if w]
    return [f"<vídeo extraído de {name}>" if c == str(tmp) else c for c in cmd], notes
