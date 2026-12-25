"""Lectura de características del archivo (ffprobe), índice de fotogramas y
análisis de cadencia: frecuencia real, CFR/VFR, duplicados, saltos y GOP."""
from __future__ import annotations

import bisect
import json
import math
import os
import re
import statistics
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import tools

IMAGE_EXTS = {
    # habituales
    ".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".apng", ".gif", ".bmp", ".dib", ".tif", ".tiff", ".webp",
    # móviles y modernos
    ".heic", ".heif", ".hif", ".heics", ".heifs", ".avif", ".avifs", ".jxl", ".mpo",
    # cámaras 360° y 3D (JPEG con otra extensión), miniaturas de cámara y capturas HDR de Windows
    ".insp", ".jps", ".thm", ".jxr", ".wdp", ".hdp",
    # imagen médica
    ".dcm", ".dicom",
    # JPEG 2000
    ".jp2", ".j2k", ".jpf", ".jpx", ".jpc", ".j2c",
    # edición, gráficos y científicos
    ".psd", ".tga", ".icb", ".vda", ".vst", ".ico", ".icns", ".cur", ".pcx", ".dcx", ".sgi", ".rgb", ".rgba",
    ".bw", ".ras", ".sun", ".qoi", ".dds", ".exr", ".hdr", ".pic", ".pbm", ".pgm", ".ppm", ".pnm", ".pam",
    ".pfm", ".xbm", ".xpm", ".svg", ".svgz", ".fits", ".fit", ".blp", ".pcd", ".wbmp",
}
RAW_EXTS = {".dng", ".cr2", ".cr3", ".crw", ".nef", ".nrw", ".arw", ".srf", ".sr2", ".raf", ".orf", ".rw2",
            ".pef", ".srw", ".x3f", ".3fr", ".iiq", ".erf", ".mrw", ".kdc", ".dcr", ".mos", ".rwl",
            ".fff", ".mef", ".sti", ".gpr", ".cap", ".bay", ".dcs", ".drf", ".k25", ".ptx", ".pxn", ".rwz"}
IMAGE_EXTS |= RAW_EXTS
# Formatos que mpv no abre: se decodifican con Pillow (HEIC/AVIF) o LibRaw (RAW) a un PNG temporal.
PILLOW_ONLY_EXTS = {".heic", ".heif", ".hif", ".heics", ".heifs", ".avif", ".jxl", ".jxr", ".wdp", ".hdp", ".dcm",
                    ".dicom"} | RAW_EXTS
# Las que mpv muestra directamente; el resto se convierte a un PNG temporal para verlas.
MPV_IMAGE_EXTS = {".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".gif", ".bmp", ".tif", ".tiff", ".webp"}
# Formatos de contenedor de FFmpeg que en realidad son una imagen fija.
IMAGE_DEMUXERS = ("_pipe", "image2", "psd", "exr", "hdr", "webp", "apng")
RAW_STREAM_FORMATS = {"h264", "hevc", "mjpeg", "mpegvideo", "m4v", "rawvideo", "vvc", "cavsvideo", "dirac"}


BRANDS = {
    "qt": "QuickTime MOV (Apple)", "isom": "MP4 (ISO/IEC 14496-14)", "iso2": "MP4 (ISO/IEC 14496-14)",
    "iso4": "MP4 (ISO/IEC 14496-14)", "iso5": "MP4 (ISO/IEC 14496-14)", "iso6": "MP4 (ISO/IEC 14496-14)",
    "mp41": "MP4 versión 1", "mp42": "MP4 versión 2", "avc1": "MP4 (H.264)", "M4V": "M4V (Apple iTunes)",
    "M4V ": "M4V (Apple iTunes)", "M4A": "M4A (audio Apple)", "M4A ": "M4A (audio Apple)", "3gp4": "3GP (móvil)",
    "3gp5": "3GP (móvil)", "3gp6": "3GP (móvil)", "3g2a": "3G2 (móvil)", "dash": "MP4 fragmentado (DASH)",
    "msnv": "MP4 (Sony PSP)", "XAVC": "MP4 XAVC (Sony)", "heic": "HEIF / HEIC", "mif1": "HEIF", "crx": "Canon CR3",
}


def real_container(fmt: dict) -> str:
    """Formato real del archivo. FFmpeg usa el mismo lector para MOV, MP4, M4A, 3GP… y lo llama
    «QuickTime / MOV»; la marca (major_brand) dice cuál es en realidad."""
    tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
    brand = str(tags.get("major_brand", "")).strip()
    if brand:
        name = BRANDS.get(brand) or BRANDS.get(brand.strip()) or "Familia MP4/MOV"
        compat = tags.get("compatible_brands", "")
        extra = f", compatibles: {compat}" if compat else ""
        return f"{name} · marca «{brand}»{extra}"
    return f"{fmt.get('format_long_name', '—')}"


VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".mts", ".m2ts", ".ts", ".mpg", ".mpeg", ".wmv", ".asf", ".flv",
              ".webm", ".3gp", ".m4v", ".dav", ".g64", ".g64x", ".264", ".h264", ".265", ".h265", ".hevc", ".mjpeg", ".mjpg",
              ".vob", ".mxf", ".ogv", ".dv", ".rm", ".rmvb", ".y4m",
              # cámaras de vídeo, de acción, 360° y drones (son MP4, MPEG o TS con otra extensión)
              ".mod", ".tod", ".insv", ".lrv", ".360", ".lrf", ".3g2", ".3gpp", ".m2v", ".mpv", ".m1v", ".m2t", ".m2p",
              ".trp", ".tp", ".divx", ".f4v", ".qt", ".ogm", ".ivf", ".obu", ".wtv", ".dvr-ms", ".amv", ".nut", ".gxf",
              ".lxf", ".266", ".h266", ".vvc", ".h26x", ".mk3d", ".mpe", ".mp4v", ".xvid",
              # grabadores de videovigilancia (ver services/dvr.py)
              ".ifv", ".ave", ".hik"}


def is_image(path: str) -> bool:
    return Path(path).suffix.lower() in IMAGE_EXTS


def is_video(path: str) -> bool:
    return Path(path).suffix.lower() in VIDEO_EXTS


def is_media(path: str) -> bool:
    """Foto o vídeo que el visor sabe abrir (por la extensión)."""
    suf = Path(path).suffix.lower()
    return suf in IMAGE_EXTS or suf in VIDEO_EXTS


def probe_says_image(info: dict | None) -> bool:
    """Archivo sin extensión conocida que FFmpeg reconoce como imagen fija."""
    if not info or "error" in info:
        return False
    name = str(info.get("format", {}).get("format_name", ""))
    vids = [st for st in info.get("streams", []) if st.get("codec_type") == "video"]
    auds = [st for st in info.get("streams", []) if st.get("codec_type") == "audio"]
    return bool(vids) and not auds and any(name.endswith(k) or name == k for k in IMAGE_DEMUXERS) \
        and (fnum(vids[0].get("nb_frames"), 1) or 1) <= 1


def parse_rate(r: str | None) -> float | None:
    if not r or r in ("0/0", "N/A"):
        return None
    try:
        if "/" in r:
            a, b = r.split("/")
            return float(a) / float(b) if float(b) else None
        return float(r)
    except ValueError:
        return None


def fnum(v, default=None):
    try:
        if v in (None, "N/A", ""):
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


def probe(path: str) -> dict:
    res = tools.run([tools.ffprobe(), "-v", "error", "-hide_banner", "-print_format", "json",
                     "-show_format", "-show_streams", "-show_chapters", "-show_programs", path], timeout=120)
    return json.loads(res.stdout.decode("utf-8", "replace"))


_PROBES: dict[tuple, dict] = {}


def probe_cached(path: str) -> dict:
    """Como `probe`, pero sin releer la cabecera de un archivo que no ha cambiado (solo para consultar)."""
    try:
        st = os.stat(path)
        key = (os.path.abspath(path), st.st_size, st.st_mtime_ns)
    except OSError:
        return probe(path)
    if key not in _PROBES:
        while len(_PROBES) >= 32:
            _PROBES.pop(next(iter(_PROBES)), None)
        _PROBES[key] = probe(path)
    return _PROBES[key]


def _avi_reordered(info: dict, vs: dict) -> bool:
    return (info.get("format") or {}).get("format_name") == "avi" and int(vs.get("has_b_frames") or 0) > 0


def decode_shift(path: str, info: dict) -> float:
    """Cuánto se retrasan los tiempos al decodificar respecto a los del índice. Solo ocurre en AVI con fotogramas B:
    no guardan el tiempo de cada imagen, y al decodificar cuentan desde un par de fotogramas después."""
    vs = main_video_stream(info) or {}
    if not _avi_reordered(info, vs):
        return 0.0
    base = [tools.ffprobe(), "-v", "error", "-select_streams", str(vs["index"]), "-read_intervals", "%+#30", "-of",
            "csv=p=0"]

    def read(*extra: str) -> list[list[str]]:
        r = tools.run(base + list(extra) + [path], timeout=120)
        return [ln.strip().split(",") for ln in r.stdout.decode("utf-8", "replace").splitlines() if ln.strip(", ")]
    first = [t for t in (fnum(p[0]) for p in read("-show_entries", "packet=dts_time")) if t is not None]
    shown = [t for t in (fnum(p[0]) for p in read("-show_entries", "frame=best_effort_timestamp_time"))
             if t is not None]
    return min(shown) - min(first) if first and shown else 0.0


def main_video_stream(info: dict) -> dict | None:
    vids = [s for s in info.get("streams", []) if s.get("codec_type") == "video"
            and not s.get("disposition", {}).get("attached_pic")]
    if not vids:
        return None
    for s in vids:
        if s.get("disposition", {}).get("default"):
            return s
    return vids[0]


def start_time(info: dict) -> float:
    return fnum(info.get("format", {}).get("start_time"), 0.0) or 0.0


def _date_tags(info: dict) -> list[tuple[str, str]]:
    """(campo, valor) de fecha en los metadatos: primero los del archivo y luego los de la pista de vídeo
    principal (no se mezclan etiquetas de otras pistas)."""
    out = []
    vs = main_video_stream(info) or {}
    for where, src in (("archivo", info.get("format", {})), ("pista de vídeo", vs)):
        tags = {k.lower(): v for k, v in (src.get("tags") or {}).items()}
        for k in ("com.apple.quicktime.creationdate", "creation_time"):
            if tags.get(k):
                out.append((f"{k} ({where})", str(tags[k])))
    return out


def recording_field(info: dict) -> str | None:
    t = _date_tags(info)
    return t[0][0] if t else None


def recording_start(info: dict):
    """Fecha y hora que declaran los metadatos (com.apple.quicktime.creationdate o creation_time), como
    datetime. Si el valor no indica zona horaria se devuelve SIN zona (no se supone UTC): quien la muestra
    debe decir «zona horaria desconocida». Es un dato de la cámara o del programa que exportó el archivo:
    muchos DVR guardan la hora de exportación y no la de grabación."""
    from datetime import datetime
    tags = _date_tags(info)
    if not tags:
        return None
    txt = tags[0][1].strip()
    if txt.endswith("Z"):
        txt = txt[:-1] + "+00:00"
    if re.match(r".*[+-]\d{4}$", txt):  # +0100 -> +01:00
        txt = txt[:-2] + ":" + txt[-2:]
    try:
        return datetime.fromisoformat(txt)
    except ValueError:
        return None


# --------------------------------------------------------------------------- índice rápido

@dataclass
class FrameIndex:
    """Tiempos de presentación de cada fotograma, relativos al inicio del archivo
    (los mismos que muestra el reproductor). Permite numerar fotogramas con exactitud
    también en vídeos de frecuencia variable."""
    times: list[float] = field(default_factory=list)
    keyframes: list[int] = field(default_factory=list)
    types: list[str] = field(default_factory=list)  # I/P/B si se conoce (tras el análisis)
    exact: bool = False  # True si procede de decodificar todos los fotogramas

    def __len__(self):
        return len(self.times)

    def frame_at(self, t: float) -> int:
        if not self.times:
            return -1
        i = bisect.bisect_right(self.times, t + 1e-4) - 1
        return max(0, min(i, len(self.times) - 1))

    def duration_of(self, i: int) -> float:
        if 0 <= i < len(self.times) - 1:
            return self.times[i + 1] - self.times[i]
        if len(self.times) >= 2:
            return statistics.median(self.deltas()[-50:])
        return 0.04

    def seek_gap(self, i: int) -> float:
        """El intervalo más corto que separa el tiempo del fotograma i de los tiempos DISTINTOS vecinos
        (anterior y siguiente). Para extraerlo se busca un poco antes de su tiempo, sin llegar nunca al
        fotograma anterior: tras un salto de tiempo el intervalo hacia delante es enorme y no sirve de
        margen. Los fotogramas con el mismo tiempo que i no cuentan (eso lo resuelve tie_skip)."""
        t, gaps = self.times, []
        if 0 <= i < len(t):
            j = i - 1
            while j >= 0 and t[j] >= t[i]:
                j -= 1
            if j >= 0:
                gaps.append(t[i] - t[j])
            k = i + 1
            while k < len(t) and t[k] <= t[i]:
                k += 1
            if k < len(t):
                gaps.append(t[k] - t[i])
        gaps = [g for g in gaps if g > 0]
        return min(gaps) if gaps else 0.04

    def tie_skip(self, i: int) -> int:
        """Cuántos fotogramas ANTERIORES a i tienen exactamente su mismo tiempo. Un salto en el tiempo no
        distingue imágenes con el mismo PTS: se busca la primera de ellas y se descartan estas."""
        t, n = self.times, 0
        while 0 <= i - n - 1 < len(t) and abs(t[i - n - 1] - t[i]) < 1e-9:
            n += 1
        return n

    def ties(self) -> int:
        """Número de fotogramas que repiten el tiempo del anterior (PTS iguales)."""
        t = self.times
        return sum(1 for k in range(1, len(t)) if abs(t[k] - t[k - 1]) < 1e-9)

    def deltas(self) -> list[float]:
        t = self.times
        return [t[i + 1] - t[i] for i in range(len(t) - 1)]

    def is_key(self, i: int) -> bool:
        k = bisect.bisect_left(self.keyframes, i)
        return k < len(self.keyframes) and self.keyframes[k] == i

    def prev_key(self, i: int) -> int:
        k = bisect.bisect_right(self.keyframes, i) - 1
        return self.keyframes[k] if k >= 0 else 0

    def next_key(self, i: int) -> int | None:
        k = bisect.bisect_left(self.keyframes, i)
        return self.keyframes[k] if k < len(self.keyframes) else None


def packet_index(path: str, info: dict) -> FrameIndex:
    """Índice a partir de los paquetes (no decodifica, es rápido)."""
    vs = main_video_stream(info)
    if not vs:
        return FrameIndex()
    st = start_time(info)

    def read(*extra: str) -> list[list[str]]:
        res = tools.run([tools.ffprobe(), "-v", "error", *extra, "-select_streams", str(vs["index"]),
                         "-show_entries", "packet=pts_time,dts_time,flags", "-of", "csv=p=0", path], timeout=600)
        out = [ln.strip().split(",") for ln in res.stdout.decode("utf-8", "replace").splitlines()]
        return [p for p in out if len(p) >= 3]
    packets = read()
    blank = sum(1 for p in packets if p[0] == "N/A")
    if 0 < blank < len(packets):
        # MPG y VOB no llevan el tiempo en todos los fotogramas: faltaban del índice rápido y los números no cuadraban
        # hasta terminar el análisis (0.15.2)
        packets = read("-fflags", "+genpts") or packets
    rows = []
    for parts in packets:
        pts = fnum(parts[0])
        if pts is None:
            pts = fnum(parts[1])
        if pts is None:
            continue
        t = pts - st
        if t < -0.0005:  # paquetes previos al inicio (listas de edición): el reproductor no los muestra
            continue
        rows.append((t, "K" in parts[2]))
    if not rows:
        return FrameIndex()
    rows.sort(key=lambda r: r[0])
    if _avi_reordered(info, vs):  # el primero es el del inicio, como en el visor (ver decode_shift)
        dts = [t for t in (fnum(p[1]) for p in packets) if t is not None]
        back = rows[0][0] - (min(dts) - st) if dts else 0.0
        rows = [(t - back, k) for t, k in rows]
    # elimina duplicados exactos de marca de tiempo (paquetes partidos)
    times, keys = [], []
    for t, k in rows:
        if times and abs(t - times[-1]) < 1e-6:
            if k and (not keys or keys[-1] != len(times) - 1):
                keys.append(len(times) - 1)
            continue
        if k:
            keys.append(len(times))
        times.append(round(t, 6))
    _remember_keys(path, vs.get("index"), [times[k] for k in keys])
    return FrameIndex(times=times, keyframes=keys, exact=False)


_KEYS: dict[tuple, list[float]] = {}  # tiempos de los fotogramas clave de los últimos vídeos leídos


def _keys_id(path: str, stream) -> tuple | None:
    try:
        st = os.stat(path)
        return (os.path.abspath(path), st.st_size, st.st_mtime_ns, stream)
    except OSError:
        return None


def _remember_keys(path: str, stream, keys: list[float]) -> None:
    k = _keys_id(path, stream)
    if k is not None:
        _KEYS.pop(k, None)
        _KEYS[k] = keys
        while len(_KEYS) > 32:
            _KEYS.pop(next(iter(_KEYS)), None)


def key_before(path: str, info: dict, t: float, stream: int | None = None) -> float:
    """Tiempo del último fotograma clave que se ve en `t` o antes (0 si no hay ninguno). Usa el índice si ya se leyó
    y, si no, lee solo los paquetes anteriores a ese punto."""
    if stream is None:
        stream = (main_video_stream(info) or {}).get("index")
    keys = _KEYS.get(_keys_id(path, stream) or ())
    if keys is not None:
        i = bisect.bisect_right(keys, t + 1e-6)
        return keys[i - 1] if i else 0.0
    st = start_time(info)
    for back in (12.0, 60.0, 600.0):
        if t - back <= 0:
            break
        res = tools.run([tools.ffprobe(), "-v", "error", "-select_streams", str(stream), "-read_intervals",
                         f"{t - back + st:.6f}%{t + st + 0.5:.6f}", "-show_entries", "packet=pts_time,flags",
                         "-of", "csv=p=0", path], timeout=300)
        best = None
        for line in res.stdout.decode("utf-8", "replace").splitlines():
            c = line.strip().split(",")
            pts = fnum(c[0])
            if len(c) > 1 and "K" in c[1] and pts is not None and pts - st <= t + 1e-6:
                best = max(best or 0.0, pts - st)
        if best is not None:
            return best
    return 0.0


# --------------------------------------------------------------------------- análisis completo

SHOWINFO_RE = re.compile(
    r"\[showinfo@(all|uniq)[^\]]*\]\s+n:\s*(\d+)\s+pts:\s*(-?\d+)\s+pts_time:(\S+).*?iskey:(\d)\s+type:(\S)"
    r"(?:\s+checksum:([0-9A-Fa-f]+))?")
# Formatos en los que «framecrc» da, fotograma a fotograma, la misma suma que «showinfo» (los dos hacen Adler-32 de las
# mismas filas en el mismo orden). Comprobado uno a uno en tests/test_v0170_velocidad.py; con cualquier otro, como antes.
SAME_SUM_FORMATS = {"yuv420p", "yuvj420p", "yuv422p", "yuvj422p", "yuv444p", "yuvj444p", "yuv420p10le", "yuv422p10le",
                    "yuv444p10le", "yuv420p12le", "yuv410p", "yuv411p", "nv12", "gray", "bgr24", "rgb24", "bgr0",
                    "gbrp", "yuyv422", "uyvy422"}
_SHAPE_RE = re.compile(r"\bfmt:(\S+).*?\bs:(\d+x\d+)")


@dataclass
class FrameAnalysis:
    times: list[float]
    types: list[str]
    keyframes: list[int]
    checksums: list[str]
    exact_dup: list[bool]
    near_dup: list[bool]
    nominal_fps: float | None
    avg_fps: float | None
    duration: float
    cancelled: bool = False
    partial: str = ""  # si FFmpeg se detuvo con error tras leer parte del vídeo: el motivo
    mode: str = "pericial"  # «rapido»: decodificado por la tarjeta gráfica; «pericial»: por el procesador
    decode_errors: list = field(default_factory=list)  # avisos de FFmpeg al leer (archivo truncado, dañado…)
    backwards: int = 0  # fotogramas cuyo tiempo retrocede respecto al anterior (antes de ordenar)
    raw_stream: bool = False  # flujo sin contenedor: los tiempos los reconstruye FFmpeg, no son de la cámara
    expected_frames: int | None = None  # nº de fotogramas que declara la cabecera (si lo declara)
    video_duration: float | None = None  # duración de la pista de vídeo según la cabecera (si se conoce)

    # ---- métricas derivadas
    @property
    def count(self) -> int:
        return len(self.times)

    @property
    def deltas(self) -> list[float]:
        t = self.times
        return [t[i + 1] - t[i] for i in range(len(t) - 1)]

    def stats(self) -> dict:
        n = self.count
        d = [x for x in self.deltas if x > 0]
        res: dict = {"frames": n, "nominal_fps": self.nominal_fps, "avg_fps_container": self.avg_fps}
        if n < 2 or not d:
            res.update(cfr=None, real_fps=None)
            return res
        span = self.times[-1] - self.times[0]
        med = statistics.median(d)
        tol = max(med * 0.1, 0.0015)
        irregular = sum(1 for x in d if abs(x - med) > tol)
        gaps = [i for i, x in enumerate(self.deltas) if x > med * 1.5]
        real_fps = (n - 1) / span if span > 0 else None
        exact = sum(self.exact_dup)
        near = sum(self.near_dup)
        unique = n - near
        types = {t: self.types.count(t) for t in sorted(set(self.types))}
        gops = [b - a for a, b in zip(self.keyframes, self.keyframes[1:])]
        ties = sum(1 for x in self.deltas if abs(x) < 1e-9)
        res.update(
            ties=ties,
            backwards=self.backwards,
            span=span,
            median_interval=med,
            min_interval=min(d),
            max_interval=max(d),
            fps_from_median=1.0 / med if med else None,
            real_fps=real_fps,
            irregular_intervals=irregular,
            irregular_pct=100.0 * irregular / len(d),
            cfr=(irregular / len(d)) <= 0.01 and not ties and not self.backwards,
            cfr_intervals=(irregular / len(d)) <= 0.01,
            min_fps=1.0 / max(d),
            max_fps=1.0 / min(d),
            gaps=len(gaps),
            gap_frames=gaps[:200],
            exact_duplicates=exact,
            near_duplicates=near,
            near_duplicates_pct=100.0 * near / n,
            unique_frames=unique,
            effective_fps=(unique - 1) / span if span > 0 and unique > 1 else None,
            frame_types=types,
            keyframes=len(self.keyframes),
            gop_avg=statistics.mean(gops) if gops else None,
            gop_max=max(gops) if gops else None,
        )
        return res

    def verdict(self) -> tuple[str, str]:
        """Devuelve (nivel, texto) para el semáforo: ok / aviso / alerta."""
        return self._verdict()

    def _verdict(self) -> tuple[str, str]:
        if self.partial:
            return "alerta", (f"ANÁLISIS INCOMPLETO: FFmpeg se detuvo tras {self.count} fotogramas "
                              f"({self.partial}). La numeración exacta no está garantizada más allá de ese punto.")
        pre, pre_level = [], None
        if self.decode_errors:
            pre_level = "alerta"
            pre.append(f"ARCHIVO CON ERRORES DE LECTURA ({'; '.join(self.decode_errors[:3])}): se han podido leer "
                       f"{self.count} fotogramas" + (f" de los {self.expected_frames} que declara la cabecera"
                                                     if self.expected_frames else "")
                       + ". Los leídos son válidos, pero puede faltar parte del vídeo")
        elif self.expected_frames and self.count < self.expected_frames:
            pre_level = "alerta"
            pre.append(f"FALTAN FOTOGRAMAS: la cabecera declara {self.expected_frames} y solo se han podido leer "
                       f"{self.count}")
        if self.times and self.video_duration and not self.raw_stream:
            d = [x for x in self.deltas if x > 0]
            end = self.times[-1] + (statistics.median(d) if d else 0.0)
            if end < self.video_duration * 0.9 - 0.1:
                pre_level = "alerta"
                pre.append(f"la cabecera indica {human_time(self.video_duration)} de vídeo pero solo hay imagen "
                           f"hasta {human_time(end)}")
        if self.raw_stream:
            pre_level = pre_level or "aviso"
            pre.append("Flujo de vídeo sin contenedor o copia de un grabador: los tiempos se han reconstruido (no los "
                       "grabó la cámara) y no sirven por sí solos para medir velocidades")
        lvl, txt = self._verdict_cadence()
        if not pre:
            return lvl, txt
        order = {"ok": 0, "aviso": 1, "alerta": 2}
        return max(lvl, pre_level, key=order.get), "; ".join(pre + [txt])

    def _verdict_cadence(self) -> tuple[str, str]:
        s = self.stats()
        if s.get("cfr") is None:
            return "aviso", "No hay fotogramas suficientes para analizar la cadencia"
        nominal = s.get("nominal_fps")
        real = s.get("fps_from_median") or 0
        parts = []
        level = "ok"
        if s["cfr"]:
            parts.append(f"Frecuencia constante: {real:.3f} fps")
        elif s.get("cfr_intervals"):
            level = "aviso"
            parts.append(f"Intervalo habitual de {1000 / real:.2f} ms ({real:.3f} fps), pero con tiempos repetidos "
                         "o que retroceden")
        else:
            level = "aviso"
            parts.append(f"Frecuencia VARIABLE: {s['min_fps']:.2f}–{s['max_fps']:.2f} fps "
                         f"(media {s['real_fps']:.3f} fps)")
        if nominal and abs(nominal - real) / max(real, 1e-6) > 0.02 and s["cfr"]:
            level = "aviso"
            parts.append(f"declara {nominal:.3f} fps en la cabecera")
        pct = s["near_duplicates_pct"]
        near, exact = s["near_duplicates"], s["exact_duplicates"]
        if pct >= 1:  # el umbral solo decide el color del semáforo; los recuentos se dicen siempre
            if pct >= 20:
                level = "alerta"
            elif level == "ok":
                level = "aviso"
        if near or exact:
            eff = s.get("effective_fps")
            parts.append(f"{near} fotograma(s) ({pct:.1f} %) iguales o casi iguales al anterior"
                         f" ({exact} con la misma suma de control)"
                         + (f", ≈ {eff:.2f} fotogramas distintos por segundo" if eff and pct >= 1 else ""))
        else:
            parts.append("ningún fotograma igual al anterior")
        if s["gaps"]:
            level = "alerta" if s["gaps"] > 2 else ("aviso" if level == "ok" else level)
            parts.append(f"{s['gaps']} saltos de tiempo (posibles fotogramas perdidos)")
        if s.get("ties") or s.get("backwards"):
            level = "alerta"
            if s.get("ties"):
                parts.append(f"{s['ties']} fotograma(s) con el MISMO tiempo (PTS) que el anterior: entre ellos el "
                             "intervalo es 0 y no se puede medir velocidad")
            if s.get("backwards"):
                parts.append(f"{s['backwards']} fotograma(s) cuyo tiempo RETROCEDE respecto al anterior")
        return level, "; ".join(parts)

    def to_index(self) -> FrameIndex:
        return FrameIndex(times=list(self.times), keyframes=list(self.keyframes), types=list(self.types), exact=True)


DECODE_ERR_RE = re.compile(r"(?i)ended prematurely|truncat|corrupt|invalid data|error while decoding|"
                           r"concealing|decode_slice|missing reference|"
                           r"packet too small|partial file|moov atom not found")
RAW_FORMATS = {"h264", "hevc", "mpegvideo", "m4v", "cavsvideo", "vc1", "avs2", "avs3", "vvc", "mjpeg",
               "rawvideo", "obu", "dirac"}


def _video_duration(info: dict, vs: dict) -> float | None:
    """Duración de la pista de vídeo: la suya si la declara; si no, la del archivo solo cuando no hay otras
    pistas (el audio puede durar más que la imagen y daría una falsa alarma)."""
    d = fnum(vs.get("duration"))
    if d:
        return d
    others = [x for x in info.get("streams", []) if x is not vs and x.get("codec_type") in ("audio", "video")]
    return None if others else fnum(info.get("format", {}).get("duration"))


def is_raw_stream(info: dict) -> bool:
    """¿Flujo de vídeo sin contenedor (p. ej. .h264 / .264 / .h265 de un DVR)? En ellos no hay tiempos
    grabados ni búsqueda por tiempo fiable: los tiempos los reconstruye FFmpeg y para extraer un
    fotograma hay que decodificar desde el principio y contar."""
    names = set(str((info or {}).get("format", {}).get("format_name", "")).split(","))
    return bool(names & RAW_FORMATS)


def times_rebuilt(info: dict) -> bool:
    """¿Los tiempos no los grabó la cámara? Flujos sin contenedor y copias legibles de grabadores (services/dvr.py),
    que llevan una etiqueta que lo dice."""
    tags = (info or {}).get("format", {}).get("tags") or {}
    return is_raw_stream(info) or any(k.upper() == "VP_TIEMPOS" for k in tags)


def analyze_frames(path: str, info: dict, progress: Callable[[float], None] | None = None,
                   cancelled: Callable[[], bool] | None = None) -> FrameAnalysis:
    """Siempre con el procesador, en los dos modos de trabajo. Medido en un Mac con VideoToolbox: la
    gráfica decodifica más deprisa, pero cada fotograma debe volver a la memoria para las sumas de
    control y la detección de repetidos, y el análisis completo NO salía más rápido (6,6 s frente a
    5,2 s en H.264 1080p; igual en HEVC). Además, por procesador el resultado es idéntico en cualquier equipo."""
    return _analyze_frames(path, info, progress, cancelled, [])


class _SumsDiffer(Exception):
    """Las sumas calculadas aparte no se pueden casar con los fotogramas: hay que repetir por el camino de siempre."""


def _analyze_frames(path: str, info: dict, progress: Callable[[float], None] | None = None,
                    cancelled: Callable[[], bool] | None = None, hw: list[str] | None = None) -> FrameAnalysis:
    """Las sumas de control se calculan aparte del filtro «showinfo» (0.17.0): este, además de la suma, calcula la media y
    la desviación de cada fotograma, que no se usan y costaban más que decodificar. El resultado es idéntico; si algo no
    cuadra (otro formato, cambio de tamaño a mitad, archivo dañado) se repite como se hacía antes."""
    if (main_video_stream(info) or {}).get("pix_fmt") in SAME_SUM_FORMATS:
        try:
            return _read_frames(path, info, progress, cancelled, hw, True)
        except _SumsDiffer:
            pass
    return _read_frames(path, info, progress, cancelled, hw, False)


def _read_frames(path: str, info: dict, progress: Callable[[float], None] | None, cancelled: Callable[[], bool] | None,
                 hw: list[str] | None, apart: bool) -> FrameAnalysis:
    """Decodifica todos los fotogramas del vídeo principal una vez y obtiene para cada uno
    su marca de tiempo, tipo (I/P/B), si es clave, su suma de control (duplicado exacto)
    y si es casi idéntico al anterior (filtro mpdecimate: fotograma congelado o repetido
    con ruido de compresión)."""
    vs = main_video_stream(info)
    if not vs:
        raise RuntimeError("El archivo no contiene vídeo")
    duration = fnum(info.get("format", {}).get("duration"), 0.0) or fnum(vs.get("duration"), 0.0) or 0.0
    vi = vs["index"]
    st = start_time(info) + decode_shift(path, info)
    # «setpts=N/TB» (un segundo por fotograma) DESPUÉS de showinfo, que ya anotó el tiempo real: la salida
    # nula recibe tiempos siempre crecientes. Con tiempos repetidos (o con fotogramas B) el FFmpeg moderno
    # (7+, multihilo) avisa «non monotonically increasing dts» desde otro hilo, y ese aviso podía colarse en
    # medio de una línea de showinfo: ese fotograma no se leía y desaparecía del índice exacto (0.13.3; visto
    # con FFmpeg 8/9, hasta 3 de cada 20 análisis).
    plain = "=checksum=0" if apart else ""
    graph = (f"[0:{vi}]split=2[a][b];[a]showinfo@all{plain},setpts=N/TB[o1];"
             f"[b]scale=w='min(320,iw)':h=-2:flags=area,mpdecimate,showinfo@uniq{plain},setpts=N/TB[o2]")
    cmd = [tools.ffmpeg(), "-hide_banner", "-nostats", "-nostdin", "-threads", "0"] + list(hw or []) + ["-copyts", "-i", path,
           "-filter_complex", graph,
           "-map", "[o1]", "-fps_mode", "passthrough"] + (
               ["-c:v", "rawvideo", "-f", "framecrc", "pipe:1"] if apart else ["-f", "null", "-"]) + [
           "-map", "[o2]", "-fps_mode", "passthrough", "-f", "null", "-"]
    proc = tools.popen(cmd, stdout=subprocess.PIPE if apart else subprocess.DEVNULL, stderr=subprocess.PIPE,
                       low=True)  # ahora aprovecha más el procesador: que no se lo quite a la reproducción
    crcs: list[str] = []
    shapes: set[tuple[str, str]] = set()
    reader = None
    if apart:
        # en otro hilo: si nadie lee una de las dos salidas, FFmpeg se para al llenarse
        def read_sums(out=proc.stdout):
            for row in out:
                if row.endswith(b"\n") and not row.startswith(b"#"):  # sin salto: cortada al cancelar
                    crcs.append(row.rsplit(b",", 1)[-1].strip().decode("ascii", "replace")[2:].upper())
        reader = threading.Thread(target=read_sums, name="sumas", daemon=True)
        reader.start()
    all_frames: list[tuple[int, float, bool, str, str]] = []
    uniq_pts: set[int] = set()
    errors: list[str] = []
    backwards, last_pts = 0, None
    was_cancelled = False
    assert proc.stderr is not None
    for raw in proc.stderr:
        line = raw.decode("utf-8", "replace")
        m = SHOWINFO_RE.search(line)
        if not m:
            # el nombre del archivo y sus metadatos (líneas «Input #…» y sangradas) no cuentan: una carpeta
            # llamada «corrupto» o un título con «truncated» no son errores de lectura
            body = line.replace(path, "«archivo»")
            if not body.startswith((" ", "\t", "Input #", "Output #", "Stream mapping")) and DECODE_ERR_RE.search(body):
                msg = re.sub(r"^\[[^\]]*\]\s*", "", body.strip())[:160]
                if msg and msg not in errors and len(errors) < 20:
                    errors.append(msg)
            continue
        which, _n, pts, pts_time, iskey, ftype, checksum = m.groups()
        t_frame = fnum(pts_time)
        if t_frame is None:  # «N/A» en flujos dañados: el fotograma no tiene tiempo, no se puede situar
            continue
        t_frame -= st  # con «-copyts» son los tiempos grabados: se cuentan desde el inicio del archivo, como el visor
        if which == "all":
            if last_pts is not None and int(pts) < last_pts:
                backwards += 1
            last_pts = int(pts)
            if apart:
                shape = _SHAPE_RE.search(line)
                shapes.add(shape.groups() if shape else ("", ""))
                checksum = int(_n)  # de momento, su número de orden: la suma llega por la otra salida
            all_frames.append((int(pts), t_frame, iskey == "1", ftype, checksum))
            if progress and duration and len(all_frames) % 25 == 0:
                progress(min(1.0, t_frame / duration))
        else:
            uniq_pts.add(int(pts))
        if cancelled and cancelled():
            proc.kill()
            was_cancelled = True
            break
    proc.wait()
    if reader is not None:
        reader.join()
        proc.stdout.close()
        if was_cancelled:  # lo que ya tenía su suma
            all_frames = [f for f in all_frames if f[4] < len(crcs)]
        elif (proc.returncode != 0 or len(shapes) > 1 or not {f for f, _s in shapes} <= SAME_SUM_FORMATS
                or sorted(f[4] for f in all_frames) != list(range(len(crcs)))):
            raise _SumsDiffer
        all_frames = [(*f[:4], crcs[f[4]]) for f in all_frames]
    if not was_cancelled and proc.returncode != 0 and not all_frames:
        raise RuntimeError("FFmpeg no pudo decodificar el vídeo")
    partial = "" if was_cancelled or proc.returncode == 0 else f"código de salida {proc.returncode}"
    all_frames.sort(key=lambda x: x[0])
    times, types, keys, sums, exact, near = [], [], [], [], [], []
    prev_sum = None
    for i, (pts, t, k, ft, cs) in enumerate(all_frames):
        times.append(round(t, 6))
        types.append(ft)
        if k:
            keys.append(i)
        sums.append(cs)
        exact.append(prev_sum is not None and cs == prev_sum)
        # mpdecimate compara cada fotograma con el último conservado; los descartados son repeticiones
        near.append(i > 0 and bool(uniq_pts) and pts not in uniq_pts)
        prev_sum = cs
    near = [a or b for a, b in zip(near, exact)]
    if progress:
        progress(1.0)
    return FrameAnalysis(times=times, types=types, keyframes=keys, checksums=sums, exact_dup=exact,
                         near_dup=near, nominal_fps=parse_rate(vs.get("r_frame_rate")),
                         avg_fps=parse_rate(vs.get("avg_frame_rate")), duration=duration,
                         cancelled=was_cancelled, partial=partial, decode_errors=errors, backwards=backwards,
                         raw_stream=times_rebuilt(info), video_duration=_video_duration(info, vs),
                         expected_frames=int(vs["nb_frames"]) if str(vs.get("nb_frames", "")).isdigit() else None)


# --------------------------------------------------------------------------- resumen legible

def human_size(n: float | None) -> str:
    if n is None:
        return "—"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.2f} {unit}"
        n /= 1024
    return str(n)


def human_time(t: float | None, ms: bool = True) -> str:
    if t is None or math.isnan(t):
        return "—"
    sign = "-" if t < 0 else ""
    # se redondea a milésimas ANTES de separar horas, minutos y segundos: al revés, 59,9996 s salía como
    # «00:00:60.000» (0.13.4)
    whole, frac = f"{abs(t):.3f}".split(".") if ms else (int(abs(t)), "")
    m, s = divmod(int(whole), 60)
    h, m = divmod(m, 60)
    return f"{sign}{h:02d}:{m:02d}:{s:02d}" + (f".{frac}" if ms else "")


def summary(info: dict) -> list[tuple[str, str, str]]:
    """Lista de (sección, campo, valor) con los datos principales del archivo."""
    out: list[tuple[str, str, str]] = []
    fmt = info.get("format", {})
    sec = "Archivo"
    out.append((sec, "Formato", real_container(fmt)))
    out.append((sec, "Lector de FFmpeg", f"{fmt.get('format_long_name', '—')} ({fmt.get('format_name', '—')})"))
    out.append((sec, "Tamaño", f"{human_size(fnum(fmt.get('size')))} ({fmt.get('size', '—')} bytes)"))
    out.append((sec, "Duración", human_time(fnum(fmt.get("duration")))))
    br = fnum(fmt.get("bit_rate"))
    out.append((sec, "Tasa de bits total", f"{br / 1000:.0f} kb/s" if br else "—"))
    out.append((sec, "Inicio (start_time)", fmt.get("start_time", "—")))
    out.append((sec, "Número de pistas", str(fmt.get("nb_streams", "—"))))
    for k, v in sorted((fmt.get("tags") or {}).items()):
        out.append((sec, f"Etiqueta: {k}", str(v)))
    for s in info.get("streams", []):
        ct = s.get("codec_type", "?")
        name = {"video": "Vídeo", "audio": "Audio", "subtitle": "Subtítulos", "data": "Datos"}.get(ct, ct)
        sec = f"Pista {s.get('index')} · {name}"
        out.append((sec, "Códec", f"{s.get('codec_long_name', '—')} ({s.get('codec_name', '—')})"))
        if s.get("profile"):
            out.append((sec, "Perfil / nivel", f"{s.get('profile')} / {s.get('level', '—')}"))
        if s.get("codec_tag_string"):
            out.append((sec, "Etiqueta del códec (FourCC)", s["codec_tag_string"]))
        if ct == "video":
            out.append((sec, "Resolución", f"{s.get('width')} × {s.get('height')} px"))
            if s.get("sample_aspect_ratio") or s.get("display_aspect_ratio"):
                out.append((sec, "Relación de aspecto", f"píxel {s.get('sample_aspect_ratio', '—')}, "
                                                          f"imagen {s.get('display_aspect_ratio', '—')}"))
            out.append((sec, "Frecuencia nominal (r_frame_rate)",
                        f"{s.get('r_frame_rate')} ≈ {parse_rate(s.get('r_frame_rate')) or 0:.3f} fps"))
            out.append((sec, "Frecuencia media (avg_frame_rate)",
                        f"{s.get('avg_frame_rate')} ≈ {parse_rate(s.get('avg_frame_rate')) or 0:.3f} fps"))
            out.append((sec, "Base de tiempo", s.get("time_base", "—")))
            if s.get("nb_frames"):
                out.append((sec, "Fotogramas declarados", s["nb_frames"]))
            out.append((sec, "Formato de píxel", s.get("pix_fmt", "—")))
            if s.get("bits_per_raw_sample"):
                out.append((sec, "Profundidad de color", f"{s['bits_per_raw_sample']} bits"))
            out.append((sec, "Espacio de color", " / ".join(
                str(s.get(k, "—")) for k in ("color_space", "color_primaries", "color_transfer", "color_range"))))
            out.append((sec, "Barrido", s.get("field_order", "progresivo / desconocido")))
            out.append((sec, "Fotogramas B", str(s.get("has_b_frames", "—"))))
            for sd in s.get("side_data_list", []) or []:
                if "rotation" in sd:
                    out.append((sec, "Rotación", f"{sd['rotation']}°"))
        elif ct == "audio":
            out.append((sec, "Muestreo", f"{s.get('sample_rate', '—')} Hz"))
            out.append((sec, "Canales", f"{s.get('channels', '—')} ({s.get('channel_layout', '—')})"))
            out.append((sec, "Formato de muestra", s.get("sample_fmt", "—")))
        sbr = fnum(s.get("bit_rate"))
        if sbr:
            out.append((sec, "Tasa de bits", f"{sbr / 1000:.0f} kb/s"))
        if s.get("duration"):
            out.append((sec, "Duración", human_time(fnum(s.get("duration")))))
        if s.get("start_time"):
            out.append((sec, "Inicio", s["start_time"]))
        for k, v in sorted((s.get("tags") or {}).items()):
            out.append((sec, f"Etiqueta: {k}", str(v)))
    return out
