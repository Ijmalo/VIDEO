"""Grabaciones de videovigilancia que FFmpeg no abre directamente (0.14.0).

Muchos grabadores (DVR/NVR) guardan vídeo H.264/H.265 corriente dentro de un envoltorio propio. Aquí se
reconoce ese envoltorio y se saca el vídeo SIN RECODIFICAR a una copia MKV. El original solo se lee.

Dos caminos:
- «xm»: grabadores con placa Xiongmai (XMeye y cientos de marcas blancas). El formato se entiende por completo: vídeo,
  audio G.711, frecuencia declarada y fecha y hora de cada fotograma clave.
- «flujo»: envoltorio desconocido con vídeo estándar dentro. Se localiza el principio del vídeo y se deja que FFmpeg
  salte lo que no entiende. No hay tiempos fiables y puede haber zonas dañadas: se avisa siempre.

Lo que no se puede leer se identifica, si se sabe la marca, para decir qué hace falta."""
from __future__ import annotations

import mmap
import os
import re
import struct
import subprocess
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .. import tools

SCAN_BYTES = 32 << 20        # hasta dónde se busca el principio del vídeo en un envoltorio desconocido
XM_SCAN = 8 << 20            # hasta dónde se busca el primer bloque de un archivo Xiongmai
TIMES_TAG = "VP_TIEMPOS"     # etiqueta de la copia: los tiempos no los puso la cámara (ver media.is_raw_stream)

# Dos variantes con la misma estructura y distintos números de bloque: (clave, intermedio, audio, datos)
_XM_VARIANTS = {"a": (0xFC, 0xFD, 0xFA, 0xF9), "b": (0xFD, 0xFC, 0xF0, 0xF9)}

# Firmas del principio del archivo de formatos cerrados: (bytes, marca, qué hacer)
_CLOSED = [
    (b"4HKH", "Hikvision (formato antiguo «4HKH»)",
     "El vídeo está codificado con un sistema propio de Hikvision. Hace falta su reproductor (VSPlayer) o su "
     "conversor (HIKConvert) para sacar una copia en AVI o MP4."),
    (b"DHAV", "Dahua",
     "Este archivo usa un tipo de vídeo de Dahua que FFmpeg todavía no lee (otros .dav de Dahua sí se abren). Use Smart "
     "Player o SmartPSS de Dahua, o pida la grabación exportada en H.264 o H.265."),
]
_GENETEC = ("El programa lee los .g64 de Genetec con vídeo H.264 o H.265, pero no los cifrados ni los .g64x comprimidos. Ábralo con "
            "Genetec Video Player (para Windows, en la web de Genetec) y guárdelo como MP4 con «File ▸ Save as», o pida que lo "
            "exporten así.")
_GENERIC = ("Pida la grabación exportada en MP4 o AVI, o el reproductor del fabricante del grabador. Conserve siempre "
            "el archivo original: es la prueba.")


@dataclass
class Found:
    kind: str            # «xm», «genetec», «flujo», «mp4» (sin índice: ver repair.py) o «cerrado»
    brand: str
    codec: str = ""      # h264 / hevc / m4v
    offset: int = 0
    variant: str = "a"
    fps: float | None = None
    start: datetime | None = None
    advice: str = ""
    errors: int = 0      # avisos de FFmpeg al probar los primeros fotogramas («flujo»)
    details: dict = field(default_factory=dict)

    @property
    def readable(self) -> bool:
        return self.kind != "cerrado"


# --------------------------------------------------------------------------- Xiongmai

def xm_datetime(v: int) -> datetime | None:
    try:
        return datetime(2000 + (v >> 26), (v >> 22) & 15, (v >> 17) & 31, (v >> 12) & 31, (v >> 6) & 63, v & 63)
    except ValueError:
        return None


def _xm_block(d, p: int, marks: tuple) -> tuple[int, int, int] | None:
    """(tipo, inicio de los datos, longitud) del bloque que empieza en p, o None si no es un bloque."""
    if d[p:p + 3] != b"\0\0\1" or p + 8 > len(d):
        return None
    t = d[p + 3]
    if t == marks[0]:
        if p + 16 > len(d):
            return None
        return t, p + 16, struct.unpack_from("<I", d, p + 12)[0]
    if t == marks[1]:
        return t, p + 8, struct.unpack_from("<I", d, p + 4)[0]
    if t in marks[2:]:
        return t, p + 8, struct.unpack_from("<H", d, p + 6)[0]
    return None


def _xm_good(d, p: int, marks: tuple) -> tuple[int, int, int] | None:
    """Como _xm_block, y además lo que sigue al bloque tiene que ser otro bloque, relleno a cero o el final."""
    b = _xm_block(d, p, marks)
    if not b or not b[2]:
        return None
    end = b[1] + b[2]
    if end > len(d):
        return None
    nxt = d[end:end + 4]
    if len(nxt) < 4 or nxt == b"\0\0\0\0" or (nxt[:3] == b"\0\0\1" and nxt[3] in marks):
        return b
    return None


def _xm_blocks(d, p: int, marks: tuple, cancelled=None):
    """Recorre los bloques válidos; tras una zona dañada busca el siguiente. Da (tipo, inicio, longitud, posición)."""
    keys = [b"\0\0\1" + bytes([m]) for m in marks]
    n = 0
    while p + 8 <= len(d):
        b = _xm_good(d, p, marks)
        if b:
            yield (*b, p)
            p = b[1] + b[2]
        else:
            nxt = [q for q in (d.find(k, p + 1) for k in keys) if q >= 0]
            if not nxt:
                return
            p = min(nxt)
        n += 1
        if cancelled and n % 500 == 0 and cancelled():
            raise RuntimeError("Operación cancelada")


def _nal_codec(data: bytes) -> str:
    """Códec de los datos de un fotograma clave, por su primer NAL (no por lo que declara la cabecera)."""
    i = data.find(b"\0\0\1")
    if i < 0 or i > 64 or i + 5 > len(data):
        return ""
    b0, b1 = data[i + 3], data[i + 4]
    if b0 in (0x40, 0x42) and b1 == 1:
        return "hevc"
    if b0 & 0x80 == 0 and b0 & 0x1F in (6, 7, 9):
        return "h264"
    return ""


def _find_xm(d) -> Found | None:
    for variant, marks in _XM_VARIANTS.items():
        key = b"\0\0\1" + bytes([marks[0]])
        p, tries = d.find(key, 0, XM_SCAN), 0
        while p >= 0 and tries < 200:
            tries += 1
            b = _xm_good(d, p, marks)
            if b and d[p + 5] and d[p + 6] and d[p + 7]:
                codec = _nal_codec(d[b[1]:b[1] + 96])
                when = xm_datetime(struct.unpack_from("<I", d, p + 8)[0])
                # tres bloques seguidos encadenados: no es casualidad
                q, ok = b[1] + b[2], 0
                while ok < 2 and (c := _xm_good(d, q, marks)):
                    q, ok = c[1] + c[2], ok + 1
                if codec and when and ok == 2:
                    big = 2048 if d[p + 4] & 0x10 else 0
                    return Found("xm", "Xiongmai (XMeye y marcas compatibles)", codec, p, variant, float(d[p + 5]), when,
                                 details={"ancho": d[p + 6] * 8 + big, "alto": d[p + 7] * 8})
            p = d.find(key, p + 1, XM_SCAN)
    return None


# --------------------------------------------------------------------------- vídeo estándar en otro envoltorio

_START = {
    "hevc": re.compile(rb"\x00\x00\x01\x40\x01\x0c"),
    "h264": re.compile(rb"\x00\x00\x01[\x67\x27\x47][\x42\x4d\x58\x64\x6e]"),
    "m4v": re.compile(rb"\x00\x00\x01\x20[\x00-\xff]{4,200}?\x00\x00\x01[\xb2\xb3\xb6]", re.S),
}


def raw_input(found: Found) -> list[str]:
    """Opciones de FFmpeg para leer el vídeo que hay dentro, saltando la cabecera del fabricante."""
    pre = ["-skip_initial_bytes", str(found.offset)] if found.offset else []
    return pre + ["-f", found.codec]


def _try_stream(path: str, f: Found) -> tuple[int, int]:
    """(fotogramas, avisos) al decodificar el principio del vídeo encontrado."""
    r = tools.run([tools.ffmpeg(), "-v", "error", "-nostdin"] + raw_input(f) +
                  ["-i", path, "-map", "0:v:0", "-frames:v", "60", "-fps_mode", "passthrough", "-f", "framemd5", "-"],
                  timeout=60)
    n = sum(1 for ln in (r.stdout or b"").splitlines() if ln and not ln.startswith(b"#"))
    return n, len((r.stderr or b"").splitlines())


def _find_stream(path: str, d) -> Found | None:
    best = None
    for codec, rx in _START.items():
        m = rx.search(d, 0, min(len(d), SCAN_BYTES))
        if not m:
            continue
        f = Found("flujo", "envoltorio desconocido", codec, m.start())
        try:
            n, errs = _try_stream(path, f)
        except (subprocess.SubprocessError, OSError, RuntimeError):
            continue
        # con más de un aviso por cada cuatro fotogramas lo que se ve no es de fiar: no se ofrece
        if n >= 5 and errs * 4 <= n and (best is None or n > best[0]):
            f.errors = errs
            best = (n, f)
    return best[1] if best else None


def _closed(head: bytes) -> Found:
    for sig, brand, advice in _CLOSED:
        if head.startswith(sig):
            return Found("cerrado", brand, advice=advice + " Conserve siempre el archivo original: es la prueba.")
    return Found("cerrado", "", advice=_GENERIC)


# --------------------------------------------------------------------------- detección

def _video_ok(info: dict | None) -> bool:
    """¿Ve FFmpeg una pista de vídeo utilizable (o es solo audio)?"""
    streams = (info or {}).get("streams") or []
    vids = [s for s in streams if s.get("codec_type") == "video"]
    if not vids:
        return any(s.get("codec_type") == "audio" and s.get("codec_name") for s in streams)
    return any(s.get("codec_name") not in (None, "", "unknown", "none") and s.get("width") for s in vids)


def _mislabelled(d, info: dict | None) -> bool:
    """MP4 que declara H.264 y lleva H.265 (algunas cámaras): el principio de los datos lo delata."""
    vs = [s for s in (info or {}).get("streams") or [] if s.get("codec_type") == "video"]
    if not vs or vs[0].get("codec_name") != "h264" or "mp4" not in str(info.get("format", {}).get("format_name")):
        return False
    return bool(re.search(rb"\x00\x00\x00\x01\x40\x01\x0c", d[:4096]))


def inspect(path: str, info: dict | None) -> Found | None:
    """None si FFmpeg abre bien el archivo; si no, qué es y si se puede sacar el vídeo. Es rápida con los archivos
    normales: solo lee el principio."""
    ok = _video_ok(info)
    try:
        size = os.path.getsize(path)
        if size < 64:
            return None
        with open(path, "rb") as fh:
            head = fh.read(4096)
            if ok and b"\0\0\1" not in head and not head.startswith(b"Genetec"):
                return None
            with mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as d:
                if not ok or head.startswith(b"Genetec"):
                    from . import genetec
                    g = genetec.inspect(d)
                    if g:
                        return Found("genetec", "Genetec Security Center", g.codec, g.start, start=g.first)
                    if head.startswith(b"Genetec") or path.lower().endswith((".g64", ".g64x")):
                        return Found("cerrado", "Genetec Security Center",
                                     advice=_GENETEC + " Conserve siempre el archivo original: es la prueba.")
                xm_head = head[:3] == b"\0\0\1" and head[3] in (0xFC, 0xFD)
                if xm_head or not ok:
                    xm = _find_xm(d)
                    if xm:
                        return xm
                if ok and not _mislabelled(head, info):
                    return None
                if not ok:
                    from . import repair
                    damage = repair.diagnose(path)
                    if damage:
                        near = repair.suggest_reference(path) if damage.kind == "sin_indice" else None
                        return Found("mp4", "", details={"dano": damage, "referencia": near})
                return _find_stream(path, d) or _closed(head)
    except (OSError, ValueError):
        return None


# --------------------------------------------------------------------------- copia legible

def _need_space(folder: Path, size: int) -> None:
    import shutil
    try:
        free = shutil.disk_usage(folder).free
    except OSError:
        return
    if free < size + (64 << 20):
        raise RuntimeError(f"No hay espacio suficiente en «{folder}»: hacen falta unos {size / 1e9:.1f} GB.")


def _real_fps(declared: float, clock: list[tuple[datetime, int]]) -> tuple[float, str]:
    """Frecuencia de la copia: la que declara el grabador, salvo que su propio reloj diga claramente otra cosa."""
    if len(clock) >= 2:
        secs = (clock[-1][0] - clock[0][0]).total_seconds()
        frames = clock[-1][1] - clock[0][1]
        if secs >= 10 and frames > 0:
            real = frames / secs
            # el reloj tiene resolución de 1 s: el margen baja con la duración
            if abs(real - declared) / declared > max(0.05, 2.0 / secs):
                return round(real, 3), (f"El grabador declara {declared:g} fps, pero según la hora que él mismo anota son "
                                        f"{real:.3f} fps de media: se ha usado esta última.")
    return declared, f"Frecuencia declarada por el grabador: {declared:g} fps."


def convert(path: str, out: Path, found: Found, fps: float | None = None, progress=None, cancelled=None):
    """Crea la copia MKV con el vídeo (y el audio, si se entiende) copiado sin recodificar."""
    from .. import operations as ops
    if found.kind == "xm":
        return _convert_xm(path, out, found, fps, progress, cancelled)
    if found.kind == "genetec":
        from . import genetec
        return genetec.convert(path, out, found, progress, cancelled)
    if found.kind != "flujo":
        raise RuntimeError(found.advice or _GENERIC)
    rate = fps or found.fps or 25.0
    notes = [f"Tiempos no fiables: el archivo no los da de forma legible y se ha supuesto {rate:g} fps.",
             "Puede haber zonas dañadas o fotogramas perdidos: compare la copia con el reproductor del fabricante."]
    meta = _tags("vídeo extraído de un envoltorio desconocido. " + " ".join(notes))
    args = ["-fflags", "+genpts", "-r", f"{rate:g}"] + raw_input(found) + ["-i", path, "-map", "0:v:0", "-c", "copy"]
    cmd = ops.run_ffmpeg(args + meta + [str(out)], None, progress, cancelled,
                         validate=lambda p: _check_picture(str(p)))
    return ops.Result([str(out)], cmd, "\n".join(notes))


_BROKEN = re.compile(r"error while decoding|Invalid NAL|Invalid data|header damaged|decode_slice", re.I)


def _check_picture(path: str) -> str:
    """Decodifica el principio de la copia. Si fallan los fotogramas clave (que no dependen de ningún otro) o buena
    parte de todos, el vídeo está cifrado o dañado y no se entrega."""
    def decode(pre: list[str], frames: int) -> tuple[int, int, bool]:
        r = tools.run([tools.ffmpeg(), "-v", "error", "-nostdin"] + pre + ["-i", path, "-map", "0:v:0", "-frames:v",
                      str(frames), "-fps_mode", "passthrough", "-f", "framemd5", "-"], timeout=120, check=False)
        n = sum(1 for ln in (r.stdout or b"").splitlines() if ln and not ln.startswith(b"#"))
        errs = (r.stderr or b"").decode("utf-8", "replace").splitlines()
        return n, sum(1 for ln in errs if _BROKEN.search(ln)), bool(errs)

    n, bad, errs = decode([], 100)
    keys, bad_keys, _ = decode(["-skip_frame", "nokey"], 4) if bad else (1, 0, False)
    if not n or bad * 4 > n or not keys or bad_keys * 2 >= keys:
        raise RuntimeError("Se reconoce el formato del archivo, pero la imagen sale ilegible: el vídeo está cifrado o "
                           "dañado. No se ha guardado ninguna copia. " + _GENERIC)
    if errs:
        return ("FFmpeg da avisos al leer los primeros fotogramas de la copia: puede haber zonas dañadas o fotogramas "
                "perdidos.")
    return ""


def _tags(text: str) -> list[str]:
    return ["-metadata", f"comment=Copia sin recodificar hecha con Visor Pericial: {text}",
            "-metadata", f"{TIMES_TAG}=reconstruidos"]


def _convert_xm(path: str, out: Path, found: Found, fps, progress, cancelled):
    import shutil

    from .. import operations as ops
    marks = _XM_VARIANTS[found.variant]
    size = os.path.getsize(path)
    work = ops._private_dir()
    try:
        _need_space(work, size)
        _need_space(Path(out).parent, size)
        video, audio = work / "video.bin", work / "audio.bin"
        clock: list[tuple[datetime, int]] = []
        frames = used = skipped_audio = audio_bytes = 0
        first = None
        with open(path, "rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as d, \
                open(video, "wb") as fv, open(audio, "wb") as fa:
            for t, a, n, p in _xm_blocks(d, found.offset, marks, cancelled):
                if first is None:
                    first = p
                used += a - p + n
                if t in marks[:2]:
                    if t == marks[0]:
                        when = xm_datetime(struct.unpack_from("<I", d, p + 8)[0])
                        if when:
                            clock.append((when, frames))
                    fv.write(d[a:a + n])
                    frames += 1
                elif t == marks[2]:
                    if d[p + 4] == 0x0E and d[p + 5] == 0x02:  # G.711 ley A, 8 kHz
                        fa.write(d[a:a + n])
                        audio_bytes += n
                    else:
                        skipped_audio += 1
                if progress and frames % 200 == 0:
                    progress(0.7 * (a + n) / size)
        if not frames:
            raise RuntimeError("No se encontró ningún fotograma en el archivo.")
        rate, note = (fps, f"Frecuencia indicada a mano: {fps:g} fps.") if fps else _real_fps(found.fps or 25.0, clock)
        notes = []
        if clock:
            notes.append(f"Hora del grabador: de {clock[0][0]:%d/%m/%Y %H:%M:%S} a {clock[-1][0]:%d/%m/%Y %H:%M:%S} "
                         "(la del último fotograma clave; zona horaria desconocida).")
        notes.append(note + " Cada fotograma va a intervalos iguales: el grabador solo anota la hora de los fotogramas "
                            "clave, con precisión de un segundo.")
        jumps = _clock_jumps(clock, rate)
        if jumps:
            notes.append(f"La hora del grabador da {jumps} salto(s) que no corresponden a los fotogramas grabados: puede "
                         "haber pausas o cortes que en la copia no se ven.")
        lost = size - used
        if lost > 65536:
            notes.append(f"{lost:,} bytes del archivo no se han podido interpretar.".replace(",", "."))
        if skipped_audio:
            notes.append("El audio usa un formato que no se reconoce y no se ha copiado.")
        args = ["-fflags", "+genpts", "-r", f"{rate:g}", "-f", found.codec, "-i", str(video)]
        maps = ["-map", "0:v:0"]
        if audio_bytes:
            args += ["-f", "alaw", "-ar", "8000", "-ch_layout", "mono", "-i", str(audio)]
            maps += ["-map", "1:a:0"]
        warn: list[str] = []
        cmd = ops.run_ffmpeg(args + maps + ["-c", "copy"] + _tags(f"grabación de {found.brand}. " + " ".join(notes))
                             + [str(out)], frames / rate, (lambda v: progress(0.7 + 0.3 * v)) if progress else None,
                             cancelled, validate=lambda p: warn.append(_check_picture(str(p))))
        notes += [w for w in warn if w]
        # en el registro no quedan rutas de temporales ya borrados, sino lo que son
        cmd = [f"<vídeo extraído de {Path(path).name}>" if c == str(video) else
               f"<audio extraído de {Path(path).name}>" if c == str(audio) else c for c in cmd]
        return ops.Result([str(out)], cmd, "\n".join(notes))
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _clock_jumps(clock: list[tuple[datetime, int]], fps: float) -> int:
    """Saltos de la hora entre fotogramas clave que no explica el número de fotogramas (margen: 2 s o un 20 %)."""
    n = 0
    for (t0, f0), (t1, f1) in zip(clock, clock[1:]):
        want, got = (f1 - f0) / fps, (t1 - t0).total_seconds()
        if abs(got - want) > max(2.0, want * 0.2):
            n += 1
    return n
