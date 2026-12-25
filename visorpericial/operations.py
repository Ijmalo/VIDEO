"""Operaciones de procesado con FFmpeg y Pillow. Nunca escriben sobre el original:
todas las salidas van a archivos nuevos en la carpeta del caso."""
from __future__ import annotations

import contextvars
import io
import os
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import media, tools
from .hashing import sha256

Progress = Callable[[float], None] | None
Cancelled = Callable[[], bool] | None


@dataclass
class Result:
    outputs: list[str]
    command: list[str] | str
    notes: str = ""
    mode: str = ""  # modo de trabajo con que se hizo (si se eligió uno solo para esta función)
    sanitized: bool = False  # se quitaron los metadatos de las copias (opción «Limpiar metadatos»)
    unverified: list[str] = field(default_factory=list)  # salidas que cambiaron tras publicarlas: sin huella
    dropped: list[str] = field(default_factory=list)  # pistas que el formato de salida no admite: no se copiaron



_VSEL_CACHE: dict = {}


def vsel(src: str, stream_index: int | None = None) -> str:
    """Selector FFmpeg de la pista de vídeo principal («0:N»): la MISMA que eligen el visor, el análisis y
    la exportación de un fotograma (la marcada como predeterminada o, si no hay, la primera). Antes varias
    operaciones usaban «0:V:0» (la primera pista), que en grabaciones con varias cámaras puede ser otra."""
    if stream_index is not None:
        return f"0:{stream_index}"
    try:
        st = os.stat(src)
        key = (os.path.abspath(src), st.st_size, st.st_mtime_ns)
    except OSError:
        return "0:V:0"
    if key not in _VSEL_CACHE:
        from .media import main_video_stream, probe
        try:
            vs = main_video_stream(probe(src))
        except Exception:
            vs = None
        _VSEL_CACHE[key] = f"0:{vs['index']}" if vs else "0:V:0"
    return _VSEL_CACHE[key]

def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suf = path.stem, path.suffix
    i = 2
    while True:
        p = path.with_name(f"{stem}_{i}{suf}")
        if not p.exists():
            return p
        i += 1


def fmt_t(t: float) -> str:
    return f"{max(0.0, t):.6f}"


# Aceleración por hardware: activada siempre que se pueda. La decodificación por hardware se usa
# al recodificar, unir, estabilizar y crear GIF; NO en la extracción de fotogramas, el corte
# inteligente ni el análisis forense, donde se exige el mismo resultado exacto en cualquier equipo.
HW_DECODE = True

# Modo de trabajo. «rapido» (por defecto): la tarjeta gráfica en todo lo posible. «pericial»: el
# procesador allí donde la exactitud lo exige (decodificación de fotogramas y análisis idénticos en
# cualquier equipo, codificación reproducible). Una función concreta puede pedir el modo pericial
# solo para ella con `in_mode(fn, "pericial")`: se aplica al hilo que la ejecuta.
MODE = "rapido"
MODE_NAMES = {"rapido": "rápido (tarjeta gráfica)", "pericial": "pericial (procesador, resultado exacto)"}
_LOCAL = threading.local()


def current_mode() -> str:
    return getattr(_LOCAL, "mode", None) or MODE


def in_mode(fn, mode: str | None):
    """Envuelve `fn` para que se ejecute en el modo indicado (None = el modo global)."""
    if not mode:
        return fn

    def wrapped(*a, **k):
        prev = getattr(_LOCAL, "mode", None)
        _LOCAL.mode = mode
        try:
            res = fn(*a, **k)
        finally:
            _LOCAL.mode = prev
        if isinstance(res, Result):
            res.mode = mode
        return res
    return wrapped


def hw_in() -> list[str]:
    """Opciones de entrada para decodificar con la tarjeta gráfica (VideoToolbox, D3D11, NVDEC, QSV…).
    En modo pericial no se usan: decodifica el procesador."""
    return ["-hwaccel", "auto"] if HW_DECODE and current_mode() == "rapido" else []


def software_preset(presets: list[str]) -> str | None:
    """Primer perfil que codifica por procesador (el habitual en modo pericial)."""
    for k in presets:
        if not ENCODE_PRESETS.get(k, {}).get("hw"):
            return k
    return None


def _without_hw(args: list[str]) -> list[str]:
    out, skip = [], False
    for a in args:
        if skip:
            skip = False
            continue
        if a == "-hwaccel":
            skip = True
            continue
        out.append(a)
    return out


def steady_aac(args: list[str]) -> list[str]:
    """Codificador AAC con el método de siempre («twoloop»). El que FFmpeg 9.1 usa por defecto («nmr») entra en un bucle
    sin fin con algunos sonidos (un pitido tras un silencio, a 192 kb/s) y la exportación no terminaba nunca (0.16.2)."""
    out: list[str] = []
    for a in args:
        codec = out[-1] if out else ""
        out.append(a)
        if a == "aac" and (codec == "-c:a" or codec.startswith("-c:a:")) and "-aac_coder" + codec[2:] not in args:
            out += ["-aac_coder" + codec[2:], "twoloop"]
    return out


def run_ffmpeg(args: list[str], total: float | None = None, progress: Progress = None,
               cancelled: Cancelled = None, stderr_tail: list[str] | None = None,
               validate: Callable[[Path], None] | None = None, internal: bool = False) -> list[str]:
    """Ejecuta ffmpeg informando del progreso. Devuelve el comando completo. Si falla con
    decodificación por hardware (driver raro, formato no admitido), se repite por software.
    `internal`: paso intermedio en una carpeta privada (no es una entrega): se escribe directamente, sin
    temporal, limpieza ni huella (auditoría 0.11.1, R-04: el corte inteligente hasheaba cada trozo)."""
    args = steady_aac(args)
    try:
        return _run_ffmpeg(args, total, progress, cancelled, stderr_tail, validate, internal)
    except RuntimeError as e:
        if "-hwaccel" not in args or "cancelada" in str(e) or (cancelled and cancelled()):
            raise
        return _run_ffmpeg(_without_hw(args), total, progress, cancelled, stderr_tail, validate, internal)


# Trabajo en curso (lo abre `custody()` en el hilo del trabajo): si hay que limpiar las copias, y el registro de lo
# que se publicó (huella e identidad de cada destino, tomadas ANTES de publicar). `_run_ffmpeg` lo rellena.
_JOB: contextvars.ContextVar = contextvars.ContextVar("vp_job", default=None)
# Comprobación de que el original sigue siendo la versión identificada, justo antes de publicar su copia
_SOURCE_CHECK: contextvars.ContextVar = contextvars.ContextVar("vp_source_check", default=None)


@dataclass
class PubRecord:
    """Lo que se publicó en un destino: huella de los bytes publicados e identidad del archivo justo después."""
    sha256: str
    ident: tuple | None
    clean: bool


class Job:
    def __init__(self, sanitize: bool):
        self.sanitize = sanitize
        self.records: dict[str, PubRecord] = {}


class custody:
    """`with custody(sanitize) as job:` cada salida de FFmpeg de este hilo se limpia (si se pidió) fuera de la
    carpeta de entrega, se le calcula la huella y solo entonces se publica, sin pisar nada que haya aparecido en
    el destino; `job.records` guarda qué se publicó (revisión de 8425432, apartados 1–3)."""

    def __init__(self, sanitize: bool = False):
        self.job = Job(sanitize)

    def __enter__(self) -> Job:
        self._tok = _JOB.set(self.job)
        return self.job

    def __exit__(self, *exc):
        _JOB.reset(self._tok)
        return False


class source_bound:
    """`with source_bound(path, sha):` la copia solo se publica si el original sigue teniendo esa huella al
    terminar FFmpeg (si se sustituye mientras tanto, la copia sería de otra versión)."""

    def __init__(self, path: str, sha: str, cancelled: Cancelled = None):
        self.path, self.sha, self.cancelled = path, sha, cancelled

    def check(self):
        from .hashing import sha256_stable
        try:
            now = sha256_stable(self.path, cancelled=self.cancelled)
        except RuntimeError as e:
            if "cancelada" in str(e):
                raise
            now = None
        if now != self.sha:
            raise RuntimeError("El original cambió durante la operación: la copia no corresponde a la versión "
                               "identificada y no se ha guardado.")

    def __enter__(self):
        self._tok = _SOURCE_CHECK.set(self.check)
        return self

    def __exit__(self, *exc):
        _SOURCE_CHECK.reset(self._tok)
        return False


def file_ident(path) -> tuple | None:
    """Identidad de un archivo concreto: si cambia, ya no es el mismo (se sustituyó o se reescribió). El
    «ctime» cambia con cualquier escritura en macOS y Linux aunque se restaure la fecha de modificación."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    # En Windows st_ctime es la fecha de CREACIÓN: se usa la «ChangeTime» de NTFS, que, como el ctime de
    # macOS y Linux, cambia con cualquier escritura aunque luego se restaure la fecha de modificación (0.13.3)
    ctime = st.st_ctime_ns if os.name != "nt" else _win_change_time(path)
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, ctime)


def _win_change_time(path) -> int:
    """ChangeTime de Windows (FILE_BASIC_INFO), en unidades de 100 ns; 0 si no se puede leer."""
    import ctypes
    from ctypes import wintypes

    class _BasicInfo(ctypes.Structure):
        _fields_ = [("CreationTime", ctypes.c_int64), ("LastAccessTime", ctypes.c_int64),
                    ("LastWriteTime", ctypes.c_int64), ("ChangeTime", ctypes.c_int64),
                    ("FileAttributes", wintypes.DWORD)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k32.GetFileInformationByHandleEx.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    FILE_READ_ATTRIBUTES, SHARE_ALL, OPEN_EXISTING, BACKUP_SEMANTICS = 0x80, 0x7, 3, 0x02000000
    h = k32.CreateFileW(str(path), FILE_READ_ATTRIBUTES, SHARE_ALL, None, OPEN_EXISTING, BACKUP_SEMANTICS, None)
    if not h or h == wintypes.HANDLE(-1).value:
        return 0
    try:
        info = _BasicInfo()
        if not k32.GetFileInformationByHandleEx(h, 0, ctypes.byref(info), ctypes.sizeof(info)):  # FileBasicInfo
            return 0
        return int(info.ChangeTime)
    finally:
        k32.CloseHandle(h)


_SEQ_RE = None
_SEQ_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp", ".ppm", ".pgm", ".dpx", ".tga", ".exr"}


def _ff_output_kind(args: list[str]) -> tuple[str, Path | None]:
    """Qué escribe FFmpeg: «file» (un archivo: temporal propio y publicación), «sequence» (fotogramas
    numerados), «pipe» o «null». Un «%» en el nombre o en la carpeta NO hace una secuencia: solo un patrón de
    numeración real (%d, %06d…) en el nombre de una imagen (el muxer de imágenes es el único que numera)."""
    global _SEQ_RE
    import re
    if _SEQ_RE is None:
        _SEQ_RE = re.compile(r"(?<!%)(?:%%)*%0?\d*d")
    last = args[-1] if args else "-"
    if last == "-" or last.startswith("pipe:"):
        return "pipe", None
    if last in (os.devnull, "NUL", "/dev/null"):
        return "null", None
    if last.startswith("-"):
        return "pipe", None
    p = Path(last)
    if p.suffix.lower() in _SEQ_EXTS and _SEQ_RE.search(p.name) and "-update" not in args:
        return "sequence", p
    return "file", p


def _private_dir() -> Path:
    """Carpeta privada fuera de la entrega (temporal del sistema, solo para este usuario)."""
    import tempfile
    try:
        return Path(tempfile.mkdtemp(prefix="vp_privado_"))
    except OSError as e:
        raise RuntimeError(f"No se pudo reservar un temporal privado ({e}). No se ha ejecutado FFmpeg.") from e


def _drop_private(f: Path) -> None:
    """Borra un archivo de trabajo creado con `_private_dir()` y su carpeta."""
    import shutil
    shutil.rmtree(f.parent, ignore_errors=True) if f.parent.name.startswith("vp_privado_") else \
        f.unlink(missing_ok=True)


def _reserve_beside(dest: Path) -> Path:
    """Temporal exclusivo junto al destino, con su misma extensión (el formato lo decide la extensión)."""
    import tempfile
    try:
        fd, name = tempfile.mkstemp(prefix=".vp_ff_", suffix=dest.suffix, dir=str(dest.parent))
    except OSError as e:
        raise RuntimeError(f"No se pudo reservar un temporal junto al destino ({e}). "
                           "No se ha ejecutado FFmpeg y el destino no se ha tocado.") from e
    os.close(fd)
    return Path(name)


def _copy_hashing(src: Path, dst: Path, cancelled: Cancelled = None) -> str:
    """Copia `src` en `dst` (ya reservado) y devuelve la huella de los bytes escritos."""
    import hashlib
    from .hashing import CHUNK
    h = hashlib.sha256()
    with open(src, "rb") as fi, open(dst, "wb") as fo:
        while True:
            if cancelled and cancelled():
                raise RuntimeError("Operación cancelada")
            buf = fi.read(CHUNK)
            if not buf:
                break
            h.update(buf)
            fo.write(buf)
    return h.hexdigest()


class DestinationChanged(RuntimeError):
    pass


def _publish(tmp: Path, dest: Path, authorized: tuple | None) -> None:
    """Publica el temporal propio `tmp` en `dest`. Si el destino no existía al empezar, no se sobrescribe nada que
    haya aparecido después (enlace sin sobrescribir o reserva exclusiva). Si existía, solo se sustituye si sigue
    siendo el mismo archivo que se autorizó sustituir."""
    if authorized is None:
        try:
            os.link(tmp, dest)
        except FileExistsError:
            raise DestinationChanged(f"Mientras se trabajaba apareció otro archivo «{dest.name}» en el destino: "
                                     "no se ha sobrescrito. Elija otro nombre o vuelva a intentarlo.") from None
        except OSError:
            # volumen sin enlaces duros: se reserva el nombre en exclusiva y se sustituye esa reserva propia
            try:
                fd = os.open(dest, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666)
            except FileExistsError:
                raise DestinationChanged(f"Mientras se trabajaba apareció otro archivo «{dest.name}» en el "
                                         "destino: no se ha sobrescrito. Elija otro nombre o vuelva a "
                                         "intentarlo.") from None
            os.close(fd)
            os.replace(tmp, dest)  # sustituye la reserva propia, recién creada
        else:
            tmp.unlink(missing_ok=True)
        return
    if file_ident(dest) != authorized:
        raise DestinationChanged(f"El archivo de destino «{dest.name}» cambió mientras se trabajaba (lo sustituyó "
                                 "otro programa u otro trabajo): no se ha sustituido.")
    os.replace(tmp, dest)


def _finalize(stage: Path, dest: Path, authorized: tuple | None, *, clean: bool,
              cancelled: Cancelled = None, precleaned: bool = False) -> None:
    """Termina una salida escrita en el temporal propio `stage` (privado si `clean`): la limpia y comprueba, la
    lleva a un temporal exclusivo junto al destino, calcula su huella, comprueba que el original no cambió y la
    publica. Todo antes del siguiente elemento de un lote. Nada se publica si falla cualquier paso."""
    job = _JOB.get()
    final = stage
    try:
        # `precleaned`: ya se limpió junto con otros (una sola llamada a ExifTool para toda una secuencia)
        cleaned = True if (clean and precleaned) else (_clean_in_place(stage) if clean else False)
        if cancelled and cancelled():
            raise RuntimeError("Operación cancelada")
        digest = None
        if clean:
            final = _reserve_beside(dest)
            digest = _copy_hashing(stage, final, cancelled)  # solo bytes ya limpios entran en la entrega
        elif job is not None:
            from .hashing import sha256_stable
            digest = sha256_stable(str(final), cancelled=cancelled)
        check = _SOURCE_CHECK.get()
        if check is not None:
            check()
        if cancelled and cancelled():
            raise RuntimeError("Operación cancelada")
        from .services import guard
        guard.check_dest(dest)
        _publish(final, dest, authorized)
        if job is not None:
            job.records[str(dest)] = PubRecord(digest or "", file_ident(dest), cleaned)
    finally:
        for t in {stage, final}:
            try:
                t.unlink(missing_ok=True)
            except OSError:
                pass


def explain_error(lines: list[str], out: Path | None = None) -> str:
    """El error de FFmpeg con una primera línea que se entienda, si es de los conocidos, y debajo el texto original
    (0.15.2: «Could not find tag for codec…» no le decía a nadie que bastaba con elegir MKV)."""
    import re
    text = "\n".join(lines)
    ext = (out.suffix.lstrip(".").upper() if out else "") or "de salida"
    use = " Elija MKV, que admite casi todo, o «Recodificar»."
    why = ""
    m = re.search(r"Could not find tag for codec (\S+) in stream", text)
    if m:
        why = f"El formato {ext} no admite «{m.group(1)}» sin recodificar." + use
    elif "Only VP8 or VP9 or AV1 video" in text:
        why = "WebM solo admite vídeo VP8, VP9 o AV1 y audio Vorbis u Opus: este archivo lleva otros." + use
    elif "only supported in MP4" in text or "Could not write header" in text:
        why = f"El formato {ext} no admite alguna de las pistas de este archivo." + use
    elif "unknown timestamp" in text or "first pts and dts value must be set" in text or \
            "first pts value must be set" in text:
        why = (f"Este vídeo no lleva el tiempo de cada fotograma y el formato {ext} lo exige. Cambie el contenedor a "
               "MP4 o use «Recodificar» (hay perfiles sin pérdida).")
    elif "No space left on device" in text:
        why = "No queda espacio libre en el disco."
    elif "input dimensions too small" in text or "is not valid for DNxHD" in text or "DNXHD" in text.upper() and \
            "256x120" in text:
        why = "DNxHR necesita una imagen de al menos 256 × 120 px. Elija otro perfil."
    tail = "FFmpeg devolvió un error:\n" + "\n".join(lines[-12:])
    return f"{why}\n\n{tail}" if why else tail


def short_error(msg) -> str:
    """Una línea con lo que ha fallado, para listas y avisos de lotes: la explicación o, si no la hay, la última
    línea de FFmpeg."""
    lines = [x.strip() for x in str(msg).splitlines() if x.strip()]
    if not lines:
        return str(msg)
    return lines[-1] if lines[0].startswith("FFmpeg devolvió un error") else lines[0]


def _run_ffmpeg(args: list[str], total: float | None = None, progress: Progress = None,
                cancelled: Cancelled = None, stderr_tail: list[str] | None = None,
                validate: Callable[[Path], None] | None = None, internal: bool = False) -> list[str]:
    # Cada archivo de salida se escribe en un temporal propio (obligatorio: si no se puede reservar, no se ejecuta
    # FFmpeg). Si hay que limpiar los metadatos, ese temporal está FUERA de la carpeta de entrega y solo los bytes
    # ya limpios llegan a ella. Al terminar bien se publica (ver `_finalize`); si falla o se cancela, el destino
    # sigue intacto y no queda nada a medias.
    import shutil
    kind, out_file = _ff_output_kind(args)
    if internal:
        kind = "pipe"
    run_args = args
    stage = private = None
    authorized = None
    clean = False
    if kind == "sequence":
        # FFmpeg lee TODA la ruta como patrón: un «%» literal de la carpeta se escribe «%%»
        run_args = args[:-1] + [str(out_file.parent).replace("%", "%%") + os.sep + out_file.name]
    elif kind == "file":
        job = _JOB.get()
        clean = bool(job and job.sanitize and _cleanable(out_file))
        authorized = file_ident(out_file)
        if clean:
            private = _private_dir()
            stage = private / ("salida" + out_file.suffix)
        else:
            stage = _reserve_beside(out_file)
        run_args = args[:-1] + [str(stage)]
    cmd = [tools.ffmpeg(), "-hide_banner", "-nostdin", "-y", "-progress", "pipe:1", "-nostats"] + run_args
    shown = [tools.ffmpeg(), "-hide_banner", "-nostdin", "-y", "-progress", "pipe:1", "-nostats"] + args

    def _discard():
        if stage is not None:
            try:
                stage.unlink(missing_ok=True)
            except OSError:
                pass
        if private is not None:
            shutil.rmtree(private, ignore_errors=True)
    try:
        proc = tools.popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except BaseException:
        _discard()
        raise
    err_lines: list[str] = []

    def _read_err():
        assert proc.stderr is not None
        for raw in proc.stderr:
            err_lines.append(raw.decode("utf-8", "replace").rstrip())
            del err_lines[:-40]

    th = threading.Thread(target=_read_err, daemon=True)
    th.start()
    assert proc.stdout is not None
    # FFmpeg informa cada medio segundo aunque se haya quedado atascado: avanza si cambia alguno de estos datos
    seen: dict[str, str] = {}
    tools.beat()
    for raw in proc.stdout:
        line = raw.decode("utf-8", "replace").strip()
        name, _, value = line.partition("=")
        if name in ("frame", "out_time_us", "total_size") and seen.get(name) != value:
            seen[name] = value
            tools.beat()
        if line.startswith("out_time_us=") and total and progress:
            try:
                progress(min(1.0, int(line.split("=")[1]) / 1e6 / total))
            except ValueError:
                pass
        if cancelled and cancelled():
            proc.kill()
            proc.wait()
            tools.beat(False)
            _discard()
            raise RuntimeError("Operación cancelada")
    proc.wait()
    tools.beat(False)
    th.join(timeout=2)
    if stderr_tail is not None:
        stderr_tail[:] = err_lines
    if proc.returncode != 0:
        _discard()
        raise RuntimeError(explain_error(err_lines, out_file))
    if stage is not None:
        try:
            if validate is not None:
                validate(stage)
            _finalize(stage, out_file, authorized, clean=clean, cancelled=cancelled)
        finally:
            _discard()
    if progress:
        progress(1.0)
    return shown


CONTAINERS = {
    "MP4": ".mp4", "MKV (Matroska)": ".mkv", "MOV (QuickTime)": ".mov", "TS (MPEG-TS)": ".ts",
    "AVI": ".avi", "M4V": ".m4v", "WebM": ".webm",
}


_MOV_FAMILY = (".mp4", ".m4v", ".mov")
_TEXT_SUBS = {"subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text", "microdvd", "subviewer"}


@dataclass
class CopyPlan:
    """Qué pistas se copian al formato elegido, cómo, y cuáles no caben en él."""
    maps: list[str]
    codecs: list[str]
    notes: str = ""
    dropped: list[str] = field(default_factory=list)
    video: str = ""      # códec del vídeo que se copia, para comprobar la copia
    audio: int = 0       # pistas de audio que se copian


def _subtitle_codec(codec: str, ext: str) -> str | None:
    """Cómo pasa un subtítulo a ese formato: «copy», un códec de texto o None si no cabe."""
    text = codec in _TEXT_SUBS
    if ext in _MOV_FAMILY:
        return "copy" if codec == "mov_text" else "mov_text" if text else None
    if ext == ".mkv":
        return "srt" if codec in ("mov_text", "text") else None if codec in ("eia_608", "dvb_teletext") else "copy"
    if ext == ".webm":
        return "copy" if codec == "webvtt" else "webvtt" if text else None
    if ext in (".ts", ".m2ts", ".mts"):
        return "copy" if codec in ("dvb_subtitle", "dvb_teletext", "hdmv_pgs_subtitle") else None
    return "copy" if codec == "xsub" and ext == ".avi" else None


def _stream_fits(st: dict, ext: str) -> bool:
    kind, codec = st.get("codec_type"), st.get("codec_name") or "unknown"
    if kind == "attachment":
        return ext == ".mkv"
    if (st.get("disposition") or {}).get("attached_pic"):
        return ext in _MOV_FAMILY + (".mkv",)
    if kind == "subtitle":
        return _subtitle_codec(codec, ext) is not None
    if kind in ("video", "audio"):
        return True
    if ext == ".mov":
        return True
    if ext == ".mp4":  # la telemetría de GoPro (gpmd) cabe; el código de tiempo y otras pistas propias, no
        return codec not in ("unknown", "none")
    return ext in (".ts", ".m2ts", ".mts") and codec not in ("unknown", "none")


def copy_plan(src: str, out: Path, streams: list[int] | None = None, inp: int = 0,
              kinds: tuple[str, ...] | None = None, first_sub: int = 0) -> CopyPlan:
    """Pistas de `src` que se copian en `out`. FFmpeg no omite por sí solo las que el formato no admite: con una sola
    (el código de tiempo de una GoPro, los subtítulos de un MP4 al pasar a MKV) se negaba a hacer la copia entera
    (0.15.2). Aquí se dejan fuera, o se convierten si son subtítulos de texto, y se dice cuáles."""
    ext = Path(out).suffix.lower()
    try:
        every = media.probe(src).get("streams", [])
    except Exception:  # noqa: BLE001  (que lo intente FFmpeg)
        every = []
    if not every:
        return CopyPlan([x for i in streams for x in ("-map", f"{inp}:{i}")] if streams else ["-map", str(inp)], [])
    want = [s for s in every if (streams is None or s.get("index") in streams)
            and (kinds is None or s.get("codec_type") in kinds)]
    keep = [s for s in want if _stream_fits(s, ext)]
    if want and not keep and kinds is None:
        raise RuntimeError(f"El formato {ext.lstrip('.').upper()} no admite ninguna de las pistas elegidas.")
    if len(keep) == len(every):
        maps = ["-map", str(inp)]
    else:
        maps = [x for s in keep for x in ("-map", f"{inp}:{s['index']}")]
    codecs: list[str] = []
    subs = [s for s in keep if s.get("codec_type") == "subtitle"]
    for n, s in enumerate(subs):
        c = _subtitle_codec(s.get("codec_name") or "", ext)
        if c and c != "copy":
            codecs += [f"-c:s:{first_sub + n}", c]
    dropped = [stream_label(s) for s in want if s not in keep]
    notes = (f"El formato {ext.lstrip('.').upper()} no admite estas pistas y no se han copiado: "
             + "; ".join(dropped) + ". El vídeo y el audio van completos.") if dropped else ""
    main = next((s for s in keep if s.get("codec_type") == "video"
                 and not (s.get("disposition") or {}).get("attached_pic")), None)
    if ext == ".avi" and (main or {}).get("codec_name") == "h264":
        # AVI guarda el H.264 de otra forma; al venir de MKV, FFmpeg no lo convierte solo y fallaba
        codecs += ["-bsf:v", "h264_mp4toannexb"]
    return CopyPlan(maps, codecs, notes, dropped, (main or {}).get("codec_name") or "",
                    sum(1 for s in keep if s.get("codec_type") == "audio"))


def _copy_in(src: str) -> list[str]:
    """Opciones de entrada para copiar sin recodificar. AVI, MPG y VOB no llevan el tiempo en todos los fotogramas: si
    no se completan, MKV y TS rechazan la copia y en MP4 quedaban fotogramas con el tiempo repetido (0.15.2)."""
    try:
        name = (media.probe_cached(src).get("format") or {}).get("format_name") or ""
    except Exception:  # noqa: BLE001
        return []
    return ["-fflags", "+genpts"] if name in ("avi", "mpeg") else []


def _avi_reordered(src: str) -> bool:
    try:
        info = media.probe_cached(src)
    except Exception:  # noqa: BLE001
        return False
    return media._avi_reordered(info, media.main_video_stream(info) or {})


@dataclass
class _Packets:
    """Paquetes de vídeo de una copia, en el orden en que están guardados."""
    dts: list[int] = field(default_factory=list)
    pts: list[int | None] = field(default_factory=list)
    data: list[tuple[str, str]] = field(default_factory=list)  # (tamaño, suma de control): identifica cada fotograma
    tick: float = 0.0


def _copied_packets(args: list[str], cancelled: Cancelled = None) -> _Packets:
    """Los paquetes que saldrían de una copia, sin escribirla: solo se leen."""
    from fractions import Fraction
    lst = _private_dir() / "paquetes.txt"
    got = _Packets()
    try:
        run_ffmpeg([*args, "-an", "-sn", "-dn", "-c", "copy", "-f", "framecrc", str(lst)], None, None, cancelled,
                   internal=True)
        with open(lst, encoding="utf-8") as f:
            for line in f:
                if line.startswith("#tb 0:"):
                    got.tick = float(Fraction(line.split(":")[1].strip()))
                elif not line.startswith("#"):
                    c = [x.strip() for x in line.split(",")]
                    pts = int(c[2]) if c[2].lstrip("-").isdigit() else None
                    got.dts.append(int(c[1]))
                    got.pts.append(None if pts is None or pts - int(c[1]) >= _NO_TIME else pts)
                    got.data.append((c[4], c[5]))
    finally:
        _drop_private(lst)
    return got


_ORDER_NOTE = ("Este AVI no guarda en qué momento se ve cada fotograma y no se ha podido deducir: en la copia, algunos "
               "programas pueden mostrar fotogramas en otro orden. Para una copia exacta, use «Recodificar» con un "
               "perfil sin pérdida.")
_NO_TIME = 10 ** 9
_MAX_FIXES = 1000  # las que caben con holgura en la línea de comandos de Windows (32 767 letras)


def _sum(terms: list[str]) -> str:
    """Suma por mitades: FFmpeg solo admite fórmulas de hasta cien niveles, y una suma seguida gasta uno por término."""
    if len(terms) < 3:
        return "+".join(terms)
    half = len(terms) // 2
    return f"({_sum(terms[:half])})+({_sum(terms[half:])})"


def _show_order(src: str, vmap: str, pre: list[str] = (), post: list[str] = (), limit: list[str] = (),
                past: float | None = None, start: float = 0.0, bsf: str = "",
                cancelled: Cancelled = None) -> tuple[str, _Packets | None]:
    """AVI con fotogramas B: filtro que da a cada fotograma copiado el momento en que se ve ("" si no se puede).

    AVI solo guarda los fotogramas en el orden en que se decodifican, y FFmpeg copiaba a MP4 o MKV ese orden como si
    fuera el de verse: en otros programas la imagen iba adelante y atrás (0.16.3). «dts2pts» lee el orden del propio
    H.264, pero se equivoca en unos pocos fotogramas del último grupo, al acabarse la lectura. Se compara con otra
    lectura que sigue más allá del final (y vuelve a empezar el archivo si hace falta) y se corrigen esos.
    `past`: segundos que hay que leer desde `start` (el principio de la copia) para pasar del fotograma clave
    siguiente a su final."""
    codec = (media.main_video_stream(media.probe_cached(src)) or {}).get("codec_name")
    find = "dts2pts" if codec == "h264" else ""
    chain = ",".join(x for x in (bsf, find) if x)
    # un fotograma sin tiempo lo rellenaría FFmpeg a su manera, sin decirlo: se marca con uno imposible
    mark = f"setts=pts='if(eq(PTS,NOPTS)+lt(PTS,DTS),DTS+{_NO_TIME},PTS)'"
    use = ["-bsf:v", ",".join(x for x in (chain, mark) if x)]
    head = [*_copy_in(src), *pre]
    want = _copied_packets([*head, "-i", src, *post, *limit, "-map", vmap, *use], cancelled)
    n = len(want.dts)
    if not n:
        return "", None
    if past is None:
        past = (max(want.dts) - min(want.dts)) * want.tick + 2.0

    def real(at: float, opts: list[str], after: list[str]) -> list[int]:
        got = _copied_packets(["-stream_loop", "1", *_copy_in(src), *opts, "-i", src, *after, "-t", fmt_t(at + past),
                               "-map", vmap, *use], cancelled) if find else want
        first = next((i for i in range(len(got.dts) - n + 1)
                      if got.data[i] == want.data[0] and got.data[i:i + n] == want.data), None)
        if first is None:
            return []
        # tras el final de la copia los tiempos se cuentan seguidos: al volver a empezar el archivo, FFmpeg deja un
        # hueco si el sonido es más largo que la imagen
        last = first + n - 1
        gaps = [y - x for x, y in zip(got.dts, got.dts[1:last + 1])]
        step = max(set(gaps), key=gaps.count) if gaps else 1
        even = {d: got.dts[last] + (i + 1) * step for i, d in enumerate(got.dts[last + 1:])}
        move = want.dts[0] - got.dts[first]
        out = [even.get(p, p) + move if p is not None else None for p in got.pts[first:first + n]]
        return [] if None in out or len(set(out)) != n or any(p < d for p, d in zip(out, want.dts)) else out
    pts = real(0.0, list(pre), list(post))
    if not pts and find and (pre or post):
        # con grupos abiertos, el orden solo se sabe leyendo desde el principio del archivo
        pts = real(start, [], [])
    if not pts:
        return "", None
    # cuánto se adelanta la decodificación: el primero que se ve ha de coincidir con el principio de la copia
    lags = [p - d for p, d in zip(sorted(pts), sorted(want.dts))]
    lag = max(set(lags), key=lags.count)
    wrong = [i for i in range(n) if want.pts[i] != pts[i]]
    if len(wrong) > _MAX_FIXES:
        return "", None
    value, low = "PTS", min(pts) - 1
    if wrong:
        value = f"if(st(0,{_sum([f'eq(N,{i})*{pts[i] - low}' for i in wrong])}),ld(0){low:+d},PTS)"
    want.pts = [p - lag for p in pts]
    return ",".join(x for x in (chain, f"setts=pts='{value}-{lag}':dts='DTS-{lag}'") if x), want


def _keep_order(src: str, out: Path, plan: CopyPlan, cancelled: Cancelled = None) -> None:
    """Completa el plan de una copia entera para que cada fotograma de un AVI se vea en su momento."""
    if not plan.video or Path(out).suffix.lower() == ".avi" or not _avi_reordered(src):
        return
    fix, _ = _show_order(src, vsel(src, None), cancelled=cancelled)
    if fix:
        plan.codecs += ["-bsf:v", fix]
    else:
        plan.notes = "\n".join(x for x in (plan.notes, _ORDER_NOTE) if x)


def _copy_check(plan: CopyPlan, out: Path) -> Callable[[Path], None]:
    """Comprueba la copia antes de publicarla: MPEG-TS acepta sin quejarse vídeos que después nadie puede leer
    (MJPEG, ProRes, WMV, FLV…) y se entregaba un archivo inservible como si estuviera bien (0.15.2)."""
    def check(tmp: Path):
        if not plan.video and not plan.audio:
            return
        got = media.probe(str(tmp)).get("streams", [])
        known = [s for s in got if (s.get("codec_name") or "unknown") not in ("unknown", "none", "bin_data")]
        # H.265 en AVI se escribe sin queja y después se lee como vídeo sin comprimir: no se ve nada
        bad = plan.video and not any(s.get("codec_type") == "video" and (s.get("codec_name") != "rawvideo" or
                                                                         plan.video == "rawvideo") for s in known)
        if bad or sum(1 for s in known if s.get("codec_type") == "audio") < plan.audio:
            what = f"el vídeo «{plan.video}»" if bad else "el audio de este archivo"
            raise RuntimeError(f"El formato {Path(out).suffix.lstrip('.').upper()} no admite {what}: la copia no se "
                               "podría ver o le faltaría el sonido. Elija MKV, que admite casi todo, o «Recodificar». "
                               "No se ha guardado nada.")
    return check


def _seeks_exactly(src: str) -> bool:
    """MP4/MOV: FFmpeg salta por tiempo de presentación. En los demás formatos (MKV, TS, AVI, WMV…) retrocede un
    poco más si hay fotogramas B y acaba en el fotograma clave ANTERIOR al pedido."""
    return Path(src).suffix.lower() in _MOV_FAMILY + (".3gp", ".3g2", ".qt") or \
        "mov" in ((media.probe_cached(src).get("format") or {}).get("format_name") or "")


_INDEXED = ("matroska", "webm", "avi", "asf", "flv", "mov", "mxf")  # formatos con índice: el salto acierta


def decode_seek(src: str, t: float, stream_index: int | None = None,
                end: float | None = None) -> tuple[list[str], list[str]]:
    """Cómo llegar decodificando al fotograma del tiempo `t`: (opciones antes de «-i», filtros que van los primeros).
    Con `end`, los filtros también cortan ahí.

    El «-ss» de FFmpeg no basta en todos los formatos (0.15.2): en TS, MTS, MPG y VOB cae en mitad de un grupo de
    fotogramas y el primero que sale es el del SIGUIENTE fotograma clave (hasta varios segundos después); en MP4 con
    grupos abiertos (H.265) pasa lo mismo justo antes de un clave, y en AVI con fotogramas B los tiempos cambian tras
    el salto. Por eso se salta antes de un fotograma clave conocido y se descarta por tiempo hasta el pedido. Con
    «-copyts» los tiempos son los grabados en el archivo: sin él, FFmpeg los cuenta en TS desde la primera pista que
    usa, y no desde el inicio del archivo como el visor.

    Si los filtros salen vacíos, el salto normal es exacto y no hay nada que descartar."""
    if t <= 0:
        return [], []
    try:
        info = media.probe_cached(src)
    except Exception:  # noqa: BLE001
        return ["-ss", fmt_t(t)], []
    name = (info.get("format") or {}).get("format_name") or ""
    vs = next((s for s in info.get("streams", []) if s.get("index") == stream_index), None) \
        or media.main_video_stream(info) or {}
    reorders = int(vs.get("has_b_frames") or 0) > 0
    if "mov" in name:
        base = max(0.0, t - 0.5) if reorders else t
    elif t < 1.0 or (name == "avi" and reorders) or media.is_raw_stream(info):
        base = 0.0
    elif any(k in name for k in _INDEXED):
        base = t
    else:
        base = max(0.0, media.key_before(src, info, t, vs.get("index")) - 1.0)
    if base == t:
        return ["-ss", fmt_t(t)], []
    st = media.start_time(info) + media.decode_shift(src, info)
    trim = f"trim=start={t + st:.6f}" + (f":end={end + st:.6f}" if end is not None else "")
    return ["-copyts"] + (["-ss", fmt_t(base)] if base > 0 else []), [trim, "setpts=PTS-STARTPTS"]


SEEK_MARGIN = 10.0


def _key_dts(src: str, base: float, start: float) -> float:
    """Tiempo de decodificación del fotograma clave que se ve en `start`: con fotogramas B es algo anterior, y es el
    que FFmpeg mira para descartar paquetes."""
    info = media.probe_cached(src)
    st = media.start_time(info)
    vs = media.main_video_stream(info) or {}
    fps = media.parse_rate(vs.get("avg_frame_rate")) or 25.0
    # en AVI con fotogramas B los tiempos se deducen y bailan uno o dos fotogramas (ver media.decode_shift)
    tol = 2.5 / fps if media.decode_shift(src, info) else 0.002
    try:
        r = tools.run([tools.ffprobe(), "-v", "error", "-fflags", "+genpts", "-select_streams", str(vs["index"]),
                       "-read_intervals", f"{base + st:.6f}%{start + st + 1.0:.6f}", "-show_entries", "packet=pts_time,dts_time,flags",
                       "-of", "csv=p=0", src], timeout=300)
        for line in r.stdout.decode("utf-8", "replace").splitlines():
            c = line.split(",")
            pts, dts = media.fnum(c[0]), media.fnum(c[1]) if len(c) > 2 else None
            if len(c) > 2 and "K" in c[2] and abs((pts if pts is not None else dts or -1e9) - st - start) < tol:
                return min(start, (dts if dts is not None else pts) - st)
    except Exception:  # noqa: BLE001
        pass
    return start - int(vs.get("has_b_frames") or 0) / fps


def _first_delay(path: str) -> float:
    """Cuánto antes de verse se decodifica el primer fotograma de un vídeo (0 sin fotogramas B)."""
    r = tools.run([tools.ffprobe(), "-v", "error", "-select_streams", "v:0", "-read_intervals", "%+#1",
                   "-show_entries", "packet=pts_time,dts_time", "-of", "csv=p=0", path], timeout=120)
    c = (r.stdout.decode("utf-8", "replace").splitlines() or [""])[0].split(",")
    pts, dts = media.fnum(c[0]), media.fnum(c[1]) if len(c) > 1 else None
    return max(0.0, pts - dts) if pts is not None and dts is not None else 0.2


def _copy_seek(src: str, start: float, video_only: bool = False) -> tuple[list[str], list[str], float]:
    """Para copiar sin recodificar desde el fotograma clave en `start`: opciones antes de «-i», opciones después y
    cuánto antes de `start` empiezan a contar (hay que sumarlo a la duración). Fuera de MP4/MOV se salta a un punto
    anterior y se descartan los paquetes hasta el pedido, por su tiempo real: antes el recorte de un MKV empezaba un
    grupo de fotogramas antes, y el corte inteligente se llevaba fotogramas de otro sitio (0.15.2)."""
    if start <= 0:
        return [], [], 0.0
    if _seeks_exactly(src):
        return ["-ss", fmt_t(start)], [], 0.0
    base = max(0.0, start - SEEK_MARGIN)
    lead = start - _key_dts(src, base, start) + 0.0005
    if video_only:
        # en TS, FFmpeg cuenta desde la primera pista que se copia: sin el sonido, el vídeo «empieza» antes
        info = media.probe_cached(src)
        lead += max(0.0, (media.fnum((media.main_video_stream(info) or {}).get("start_time"), 0.0) or 0.0)
                    - media.start_time(info))
    return (["-ss", fmt_t(base)] if base else []), ["-ss", fmt_t(max(0.0, start - base - lead))], lead


def _past_key(src: str, end: float) -> float:
    """Un momento posterior al fotograma clave que sigue a `end` (o al final del archivo si no hay ninguno)."""
    info = media.probe_cached(src)
    index = media.packet_index(src, info)
    key = next((index.times[k] for k in index.keyframes if index.times[k] > end + 1e-3), None)
    return (key if key is not None else media.fnum((info.get("format") or {}).get("duration"), end) or end) + 2.0


def _avi_cut(src: str, vmap: str, start: float, end: float, pre: list[str], post: list[str], lead: float,
             cancelled: Cancelled = None) -> tuple[float, str]:
    """Cuánto hay que copiar de un AVI con fotogramas B para que estén todos los pedidos, y el filtro que los pone en
    su momento. Un fotograma B se guarda detrás del siguiente de referencia: al parar por tiempo se quedaba fuera el
    último pedido y entraba en su lugar uno posterior, sin que el recuento lo notase (0.16.3)."""
    info = media.probe_cached(src)
    vs = media.main_video_stream(info) or {}
    frame = 1.0 / (media.parse_rate(vs.get("avg_frame_rate")) or 25.0)
    longest = end - start + lead + (int(vs.get("has_b_frames") or 0) + 1) * frame
    past = _past_key(src, end) - start + lead
    fix, got = _show_order(src, vmap, pre, post, ["-t", fmt_t(longest)], past, start, cancelled=cancelled)
    if not fix or got is None:
        return longest - frame, ""
    first = got.pts[0]  # el clave; delante pueden verse otros que no están (grupos abiertos)
    inside = [i for i, p in enumerate(got.pts) if (p - first) * got.tick < end - start - frame / 2]
    need = max(inside, default=0) + 1
    if need >= len(got.dts):
        return longest, fix
    # hasta la mitad entre el último que hace falta y el siguiente
    length = longest - (got.dts[-1] - got.dts[need - 1]) * got.tick
    fix, again = _show_order(src, vmap, pre, post, ["-t", fmt_t(length)], past, start, cancelled=cancelled)
    return length, fix if again is not None and len(again.dts) >= need else ""


def cut_lossless(src: str, out: Path, start: float, end: float, all_streams: bool = True,
                 progress: Progress = None, cancelled: Cancelled = None, expected_frames: int | None = None,
                 streams: list[int] | None = None, on_key: bool = True) -> Result:
    """Copia un tramo sin recodificar. `start` debe ser un fotograma clave para un corte exacto; con
    `on_key=False` no lo es y se copia desde ahí tal cual (el principio puede verse mal)."""
    dur = max(0.001, end - start)
    plan = copy_plan(src, out, streams, kinds=None if all_streams or streams else ("video", "audio"))
    pre, post, lead = _copy_seek(src, start)
    if post and not on_key:
        post += ["-copyinkf"]
    length = dur + lead
    if plan.video and _avi_reordered(src):
        length, fix = _avi_cut(src, vsel(src, None), start, end, pre, post, lead, cancelled)
        if Path(out).suffix.lower() == ".avi":
            pass
        elif fix:
            plan.codecs += ["-bsf:v", fix]
        else:
            plan.notes = "\n".join(x for x in (plan.notes, _ORDER_NOTE) if x)
    args = _copy_in(src) + pre + ["-i", src] + post + ["-t", fmt_t(length)] + plan.maps + ["-c", "copy"] + plan.codecs + [
        "-map_metadata", "0", "-avoid_negative_ts", "make_zero", "-ignore_unknown", str(out)]
    cmd = run_ffmpeg(args, dur, progress, cancelled, validate=_copy_check(plan, out))
    notes = ""
    try:
        got = len(media.packet_index(str(out), media.probe(str(out))))
        want = expected_frames
        if want and got > want:
            notes = (f"El archivo contiene {got - want} fotograma(s) adicional(es) al final: sin recodificar, "
                     f"los fotogramas B necesitan sus fotogramas de referencia para poder verse.")
        elif want and got < want:
            notes = f"Atención: el archivo contiene {got} fotogramas y se esperaban {want}."
    except Exception:
        pass
    return Result([str(out)], cmd, "\n".join(x for x in (notes, plan.notes) if x), dropped=plan.dropped)


def remux(src: str, out: Path, all_streams: bool = True, input_fps: float | None = None,
          progress: Progress = None, cancelled: Cancelled = None, duration: float | None = None,
          streams: list[int] | None = None, fix_timestamps: bool = False) -> Result:
    """Cambia el contenedor copiando los flujos tal cual (sin recodificar). Con `fix_timestamps`
    se regeneran las marcas de tiempo que falten o estén desordenadas (vídeos de DVR dañados)."""
    pre = ["-r", str(input_fps)] if input_fps else []
    if fix_timestamps:
        pre = ["-fflags", "+genpts+igndts", "-err_detect", "ignore_err"] + pre
    else:
        pre = _copy_in(src) + pre
    plan = copy_plan(src, out, streams, kinds=None if all_streams or streams else ("video", "audio"))
    if not input_fps and not fix_timestamps:
        _keep_order(src, out, plan, cancelled)
    args = pre + ["-i", src] + plan.maps + ["-c", "copy"] + plan.codecs + [
        "-map_metadata", "0", "-ignore_unknown"] + _faststart(out) + [str(out)]
    cmd = run_ffmpeg(args, duration, progress, cancelled, validate=_copy_check(plan, out))
    notes = plan.notes
    info = media.probe_cached(src)
    if media.is_raw_stream(info) and int((media.main_video_stream(info) or {}).get("has_b_frames") or 0):
        notes = (notes + "\n" if notes else "") + (
            "El original no lleva el tiempo de cada fotograma y usa fotogramas B: en la copia algunos programas pueden no "
            "mostrar los últimos. Para una copia exacta, use «Recodificar» con un perfil sin pérdida.")
    return Result([str(out)], cmd, notes, dropped=plan.dropped)


ENCODE_PRESETS: dict[str, dict] = {
    "H.264 alta calidad (MP4, compatible con todo)": {
        "ext": ".mp4", "v": ["-c:v", "libx264", "-preset", "slow", "-crf", "16", "-pix_fmt", "yuv420p"],
        "a": ["-c:a", "aac", "-b:a", "192k"]},
    "H.264 sin pérdida (MKV)": {
        "ext": ".mkv", "v": ["-c:v", "libx264", "-preset", "medium", "-qp", "0"], "a": ["-c:a", "flac"]},
    "H.265 / HEVC (MP4, archivos más pequeños)": {
        "ext": ".mp4", "v": ["-c:v", "libx265", "-preset", "medium", "-crf", "20", "-tag:v", "hvc1"],
        "a": ["-c:a", "aac", "-b:a", "192k"]},
    "FFV1 sin pérdida, archivo (MKV)": {
        "ext": ".mkv", "v": ["-c:v", "ffv1", "-level", "3", "-g", "1", "-slicecrc", "1"], "a": ["-c:a", "flac"]},
    "ProRes 422 HQ para edición (MOV)": {
        "ext": ".mov", "v": ["-c:v", "prores_ks", "-profile:v", "3"], "a": ["-c:a", "pcm_s16le"]},
    "Todos los fotogramas clave, H.264 (MP4, ideal para análisis fotograma a fotograma)": {
        "ext": ".mp4", "v": ["-c:v", "libx264", "-preset", "medium", "-crf", "12", "-g", "1", "-pix_fmt", "yuv420p"],
        "a": ["-c:a", "aac", "-b:a", "192k"]},
    "MPEG-4 compatible con programas antiguos (AVI)": {
        "ext": ".avi", "v": ["-c:v", "mpeg4", "-q:v", "2", "-vtag", "xvid"], "a": ["-c:a", "libmp3lame", "-q:a", "2"]},
    "DNxHR HQ para edición (MOV)": {
        "ext": ".mov", "v": ["-c:v", "dnxhd", "-profile:v", "dnxhr_hq", "-pix_fmt", "yuv422p"],
        "a": ["-c:a", "pcm_s16le"], "needs": "dnxhd"},
    "AV1 (MKV, el más compacto; lento)": {
        "ext": ".mkv", "v": ["-c:v", "libsvtav1", "-preset", "6", "-crf", "28", "-pix_fmt", "yuv420p"],
        "a": ["-c:a", "libopus", "-b:a", "160k"], "needs": "libsvtav1"},
    "VP9 (WebM, para navegadores)": {
        "ext": ".webm", "v": ["-c:v", "libvpx-vp9", "-crf", "30", "-b:v", "0", "-row-mt", "1"],
        "a": ["-c:a", "libopus", "-b:a", "160k"], "needs": "libvpx-vp9"},
}

_CAPS: dict[str, str] = {}


def ffmpeg_caps(kind: str) -> str:
    """Salida (en caché) de `ffmpeg -encoders` o `ffmpeg -filters`."""
    if kind not in _CAPS:
        try:
            _CAPS[kind] = tools.run([tools.ffmpeg(), "-hide_banner", f"-{kind}"], timeout=30).stdout.decode(
                "utf-8", "replace")
        except Exception:
            _CAPS[kind] = ""
    return _CAPS[kind]


def has_encoder(name: str) -> bool:
    return f" {name} " in ffmpeg_caps("encoders")


def has_filter(name: str) -> bool:
    return f" {name} " in ffmpeg_caps("filters")


HDR_NOTE = ("Vídeo HDR: los colores se han convertido a los de una imagen normal (BT.709) para que se vean bien. "
            "Los valores de los píxeles no son los del original.")
HDR_NO_FILTER = "Vídeo HDR: este FFmpeg no trae el filtro zscale, y la imagen puede salir apagada o con otros colores."


def is_hdr(src: str, stream_index: int | None = None) -> bool:
    """¿La pista de vídeo es HDR (HLG de los móviles o PQ de HDR10 y Dolby Vision)?"""
    try:
        st = os.stat(src)
        key = (os.path.abspath(src), st.st_size, st.st_mtime_ns, stream_index)
    except OSError:
        return False
    if key not in _HDR_CACHE:
        from .media import main_video_stream, probe
        try:
            info = probe(src)
            vs = main_video_stream(info) if stream_index is None else next(
                (s for s in info.get("streams", []) if s.get("index") == stream_index), None)
            _HDR_CACHE[key] = (vs or {}).get("color_transfer") in ("smpte2084", "arib-std-b67")
        except Exception:
            return False
    return _HDR_CACHE[key]


_HDR_CACHE: dict = {}


def hdr_filters(src: str, stream_index: int | None = None) -> list[str]:
    """Filtros que pasan un vídeo HDR a color normal; vacío si no lo es. Una imagen PNG o JPG no guarda que es HDR:
    sin esto el fotograma salía apagado y con otros colores (0.14.0). 203 cd/m² es el blanco de referencia de la
    norma BT.2408; «mobius» deja igual los tonos normales y solo comprime las luces más altas."""
    if not is_hdr(src, stream_index) or not has_filter("zscale") or not has_filter("tonemap"):
        return []
    return ["zscale=t=linear:npl=203", "format=gbrpf32le", "zscale=p=bt709", "tonemap=mobius:desat=0",
            "zscale=t=bt709:m=bt709:r=tv", "format=yuv444p"]


def hdr_note(src: str, stream_index: int | None = None) -> str:
    if not is_hdr(src, stream_index):
        return ""
    return HDR_NOTE if hdr_filters(src, stream_index) else HDR_NO_FILTER


def available_presets() -> list[str]:
    return [k for k, v in ENCODE_PRESETS.items() if not v.get("needs") or has_encoder(v["needs"])]

SCALES = {"Original": None, "3840 px de ancho (4K)": 3840, "2560 px de ancho": 2560, "1920 px de ancho": 1920,
          "1600 px de ancho": 1600, "1280 px de ancho": 1280, "1024 px de ancho": 1024, "960 px de ancho": 960,
          "854 px de ancho": 854, "640 px de ancho": 640, "480 px de ancho": 480, "320 px de ancho": 320,
          "75 %": 0.75, "50 %": 0.5, "33 %": 1 / 3, "25 %": 0.25, "10 %": 0.1}

# Calidad de vídeo: cuánto se comprime con los perfiles con pérdida (H.264, H.265, AV1, VP9, MPEG-4).
# «Del perfil» deja el valor del perfil. Los perfiles sin pérdida (FFV1, ProRes, DNxHR, H.264 sin pérdida) no
# cambian: ahí lo que reduce es el tamaño de imagen.
VIDEO_QUALITY = {"Del perfil": None, "Máxima (casi sin pérdida)": 0, "Muy alta": 1, "Alta": 2, "Media": 3,
                 "Baja (archivo pequeño)": 4, "Muy baja (archivo mínimo)": 5}
_CRF = {"libx264": (12, 16, 19, 23, 28, 34), "libx265": (14, 18, 22, 26, 31, 36),
        "libsvtav1": (18, 24, 28, 34, 42, 50), "libvpx-vp9": (18, 24, 30, 36, 44, 52)}
_MPEG4_Q = (1, 2, 3, 5, 8, 12)
AUDIO_KBPS = {"Del perfil": 0, "320 kb/s": 320, "256 kb/s": 256, "192 kb/s": 192, "160 kb/s": 160, "128 kb/s": 128,
              "96 kb/s": 96, "64 kb/s": 64, "32 kb/s (solo voz)": 32}


# Codificadores por hardware: la misma escala de seis niveles en el parámetro de calidad de cada uno
# (auditoría 0.11.1, F-01: sin esto la calidad no cambiaba nada con el perfil recomendado por GPU)
_HW_QUALITY = {
    "h264_videotoolbox": ("-q:v", (82, 74, 65, 54, 42, 28)), "hevc_videotoolbox": ("-q:v", (82, 74, 65, 54, 42, 28)),
    "h264_nvenc": ("-cq", (14, 18, 21, 25, 30, 36)), "hevc_nvenc": ("-cq", (16, 20, 23, 27, 32, 38)),
    "h264_qsv": ("-global_quality", (15, 19, 22, 26, 31, 37)),
    "hevc_qsv": ("-global_quality", (17, 21, 24, 28, 33, 39)),
}
_AMF_QP = (14, 18, 21, 25, 30, 36)
# Parámetros de calidad constante que hay que quitar al pedir un peso (una tasa de bits)
_RATE_FLAGS = ("-crf", "-q:v", "-b:v", "-maxrate", "-bufsize", "-cq", "-global_quality", "-rc", "-qp_i", "-qp_p",
               "-qp_b")


def is_lossless_preset(preset: str) -> bool:
    """Perfil sin pérdida: la calidad y el peso objetivo no se aplican (solo reduce el tamaño de imagen)."""
    p = ENCODE_PRESETS.get(preset)
    return bool(p) and _is_lossless(p["v"])


def _is_lossless(v: list[str]) -> bool:
    codec = v[v.index("-c:v") + 1] if "-c:v" in v else ""
    return codec in ("ffv1", "prores_ks", "dnxhd") or ("-qp" in v and v[v.index("-qp") + 1] == "0")


def _video_codec_args(v: list[str], quality: str | None, target_kbps: int = 0) -> list[str]:
    """Argumentos de vídeo del perfil con la calidad elegida o con una tasa de bits para un peso objetivo."""
    v = list(v)
    codec = v[v.index("-c:v") + 1] if "-c:v" in v else ""
    if _is_lossless(v):
        return v

    def drop(flag):
        while flag in v:
            i = v.index(flag)
            del v[i:i + 2]
    if target_kbps > 0:
        for f in _RATE_FLAGS:
            drop(f)
        k = int(target_kbps)
        if "nvenc" in codec:
            v += ["-rc", "vbr"]
        elif "amf" in codec:
            v += ["-rc", "vbr_peak"]
        return v + ["-b:v", f"{k}k", "-maxrate", f"{int(k * 1.5)}k", "-bufsize", f"{k * 2}k"]
    lvl = VIDEO_QUALITY.get(quality or "Del perfil")
    if lvl is None:
        return v
    if codec in _CRF:
        drop("-crf")
        v += ["-crf", str(_CRF[codec][lvl])]
    elif codec == "mpeg4":
        drop("-q:v")
        v += ["-q:v", str(_MPEG4_Q[lvl])]
    elif codec in _HW_QUALITY:
        flag, table = _HW_QUALITY[codec]
        drop(flag)
        if "nvenc" in codec and "-rc" not in v:
            v += ["-rc", "vbr"]
        v += [flag, str(table[lvl])]
    elif "amf" in codec:
        for f in ("-rc", "-qp_i", "-qp_p", "-qp_b"):
            drop(f)
        q = _AMF_QP[lvl]
        v += ["-rc", "cqp", "-qp_i", str(q), "-qp_p", str(q + 2), "-qp_b", str(q + 4)]
    return v


def _faststart(out) -> list[str]:
    """MP4/MOV con el índice al principio: se puede empezar a ver antes de descargarlo entero (F-01)."""
    return ["-movflags", "+faststart"] if Path(out).suffix.lower() in (".mp4", ".mov", ".m4v") else []


def _audio_args(a: list[str], kbps: int) -> list[str]:
    if not kbps or "-c:a" not in a or a[a.index("-c:a") + 1] in ("flac", "pcm_s16le", "copy"):
        return a
    a = list(a)
    for f in ("-b:a", "-q:a"):
        while f in a:
            i = a.index(f)
            del a[i:i + 2]
    return a + ["-b:a", f"{kbps}k"]


# Ajustes de vista (solo en pantalla)
CURVES = [("Ninguna", ""),
          ("Aclarar sombras", "curves=all='0/0 0.12/0.28 0.35/0.55 1/1'"),
          ("Oscurecer luces", "curves=all='0/0 0.65/0.45 0.88/0.72 1/1'"),
          ("Más contraste (S)", "curves=all='0/0 0.25/0.15 0.75/0.85 1/1'"),
          ("Menos contraste", "curves=all='0/0.08 0.5/0.5 1/0.92'"),
          ("Negativo", "negate")]


def levels_filter(black: int, white: int) -> str | None:
    """Niveles de entrada (0-100): todo lo que quede por debajo del negro pasa a negro y lo que
    quede por encima del blanco pasa a blanco; el resto se estira."""
    if black <= 0 and white >= 100:
        return None
    from .gpu_adjust import _bw
    b, w = _bw(black, white)
    return (f"colorlevels=rimin={b:.3f}:gimin={b:.3f}:bimin={b:.3f}"
            f":rimax={w:.3f}:gimax={w:.3f}:bimax={w:.3f}")


def eq_filter(brightness: int, contrast: int, gamma: int, saturation: int) -> str | None:
    """Traduce los ajustes de la vista (escala de mpv, -100..100) al filtro eq de FFmpeg (aproximado)."""
    if not any((brightness, contrast, gamma, saturation)):
        return None
    import math
    b = brightness / 100.0
    c = max(0.0, 1.0 + contrast / 100.0)
    g = math.exp(math.log(8.0) * gamma / 100.0)
    s = max(0.0, 1.0 + saturation / 100.0)
    return f"eq=brightness={b:.3f}:contrast={c:.3f}:gamma={g:.3f}:saturation={s:.3f}"


DENOISE = {"No": None, "Suave (rápido)": "hqdn3d=2:1.5:3:2.25", "Medio": "hqdn3d=4:3:6:4.5",
           "Fuerte (lento, mejor calidad)": "nlmeans=s=4:p=7:r=15"}
STABILIZE = {"No": None, "Normal": 10, "Fuerte": 20}
SPEEDS = {"Normal": 1.0, "×0,1 (cámara superlenta)": 0.1, "×0,25": 0.25, "×0,5": 0.5, "×2": 2.0, "×4": 4.0}
FPS_MODES = {"Mantener la original": None, "Duplicar o quitar fotogramas": "fps",
             "Interpolar movimiento (lento, crea fotogramas nuevos)": "minterpolate"}
OVERLAY_POS = {"Arriba a la izquierda": "x=10:y=10", "Arriba a la derecha": "x=w-tw-10:y=10",
               "Abajo a la izquierda": "x=10:y=h-th-10", "Abajo a la derecha": "x=w-tw-10:y=h-th-10"}


@dataclass
class Processing:
    """Opciones de procesado de vídeo (todas opcionales)."""
    deinterlace: bool = False
    crop: tuple[int, int, int, int] | None = None   # ancho, alto, x, y en píxeles del original
    scale: str = "Original"
    stabilize: str = "No"
    denoise: str = "No"
    view_filters: list[str] | None = None            # ajustes de imagen de la vista
    speed: float = 1.0
    fps: float | None = None
    fps_mode: str | None = None                      # "fps" | "minterpolate"
    reverse: bool = False
    overlay: list[str] | None = None                 # campos: "tiempo", "fotograma", "archivo", "texto"
    overlay_text: str = ""
    overlay_pos: str = "Arriba a la izquierda"
    overlay_size: int = 0                            # 0 = automático (según la altura)
    start_offset: float = 0.0                        # tiempo del primer fotograma procesado
    start_frame: int = 0
    file_name: str = ""
    quality: str = "Del perfil"                      # VIDEO_QUALITY
    target_mb: float = 0.0                           # peso objetivo del archivo (MB); 0 = según la calidad
    audio_kbps: int = 0                              # 0 = la del perfil
    sar: str = ""                                    # forma del píxel que se declara (proporción elegida a mano)

    def describe(self) -> dict:
        from dataclasses import asdict, fields
        defaults = {f.name: f.default for f in fields(self)}
        return {k: v for k, v in asdict(self).items() if v != defaults.get(k) and v not in (None, [])}


def find_font() -> str | None:
    cands = [r"C:/Windows/Fonts/arialbd.ttf", r"C:/Windows/Fonts/arial.ttf", r"C:/Windows/Fonts/segoeui.ttf",
             "/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf",
             "/Library/Fonts/Arial.ttf", "/System/Library/Fonts/Helvetica.ttc",
             "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
    windir = os.environ.get("WINDIR")
    if windir:
        cands.insert(0, str(Path(windir) / "Fonts" / "arialbd.ttf"))
    for c in cands:
        if Path(c).exists():
            return c
    return None


def _ff_path(p: str) -> str:
    """Ruta escapada para usarla como valor de opción dentro de un filtro."""
    return "'" + str(p).replace("\\", "/").replace("'", r"'\''").replace(":", r"\:") + "'"


def _drawtext_literal(text: str) -> str:
    """Texto literal para drawtext con expansión activada: «\\» y «%» deben escaparse."""
    return text.replace("\\", "\\\\").replace("%", "\\%")


def _overlay_filter(pr: Processing, tmp_dir: Path) -> str | None:
    if not pr.overlay:
        return None
    lines = []
    if "archivo" in pr.overlay and pr.file_name:
        lines.append(_drawtext_literal(pr.file_name))
    if "tiempo" in pr.overlay:
        lines.append(f"%{{pts:hms:{pr.start_offset:.6f}}}")
    if "fotograma" in pr.overlay:
        lines.append(f"Fotograma %{{eif:n+{pr.start_frame}:d}}")
    if "texto" in pr.overlay and pr.overlay_text.strip():
        lines.append(_drawtext_literal(pr.overlay_text.strip()))
    if not lines:
        return None
    if not has_filter("drawtext"):
        # FFmpeg sin el filtro de texto (p. ej. el de Homebrew 8): un aviso claro en vez del error de FFmpeg
        raise RuntimeError("Este FFmpeg no puede escribir texto en el vídeo (le falta el filtro «drawtext»). "
                           "Quite los datos incrustados o use el FFmpeg incluido con la aplicación.")
    tmp_dir.mkdir(parents=True, exist_ok=True)
    txt = tmp_dir / f"rotulo_{os.getpid()}_{id(pr)}.txt"
    txt.write_text("\n".join(lines), encoding="utf-8")
    size = pr.overlay_size or "max(14\\,h/28)"
    opts = [f"textfile={_ff_path(str(txt))}", "expansion=normal", f"fontsize={size}", "fontcolor=white",
            "box=1", "boxcolor=black@0.6", "boxborderw=6", "line_spacing=4", OVERLAY_POS.get(pr.overlay_pos, "x=10:y=10")]
    font = find_font()
    if font:
        opts.insert(0, f"fontfile={_ff_path(font)}")
    return "drawtext=" + ":".join(opts)


def _atempo_chain(speed: float) -> str:
    parts, f = [], speed
    while f < 0.5:
        parts.append("atempo=0.5")
        f /= 0.5
    while f > 2.0:
        parts.append("atempo=2.0")
        f /= 2.0
    parts.append(f"atempo={f:.6f}")
    return ",".join(parts)


def stabilize_detect(src: str, trf: Path, shakiness: int, pre: list[str], post: list[str], crop: str | None,
                     total: float | None, progress: Progress, cancelled: Cancelled) -> list[str]:
    vf = ([crop] if crop else []) + [f"vidstabdetect=shakiness={min(10, shakiness // 2)}:accuracy=15:"
                                     f"result={_ff_path(str(trf))}"]
    return run_ffmpeg(hw_in() + pre + ["-i", src] + post + ["-map", vsel(src), "-vf", ",".join(vf), "-f", "null", "-"],
                      total, progress, cancelled)


def build_filters(pr: Processing, tmp_dir: Path, trf: Path | None = None) -> tuple[list[str], list[str]]:
    """Cadena de filtros de vídeo y de audio. El rótulo se dibuja antes de cambiar la velocidad
    para que muestre el tiempo y el fotograma del original."""
    v: list[str] = []
    a: list[str] = []
    if pr.deinterlace:
        v.append("bwdif=mode=send_frame")
    if pr.sar:  # los píxeles no cambian: solo se corrige lo que el vídeo dice de su forma
        v.append(f"setsar={pr.sar}")
    if pr.crop:
        w, h, x, y = pr.crop
        v.append(f"crop={w}:{h}:{x}:{y}")
    st = STABILIZE.get(pr.stabilize)
    if st:
        if trf is not None:
            v.append(f"vidstabtransform=input={_ff_path(str(trf))}:smoothing={st}:zoom=0:optzoom=1,unsharp=5:5:0.6")
        else:
            v.append("deshake=rx=32:ry=32")
    dn = DENOISE.get(pr.denoise)
    if dn:
        v.append(dn)
    v.extend(pr.view_filters or [])
    sc = SCALES.get(pr.scale)
    if isinstance(sc, int):
        v.append(f"scale='min({sc},iw)':-2:flags=lanczos")
    elif isinstance(sc, float):
        v.append(f"scale=trunc(iw*{sc}/2)*2:-2:flags=lanczos")
    ov = _overlay_filter(pr, tmp_dir)
    if ov:
        v.append(ov)
    if pr.reverse:
        v.append("reverse")
        a.append("areverse")
    if pr.speed and abs(pr.speed - 1.0) > 1e-6:
        v.append(f"setpts=PTS/{pr.speed:.6f}")
        a.append(_atempo_chain(pr.speed))
    if pr.fps and pr.fps_mode == "minterpolate":
        v.append(f"minterpolate=fps={pr.fps:g}:mi_mode=mci:mc_mode=aobmc:vsbmc=1")
    elif pr.fps and pr.fps_mode == "fps":
        v.append(f"fps={pr.fps:g}")
    return v, a


def encode(src: str, out: Path, preset: str, start: float | None = None, end: float | None = None,
           scale: str = "Original", deinterlace: bool = False, eq: str | None = None,
           audio: str = "preset", progress: Progress = None, cancelled: Cancelled = None,
           duration: float | None = None, processing: Processing | None = None,
           tmp_dir: Path | None = None, quality: str = "Del perfil", target_mb: float = 0.0,
           audio_kbps: int = 0) -> Result:
    p = ENCODE_PRESETS[preset]
    pr = processing or Processing()
    if processing is None:
        pr.deinterlace, pr.scale = deinterlace, scale
        pr.view_filters = [eq] if eq else None
        pr.quality, pr.target_mb, pr.audio_kbps = quality, target_mb, audio_kbps
    pre, post = [], []
    total = duration
    trim: list[str] = []
    snd, amap, back = [], "0:a?", 0.0
    if start is not None and end is not None:
        # -t como opción de entrada: limita lo que se lee del original, no la duración de la salida
        # (que cambia con la velocidad).
        pre, trim = decode_seek(src, start, end=end)
        if not trim:
            pre = pre + ["-t", fmt_t(end - start)]
        else:  # el sonido se lee aparte: en él el salto normal ya es exacto (y se puede copiar tal cual)
            back = start + media.start_time(media.probe_cached(src))  # «-copyts» vale para todas las entradas
            snd = ["-ss", fmt_t(start), "-t", fmt_t(end - start), "-i", src]
            amap = "1:a?"
        total = end - start
    # temporales (rótulo, estabilización) en una carpeta privada y dentro del try: al cancelar no quedan
    # restos junto a la entrega (auditoría 0.11.1, F-08)
    own_tmp = tmp_dir is None
    tmp = _private_dir() if own_tmp else tmp_dir
    trf = None
    cmds: list[str] = []
    stab = STABILIZE.get(pr.stabilize)
    try:
        if stab and has_filter("vidstabdetect"):
            trf = tmp / f".estabilizar_{os.getpid()}_{id(pr)}.trf"
            half = (lambda v: progress(v * 0.4)) if progress else None
            crop = f"crop={pr.crop[0]}:{pr.crop[1]}:{pr.crop[2]}:{pr.crop[3]}" if pr.crop else None
            if pr.deinterlace:
                crop = "bwdif=mode=send_frame" + ("," + crop if crop else "")
            crop = ",".join(trim + ([crop] if crop else [])) or None
            cmds.append(" ".join(stabilize_detect(src, trf, stab, pre, post, crop, total, half, cancelled)))
            progress = (lambda v, _p=progress: _p(0.4 + v * 0.6)) if progress else None
        vf, af = build_filters(pr, tmp, trf)
        # los perfiles de 8 bits no pueden guardar HDR; los demás (H.265, FFV1, ProRes…) lo conservan tal cual
        to_sdr = "yuv420p" in p["v"] or "264" in p["v"][1] or p["v"][1] == "mpeg4"
        if to_sdr:
            vf = hdr_filters(src) + vf
        vf = trim + vf
        speed = pr.speed or 1.0
        if total:
            total = total / speed
        if audio == "none" or pr.speed < 0.25:
            a = ["-an"]
        elif audio == "copy" and not af:
            a = ["-c:a", "copy"]
            if start is not None and end is not None:
                # sin esto, el sonido copiado empezaba en el fotograma clave anterior: en MKV, varios segundos de solo
                # sonido antes de la imagen (0.15.2)
                a += ["-copypriorss:a", "0"]
            if snd:
                snd = ["-itsoffset", f"{-back:.6f}"] + snd
                a += ["-t", fmt_t(end - start)]
        else:
            if snd:
                af = [f"asetpts=PTS-{back:.6f}/TB"] + af
            a = _audio_args(p["a"], pr.audio_kbps) + (["-af", ",".join(af)] if af else [])
        target_kbps = 0
        if pr.target_mb and total:
            # tasa de bits para que el archivo pese lo pedido (vídeo + audio, con un 3 % para el contenedor)
            akbps = 0 if "-an" in a else (pr.audio_kbps or 160)
            target_kbps = max(50, int(pr.target_mb * 8192 * 0.97 / total - akbps))
        vargs = _video_codec_args(p["v"], pr.quality, target_kbps)
        rate = (["-fps_mode", "cfr", "-r", f"{pr.fps:g}"] if pr.fps and pr.fps_mode
                else ["-fps_mode", "passthrough"])
        args = (hw_in() + pre + ["-i", src] + snd + post + ["-map", vsel(src), "-map", amap, "-map_metadata", "0"]
                + (["-vf", ",".join(vf)] if vf else []) + vargs + a + rate + _faststart(out) + [str(out)])
        cmd = run_ffmpeg(args, total, progress, cancelled)
    finally:
        if trf is not None:
            trf.unlink(missing_ok=True)
        for f in tmp.glob(f"rotulo_{os.getpid()}_{id(pr)}.txt"):
            f.unlink(missing_ok=True)
        if own_tmp:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)
    notes = []
    if pr.speed < 0.25 and audio != "none":
        notes.append("A esa velocidad se quita el audio (no sería inteligible).")
    if stab and trf is None:
        notes.append("Este FFmpeg no incluye vid.stab: se ha usado el estabilizador sencillo (deshake).")
    if to_sdr and is_hdr(src):
        notes.append(hdr_note(src))
    if cmds:
        return Result([str(out)], " ; ".join(cmds + [" ".join(cmd)]), "\n".join(notes))
    return Result([str(out)], cmd, "\n".join(notes))


def make_gif(src: str, out: Path, start: float, end: float, fps: float = 10, width: int = 640,
             view_filters: list[str] | None = None, progress: Progress = None, cancelled: Cancelled = None) -> Result:
    """GIF animado de un tramo con paleta optimizada (dos fases en un solo comando)."""
    pre, trim = decode_seek(src, start, end=end)
    chain = ",".join(trim + hdr_filters(src) + (view_filters or []) + [f"fps={fps:g}", f"scale='min({width},iw)':-2:flags=lanczos"])
    graph = f"[{vsel(src)}]{chain},split[a][b];[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4"
    cmd = run_ffmpeg(hw_in() + pre + ["-i", src, "-t", fmt_t(end - start), "-filter_complex", graph,
                      "-loop", "0", str(out)], end - start, progress, cancelled)
    return Result([str(out)], cmd, hdr_note(src))


def images_to_video(files: list[str], out: Path, fps: float, preset: str, progress: Progress = None,
                    cancelled: Cancelled = None) -> Result:
    """Une una serie de imágenes (en el orden dado) en un vídeo de frecuencia constante."""
    if not files:
        raise RuntimeError("No hay imágenes")
    p = ENCODE_PRESETS[preset]
    work = _private_dir()  # fuera de la carpeta de entrega (F-08)
    lst = work / "imagenes.txt"
    d = 1.0 / fps
    notes = ""
    try:
        from collections import Counter
        sizes = []
        for f in files:
            size = image_size(f)
            if size and exif_orientation(f) in (5, 6, 7, 8):
                size = (size[1], size[0])
            sizes.append(size)
        mixed = len(set(sizes)) > 1 or len({Path(f).suffix.lower() for f in files}) > 1
        use = list(files)
        if mixed or any(exif_orientation(f) != 1 for f in files):
            # FFmpeg fija el tamaño, el giro y el formato con la primera imagen: con fotos en vertical o de distintos
            # tamaños salían tumbadas, deformadas o no salían. Se preparan todas al mismo tamaño, derechas y centradas
            # sobre negro si no coinciden (0.15.2)
            from PIL import Image, ImageOps
            w, h = max(Counter(x for x in sizes if x).items(), key=lambda c: c[1])[0] if any(sizes) else (1920, 1080)
            w, h = max(2, w // 2 * 2), max(2, h // 2 * 2)
            other = 0
            for n, f in enumerate(files):
                if cancelled and cancelled():
                    raise RuntimeError("Operación cancelada")
                im = ImageOps.exif_transpose(open_image(f)) or None
                im = _plain_rgb(im)
                if abs(im.width - w) > 1 or abs(im.height - h) > 1:
                    other += 1
                    im = ImageOps.pad(im, (w, h), Image.Resampling.LANCZOS, color="black")
                elif im.size != (w, h):
                    im = im.crop((0, 0, w, h))
                use[n] = str(work / f"i_{n:06d}.bmp")
                im.save(use[n])
                if progress:
                    progress(0.4 * (n + 1) / len(files))
            if progress:
                progress = (lambda v, _p=progress: _p(0.4 + 0.6 * v))
            if other:
                notes = f"{other} imagen(es) de otro tamaño: se han ajustado a {w}×{h} px con bandas negras, sin deformarlas."
        with open(lst, "w", encoding="utf-8") as f:
            f.write("ffconcat version 1.0\n")
            for x in use:
                f.write(f"file '{_concat_escape(x)}'\nduration {d:.6f}\n")
            f.write(f"file '{_concat_escape(use[-1])}'\n")
        vf = "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p" if "-pix_fmt" in p["v"] or "libx264" in p["v"] else \
            "scale=trunc(iw/2)*2:trunc(ih/2)*2"
        cmd = run_ffmpeg(["-f", "concat", "-safe", "0", "-i", str(lst), "-vf", vf] + p["v"]
                         + ["-fps_mode", "cfr", "-r", f"{fps:g}", "-frames:v", str(len(files)), "-an", str(out)],
                         len(files) * d, progress, cancelled)
    finally:
        _drop_private(lst)
    return Result([str(out)], cmd, notes)


IMAGE_FORMATS = {"PNG (sin pérdida)": ".png", "TIFF (sin pérdida)": ".tiff", "JPG (calidad máxima)": ".jpg"}


def _valid_image(path: Path) -> bool:
    try:
        if not path.exists() or path.stat().st_size == 0:
            return False
        open_image(str(path)).load()
        return True
    except Exception:
        return False


def check_source(src: str, sig: str | None) -> None:
    """Falla si el archivo de origen ya no es el que se abrió (sustituido o modificado en el disco)."""
    from .hashing import file_sig
    if sig and file_sig(src) != sig:
        raise RuntimeError("El archivo de origen ha cambiado en el disco durante la operación (otro tamaño o fecha "
                           "de modificación). Se ha descartado el resultado: vuelva a abrir el archivo.")


def export_frame(src: str, out: Path, t: float, gap: float, stream_index: int | None = None,
                 filters: list[str] | None = None, skip: int = 0, ordinal: int | None = None,
                 linear: bool = False) -> Result:
    """Extrae el fotograma con tiempo de presentación t (relativo al inicio). `gap` es el intervalo
    más corto con sus vecinos (FrameIndex.seek_gap): se busca un cuarto de ese intervalo antes de t,
    así nunca se toma el fotograma anterior. Sin `filters` es el fotograma original; con ellos,
    una copia derivada con esos ajustes de imagen aplicados.
    Se escribe primero en un temporal y solo se publica si es una imagen válida: un archivo que
    ya existiera con ese nombre nunca pasa por el resultado."""
    ss = max(0.0, t - gap * 0.25)
    vmap = ["-map", vsel(src, stream_index)]
    q = ["-q:v", "1"] if out.suffix.lower() in (".jpg", ".jpeg") else []
    # skip: fotogramas con el MISMO tiempo antes del pedido (FrameIndex.tie_skip): se descartan por orden
    # linear: flujos sin contenedor (.264 / .265 de DVR) donde buscar por tiempo no es fiable: se decodifica
    # desde el principio y se toma el fotograma por su número de orden
    filters = hdr_filters(src, stream_index) + list(filters or [])
    if linear and ordinal is not None:
        chain = [f"select=eq(n\\,{ordinal})"] + list(filters or [])
        seek = []
    else:
        seek, trim = decode_seek(src, ss, stream_index)
        chain = trim + ([f"select=gte(n\\,{skip})"] if skip else []) + list(filters or [])
    vf = ["-vf", ",".join(chain)] if chain else []
    args = seek + ["-i", src] + vmap + ["-frames:v", "1", "-fps_mode", "passthrough"] + vf + q + [
        "-update", "1", str(out)]

    def valid(tmp: Path):
        if not _valid_image(tmp):
            raise RuntimeError(f"No se pudo extraer el fotograma de {t:.6f} s: FFmpeg no produjo ninguna imagen "
                               "(¿tiempo fuera del vídeo o archivo dañado?). No se ha guardado nada.")
    # FFmpeg escribe en un temporal propio y solo se publica si es una imagen válida (ver _run_ffmpeg)
    cmd = run_ffmpeg(args, validate=valid)
    return Result([str(out)], cmd, hdr_note(src, stream_index))


def export_sequence(src: str, out_dir: Path, prefix: str, ext: str, start_t: float, end_t: float,
                    first_frame: int, gap: float, progress: Progress = None,
                    cancelled: Cancelled = None, count: int | None = None,
                    times: list[float] | None = None, stream_index: int | None = None, skip: int = 0,
                    linear: bool = False, filters: list[str] | None = None) -> Result:
    """Exporta los fotogramas del tramo (incluidos los extremos). Los archivos se nombran con el
    número de fotograma del vídeo original. Con `count` (nº de fotogramas del tramo) se extraen
    exactamente esos y se comprueba que han salido todos; `gap` como en export_frame.
    FFmpeg escribe en una subcarpeta temporal propia con un nombre fijo (así un prefijo con «[ ]», «%» o
    tildes no rompe nada) y solo se publican las imágenes si salieron todas; si falla o se cancela, la
    subcarpeta se borra entera y no queda nada a medias."""
    import shutil
    import uuid
    ss = max(0.0, start_t - gap * 0.25)
    dur = end_t - ss + gap * 0.5
    job = _JOB.get()
    clean = bool(job and job.sanitize and _cleanable(Path("f" + ext)))
    if clean:  # los fotogramas sin limpiar no pasan por la carpeta de entrega (revisión de 8425432, 1)
        work = _private_dir()
    else:
        work = out_dir / f".en_curso_{uuid.uuid4().hex[:12]}"
        work.mkdir(parents=True)
    q = ["-q:v", "1"] if ext in (".jpg", ".jpeg") else []
    limit = ["-frames:v", str(count)] if count else ["-t", fmt_t(dur)]
    if linear and count:  # flujo sin contenedor: decodificar desde el principio y contar (ver export_frame)
        seek, limit = [], ["-frames:v", str(count)]
        sel = [f"select=gte(n\\,{first_frame})"]
    else:
        seek, trim = decode_seek(src, ss, stream_index)
        sel = trim + ([f"select=gte(n\\,{skip})"] if skip else [])  # PTS repetidos: ver export_frame
    sel += hdr_filters(src, stream_index) + list(filters or [])
    sel = ["-vf", ",".join(sel)] if sel else []
    # siempre el procesador: con la gráfica no era más rápido (cada fotograma vuelve a la memoria para
    # codificar el PNG) y así los píxeles son idénticos en cualquier equipo
    args = (seek + ["-i", src] + limit + ["-map", vsel(src, stream_index), "-fps_mode", "passthrough"]
            + sel + q + [str(work / f"f_%08d{ext}")])
    try:
        cmd = run_ffmpeg(args, dur, progress, cancelled)
        files = sorted(p for p in work.iterdir() if p.name.startswith("f_") and p.suffix == ext)
        if count and len(files) != count:
            raise RuntimeError(f"Se esperaban {count} fotogramas y FFmpeg extrajo {len(files)}. No se ha guardado "
                               "nada para no entregar imágenes que no correspondan al tramo.")
        pre = False
        if clean and files:
            # una sola llamada a ExifTool para toda la carpeta privada (antes, una por fotograma: con 500
            # fotogramas, 500 arranques de Perl; auditoría 0.11.1, R-04)
            _sanitize_dir(work, ext)
            pre = True
        outs = []
        for i, f in enumerate(files):
            # con `times`, la marca de tiempo va también en el nombre (sin «:», que Windows no admite)
            stamp = f"_t{time_tag(times[i])}" if times and i < len(times) else ""
            dest = unique_path(out_dir / f"{prefix}_f{first_frame + i:06d}{stamp}{ext}")
            if job is not None:  # limpio (si se pidió), con huella y sin pisar nada que aparezca
                _finalize(f, dest, None, clean=clean, cancelled=cancelled, precleaned=pre)
            else:
                _publish(f, dest, None)
            outs.append(str(dest))
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise
    shutil.rmtree(work, ignore_errors=True)
    return Result(outs, cmd, hdr_note(src, stream_index))


def sample_luma(src: str, dur: float, n: int = 40, progress: Progress = None,
                cancelled: Cancelled = None) -> bytes:
    """Luminancia de `n` fotogramas repartidos por el vídeo, reducidos a 240 px de ancho y en orden, para el ajuste
    automático. Se leen de tres en tres: cada uno es un FFmpeg que sobre todo espera a abrir y situarse."""
    from concurrent.futures import ThreadPoolExecutor
    sel = vsel(src)

    def one(k: int) -> bytes:
        if cancelled and cancelled():
            return b""
        r = tools.run([tools.ffmpeg(), "-v", "error", "-ss", f"{dur * (k + 0.5) / n:.3f}", "-i", src, "-map", sel,
                       "-frames:v", "1", "-vf", "scale=240:-2,format=gray", "-f", "rawvideo", "-"], timeout=60)
        return r.stdout or b""

    data = bytearray()
    with ThreadPoolExecutor(max_workers=max(1, min(3, (os.cpu_count() or 2) - 1))) as ex:
        futs = [ex.submit(one, k) for k in range(n)]
        try:
            for k, f in enumerate(futs):
                data += f.result()
                if cancelled and cancelled():
                    raise RuntimeError("Operación cancelada")
                if progress:
                    progress((k + 1) / n)
        except BaseException:
            for f in futs:
                f.cancel()
            raise
    return bytes(data)


def time_tag(t: float) -> str:
    """00:01:02.345 → «00-01-02.345» (válido en nombres de archivo de Windows y macOS)."""
    from .media import human_time
    return human_time(t).replace(":", "-")


def write_frame_index(csv_path: Path, frames: list[int], times: list[float], files: list[str],
                      hashes: dict[str, str] | None = None, stamped: list[str] | None = None,
                      start: float = 0.0) -> None:
    """Índice de la exportación: nº de fotograma, tiempo exacto, PTS (como ffprobe), archivo y su SHA-256.
    Las rutas van RELATIVAS a la carpeta del CSV (p. ej. «con_datos/…»), así cada fila identifica sin
    ambigüedad su imagen, y la copia con los datos impresos lleva también su propia huella."""
    import csv
    import os as _os
    from .hashing import sha256
    from .media import human_time
    base = Path(csv_path).parent

    def rel(fn: str) -> str:
        try:
            return Path(_os.path.relpath(fn, base)).as_posix()
        except ValueError:  # otra unidad en Windows
            return str(fn)

    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["fotograma", "tiempo_s", "tiempo", "archivo", "sha256", "pts_s"]
                   + (["copia_con_datos", "sha256_copia_con_datos"] if stamped else []))
        for k, (n, t, fn) in enumerate(zip(frames, times, files)):
            h = (hashes or {}).get(fn) or sha256(fn)
            row = [n, f"{t:.6f}", human_time(t), rel(fn), h, f"{t + start:.6f}"]
            if stamped:
                sf = stamped[k] if k < len(stamped) else ""
                row += [rel(sf), ((hashes or {}).get(sf) or sha256(sf))] if sf else ["", ""]
            w.writerow(row)


# --------------------------------------------------------------------------- fotografías

PHOTO_FORMATS = {"JPG": ".jpg", "PNG": ".png", "TIFF": ".tiff", "WebP": ".webp", "JPEG XL": ".jxl", "AVIF": ".avif",
                 "HEIC": ".heic", "BMP": ".bmp"}


def avif_available() -> bool:
    """¿Puede este equipo GUARDAR en AVIF? Pillow lo trae en Windows x64, macOS y Linux, pero no en todas las
    compilaciones (p. ej. Windows ARM64, 0.13.3)."""
    from PIL import Image, features
    try:
        return bool(features.check("avif")) and "AVIF" in Image.SAVE
    except Exception:
        return False


def photo_formats() -> dict[str, str]:
    """Formatos de salida de fotos que de verdad se pueden guardar en este equipo."""
    return {k: v for k, v in PHOTO_FORMATS.items() if v != ".avif" or avif_available()}


def _register_heif():
    try:
        import importlib
        importlib.import_module("pillow_jxl")  # registra JPEG XL en Pillow
    except Exception:
        pass
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
        return True
    except Exception:
        return False


def raw_available() -> bool:
    import importlib.util
    return importlib.util.find_spec("rawpy") is not None


PREVIEW_NOTE = ("El programa no sabe revelar este RAW: se muestra la vista previa JPEG que guardó la cámara dentro del "
                "archivo ({w}×{h} px), que puede ser más pequeña y ya lleva los ajustes de la cámara.")


def _raw_preview(path: str, error: Exception):
    """La mayor vista previa JPEG que lleva dentro un RAW que LibRaw no puede revelar (cámaras muy nuevas, GoPro…)."""
    import io
    import mmap

    from PIL import Image
    best = None
    with open(path, "rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as d:
        p, tries = d.find(b"\xff\xd8\xff"), 0
        while p >= 0 and tries < 60:
            tries += 1
            try:
                im = Image.open(io.BytesIO(d[p:p + (64 << 20)]), formats=["JPEG"])
                if best is None or im.width * im.height > best.width * best.height:
                    im.load()
                    best = im
            except Exception:  # noqa: BLE001  (no era una imagen, o es el RAW comprimido como JPEG sin pérdida)
                pass
            p = d.find(b"\xff\xd8\xff", p + 3)
    if best is None or max(best.size) < 320:
        raise RuntimeError(f"LibRaw no puede revelar este RAW ({error}) y no lleva una vista previa utilizable")
    best.info["vp_aviso"] = PREVIEW_NOTE.format(w=best.width, h=best.height)
    return best


def _open_jxr(path: str):
    """JPEG XR: capturas de pantalla HDR de Windows y Xbox. Las de coma flotante usan la escala scRGB (1,0 = 80 cd/m²)."""
    import numpy as np
    from PIL import Image
    try:
        import imagecodecs
        a = imagecodecs.jpegxr_decode(Path(path).read_bytes())
    except (ImportError, AttributeError) as e:
        raise RuntimeError("Falta el módulo imagecodecs para abrir imágenes JPEG XR") from e
    note = ""
    if a.ndim == 3 and a.shape[2] > 3:
        a = a[:, :, :3]
    if a.dtype.kind == "f":
        x = np.nan_to_num(np.clip(a.astype("float32") * (80.0 / 203.0), 0, None))  # blanco de referencia: 203 cd/m²
        peak = x if x.ndim == 2 else x.max(axis=2)
        # igual hasta 0,8 y a partir de ahí se comprimen las luces, sin cambiar el tono del color
        k = 0.8
        mapped = np.where(peak <= k, peak, k + (1 - k) * (1 - np.exp(-(peak - k) / (1 - k))))
        gain = np.divide(mapped, peak, out=np.ones_like(peak), where=peak > 0)
        x = x * (gain if x.ndim == 2 else gain[..., None])
        a = np.where(x <= 0.0031308, x * 12.92, 1.055 * np.power(x, 1 / 2.4, where=x > 0, out=np.zeros_like(x)) - 0.055)
        a = (np.clip(a, 0, 1) * 255 + 0.5).astype("uint8")
        note = "Imagen HDR: los colores se han convertido a los de una pantalla normal."
    elif a.dtype != np.uint8:
        a = (a >> 8).astype("uint8")
        note = "La imagen tiene más de 8 bits por color: se muestra reducida a 8 bits."
    img = Image.fromarray(a)
    img.format = "JPEG XR"
    if note:
        img.info["vp_aviso"] = note
    return img


def _open_dicom(path: str):
    """Imagen médica DICOM (primera imagen), con la ventana de contraste que trae el archivo o, si no, todo el rango."""
    import numpy as np
    from PIL import Image
    try:
        import pydicom
        from pydicom.pixels import apply_modality_lut, apply_voi_lut
    except ImportError as e:
        raise RuntimeError("Falta el módulo pydicom para abrir imágenes DICOM") from e
    ds = pydicom.dcmread(path, force=True)
    if str(ds.get("PhotometricInterpretation", "")) == "MONOCHROME":
        ds.PhotometricInterpretation = "MONOCHROME2"
    a = ds.pixel_array
    frames = int(ds.get("NumberOfFrames", 1) or 1)
    if frames > 1:
        a = a[0]
    if a.ndim == 2:
        a = np.asarray(apply_voi_lut(apply_modality_lut(a, ds), ds), dtype="float32")
        lo, hi = float(a.min()), float(a.max())
        if ds.get("BitsStored", 16) != 8 or lo < 0 or hi > 255:
            a = (a - lo) * (255.0 / (hi - lo)) if hi > lo else a * 0
        if ds.PhotometricInterpretation == "MONOCHROME1":
            a = 255 - a
        a = np.clip(a + 0.5, 0, 255).astype("uint8")
    elif a.dtype != np.uint8:
        a = (a / max(1, int(a.max())) * 255).astype("uint8")
    img = Image.fromarray(a)
    img.format = "DICOM"
    img.info["vp_aviso"] = ("Imagen médica DICOM: se muestra " + (f"la primera de {frames} imágenes, " if frames > 1 else "")
                            + "con un contraste orientativo. No sirve para diagnóstico.")
    return img


# Avisos de la última vista preparada de cada foto (vista previa en vez de revelado, HDR convertido…)
_VIEW_NOTES: dict[str, str] = {}


def view_note(src: str) -> str:
    return _VIEW_NOTES.get(str(src), "")


def open_image(path: str, half_size_over: int = 0):
    """Abre una foto con Pillow. Los RAW de cámara (CR2, NEF, ARW, DNG…) se revelan con LibRaw
    usando el balance de blancos de la cámara, sin ajustes automáticos de brillo."""
    from PIL import Image
    from .media import RAW_EXTS
    _allow_big_images()
    if Path(path).suffix.lower() in RAW_EXTS:
        try:
            import rawpy
        except Exception as e:
            raise RuntimeError("Falta el módulo rawpy para abrir fotos RAW") from e
        from .services import vc5
        try:
            # los .GPR de GoPro llevan una compresión que LibRaw no conoce: se le da ya descomprimido (0.16.0)
            data = io.BytesIO(vc5.to_dng(path)) if vc5.is_vc5(path) else path
        except vc5.NotVC5 as e:
            return _raw_preview(path, e)
        try:
            with rawpy.imread(data) as raw:
                half = bool(half_size_over) and raw.sizes.width * raw.sizes.height > half_size_over
                rgb = raw.postprocess(use_camera_wb=True, no_auto_bright=True, output_bps=8, half_size=half)
        except rawpy.LibRawError as e:
            return _raw_preview(path, e)
        img = Image.fromarray(rgb)
        img.format = "RAW"
        if half:
            img.info["full_size"] = (rgb.shape[1] * 2, rgb.shape[0] * 2)
        return img
    if Path(path).suffix.lower() in (".jxr", ".wdp", ".hdp"):
        return _open_jxr(path)
    if Path(path).suffix.lower() in (".dcm", ".dicom"):
        return _open_dicom(path)
    _register_heif()
    return Image.open(path)


def copy_metadata(src: str, dst: str) -> bool:
    """Copia todos los metadatos (EXIF, GPS, XMP, fabricante) de src a dst con exiftool."""
    from .tools import find_exiftool, run
    cmd = find_exiftool()
    if not cmd:
        return False
    try:
        # LibRaw ya entrega la foto derecha: si se copia también la marca de giro, los programas la giran otra vez y las
        # fotos RAW en vertical salían tumbadas (0.15.2)
        run(cmd + ["-charset", "filename=utf8", "-TagsFromFile", src, "-all:all", "-unsafe", "-Orientation#=1",
                   "-overwrite_original", dst], timeout=120)
        return True
    except Exception:
        return False


# Opciones de compresión de las fotos (revisión de uso del 19-12-2026: solo se podía bajar la calidad a 70 y no
# se podía reducir el tamaño). Calidad 1–100 en los formatos con pérdida; reducción por porcentaje, lado largo,
# caja máxima o megapíxeles (nunca se amplía); peso objetivo; nivel de PNG y colores; compresión de TIFF.
PHOTO_LOSSY = {".jpg", ".jpeg", ".webp", ".jxl", ".avif", ".heic"}
PHOTO_PRESETS = {  # nombre: (calidad, lado largo máximo o 0)
    "Máxima calidad": (95, 0), "Alta": (88, 0), "Equilibrada": (80, 0), "Compacta (correo, mensajería)": (72, 2560),
    "Muy compacta (web)": (65, 1600), "Mínimo peso": (45, 1024)}
TIFF_COMPRESSION = {"LZW (sin pérdida)": "tiff_lzw", "ZIP / Deflate (sin pérdida)": "tiff_adobe_deflate",
                    "Sin comprimir": None, "JPEG (con pérdida)": "jpeg"}


@dataclass
class PhotoOptions:
    quality: int = 95                 # 1–100 (formatos con pérdida); 100 = sin pérdida en WebP, JPEG XL y AVIF
    resize: str = "original"          # original | percent | long | box | mp
    percent: int = 100
    long_side: int = 0
    box: tuple[int, int] = (0, 0)
    megapixels: float = 0.0
    target_kb: int = 0                # peso objetivo (formatos con pérdida); 0 = no
    png_level: int = 6                # 0–9, siempre sin pérdida
    png_colors: int = 0               # 0 = todos; 256, 128, 64… reduce colores (con pérdida)
    tiff_compression: str | None = "tiff_lzw"
    progressive: bool = False         # JPG progresivo (se ve antes al cargar por internet)
    subsampling: str = "auto"         # auto | 4:4:4 | 4:2:0 (JPG)

    def describe(self) -> dict:
        from dataclasses import asdict, fields
        d0 = {f.name: f.default for f in fields(self)}
        return {k: v for k, v in asdict(self).items() if v != d0.get(k)}


def photo_target_size(w: int, h: int, o: PhotoOptions) -> tuple[int, int]:
    """Tamaño final con la reducción elegida (nunca más grande que el original)."""
    f = 1.0
    if o.resize == "percent" and 0 < o.percent < 100:
        f = o.percent / 100.0
    elif o.resize == "long" and o.long_side > 0:
        f = o.long_side / max(w, h)
    elif o.resize == "box" and (o.box[0] > 0 or o.box[1] > 0):
        fw = o.box[0] / w if o.box[0] > 0 else 1e9
        fh = o.box[1] / h if o.box[1] > 0 else 1e9
        f = min(fw, fh)
    elif o.resize == "mp" and o.megapixels > 0:
        f = (o.megapixels * 1e6 / (w * h)) ** 0.5
    f = min(1.0, f)
    return max(1, round(w * f)), max(1, round(h * f))


def _plain_rgb(img, keep_alpha: bool = False):
    """La imagen en 8 bits por color y RGB (o gris), con los mismos tonos que se ven en el visor. Pillow, por sí solo,
    dejaba en blanco los grises de 16 bits y en negro o con basura lo transparente, y no sabía guardar CMYK ni Lab
    en PNG (0.15.2)."""
    from PIL import Image
    if img.mode.startswith("I;16") or img.mode in ("I", "F"):
        import numpy as np
        a = np.asarray(img)
        if a.dtype.kind == "f":
            a = np.nan_to_num(a)
            top = 1.0 if a.size and a.min() >= 0 and a.max() <= 1.0 else 255.0 if a.max() <= 255 else 65535.0
        else:
            top = 65535.0 if img.mode != "I" or a.max() > 255 else 255.0
        info = dict(img.info)
        img = Image.fromarray(np.clip(a.astype("float32") * (255.0 / top) + 0.5, 0, 255).astype("uint8"))
        img.info = info
    if img.mode in ("CMYK", "LAB", "YCbCr", "HSV"):
        icc = img.info.get("icc_profile")
        if img.mode == "CMYK" and icc:
            # el perfil de una foto CMYK describe tintas, no pantalla: se aplica y no se incrusta en la copia RGB
            try:
                import io

                from PIL import ImageCms
                rgb = ImageCms.profileToProfile(img, ImageCms.ImageCmsProfile(io.BytesIO(icc)),
                                                ImageCms.createProfile("sRGB"), outputMode="RGB")
                if rgb is not None:
                    img = rgb
            except Exception:  # noqa: BLE001  (perfil dañado: conversión directa)
                pass
        if img.mode != "RGB":
            img = img.convert("RGB")
        img.info.pop("icc_profile", None)
    if img.mode == "1":
        return img.convert("L")
    alpha = img.mode in ("RGBA", "LA", "PA", "RGBa", "La") or "transparency" in img.info
    if alpha:
        img = img.convert("RGBA")
        if keep_alpha:
            return img
        flat = Image.new("RGB", img.size, "white")
        flat.paste(img, mask=img.getchannel("A"))
        flat.info = {k: v for k, v in img.info.items() if k != "transparency"}
        return flat
    return img if img.mode in ("RGB", "L") else img.convert("RGB")


def _exif_upright(exif: bytes) -> bytes:
    """El mismo EXIF, byte a byte, con la orientación puesta a «normal» (los píxeles ya van derechos)."""
    import struct
    head = 6 if exif[:6] == b"Exif\0\0" else 0
    b = bytearray(exif)
    end = {b"II": "<", b"MM": ">"}.get(bytes(b[head:head + 2]))
    if not end or len(b) < head + 8:
        return exif
    try:
        ifd = head + struct.unpack_from(end + "I", b, head + 4)[0]
        for k in range(struct.unpack_from(end + "H", b, ifd)[0]):
            at = ifd + 2 + 12 * k
            if struct.unpack_from(end + "H", b, at)[0] == 0x0112:
                struct.pack_into(end + "H", b, at + 8, 1)
    except struct.error:
        return exif
    return bytes(b)


def _photo_bytes(img, ext: str, q: int, o: PhotoOptions, kw: dict) -> bytes:
    import io
    buf = io.BytesIO()
    kw = dict(kw)
    if ext in (".jpg", ".jpeg"):
        if img.mode not in ("RGB", "L", "CMYK"):
            img = img.convert("RGB")
        sub = {"4:4:4": 0, "4:2:0": 2}.get(o.subsampling, 0 if q >= 90 else 2)
        kw.update(quality=q, subsampling=sub, optimize=True, progressive=bool(o.progressive))
        img.save(buf, "JPEG", **kw)
    elif ext == ".png":
        kw.pop("xmp", None)
        if o.png_colors:
            from PIL import Image
            img = img.convert("RGBA" if "A" in img.mode else "RGB").quantize(
                colors=int(o.png_colors), method=Image.Quantize.FASTOCTREE if "A" in img.mode else
                Image.Quantize.MEDIANCUT, dither=Image.Dither.FLOYDSTEINBERG)
        img.save(buf, "PNG", compress_level=int(o.png_level), optimize=o.png_level >= 9, **kw)
    elif ext in (".tif", ".tiff"):
        kw.pop("xmp", None)
        if o.tiff_compression == "jpeg":
            if img.mode not in ("RGB", "L", "CMYK"):
                img = img.convert("RGB")
            kw["quality"] = q
        if o.tiff_compression:
            kw["compression"] = o.tiff_compression
        img.save(buf, "TIFF", **kw)
    elif ext in (".webp", ".jxl", ".avif", ".heic"):
        if img.mode not in ("RGB", "RGBA", "L"):
            img = img.convert("RGB")
        if ext == ".avif" and img.mode == "L":
            img = img.convert("RGB")
        if q >= 100 and ext != ".heic":
            kw["lossless"] = True
            if ext == ".avif":
                kw["quality"] = 100
        else:
            kw["quality"] = q
        if ext == ".webp":
            kw["method"] = 6
            img.save(buf, "WEBP", **kw)
        elif ext == ".jxl":
            _register_heif()
            img.save(buf, "JXL", **kw)
        elif ext == ".avif":
            if not avif_available():
                raise RuntimeError("Este equipo no puede guardar fotos en AVIF (la biblioteca de imágenes "
                                   "instalada no lo incluye). Elija otro formato, por ejemplo WebP o HEIC.")
            kw.pop("lossless", None)
            kw.pop("xmp", None)
            img.save(buf, "AVIF", **kw)
        else:
            _register_heif()
            kw.pop("lossless", None)
            img.save(buf, "HEIF", **kw)
    elif ext == ".bmp":
        if img.mode not in ("RGB", "L", "P", "1"):
            img = img.convert("RGB")
        img.save(buf, "BMP")
    else:
        img.save(buf, **kw)
    return buf.getvalue()


def convert_photo(src: str, out: Path, quality: int = 95, keep_exif: bool = True,
                  options: PhotoOptions | None = None) -> Result:
    """Convierte una foto (HEIC, PNG, TIFF, JPG, RAW…) conservando EXIF y perfil de color, con la calidad, la
    reducción y el peso que se pidan. Se escribe en un temporal y se publica sin pisar nada que aparezca."""
    from PIL import Image
    o = options or PhotoOptions(quality=quality)
    q = max(1, min(100, int(o.quality)))
    ext = out.suffix.lower()
    job = _JOB.get()
    clean = bool(job and job.sanitize and _cleanable(out))
    if clean:
        keep_exif = False
    img = open_image(src)
    warn = img.info.get("vp_aviso", "")
    exif = img.info.get("exif") if keep_exif else None
    xmp = img.info.get("xmp") if keep_exif else None
    notes = []
    if exif and exif[:6] != b"Exif\0\0":
        exif = b"Exif\0\0" + exif  # WebP lo guarda sin esta cabecera, y en JPG sin ella ningún programa lo lee
    # Fotos en vertical: solo JPG y TIFF conservan la marca de giro de forma que todos los programas la respetan. En los
    # demás formatos, o sin EXIF («Limpiar metadatos»), se giran los píxeles: antes la copia salía tumbada (0.15.2)
    from PIL import ImageOps
    if int(img.getexif().get(0x0112, 1) or 1) != 1 and not (exif and ext in (".jpg", ".jpeg", ".tif", ".tiff")):
        info = dict(img.info)
        img = ImageOps.exif_transpose(img) or img
        img.info = {**info, **{k: v for k, v in img.info.items() if k not in ("exif", "xmp")}}
        img.info.pop("exif", None)
        if exif:
            exif = _exif_upright(exif)
    deep = img.mode.startswith("I;16") and ext in (".png", ".tif", ".tiff") and not o.png_colors \
        and not (ext != ".png" and o.tiff_compression == "jpeg")
    if not deep and not (img.mode == "CMYK" and ext in (".jpg", ".jpeg", ".tif", ".tiff")):
        see_through = "A" in img.mode or "transparency" in img.info
        keep_alpha = ext in (".png", ".webp", ".jxl", ".avif", ".heic") or (
            ext in (".tif", ".tiff") and o.tiff_compression != "jpeg")
        if img.mode.startswith("I") or img.mode == "F":
            notes.append(f"El original tiene más de 8 bits por color y {ext[1:].upper()} guarda 8: se ha reducido.")
        img = _plain_rgb(img, keep_alpha)
        if see_through and not keep_alpha:
            notes.append(f"{ext[1:].upper()} no admite transparencia: las zonas transparentes van en blanco.")
    icc = img.info.get("icc_profile")
    kw: dict = {}
    if icc:
        kw["icc_profile"] = icc
    if exif:
        kw["exif"] = exif
    if xmp and ext in (".jpg", ".jpeg", ".webp", ".jxl"):
        kw["xmp"] = xmp
    w0, h0 = img.size
    w, h = photo_target_size(w0, h0, o)
    if (w, h) != (w0, h0):
        img = img.resize((w, h), Image.LANCZOS, reducing_gap=3.0)
    data = _photo_bytes(img, ext, q, o, kw)
    if o.target_kb and ext in PHOTO_LOSSY and len(data) > o.target_kb * 1024:
        # peso objetivo: la mejor calidad que cabe; si ni con calidad 10 cabe, se reduce también el tamaño
        lo, hi, best = 10, q, None
        while lo <= hi:
            mid = (lo + hi) // 2
            d = _photo_bytes(img, ext, mid, o, kw)
            if len(d) <= o.target_kb * 1024:
                best, lo = (mid, d), mid + 1
            else:
                hi = mid - 1
        cur = img
        while best is None and min(cur.size) > 64:
            cur = cur.resize((max(1, round(cur.width * 0.8)), max(1, round(cur.height * 0.8))), Image.LANCZOS)
            d = _photo_bytes(cur, ext, 40, o, kw)
            if len(d) <= o.target_kb * 1024:
                best = (40, d)
                w, h = cur.size
        if best is not None:
            q, data = best
            notes.append(f"Peso objetivo {o.target_kb} KB: calidad {q}" + (f", {w}×{h} px" if (w, h) != img.size
                                                                          else "") + ".")
        else:
            notes.append(f"No se ha podido llegar a {o.target_kb} KB: se guarda lo más pequeño posible.")
    if warn:
        notes.insert(0, warn)
    if (w, h) != (w0, h0):
        notes.insert(0, f"Reducida de {w0}×{h0} a {w}×{h} px (no es el original: es una copia reducida).")
    # con «Limpiar metadatos» la copia sin limpiar no pasa por la carpeta de entrega: si la limpieza fallaba, se
    # quedaba allí sin limpiar y solo se veía un error (0.15.2)
    private = _private_dir() if clean else None
    tmp = private / ("foto" + ext) if private else _reserve_beside(out)
    try:
        Path(tmp).write_bytes(data)
        from .media import RAW_EXTS
        cmd = ["Pillow", "convert", src, str(out), f"calidad={q}", f"exif={keep_exif}", f"tamaño={w}x{h}"] + \
            [f"{k}={v}" for k, v in o.describe().items() if k != "quality"]
        if Path(src).suffix.lower() in RAW_EXTS:
            cmd[0] = "LibRaw(rawpy) + Pillow"
            if keep_exif:
                if copy_metadata(src, tmp):
                    cmd.append("exiftool -TagsFromFile")
                else:
                    notes.append("Sin exiftool no se pudieron copiar los metadatos del RAW.")
        from .services import guard
        guard.check_dest(out, [src])
        if clean:
            _finalize(tmp, out, file_ident(out), clean=True)
            cmd.append("metadatos eliminados antes de guardar")
        else:
            _publish(tmp, out, file_ident(out))
    finally:
        tmp.unlink(missing_ok=True)
        if private:
            private.rmdir()
    return Result([str(out)], cmd, "\n".join(notes), sanitized=clean)


# Límites de la vista de fotos: por encima se enseña una copia reducida (las exportaciones, la ficha
# y la huella siempre usan el original). 16384 px es el tamaño máximo de textura de casi todas las
# tarjetas gráficas; 120 MP mantiene la memoria y la fluidez razonables con fotos enormes.
VIEW_MAX_SIDE = 16384
VIEW_MAX_PIXELS = 120_000_000
VIEW_RAW_MAX_BYTES = 200_000_000  # copia para el visor sin comprimir hasta este tamaño (unos 66 MP)
_LAST_REDUCED: dict[str, tuple[int, int]] = {}


def _allow_big_images():
    from PIL import Image
    if Image.MAX_IMAGE_PIXELS is not None and Image.MAX_IMAGE_PIXELS < 2_000_000_000:
        Image.MAX_IMAGE_PIXELS = 2_000_000_000  # fotos de 100+ MP no son una «bomba de descompresión»


def _fit_limits(w: int, h: int, max_side: int, max_pixels: int) -> tuple[int, int] | None:
    s = min(1.0, max_side / max(w, h), (max_pixels / (w * h)) ** 0.5 if w * h else 1.0)
    if s >= 1.0:
        return None
    return max(1, int(w * s)), max(1, int(h * s))


def image_to_temp_png(src: str, tmp_dir: Path, max_side: int = VIEW_MAX_SIDE,
                      max_pixels: int = VIEW_MAX_PIXELS) -> Path:
    """Para ver formatos que mpv no abre (HEIC, AVIF, RAW, PSD, SVG…) se crea una copia temporal
    fuera de la carpeta del original, girada según la orientación EXIF. Se prueba Pillow, luego FFmpeg y por
    último Qt (SVG). En color sin transparencia, la copia es un TIFF sin comprimir, con los mismos píxeles y el
    mismo perfil de color: comprimir el PNG de una foto de 12 MP tardaba más de un segundo (0.13.5). El resto,
    y las copias que ocuparían demasiado disco, siguen siendo PNG."""
    tmp_dir.mkdir(parents=True, exist_ok=True)
    out = unique_path(tmp_dir / (Path(src).stem + "_vista.png"))
    errors = []
    try:
        from PIL import ImageOps
        img = open_image(src, half_size_over=max_pixels)
        _VIEW_NOTES[str(src)] = img.info.get("vp_aviso", "")
        try:
            img.seek(0)
        except Exception:
            pass
        full = img.info.get("full_size", img.size)
        fit = _fit_limits(img.width, img.height, max_side, max_pixels)
        if fit and getattr(img, "format", None) == "JPEG":
            img.draft(img.mode, fit)  # JPEG: se decodifica ya reducida (mucho más rápido y menos memoria)
        img = ImageOps.exif_transpose(img) or img
        if fit:
            from PIL import Image
            img.thumbnail((max(fit), max(fit)), Image.Resampling.LANCZOS, reducing_gap=3.0)
        if fit or full != img.size:
            _LAST_REDUCED[str(out)] = full
        if img.mode in ("I;16", "I;16B", "I;16L", "I", "F"):
            img = img.convert("I").point(lambda v: v / 256).convert("L") if img.mode != "F" else img.convert("L")
        if img.mode not in ("RGB", "RGBA", "L", "LA"):
            img = img.convert("RGBA" if "A" in img.mode or "transparency" in img.info else "RGB")
        if img.mode == "RGB" and img.width * img.height * 3 <= VIEW_RAW_MAX_BYTES:
            tif = unique_path(out.with_suffix(".tif"))
            icc = img.info.get("icc_profile")
            try:
                img.save(tif, "TIFF", compression="raw", **({"icc_profile": icc} if icc else {}))
                if str(out) in _LAST_REDUCED:
                    _LAST_REDUCED[str(tif)] = _LAST_REDUCED.pop(str(out))
                return tif
            except Exception:  # noqa: BLE001  (p. ej. poco espacio en disco: el PNG ocupa menos)
                tif.unlink(missing_ok=True)
        img.save(out, "PNG", compress_level=1)
        return out
    except Exception as e:  # noqa: BLE001
        errors.append(f"Pillow: {e}")
    try:
        run_ffmpeg(["-i", src, "-frames:v", "1", "-update", "1", str(out)])
        if out.exists() and out.stat().st_size:
            return out
    except Exception as e:  # noqa: BLE001
        errors.append(f"FFmpeg: {str(e)[:200]}")
    try:
        from PySide6.QtGui import QImageReader
        r = QImageReader(src)
        r.setAutoTransform(True)
        img = r.read()
        if not img.isNull() and img.save(str(out), "PNG"):
            return out
        errors.append(f"Qt: {r.errorString()}")
    except Exception as e:  # noqa: BLE001
        errors.append(f"Qt: {e}")
    raise RuntimeError("; ".join(errors))


def exif_orientation(path: str) -> int:
    """Orientación EXIF (1 = normal) sin decodificar la imagen."""
    try:
        from PIL import Image
        with Image.open(path) as im:
            return int(im.getexif().get(0x0112, 1) or 1)
    except Exception:
        return 1


def image_view_path(src: str, tmp_dir: Path) -> str:
    """Archivo que se enseña en el visor: el original si mpv lo muestra tal cual y bien orientado;
    si no, una copia temporal."""
    return image_view(src, tmp_dir)[0]


def image_size(path: str) -> tuple[int, int] | None:
    """Tamaño de la foto leyendo solo la cabecera."""
    try:
        _allow_big_images()
        from PIL import Image
        with Image.open(path) as im:
            return im.size
    except Exception:
        return None


def image_view(src: str, tmp_dir: Path, max_side: int = VIEW_MAX_SIDE,
               max_pixels: int = VIEW_MAX_PIXELS) -> tuple[str, tuple[int, int] | None]:
    """(archivo para el visor, tamaño real si la vista está reducida o None)."""
    from .media import MPV_IMAGE_EXTS
    ext = Path(src).suffix.lower()
    if ext in MPV_IMAGE_EXTS and exif_orientation(src) == 1:
        size = image_size(src)
        if not size or not _fit_limits(size[0], size[1], max_side, max_pixels):
            return src, None
    out = image_to_temp_png(src, tmp_dir, max_side, max_pixels)
    return str(out), _LAST_REDUCED.pop(str(out), None)


def full_res_view(src: str, tmp_dir: Path) -> str:
    """Copia temporal a resolución completa (sin reducir) para exportar o anotar fotos enormes."""
    return str(image_to_temp_png(src, tmp_dir, max_side=10**9, max_pixels=10**15))


def image_view_needs_work(src: str, max_side: int = VIEW_MAX_SIDE, max_pixels: int = VIEW_MAX_PIXELS) -> bool:
    """True si hay que preparar una copia para el visor (se hace en segundo plano)."""
    from .media import MPV_IMAGE_EXTS
    if Path(src).suffix.lower() not in MPV_IMAGE_EXTS or exif_orientation(src) != 1:
        return True
    size = image_size(src)
    return bool(size and _fit_limits(size[0], size[1], max_side, max_pixels))


def pillow_exif(path: str) -> dict[str, str]:
    """EXIF básico con Pillow (si no está exiftool)."""
    try:
        from PIL import ExifTags
        img = open_image(path)
        out: dict[str, str] = {"Formato": str(img.format), "Tamaño": f"{img.width} × {img.height}",
                               "Modo de color": img.mode}
        ex = img.getexif()
        for k, v in ex.items():
            out[ExifTags.TAGS.get(k, str(k))] = _short(v)
        for ifd_id in (ExifTags.IFD.Exif, ExifTags.IFD.GPSInfo):
            try:
                sub = ex.get_ifd(ifd_id)
            except Exception:
                continue
            names = ExifTags.GPSTAGS if ifd_id == ExifTags.IFD.GPSInfo else ExifTags.TAGS
            for k, v in sub.items():
                out[("GPS " if ifd_id == ExifTags.IFD.GPSInfo else "") + names.get(k, str(k))] = _short(v)
        return out
    except Exception as e:
        return {"Error": str(e)}


def _short(v) -> str:
    if isinstance(v, bytes):
        return f"<{len(v)} bytes>" if len(v) > 64 else v.hex()
    s = str(v)
    return s if len(s) < 300 else s[:300] + "…"


def outputs_with_hash(paths: list[str]) -> list[dict]:
    return [{"archivo": p, "sha256": sha256(p)} for p in paths]


# --------------------------------------------------------------------------- versión 0.3

def _concat_escape(p: str) -> str:
    return str(Path(p).resolve()).replace("\\", "/").replace("'", "'\\''")


def _concat_list(files: list[str], dest: Path) -> Path:
    lst = _private_dir() / "lista.txt"  # fuera de la carpeta de entrega (F-08)
    with open(lst, "w", encoding="utf-8") as f:
        for p in files:
            q = str(Path(p).resolve()).replace("'", "'\\''")
            f.write(f"file '{q}'\n")
    return lst


def stream_signature(path: str) -> tuple:
    """Parámetros que deben coincidir para unir vídeos sin recodificar."""
    info = media.probe(path)
    sig = []
    for s in info.get("streams", []):
        if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic"):
            sig.append(("v", s.get("codec_name"), s.get("width"), s.get("height"), s.get("pix_fmt"),
                        s.get("profile")))
        elif s.get("codec_type") == "audio":
            sig.append(("a", s.get("codec_name"), s.get("sample_rate"), s.get("channels")))
    return tuple(sig)


def check_concat_compatible(files: list[str]) -> str | None:
    """None si se pueden unir sin pérdida; si no, el motivo."""
    sigs = [stream_signature(f) for f in files]
    first = sigs[0]
    for f, s in zip(files[1:], sigs[1:]):
        if s != first:
            return (f"«{Path(f).name}» no tiene el mismo códec, tamaño o pistas que «{Path(files[0]).name}». "
                    f"Para unirlos hay que recodificar.")
    return None


def concat_lossless(files: list[str], out: Path, progress: Progress = None, cancelled: Cancelled = None,
                    duration: float | None = None) -> Result:
    lst = _concat_list(files, out)
    try:
        args = ["-f", "concat", "-safe", "0", "-i", str(lst), "-map", "0", "-c", "copy", "-ignore_unknown", str(out)]
        cmd = run_ffmpeg(args, duration, progress, cancelled)
    finally:
        _drop_private(lst)
    return Result([str(out)], cmd)


def concat_reencode(files: list[str], out: Path, progress: Progress = None, cancelled: Cancelled = None,
                    duration: float | None = None) -> Result:
    """Une vídeos distintos recodificando a H.264/AAC al tamaño del primero. Si alguno no tiene sonido, se le
    pone silencio en su tramo (antes se quitaba el audio de TODA la unión; auditoría 0.11.1, F-05)."""
    infos = [media.probe(f) for f in files]
    from .services import aspect
    # tamaño con el que se VE el primero: con píxeles no cuadrados salía deformado y, si estaba girado (móvil en
    # vertical), se quedaba pequeño entre bandas negras (0.15.2)
    w, h = aspect.target(infos[0]) or aspect.stored_size(infos[0]) or (1280, 720)
    w, h = max(2, w // 2 * 2), max(2, h // 2 * 2)  # H.264 4:2:0 exige tamaños pares
    audio_of = [any(s.get("codec_type") == "audio" for s in inf.get("streams", [])) for inf in infos]
    has_audio = any(audio_of)
    args: list[str] = []
    for f in files:
        args += hw_in() + ["-i", f]
    n = len(files)
    parts = []
    for i in range(n):
        pre = "".join(x + "," for x in hdr_filters(files[i]) + aspect.filters(aspect.target(infos[i])))
        parts.append(f"[{i}:{vsel(files[i]).split(':', 1)[1]}]{pre}"
                     f"scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
                     f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p[v{i}]")
    silent = 0
    if has_audio:
        for i, ok in enumerate(audio_of):
            if ok:
                parts.append(f"[{i}:a:0]aresample=48000,aformat=channel_layouts=stereo[a{i}]")
            else:
                # MKV, WebM o MPEG-TS pueden dar «N/A» en la duración del contenedor (revisión 0.12.0, N-05)
                d = (media.fnum((infos[i].get("format") or {}).get("duration"))
                     or media.fnum((media.main_video_stream(infos[i]) or {}).get("duration")) or 1.0)
                args += ["-f", "lavfi", "-t", f"{d:.6f}", "-i", "anullsrc=r=48000:cl=stereo"]
                parts.append(f"[{n + silent}:a:0]anull[a{i}]")
                silent += 1
    chain = "".join(f"[v{i}]" + (f"[a{i}]" if has_audio else "") for i in range(n))
    graph = ";".join(parts) + f";{chain}concat=n={n}:v=1:a={1 if has_audio else 0}[v]" + ("[a]" if has_audio else "")
    venc = hw_h264() or ["-c:v", "libx264", "-preset", "medium", "-crf", "16"]
    args += ["-filter_complex", graph, "-map", "[v]"] + (["-map", "[a]", "-c:a", "aac", "-b:a", "192k"] if has_audio else []) + [
        *venc, "-fps_mode", "vfr", *_faststart(out), str(out)]
    cmd = run_ffmpeg(args, duration, progress, cancelled)
    return Result([str(out)], cmd)


def cut_segments(src: str, segments: list[tuple[float, float, int, int]], out_dir: Path, stem: str, ext: str,
                 join: bool, progress: Progress = None, cancelled: Cancelled = None) -> Result:
    """Recorta varios tramos sin pérdida. Cada segmento: (inicio, fin, fotograma_ini, fotograma_fin)."""
    import shutil
    outs, cmds, notes, dropped = [], [], [], []
    total = len(segments) + (1 if join else 0)
    # los trozos de una unión van a una carpeta privada: si falla o se cancela no quedan junto a la entrega (0.15.2)
    tmp_dir = _private_dir() if join else out_dir
    tmp_dir.mkdir(parents=True, exist_ok=True)
    try:
        for n, (a, b, fa, fb) in enumerate(segments):
            if cancelled and cancelled():
                raise RuntimeError("Operación cancelada")
            out = unique_path(tmp_dir / f"{stem}_seg{n + 1:02d}_f{fa:06d}-f{fb:06d}{ext}")
            r = cut_lossless(src, out, a, b, cancelled=cancelled, expected_frames=fb - fa + 1)
            outs.append(str(out))
            cmds.append(" ".join(r.command))
            dropped = r.dropped
            for x in r.notes.splitlines():  # antes se perdían: nadie sabía que sobraban fotogramas
                x = x if x.startswith("El formato") else f"Segmento {n + 1}: {x}"
                if x not in notes:
                    notes.append(x)
            if progress:
                progress((n + 1) / total)
        if join:
            final = unique_path(out_dir / f"{stem}_segmentos_unidos{ext}")
            r = concat_lossless(outs, final, cancelled=cancelled)
            cmds.append(" ".join(r.command))
            outs = [str(final)]
    finally:
        if join:
            shutil.rmtree(tmp_dir, ignore_errors=True)
    if progress:
        progress(1.0)
    return Result(outs, " ; ".join(cmds), "\n".join(notes), dropped=dropped)


AUDIO_EXT = {"aac": ".m4a", "alac": ".m4a", "mp3": ".mp3", "opus": ".opus", "vorbis": ".ogg", "flac": ".flac",
             "ac3": ".ac3", "eac3": ".eac3", "pcm_s16le": ".wav", "pcm_s24le": ".wav", "pcm_mulaw": ".wav",
             "pcm_alaw": ".wav", "adpcm_ima_wav": ".wav"}


def extract_audio(src: str, out_dir: Path, stem: str, mode: str = "copy", stream: int | None = None,
                  progress: Progress = None, cancelled: Cancelled = None, duration: float | None = None) -> Result:
    """Extrae la pista de audio: «copy» la copia tal cual; «wav» la convierte a PCM sin pérdida."""
    info = media.probe(src)
    auds = [s for s in info.get("streams", []) if s.get("codec_type") == "audio"]
    if not auds:
        raise RuntimeError("El archivo no tiene audio")
    s = next((a for a in auds if a.get("index") == stream), auds[0])
    if mode == "copy":
        ext = AUDIO_EXT.get(s.get("codec_name", ""), ".mka")
        codec = ["-c:a", "copy"]
    elif mode == "wav":
        ext = ".wav"
        codec = ["-c:a", "pcm_s16le" if int(s.get("bits_per_raw_sample") or 16) <= 16 else "pcm_s24le"]
    else:
        codec, ext = convert_audio_args(mode)
    out = unique_path(out_dir / f"{stem}_audio{s.get('index')}{ext}")
    args = ["-i", src, "-map", f"0:{s['index']}", "-vn", "-sn", "-dn", "-map_metadata", "0"] + codec + [str(out)]
    cmd = run_ffmpeg(args, duration, progress, cancelled)
    return Result([str(out)], cmd)


TEXT_SUBS = _TEXT_SUBS


def extract_subtitles(src: str, out_dir: Path, stem: str, progress: Progress = None,
                      cancelled: Cancelled = None) -> Result:
    info = media.probe(src)
    subs = [s for s in info.get("streams", []) if s.get("codec_type") == "subtitle"]
    if not subs:
        raise RuntimeError("El archivo no tiene subtítulos")
    outs, cmds = [], []
    for s in subs:
        lang = (s.get("tags") or {}).get("language", "")
        if s.get("codec_name") in TEXT_SUBS:
            out = unique_path(out_dir / f"{stem}_sub{s['index']}{('_' + lang) if lang else ''}.srt")
            codec = ["-c:s", "srt"]
        else:  # subtítulos de imagen (DVD, PGS): se copian a Matroska
            out = unique_path(out_dir / f"{stem}_sub{s['index']}{('_' + lang) if lang else ''}.mks")
            codec = ["-c:s", "copy"]
        r = run_ffmpeg(["-i", src, "-map", f"0:{s['index']}"] + codec + [str(out)])
        outs.append(str(out))
        cmds.append(" ".join(r))
    if progress:
        progress(1.0)
    return Result(outs, " ; ".join(cmds))


ROTATIONS = {"90° a la derecha": -90, "180°": 180, "90° a la izquierda": 90, "Quitar giro (0°)": 0}


def rotate_lossless(src: str, out: Path, ccw_degrees: int, progress: Progress = None,
                    cancelled: Cancelled = None, duration: float | None = None) -> Result:
    """Gira sin recodificar escribiendo la matriz de visualización (MP4/MOV)."""
    plan = copy_plan(src, out)
    _keep_order(src, out, plan, cancelled)
    args = _copy_in(src) + ["-display_rotation:v:0", str(ccw_degrees), "-i", src] + plan.maps + ["-c", "copy"] + plan.codecs + [
        "-map_metadata", "0", "-ignore_unknown", str(out)]
    cmd = run_ffmpeg(args, duration, progress, cancelled, validate=_copy_check(plan, out))
    return Result([str(out)], cmd, plan.notes, dropped=plan.dropped)


SCENE_RE = __import__("re").compile(r"pts_time:\s*([0-9.]+)")


def detect_scenes(src: str, threshold: float = 0.3, progress: Progress = None,
                  cancelled: Cancelled = None, duration: float | None = None) -> list[float]:
    """Tiempos (relativos al inicio) donde la imagen cambia bruscamente."""
    cmd = [tools.ffmpeg(), "-hide_banner", "-nostats", "-nostdin", "-i", src, "-map", vsel(src), "-an",
           "-vf", f"scale=w='min(480,iw)':h=-2,select='gt(scene,{threshold})',showinfo", "-fps_mode", "passthrough",
           "-f", "null", "-"]
    proc = tools.popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    times: list[float] = []
    assert proc.stderr is not None
    for raw in proc.stderr:
        line = raw.decode("utf-8", "replace")
        if "showinfo" in line and "pts_time" in line:
            m = SCENE_RE.search(line)
            if m:
                times.append(float(m.group(1)))
                if progress and duration:
                    progress(min(1.0, times[-1] / duration))
        elif line.startswith("frame=") or "time=" in line:
            pass
        if cancelled and cancelled():
            proc.kill()
            proc.wait()
            # cancelada: no se entrega una lista a medias como si fuera completa (ni se anota en el caso)
            raise RuntimeError("Operación cancelada")
    proc.wait()
    return times


def available_hw_encoders() -> dict[str, list[str]]:
    """Codificadores por hardware que ofrece el FFmpeg incluido (no requieren permisos)."""
    try:
        out = tools.run([tools.ffmpeg(), "-hide_banner", "-encoders"]).stdout.decode("utf-8", "replace")
    except Exception:
        return {}
    cands = {
        "h264_videotoolbox": ["-c:v", "h264_videotoolbox", "-q:v", "65", "-allow_sw", "1"],
        "hevc_videotoolbox": ["-c:v", "hevc_videotoolbox", "-q:v", "65", "-tag:v", "hvc1", "-allow_sw", "1"],
        "h264_nvenc": ["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "19"],
        "hevc_nvenc": ["-c:v", "hevc_nvenc", "-preset", "p5", "-cq", "21", "-tag:v", "hvc1"],
        "h264_qsv": ["-c:v", "h264_qsv", "-global_quality", "20"],
        "hevc_qsv": ["-c:v", "hevc_qsv", "-global_quality", "22", "-tag:v", "hvc1"],
        "h264_amf": ["-c:v", "h264_amf", "-rc", "cqp", "-qp_i", "18", "-qp_p", "20"],
        "hevc_amf": ["-c:v", "hevc_amf", "-rc", "cqp", "-qp_i", "20", "-qp_p", "22", "-tag:v", "hvc1"],
    }
    found = {}
    for k, v in cands.items():
        if f" {k} " not in out:
            continue
        # el codificador aparece aunque no haya tarjeta compatible: se prueba con un fotograma
        test = [tools.ffmpeg(), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                "color=c=gray:s=256x256:d=0.2", "-frames:v", "2"] + v + ["-f", "null", "-"]
        try:
            if tools.run(test, timeout=20, check=False).returncode == 0:
                found[k] = v
        except Exception:
            pass
    return found


_HW_DONE: list[str] | None = None
_HW_H264: list[str] | None = None
_HW_LOCK = __import__("threading").Lock()


def hw_h264() -> list[str] | None:
    """Argumentos del codificador H.264 por hardware de este equipo, o None."""
    register_hw_presets()
    return list(_HW_H264) if _HW_H264 else None


def register_hw_presets() -> list[str]:
    """Pone al principio de ENCODE_PRESETS los perfiles por hardware disponibles en este equipo
    (una sola vez), para que sean la opción por defecto."""
    with _HW_LOCK:
        return _register_hw_presets()


def _register_hw_presets() -> list[str]:
    global _HW_DONE, _HW_H264
    if _HW_DONE is not None:
        return _HW_DONE
    names = {"videotoolbox": "Apple", "nvenc": "NVIDIA", "qsv": "Intel Quick Sync", "amf": "AMD"}
    added = []
    for enc, vargs in available_hw_encoders().items():
        codec = "H.264" if enc.startswith("h264") else "H.265"
        vendor = next(v for k, v in names.items() if k in enc)
        label = f"{codec} por hardware {vendor} (rápido, MP4) · recomendado"
        v = vargs + ["-pix_fmt", "yuv420p"] if "videotoolbox" not in enc else vargs
        ENCODE_PRESETS[label] = {"ext": ".mp4", "v": v, "a": ["-c:a", "aac", "-b:a", "192k"], "hw": True}
        if enc.startswith("h264") and _HW_H264 is None:
            _HW_H264 = v
        added.append(label)
    if added:
        hw = {k: ENCODE_PRESETS[k] for k in added}
        rest = {k: v for k, v in ENCODE_PRESETS.items() if k not in added}
        ENCODE_PRESETS.clear()
        ENCODE_PRESETS.update(hw)
        ENCODE_PRESETS.update(rest)
    _HW_DONE = added
    return added


# Datos que se pueden imprimir en los fotogramas exportados: clave, texto del diálogo, marcado por defecto.
STAMP_FIELDS = [
    ("fotograma", "Nº de fotograma", True),
    ("tiempo", "Tiempo desde el inicio del vídeo", True),
    ("pts", "PTS: tiempo real del archivo (el de ffprobe)", True),
    ("tipo", "Tipo de fotograma (I, P, B · clave)", True),
    ("repetido", "Repetido / idéntico al anterior", True),
    ("delta", "Duración del fotograma (Δ)", False),
    ("fecha", "Fecha y hora según los metadatos (sin verificar)", False),
    ("camara", "Velocidad, posición y hora GPS grabadas por la cámara", False),
    ("archivo", "Archivo de origen", True),
    ("sha", "SHA-256 del archivo de origen", True),
    ("resolucion", "Resolución", False),
    ("exportado", "Fecha y hora de la exportación", False),
    ("caso", "Caso", False),
]
STAMP_POSITIONS = [
    ("abajo", "Banda negra debajo de la imagen (recomendado: no tapa nada)"),
    ("arriba", "Banda negra encima de la imagen"),
    ("sup_izq", "Recuadro sobre la imagen: arriba a la izquierda"),
    ("sup_centro", "Recuadro sobre la imagen: arriba en el centro"),
    ("sup_der", "Recuadro sobre la imagen: arriba a la derecha"),
    ("inf_izq", "Recuadro sobre la imagen: abajo a la izquierda"),
    ("inf_centro", "Recuadro sobre la imagen: abajo en el centro"),
    ("inf_der", "Recuadro sobre la imagen: abajo a la derecha"),
]


STAMP_STYLE_DEFAULT = {"font_scale": 1.0, "margin_scale": 1.0, "bg_alpha": 0.804,
                       "order": [k for k, _l, _d in STAMP_FIELDS]}


def _stamp_style_path() -> Path:
    from .paths import config_dir
    return config_dir() / "plantilla_datos.json"


def stamp_style() -> dict:
    """Plantilla de los datos impresos (tamaño, márgenes, opacidad y orden). Si el archivo falta o está
    dañado se usan los valores por defecto; un valor fuera de rango se acota, nunca se rechaza la exportación."""
    import json
    st = dict(STAMP_STYLE_DEFAULT)
    try:
        data = json.loads(_stamp_style_path().read_text(encoding="utf-8"))
        if isinstance(data, dict):
            for k in ("font_scale", "margin_scale", "bg_alpha"):
                if isinstance(data.get(k), (int, float)):
                    st[k] = float(data[k])
            if isinstance(data.get("order"), list):
                st["order"] = [str(k) for k in data["order"]]
    except Exception:
        pass
    st["font_scale"] = min(3.0, max(0.5, st["font_scale"]))
    st["margin_scale"] = min(3.0, max(0.3, st["margin_scale"]))
    st["bg_alpha"] = min(1.0, max(0.3, st["bg_alpha"]))
    known = [k for k, _l, _d in STAMP_FIELDS]
    order = [k for k in st["order"] if k in known]
    st["order"] = order + [k for k in known if k not in order]
    return st


def set_stamp_style(style: dict) -> None:
    from .annotations.model import save_json_atomic
    st = dict(STAMP_STYLE_DEFAULT)
    st.update({k: style[k] for k in STAMP_STYLE_DEFAULT if k in style})
    save_json_atomic(_stamp_style_path(), st)


def order_stamp_keys(keys: list[str], style: dict | None = None) -> list[str]:
    """Ordena las claves elegidas según la plantilla (las desconocidas quedan al final, en su orden)."""
    order = (style or stamp_style())["order"]
    pos = {k: n for n, k in enumerate(order)}
    return sorted(keys, key=lambda k: pos.get(k, len(order) + list(keys).index(k)))


def _wrap_text(fm, text: str, width: float) -> list[str]:
    """Parte `text` en líneas que quepan en `width` píxeles (por espacios y, si una palabra no cabe, por
    caracteres). Nunca se pierde ningún carácter: los datos impresos no se abrevian con «…»."""
    text = str(text)
    if fm.horizontalAdvance(text) <= width:
        return [text]
    lines, cur = [], ""
    for word in text.split(" "):
        cand = (cur + " " + word) if cur else word
        if fm.horizontalAdvance(cand) <= width:
            cur = cand
            continue
        if cur:
            lines.append(cur)
            cur = ""
        while fm.horizontalAdvance(word) > width and len(word) > 1:
            k = len(word)
            while k > 1 and fm.horizontalAdvance(word[:k]) > width:
                k -= 1
            lines.append(word[:k])
            word = word[k:]
        cur = word
    if cur:
        lines.append(cur)
    return lines or [""]


def stamp_image(src_img: str, out: Path, rows: list[tuple[str, str]], position: str = "abajo",
                title: str = "", style: dict | None = None) -> Path:
    """Copia de la imagen con sus datos impresos (el original no se toca).

    «abajo» / «arriba»: banda negra añadida fuera de la imagen (no tapa ningún píxel), con los datos en
    columnas «ETIQUETA  valor». Esquinas y centros: recuadro negro semitransparente sobre la imagen."""
    from PySide6.QtGui import QImage
    img = QImage(src_img)
    if img.isNull():
        raise RuntimeError("No se pudo leer la imagen exportada")
    res = stamp_qimage(img, rows, position, title, style)
    if not res.save(str(out)):
        raise RuntimeError(f"No se pudo guardar {out}")
    return out


def stamp_size(size: tuple[int, int], rows: list[tuple[str, str]], position: str = "abajo", title: str = "",
               style: dict | None = None) -> tuple[int, int]:
    """Tamaño final de la copia sellada, calculado solo con las métricas del texto: no crea ningún lienzo del
    tamaño de salida (auditoría 0.10.1, V08: la vista previa guardaba y releía un PNG de 24-48 MP)."""
    return stamp_qimage(None, rows, position, title, style, size=size)


def stamp_qimage(img, rows: list[tuple[str, str]], position: str = "abajo", title: str = "",
                 style: dict | None = None, size: tuple[int, int] | None = None):
    """Sella una QImage en memoria y devuelve la nueva. Con `size` y sin imagen solo devuelve el tamaño final."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPen
    from .ui.theme import families
    W, H = (img.width(), img.height()) if img is not None else size
    st = style if style is not None else stamp_style()
    fsc = float(st.get("font_scale", 1.0))
    msc = float(st.get("margin_scale", 1.0))
    alpha = int(round(255 * float(st.get("bg_alpha", 0.8))))
    if position not in [k for k, _ in STAMP_POSITIONS]:
        position = "abajo"
    band_mode = position in ("abajo", "arriba")
    fs = max(11, min(round(34 * fsc), round(fsc * min(W, H * 1.6) / (64 if band_mode else 80))))
    val_f = QFont()
    val_f.setFamilies(families("Menlo", "Consolas", "DejaVu Sans Mono", "Liberation Mono", "monospace"))
    val_f.setStyleHint(QFont.Monospace)
    val_f.setPixelSize(fs)
    lab_f = QFont()
    lab_f.setFamilies(families("Helvetica Neue", "Segoe UI", "DejaVu Sans", "Arial", "sans-serif"))
    lab_f.setPixelSize(max(9, round(fs * 0.72)))
    lab_f.setBold(True)
    lab_f.setLetterSpacing(QFont.PercentageSpacing, 108)
    tit_f = QFont(lab_f)
    tit_f.setPixelSize(max(10, round(fs * 0.85)))
    fmv, fml, fmt = QFontMetricsF(val_f), QFontMetricsF(lab_f), QFontMetricsF(tit_f)
    pad, line_h = fs * 0.9 * msc, fs * 1.55
    rows = [(str(a).upper(), str(b)) for a, b in rows]
    lab_w = max([fml.horizontalAdvance(a) for a, _ in rows] or [0]) + fs
    val_w = max([fmv.horizontalAdvance(b) for _, b in rows] or [0])
    cell_w = lab_w + val_w + fs * 1.6
    tit_h = (fmt.height() + fs * 0.5) if title else 0
    if not band_mode:
        # recuadro sobre la imagen: si con los valores partidos en líneas no cabe entero, se usa la banda
        # exterior de abajo (nunca se recorta ni se sustituye ningún dato por «…»)
        box_w = min(W - 2 * fs, cell_w + 2 * pad)
        vw = max(fs * 4.0, box_w - 2 * pad - lab_w - fs * 0.5)
        n_lines = sum(len(_wrap_text(fmv, b, vw)) for _, b in rows)
        if box_w < lab_w + fs * 6 or pad * 2 + n_lines * line_h + tit_h > H - 2 * fs:
            position, band_mode = "abajo", True
            fs = max(11, min(round(34 * fsc), round(fsc * min(W, H * 1.6) / 64)))
            val_f.setPixelSize(fs)
            lab_f.setPixelSize(max(9, round(fs * 0.72)))
            tit_f.setPixelSize(max(10, round(fs * 0.85)))
            fmv, fml, fmt = QFontMetricsF(val_f), QFontMetricsF(lab_f), QFontMetricsF(tit_f)
            pad, line_h = fs * 0.9 * msc, fs * 1.55
            lab_w = max([fml.horizontalAdvance(a) for a, _ in rows] or [0]) + fs
            tit_h = (fmt.height() + fs * 0.5) if title else 0
    if band_mode:
        # Los datos cortos van en columnas; los largos (archivo, huella, fecha) ocupan una fila entera
        # debajo y, si no caben, se parten en varias líneas.
        avail = W - 2 * pad
        if lab_w > avail * 0.45:  # imagen muy estrecha: la etiqueta encima del valor no; se reduce
            lab_w = avail * 0.45
        short_w = lab_w + max([fmv.horizontalAdvance(b) for _, b in rows if fmv.horizontalAdvance(b) < avail / 3]
                              or [0]) + fs * 2
        cols = max(1, min(3, int(avail // max(1.0, short_w))))
        col_w = avail / cols
        short = [r for r in rows if lab_w + fmv.horizontalAdvance(r[1]) + fs <= col_w]
        wide = [r for r in rows if r not in short]
        if not short:
            cols, col_w = 1, avail
        per_col = -(-len(short) // cols) if short else 0
        wide_vw = max(fs * 4.0, avail - lab_w - fs * 0.5)
        wide_lines = [len(_wrap_text(fmv, b, wide_vw)) for _, b in wide]
        box_h = pad * 2 + (per_col + sum(wide_lines)) * line_h + tit_h
        if img is None:
            return W, int(H + box_h + 1)
        res = QImage(W, int(H + box_h + 1), QImage.Format_RGB32)
        res.fill(QColor(0, 0, 0))
        p = QPainter(res)
        p.setRenderHint(QPainter.TextAntialiasing)
        p.drawImage(0, 0 if position == "abajo" else int(box_h + 1), img)
        top = H if position == "abajo" else 0
        p.setPen(QPen(QColor(70, 70, 70), 1))
        ly = H if position == "abajo" else int(box_h)
        p.drawLine(0, ly, W, ly)
        x0, y = pad, top + pad
        cells = [(x0 + (k // per_col) * col_w, (k % per_col), col_w) for k in range(len(short))]
        r0 = per_col
        for k in range(len(wide)):
            cells.append((x0, r0, avail))
            r0 += wide_lines[k]
        rows = short + wide
    else:
        box_h = pad * 2 + n_lines * line_h + tit_h
        if img is None:
            return W, H
        res = img.convertToFormat(QImage.Format_RGB32)
        p = QPainter(res)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        m = fs
        bx = {"izq": m, "der": W - m - box_w, "centro": (W - box_w) / 2}[position.split("_")[1]]
        by = m if position.startswith("sup") else H - m - box_h
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, alpha))
        p.drawRoundedRect(QRectF(bx, by, box_w, box_h), fs * 0.35, fs * 0.35)
        x0, y = bx + pad, by + pad
        cells, r0 = [], 0
        for _, b in rows:
            cells.append((x0, r0, box_w - 2 * pad))
            r0 += len(_wrap_text(fmv, b, vw))
    if title:
        p.setFont(tit_f)
        p.setPen(QColor(255, 255, 255))
        tw = W - 2 * x0 if band_mode else cells[0][2] if cells else W
        p.drawText(QRectF(x0, y, tw, fmt.height()), Qt.AlignLeft | Qt.AlignVCenter,
                   fmt.elidedText(title.upper(), Qt.ElideRight, tw))
        y += tit_h
    for (lab, val), (x, r, w) in zip(rows, cells):
        yy = y + r * line_h
        p.setFont(lab_f)
        p.setPen(QColor(150, 156, 166))
        p.drawText(QRectF(x, yy, lab_w, line_h), Qt.AlignLeft | Qt.AlignVCenter,
                   fml.elidedText(lab, Qt.ElideRight, lab_w - fs * 0.3))
        p.setFont(val_f)
        p.setPen(QColor(255, 255, 255))
        vw2 = max(fs * 4.0, w - lab_w - fs * 0.5)
        for k, line in enumerate(_wrap_text(fmv, val, vw2)):
            p.drawText(QRectF(x + lab_w, yy + k * line_h, vw2 + fs, line_h), Qt.AlignLeft | Qt.AlignVCenter,
                       line)
    p.end()
    return res


def annotate_image(src_png: str, out: Path, lines: list[str]) -> Path:
    """Copia de la imagen con una banda inferior con los datos del fotograma (el original no se toca)."""
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QColor, QFont, QImage, QPainter
    from .ui.theme import families
    img = QImage(src_png)
    if img.isNull():
        raise RuntimeError("No se pudo leer la imagen exportada")
    fs = max(12, img.height() // 40)
    band = int(fs * 1.6 * len(lines) + fs)
    res = QImage(img.width(), img.height() + band, QImage.Format_RGB32)
    res.fill(QColor(0, 0, 0))
    p = QPainter(res)
    p.drawImage(0, 0, img)
    f = QFont()
    f.setFamilies(families("Menlo", "Consolas", "DejaVu Sans Mono", "monospace"))
    f.setPixelSize(fs)
    p.setFont(f)
    p.setPen(QColor(255, 255, 255))
    p.drawText(QRect(fs // 2, img.height() + fs // 2, img.width() - fs, band - fs), Qt.AlignLeft | Qt.AlignTop,
               "\n".join(lines))
    p.end()
    res.save(str(out))
    return out


# --------------------------------------------------------------------------- versión 0.6: audio y pistas

def stream_label(st: dict) -> str:
    kind = {"video": "Vídeo", "audio": "Audio", "subtitle": "Subtítulos", "data": "Datos",
            "attachment": "Adjunto"}.get(st.get("codec_type", ""), st.get("codec_type", "?"))
    parts = [f"#{st.get('index')} {kind}", (st.get("codec_name") or "").upper()]
    if st.get("codec_type") == "video" and st.get("width"):
        parts.append(f"{st.get('width')}×{st.get('height')}")
    if st.get("codec_type") == "audio":
        if st.get("channels"):
            parts.append(f"{st.get('channels')} canales")
        if st.get("sample_rate"):
            parts.append(f"{int(st['sample_rate']) / 1000:g} kHz")
    tags = st.get("tags") or {}
    for k in ("language", "title", "handler_name"):
        if tags.get(k) and tags[k] not in ("und", "SoundHandler", "VideoHandler"):
            parts.append(str(tags[k]))
    return " · ".join(p for p in parts if p)


EXT_BY_CODEC = {"h264": ".h264", "hevc": ".hevc", "mpeg4": ".m4v", "mjpeg": ".mjpeg", "mpeg2video": ".m2v",
                "av1": ".mkv", "vp9": ".webm", "vp8": ".webm", "subrip": ".srt", "ass": ".ass", "webvtt": ".vtt",
                "mov_text": ".srt", "dvd_subtitle": ".mks", "hdmv_pgs_subtitle": ".sup", "bin_data": ".bin"}


def extract_all_streams(src: str, out_dir: Path, stem: str, progress: Progress = None,
                        cancelled: Cancelled = None) -> Result:
    """Cada pista (vídeo, audio, subtítulos, datos) en su propio archivo, sin recodificar."""
    info = media.probe(src)
    outs, cmds, notes = [], [], []
    streams = [s for s in info.get("streams", []) if s.get("codec_type") != "attachment"]
    for n, st in enumerate(streams):
        if cancelled and cancelled():
            raise RuntimeError("Operación cancelada")
        codec = st.get("codec_name") or "datos"
        kind = st.get("codec_type")
        ext = AUDIO_EXT.get(codec, ".mka") if kind == "audio" else EXT_BY_CODEC.get(codec, ".mkv")
        if kind == "subtitle" and codec == "mov_text":
            cc = ["-c:s", "srt"]
        else:
            cc = ["-c", "copy"]
        if kind == "data":
            ext = ".bin"
            cc = ["-c", "copy", "-f", "data"]
        out = unique_path(out_dir / f"{stem}_pista{st.get('index')}_{kind}_{codec}{ext}")
        try:
            cmd = run_ffmpeg(["-i", src, "-map", f"0:{st['index']}"] + cc + [str(out)], None, None, cancelled)
            outs.append(str(out))
            cmds.append(" ".join(cmd))
        except Exception as e:  # noqa: BLE001
            notes.append(f"Pista {st.get('index')} ({codec}): no se pudo extraer ({short_error(e)})")
            out.unlink(missing_ok=True)
        if progress:
            progress((n + 1) / max(1, len(streams)))
    return Result(outs, " ; ".join(cmds), "\n".join(notes))


AUDIO_FORMATS = {"Copiar tal cual": "copy", "WAV sin pérdida": "wav", "FLAC sin pérdida": "flac",
                 "MP3 (compatible)": "mp3", "AAC / M4A": "aac"}


def convert_audio_args(mode: str) -> tuple[list[str], str]:
    return {"wav": (["-c:a", "pcm_s16le"], ".wav"), "flac": (["-c:a", "flac"], ".flac"),
            "mp3": (["-c:a", "libmp3lame", "-q:a", "2"], ".mp3"),
            "aac": (["-c:a", "aac", "-b:a", "192k"], ".m4a")}[mode]


def replace_audio(video: str, audio: str, out: Path, mode: str = "replace", offset: float = 0.0,
                  progress: Progress = None, cancelled: Cancelled = None, duration: float | None = None) -> Result:
    """Sustituye el audio de un vídeo por otro archivo («replace») o lo añade como pista nueva («add»).
    El vídeo se copia sin recodificar. `offset` (s) retrasa (+) o adelanta (−) el audio nuevo."""
    vdur = _video_seconds(video)
    # el vídeo va siempre entero: el audio se corta donde acaba el vídeo. Antes era al revés («-shortest»): con un audio
    # más corto se perdía el final del vídeo sin avisar (0.15.2)
    limit = ["-t", fmt_t(max(0.001, vdur - max(0.0, offset)))] if vdur else []
    off = ["-itsoffset", f"{offset:.6f}"] if offset > 0 else ["-ss", fmt_t(-offset)] if offset < 0 else []
    plan = copy_plan(video, out, kinds=("video", "subtitle") if mode == "replace" else None)
    _keep_order(video, out, plan, cancelled)
    if vdur and offset >= vdur:
        raise RuntimeError("Con ese desfase el audio empezaría después de que acabe el vídeo.")
    ext = out.suffix.lower()
    acodec = ["-c:a", "aac", "-b:a", "192k"] if ext in _MOV_FAMILY else ["-c:a", "flac"]
    if mode == "add":
        # Las pistas originales se copian; solo se codifica la nueva.
        acodec = ["-c:a", "copy", f"-c:a:{plan.audio}", acodec[1]] + (["-b:a:%d" % plan.audio, "192k"]
                                                                      if len(acodec) > 2 else [])
    args = _copy_in(video) + ["-i", video] + off + limit + ["-i", audio] + plan.maps + ["-map", "1:a:0", "-c:v", "copy", "-c:s", "copy",
            "-c:d", "copy"] + plan.codecs + acodec + ["-map_metadata", "0", "-ignore_unknown", str(out)]
    cmd = run_ffmpeg(args, duration, progress, cancelled)
    notes = [plan.notes] if plan.notes else []
    adur = media.fnum((media.probe(audio).get("format") or {}).get("duration"))
    if vdur and adur:
        end = adur + offset
        if end < vdur - 0.5:
            notes.append(f"El audio nuevo termina antes que el vídeo ({media.human_time(max(0.0, end))} de "
                         f"{media.human_time(vdur)}): el resto queda en silencio.")
        elif end > vdur + 0.5:
            notes.append("El audio nuevo es más largo que el vídeo: se ha cortado donde acaba la imagen.")
    return Result([str(out)], cmd, "\n".join(notes), dropped=plan.dropped)


def _video_seconds(path: str) -> float:
    """Lo que dura la imagen (no el archivo, que puede tener un audio más largo)."""
    info = media.probe(path)
    vs = media.main_video_stream(info) or {}
    d = media.fnum(vs.get("duration"))
    if not d:  # MKV y WebM lo guardan como etiqueta «00:00:04.040000000»
        tag = str({k.upper(): v for k, v in (vs.get("tags") or {}).items()}.get("DURATION") or "")
        try:
            hh, mm, ss = tag.split(":")
            d = int(hh) * 3600 + int(mm) * 60 + float(ss) - (media.fnum(vs.get("start_time")) or 0.0)
        except ValueError:
            d = None
    return d or media.fnum((info.get("format") or {}).get("duration")) or 0.0


def normalize_audio(src: str, out: Path, target: float = -16.0, progress: Progress = None,
                    cancelled: Cancelled = None, duration: float | None = None) -> Result:
    """Normaliza la sonoridad (EBU R128, loudnorm en dos pasadas). El vídeo se copia."""
    import json as _json
    tail: list[str] = []
    # primera pasada (medir): también se puede cancelar y muestra progreso
    first = run_ffmpeg(["-i", src, "-map", "0:a:0", "-af", f"loudnorm=I={target}:TP=-1.5:LRA=11:print_format=json",
                        "-f", "null", "-"], duration, (lambda v: progress(0.4 * v)) if progress else None,
                       cancelled, tail)
    err = "\n".join(tail)
    j = err[err.rfind("{"):err.rfind("}") + 1]
    m = _json.loads(j)
    if (media.fnum(m.get("input_i")) or -99.0) <= -70.0 or "inf" in str(m.get("input_i")):
        raise RuntimeError("El audio está en silencio: no hay nada que normalizar. No se ha creado ninguna copia.")
    if progress:
        progress(0.4)
    af = (f"loudnorm=I={target}:TP=-1.5:LRA=11:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
          f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:"
          f"linear=true")
    ext = out.suffix.lower()
    acodec = ["-c:a", "aac", "-b:a", "192k"] if ext in (".mp4", ".m4v", ".mov") else ["-c:a", "flac"]
    sr = ["-ar", "48000"]
    plan = copy_plan(src, out, kinds=("video", "subtitle"))
    _keep_order(src, out, plan, cancelled)
    args = _copy_in(src) + ["-i", src] + plan.maps + ["-map", "0:a:0", "-c:v", "copy", "-c:s", "copy"] + plan.codecs + [
        "-af", af] + acodec + sr + ["-map_metadata", "0", str(out)]
    sub = (lambda v: progress(0.4 + 0.6 * v)) if progress else None
    cmd = run_ffmpeg(args, duration, sub, cancelled)
    note = (f"Sonoridad original {m['input_i']} LUFS (pico {m['input_tp']} dBTP) → objetivo {target:g} LUFS. "
            "Solo para escuchar mejor: no use la copia normalizada para medir niveles.")
    others = sum(1 for x in media.probe(src).get("streams", []) if x.get("codec_type") == "audio") - 1
    if others > 0:
        note += f" El original tiene {others} pista(s) de audio más, que no están en esta copia."
    if plan.notes:
        note += "\n" + plan.notes
    return Result([str(out)], " ".join(first) + " ; " + " ".join(cmd), note, dropped=plan.dropped)


def apply_av_offset(src: str, out: Path, offset: float, progress: Progress = None, cancelled: Cancelled = None,
                    duration: float | None = None) -> Result:
    """Copia sin recodificar desplazando el audio `offset` segundos (+ más tarde, − antes)."""
    plan = copy_plan(src, out, kinds=("video", "subtitle"))
    _keep_order(src, out, plan, cancelled)
    args = _copy_in(src) + ["-i", src, "-itsoffset", f"{offset:.6f}", "-i", src] + plan.maps + [
        "-map", "1:a?", "-c", "copy"] + plan.codecs + [
        "-map_metadata", "0", "-ignore_unknown", str(out)]
    cmd = run_ffmpeg(args, duration, progress, cancelled)
    return Result([str(out)], cmd, plan.notes, dropped=plan.dropped)


def audio_envelope(src: str, bins: int = 4000, progress: Progress = None, cancelled: Cancelled = None,
                   duration: float | None = None) -> tuple[list[float], float]:
    """Picos de la primera pista de audio, normalizados a 0..1, repartidos en `bins` tramos iguales.
    Devuelve (picos, segundos por tramo)."""
    import array
    rate = 2000
    cmd = [tools.ffmpeg(), "-hide_banner", "-nostdin", "-v", "error", "-i", src, "-map", "0:a:0", "-ac", "1",
           "-ar", str(rate), "-f", "s16le", "-"]
    proc = tools.popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    assert proc.stdout is not None
    samples = array.array("h")
    while True:
        chunk = proc.stdout.read(rate * 2 * 10)
        if not chunk:
            break
        a = array.array("h")
        a.frombytes(chunk[: len(chunk) // 2 * 2])
        samples.extend(a)
        if cancelled and cancelled():
            proc.kill()
            raise RuntimeError("Operación cancelada")
        if progress and duration:
            progress(min(1.0, len(samples) / rate / duration))
    proc.wait()
    if not samples:
        return [], 0.0
    n = len(samples)
    bins = max(1, min(bins, n))
    step = n / bins
    peaks = []
    for b in range(bins):
        seg = samples[int(b * step): int((b + 1) * step)] or samples[int(b * step): int(b * step) + 1]
        peaks.append(max(abs(min(seg)), abs(max(seg))) / 32768.0)
    top = max(peaks) or 1.0
    return [p / top for p in peaks], step / rate


def _detect(src: str, args: list[str], pattern_start: str, pattern_end: str, progress: Progress,
            cancelled: Cancelled, duration: float | None) -> list[tuple[float, float]]:
    import re
    cmd = [tools.ffmpeg(), "-hide_banner", "-nostdin", "-i", src] + args + ["-f", "null", "-"]
    proc = tools.popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    assert proc.stderr is not None
    out: list[tuple[float, float]] = []
    cur = None
    for raw in proc.stderr:
        line = raw.decode("utf-8", "replace")
        m = re.search(pattern_start + r"\s*:?\s*(-?[\d.]+)", line)
        if m:
            cur = float(m.group(1))
        m = re.search(pattern_end + r"\s*:?\s*(-?[\d.]+)", line)
        if m and cur is not None:
            out.append((cur, float(m.group(1))))
            cur = None
        m = re.search(r"time=(\d+):(\d+):([\d.]+)", line)
        if m and progress and duration:
            t = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
            progress(min(1.0, t / duration))
        if cancelled and cancelled():
            proc.kill()
            raise RuntimeError("Operación cancelada")
    proc.wait()
    if cur is not None and duration:
        out.append((cur, duration))
    return out


def detect_events(src: str, kind: str, start_time: float = 0.0, progress: Progress = None,
                  cancelled: Cancelled = None, duration: float | None = None) -> list[tuple[float, float]]:
    """Detecta tramos de silencio («silence»), imagen negra («black») o imagen congelada («freeze»).
    Devuelve (inicio, fin) en segundos relativos al inicio del archivo."""
    if kind == "silence":
        ev = _detect(src, ["-map", "0:a:0", "-af", "silencedetect=noise=-50dB:d=0.5", "-vn"], "silence_start",
                     "silence_end", progress, cancelled, duration)
    elif kind == "black":
        ev = _detect(src, ["-map", vsel(src), "-vf", "blackdetect=d=0.2:pix_th=0.10", "-an"], "black_start",
                     "black_end", progress, cancelled, duration)
    elif kind == "freeze":
        ev = _detect(src, ["-map", vsel(src), "-vf", "freezedetect=n=0.001:d=0.5", "-an"],
                     "lavfi.freezedetect.freeze_start", "lavfi.freezedetect.freeze_end", progress, cancelled,
                     duration)
    else:
        raise ValueError(kind)
    return [(max(0.0, a - start_time), max(0.0, b - start_time)) for a, b in ev]


# --------------------------------------------------------------------------- versión 0.7: flujo de recorte

SMART_CODECS = {"h264": (["-c:v", "libx264", "-preset", "medium", "-crf", "10"], "h264_mp4toannexb"),
                "hevc": (["-c:v", "libx265", "-preset", "medium", "-crf", "12", "-x265-params", "log-level=error"],
                         "hevc_mp4toannexb")}


def _leading(src: str, key: float, stream_index: int | None = None) -> list[float]:
    """Tiempos de los fotogramas guardados después del clave de `key` pero que se ven antes que él (grupo abierto)."""
    info = media.probe_cached(src)
    st = media.start_time(info)
    vi = stream_index if stream_index is not None else (media.main_video_stream(info) or {}).get("index", 0)
    r = tools.run([tools.ffprobe(), "-v", "error", "-fflags", "+genpts", "-select_streams", str(vi), "-read_intervals",
                   f"{max(0.0, key - 2.0) + st:.6f}%{key + st + 1.0:.6f}", "-show_entries", "packet=pts_time,flags",
                   "-of", "csv=p=0", src], timeout=300)
    out: list[float] = []
    inside = False
    for line in r.stdout.decode("utf-8", "replace").splitlines():
        c = line.strip().split(",")
        t = media.fnum(c[0])
        if t is None or len(c) < 2:
            continue
        t -= st
        if not inside:
            inside = "K" in c[1] and abs(t - key) < 0.002
        elif t < key - 1e-6:
            out.append(t)
        else:
            break
    return sorted(out)


def _check_smart(src: str, video: Path, n_head: int, n_copy: int | None, n_tail: int, t_key: float,
                 stream_index: int | None, compare: bool, cancelled: Cancelled) -> None:
    """Antes de entregar el corte inteligente comprueba que tiene todos los fotogramas y, si el original usa grupos
    abiertos, que los copiados se ven exactamente igual que en él. Hay cámaras cuyos fotogramas clave no se pueden
    separar de los anteriores: el corte salía con imágenes de menos o dañadas y no se avisaba (0.15.2)."""
    if not n_copy:
        return
    want = n_head + n_copy + n_tail

    def hashes(pre: list[str], path: str, vmap: str, filters: list[str], count: int) -> list[str]:
        lst = video.with_name(video.name + ".md5")
        try:
            run_ffmpeg([*pre, "-i", path, "-map", vmap, "-an", "-sn", *(["-vf", ",".join(filters)] if filters else []),
                        "-frames:v", str(count), "-fps_mode", "passthrough", "-f", "framemd5", str(lst)], None, None,
                       cancelled, internal=True)
            return [ln.split(",")[-1].strip() for ln in lst.read_text().splitlines() if ln and not ln.startswith("#")]
        finally:
            lst.unlink(missing_ok=True)
    if compare:
        got = hashes(["-noautorotate"], str(video), "0:v:0", [], want + 10)
        pre, trim = decode_seek(src, max(0.0, t_key - 0.001), stream_index)
        ok = len(got) == want and got[n_head:n_head + n_copy] == hashes(
            ["-noautorotate", *pre], src, vsel(src, stream_index), trim, n_copy)
    else:
        ok = len(media.packet_index(str(video), media.probe(str(video)))) == want
    if not ok:
        raise RuntimeError("En este vídeo los fotogramas clave dependen de los anteriores y el corte inteligente no "
                           "sale exacto. Elija «Recodificar» (exacto al fotograma) o el corte sin recodificar desde el "
                           "fotograma clave anterior. No se ha guardado nada.")


def smart_cut(src: str, out: Path, t_in: float, n_head: int, t_key: float, t_end: float, codec: str,
              pix_fmt: str | None = None, tmp_dir: Path | None = None, progress: Progress = None,
              cancelled: Cancelled = None, t_tail: float | None = None, n_tail: int = 0,
              streams: list[int] | None = None, video_index: int | None = None,
              n_copy: int | None = None) -> Result:
    """Corte inteligente: recodifica solo los `n_head` fotogramas desde la entrada hasta el siguiente
    fotograma clave (`t_key`) y, si se indica, los `n_tail` del final desde el último fotograma clave
    (`t_tail`); copia sin tocar todo lo demás. El audio se copia."""
    if codec not in SMART_CODECS:
        raise RuntimeError(f"El corte inteligente admite H.264 y H.265; este vídeo es {codec}.")
    enc, bsf = SMART_CODECS[codec]
    # El filtro mp4toannexb solo hace falta si el original está en MP4/MOV/MKV (en .ts/.264 ya viene así)
    try:
        fmt = (media.probe(src).get("format", {}).get("format_name") or "")
    except Exception:
        fmt = ""
    bsf_args = [] if any(k in fmt for k in ("mpegts", "h264", "hevc")) else ["-bsf:v", bsf]
    vmap = vsel(src, video_index)
    reordered = _avi_reordered(src)
    # Pistas que acompañan al vídeo: las elegidas en el diálogo (o todo el audio si no se eligió)
    main = int(vmap.split(":")[1]) if vmap.split(":")[1].isdigit() else video_index
    others = [i for i in streams if i != main] if streams is not None else None
    plan = copy_plan(src, out, others, inp=1, kinds=("audio", "subtitle") if streams is None else None) \
        if others is None or others else CopyPlan([], [])
    # los trozos intermedios van a una carpeta privada (nunca junto a la entrega) y no se hashean
    own_tmp = tmp_dir is None
    tmp = _private_dir() if own_tmp else tmp_dir
    tag = f"{os.getpid()}_{id(out)}"
    head, tail, video = tmp / f".sc_head_{tag}.ts", tmp / f".sc_tail_{tag}.ts", tmp / f".sc_video_{tag}.ts"
    end = tmp / f".sc_end_{tag}.ts"
    # Grupos abiertos (H.265 y algunas H.264): tras el fotograma clave se guardan otros que se ven ANTES que él y que
    # dependen del grupo anterior. Al principio se descartan (ya van en la parte recodificada) y al final se recodifican
    # con la cola; antes se perdían o salían dañados (0.15.2).
    lead_in = _leading(src, t_key, video_index) if t_key > 0 else []
    lead_out = _leading(src, t_tail, video_index) if t_tail is not None and n_tail > 0 else []
    if n_copy is not None and n_head > 0 and n_copy <= len(lead_out) and (n_copy or n_tail):
        # entre los dos claves no queda nada que se pueda copiar: el tramo entero se recodifica
        n_head, n_copy, n_tail, t_tail, lead_in, lead_out, t_key = n_head + n_copy + n_tail, 0, 0, None, [], [], t_end
    if lead_out:
        t_tail, n_tail = lead_out[0], n_tail + len(lead_out)
        n_copy = n_copy - len(lead_out) if n_copy else n_copy
    copy_to = t_tail if (t_tail is not None and n_tail > 0) else t_end
    lst = tmp / f".sc_list_{tag}.txt"
    cmds = []
    pf = ["-pix_fmt", pix_fmt] if pix_fmt else []

    def _exact(t: float) -> list[str]:
        pre, trim = decode_seek(src, max(0.0, t - 0.001), video_index)
        return pre + ["-i", src] + (["-vf", ",".join(trim)] if trim else [])
    try:
        parts = []
        if n_head > 0:
            cmds.append(run_ffmpeg([*_exact(t_in), "-map", vmap, "-an", "-sn",
                                    "-frames:v", str(n_head)] + enc + pf + ["-fps_mode", "passthrough",
                                                                             "-f", "mpegts", str(head)],
                                   None, None, cancelled, internal=True))
            parts.append(head)
        if progress:
            progress(0.3)
        if copy_to > t_key + 1e-6:
            # La parte copiada acaba justo antes de un fotograma clave. Cortando por tiempo («-t»), FFmpeg
            # se quedaba también ese clave y el siguiente P (sus marcas de decodificación caen antes del final
            # por los fotogramas B): 2 fotogramas de más. Con el número exacto de fotogramas (en orden de
            # decodificación, los de un GOP cerrado van seguidos) el corte es exacto (0.13.0).
            pre, post, lead = _copy_seek(src, t_key, video_only=True)
            drop = [f"noise=drop='lt(n,{1 + len(lead_in)})*gt(n,0)'"] if lead_in else []
            limit = ["-frames:v", str(n_copy)] if n_copy else ["-t", fmt_t(copy_to - t_key + lead)]
            order = _show_order(src, vmap, pre, post, limit, _past_key(src, copy_to) - t_key + lead, t_key,
                                bsf if bsf_args else "", cancelled)[0] if reordered else ""
            chain = ([order] if order else [bsf] if bsf_args else []) + drop
            bsf_args = ["-bsf:v", ",".join(chain)] if chain else []
            cmds.append(run_ffmpeg([*_copy_in(src), *pre, "-i", src, *post, *limit, "-map", vmap,
                                    "-c:v", "copy", *bsf_args, "-f", "mpegts", str(tail)], None, None,
                                   cancelled, internal=True))
            parts.append(tail)
        if t_tail is not None and n_tail > 0:
            cmds.append(run_ffmpeg([*_exact(t_tail), "-map", vmap, "-an", "-sn",
                                    "-frames:v", str(n_tail)] + enc + pf + ["-fps_mode", "passthrough",
                                                                             "-f", "mpegts", str(end)],
                                   None, None, cancelled, internal=True))
            parts.append(end)
        if progress:
            progress(0.6)
        with open(lst, "w", encoding="utf-8") as f:
            for p_ in parts:
                f.write(f"file '{_concat_escape(str(p_))}'\n")
        cmds.append(run_ffmpeg(["-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", "-f", "mpegts",
                                str(video)], None, None, cancelled, internal=True))
        _check_smart(src, video, n_head, n_copy, n_tail, t_key, video_index, bool(lead_in or lead_out) or reordered,
                     cancelled)
        if _seeks_exactly(src):
            ins, post = ["-i", str(video), "-ss", fmt_t(t_in), "-t", fmt_t(t_end - t_in), "-i", src], [
                "-copypriorss:a", "0"]  # el sonido, desde la entrada y no desde el fotograma clave anterior
        else:
            # mismo salto que el vídeo, por paquetes: si no, el sonido empezaba antes que la imagen y la copia arrancaba
            # con unas décimas de solo audio (ver _copy_seek)
            base = max(0.0, t_in - SEEK_MARGIN)
            # con fotogramas B el primero se decodifica algo antes de verse: margen para que no se descarte
            lead = min(t_in - base, 0.0005 + _first_delay(str(video))) if t_in > base else 0.0
            ins = ["-itsoffset", fmt_t(t_in - base), "-i", str(video)] + (["-ss", fmt_t(base)] if base else []) + [
                "-i", src]
            post = ["-ss", fmt_t(max(0.0, t_in - base - lead)), "-t", fmt_t(t_end - t_in + lead)]
        cmds.append(run_ffmpeg([*ins, *post,
                                # el vídeo ya procesado es la única pista de la primera entrada (F-02: con
                                # «vmap» = «0:1» fallaba si en el original el vídeo no era la pista 0)
                                "-map", "0:v:0", *plan.maps, "-c", "copy", *plan.codecs, "-map_metadata", "1",
                                "-ignore_unknown", str(out)], None, None, cancelled))
    finally:
        for f_ in (head, tail, end, video, lst):
            f_.unlink(missing_ok=True)
        if own_tmp:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)
    if progress:
        progress(1.0)
    note = (f"Se han recodificado {n_head} fotograma(s) al principio (hasta el primer fotograma clave)"
            if n_head else "La entrada era un fotograma clave")
    if n_tail:
        note += f" y {n_tail} al final (desde el último fotograma clave)"
    note += "; el resto es copia exacta del original." if n_copy != 0 else ": no había ningún trozo que copiar."
    if plan.notes:
        note += "\n" + plan.notes
    return Result([str(out)], " ; ".join(" ".join(c) for c in cmds), note, dropped=plan.dropped)


def add_chapters(src: str, out: Path, chapters: list[tuple[float, float, str]], progress: Progress = None,
                 cancelled: Cancelled = None, duration: float | None = None) -> Result:
    """Copia sin recodificar añadiendo capítulos (por ejemplo, uno por segmento marcado)."""
    meta = _private_dir() / "capitulos.txt"  # fuera de la carpeta de entrega (F-08)

    def esc(t: str) -> str:
        for ch in ("\\", "=", ";", "#", "\n"):
            t = t.replace(ch, "\\" + ch)
        return t
    with open(meta, "w", encoding="utf-8") as f:
        f.write(";FFMETADATA1\n")
        for a, b, title in chapters:
            f.write(f"[CHAPTER]\nTIMEBASE=1/1000\nSTART={int(a * 1000)}\nEND={int(b * 1000)}\ntitle={esc(title)}\n")
    try:
        plan = copy_plan(src, out)
        _keep_order(src, out, plan, cancelled)
        cmd = run_ffmpeg(_copy_in(src) + ["-i", src, "-i", str(meta)] + plan.maps + ["-map_metadata", "0", "-map_chapters", "1",
                          "-c", "copy"] + plan.codecs + ["-ignore_unknown", str(out)],
                         duration, progress, cancelled)
    finally:
        _drop_private(meta)
    return Result([str(out)], cmd, plan.notes, dropped=plan.dropped)


def segments_to_csv(segments: list[tuple[float, float, str]], dest: str) -> None:
    """CSV compatible con LosslessCut: inicio,fin,nombre (segundos)."""
    import csv
    with open(dest, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        for a, b, name in segments:
            w.writerow([f"{a:.6f}", f"{b:.6f}", name])


def segments_from_csv(path: str) -> list[tuple[float, float, str]]:
    """Lee CSV de tramos (inicio,fin[,nombre] en segundos; admite «;» como separador y cabecera)."""
    import csv
    out = []
    with open(path, encoding="utf-8-sig") as f:
        sample = f.read(2048)
        f.seek(0)
        delim = ";" if sample.count(";") > sample.count(",") else ","
        for row in csv.reader(f, delimiter=delim):
            if len(row) < 2:
                continue
            try:
                a, b = float(row[0].replace(",", ".") if delim == ";" else row[0]), \
                    float(row[1].replace(",", ".") if delim == ";" else row[1])
            except ValueError:
                continue  # cabecera
            if b > a:
                out.append((a, b, row[2] if len(row) > 2 else ""))
    return out




VIDEO_EXTS = media.VIDEO_EXTS

# --------------------------------------------------------------------------- versión 0.8.2: exportar fotos

def export_image_view(src: str, out: Path, filters: list[str], rotate: int = 0,
                      crop: tuple[float, float, float, float] | None = None, progress: Progress = None,
                      cancelled: Cancelled = None) -> Result:
    """Copia de la foto tal como se ve: ajustes de imagen, giro y, si se pide, solo la zona ampliada
    (crop = fracciones u0, v0, u1, v1 de la imagen ya girada). El original no se toca."""
    vf = list(filters)
    rot = int(rotate or 0) % 360
    if rot == 90:
        vf.append("transpose=clock")
    elif rot == 180:
        vf += ["hflip", "vflip"]
    elif rot == 270:
        vf.append("transpose=cclock")
    if crop:
        u0, v0, u1, v1 = crop
        vf.append(f"crop=trunc(iw*{u1 - u0:.6f}/2)*2:trunc(ih*{v1 - v0:.6f}/2)*2:"
                  f"trunc(iw*{u0:.6f}):trunc(ih*{v0:.6f})")
    q = ["-q:v", "1"] if out.suffix.lower() in (".jpg", ".jpeg") else []
    args = ["-i", src, "-map", vsel(src), "-frames:v", "1"]
    if vf:
        args += ["-vf", ",".join(vf)]
    if out.suffix.lower() in (".jpg", ".jpeg"):
        args += ["-pix_fmt", "yuvj444p"]
    args += q + ["-update", "1", str(out)]
    cmd = run_ffmpeg(args, None, progress, cancelled)
    return Result([str(out)], cmd)


def strip_metadata(src: str, out: Path, only_gps: bool = False) -> Result:
    """Copia de la foto sin metadatos (o solo sin la ubicación). La imagen no se recodifica:
    los píxeles son idénticos al original."""
    cmd = tools.find_exiftool()
    if not cmd:
        raise RuntimeError("Hace falta ExifTool para quitar metadatos sin recodificar la imagen")
    tags = ["-gps:all=", "-xmp:geotag=", "-xmp-exif:gps*=", "-xmp-iptcExt:LocationCreated*=",
            "-xmp-iptcExt:LocationShown*="] if only_gps else ["-all="]
    out = Path(out)
    # la copia se hace en un temporal propio y solo entonces ocupa el destino: si ExifTool falla, la copia que
    # hubiera antes sigue intacta (0.13.4: se borraba antes de empezar)
    authorized = file_ident(out)
    stage = _reserve_beside(out)
    try:
        stage.unlink()  # ExifTool no escribe sobre un archivo que ya existe
        tools.run(cmd + tags + ["-charset", "filename=utf8", "-o", str(stage), src], timeout=300)
        if not stage.is_file():
            raise RuntimeError("ExifTool no creó la copia")
        from .services import guard
        guard.check_dest(out)
        _publish(stage, out, authorized)
    finally:
        stage.unlink(missing_ok=True)
    return Result([str(out)], cmd + tags + ["-charset", "filename=utf8", "-o", str(out), src])


# --------------------------------------------------------------------------- 0.11: limpiar metadatos
# Opción común a todas las exportaciones y a todo lo que se hace en lote: la copia sale sin EXIF, GPS,
# XMP, IPTC, fechas, datos de la cámara ni comentarios. El original nunca se toca. Se conservan solo el
# perfil de color y la orientación de las fotos (no identifican a nadie y sin ellos la imagen se vería
# con otros colores o girada).
SANITIZE = False
AUDIO_EXTS = {".wav", ".flac", ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".wma", ".aiff", ".aif", ".ac3", ".mka"}
_SANITIZE_SKIP = {".csv", ".pdf", ".srt", ".ass", ".vtt", ".txt", ".json", ".html", ".sha256", ".md5"}


def _no_metadata_inside(path: Path) -> bool:
    """BMP y JPEG XL «pelado» no llevan metadatos, y ExifTool no los escribe: no hay nada que limpiar. Antes, con
    «Limpiar metadatos», convertir a esos formatos fallaba siempre (0.15.2)."""
    with open(path, "rb") as f:
        head = f.read(12)
    return head[:2] == b"BM" or head[:2] == b"\xff\x0a"


def _sanitize_image(path: Path) -> list[str]:
    if _no_metadata_inside(path):
        return ["(sin metadatos que quitar)", str(path)]
    cmd = tools.find_exiftool()
    if not cmd:
        raise RuntimeError("Hace falta ExifTool para limpiar los metadatos de las imágenes")
    full = cmd + ["-all=", "-tagsfromfile", "@", "-icc_profile", "-orientation", "-overwrite_original",
                  "-charset", "filename=utf8", str(path)]
    tools.run(full, timeout=300)
    return full


def _sanitize_dir(folder: Path, ext: str) -> list[str]:
    """Limpia de una vez todas las imágenes `ext` de una carpeta propia (mismas opciones que una a una)."""
    cmd = tools.find_exiftool()
    if not cmd:
        raise RuntimeError("Hace falta ExifTool para limpiar los metadatos de las imágenes")
    full = cmd + ["-all=", "-tagsfromfile", "@", "-icc_profile", "-orientation", "-overwrite_original",
                  "-ext", ext.lstrip("."), "-charset", "filename=utf8", str(folder)]
    tools.run(full, timeout=max(300, 2 * len(list(folder.iterdir()))))
    return full


# etiquetas técnicas que el contenedor escribe siempre (no identifican nada); cualquier otra que quede tras
# limpiar indica que la limpieza no funcionó
_AV_TECH_TAGS = {"language", "handler_name", "vendor_id", "major_brand", "minor_version", "compatible_brands",
                 "encoder", "duration", "_statistics_tags", "_statistics_writing_app", "_statistics_writing_date_utc",
                 "bps", "number_of_frames", "number_of_bytes"}


def av_identifying_tags(path) -> dict:
    """Etiquetas del contenedor y de las pistas que no son puramente técnicas (título, ubicación, fechas…)."""
    info = media.probe(str(path))
    out = {}
    for k, v in ((info.get("format") or {}).get("tags") or {}).items():
        if k.lower() not in _AV_TECH_TAGS:
            out[f"formato:{k}"] = v
    for n, st in enumerate(info.get("streams") or []):
        for k, v in (st.get("tags") or {}).items():
            if k.lower().split("-")[0] not in _AV_TECH_TAGS:
                out[f"pista{n}:{k}"] = v
    return out


def _cleanable(p: Path) -> bool:
    """Tipos cuyas copias se limpian con «Limpiar metadatos»."""
    ext = p.suffix.lower()
    if ext in _SANITIZE_SKIP:
        return False
    return ext in media.IMAGE_EXTS or ext == ".gif" or ext in media.VIDEO_EXTS or ext in AUDIO_EXTS


def _clean_in_place(tmp: Path) -> bool:
    """Limpia un temporal propio antes de publicarlo. True si es un tipo que se limpia."""
    ext = tmp.suffix.lower()
    if ext in _SANITIZE_SKIP:
        return False
    try:
        if ext in media.IMAGE_EXTS or ext == ".gif":
            _sanitize_image(tmp)
            return True
        if ext in media.VIDEO_EXTS or ext in AUDIO_EXTS:
            _sanitize_av(tmp)
            return True
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"Limpieza de metadatos: {str(e).splitlines()[0] if str(e) else e}. "
                           "No se ha guardado la copia.") from e
    return False


def _sanitize_av(path: Path) -> list[str]:
    """Copia sin metadatos en un temporal EXCLUSIVO de esta operación (creado aquí, en la misma carpeta) que
    sustituye a la salida solo si la comprobación posterior no encuentra etiquetas. Nunca borra un archivo que no
    haya creado (revisión 0.11.0, R02: el temporal tenía un nombre fijo y podía eliminar un archivo ajeno)."""
    import tempfile
    fd, name = tempfile.mkstemp(prefix=f".{path.stem}.limpio.", suffix=path.suffix, dir=str(path.parent))
    os.close(fd)
    tmp = Path(name)
    args = ["-i", str(path), "-map", "0", "-c", "copy", "-map_metadata", "-1", "-map_metadata:s", "-1",
            "-map_chapters", "-1", "-fflags", "+bitexact", "-flags:v", "+bitexact", "-flags:a", "+bitexact",
            "-ignore_unknown", str(tmp)]
    tok = _JOB.set(None)  # esta pasada de FFmpeg no se vuelve a limpiar a sí misma
    stok = _SOURCE_CHECK.set(None)
    try:
        full = run_ffmpeg(args, None, None)
        left = av_identifying_tags(tmp)
        if left:
            raise RuntimeError("La copia sigue teniendo metadatos tras limpiarla: " + ", ".join(sorted(left)[:5]))
        from .services import guard
        guard.check_dest(path)
        os.replace(tmp, path)
    finally:
        _SOURCE_CHECK.reset(stok)
        _JOB.reset(tok)
        tmp.unlink(missing_ok=True)  # solo el temporal propio
    return full


def sanitize_output(path: str) -> list[list[str]]:
    """Quita los metadatos de una copia ya creada (o de las imágenes y vídeos de una carpeta creada).
    Devuelve los comandos usados, para el registro de custodia."""
    p = Path(path)
    if p.is_dir():
        cmds = []
        for f in sorted(p.rglob("*")):
            if f.is_file():
                cmds += sanitize_output(str(f))
        return cmds
    ext = p.suffix.lower()
    if not p.is_file() or ext in _SANITIZE_SKIP:
        return []
    if ext in media.IMAGE_EXTS or ext == ".gif":
        return [_sanitize_image(p)]
    if ext in media.VIDEO_EXTS or ext in AUDIO_EXTS:
        return [_sanitize_av(p)]
    return []


def sanitize_result(res: "Result") -> "Result":
    """Aplica `sanitize_output` a todas las salidas de una operación y lo anota en el resultado."""
    cmds = []
    for o in res.outputs:
        cmds += sanitize_output(o)
    res.sanitized = True
    if cmds:
        extra = " && ".join(" ".join(c) for c in cmds[:3]) + (f" && … ({len(cmds) - 3} más)" if len(cmds) > 3 else "")
        res.command = (res.command if isinstance(res.command, str) else " ".join(res.command or [])) + " && " + extra
    note = "Metadatos eliminados de la copia (EXIF, GPS, XMP, IPTC, fechas, cámara y comentarios)."
    res.notes = (res.notes + "\n" if res.notes else "") + note
    return res
