"""Registro de errores (Ayuda > Registro de errores) (0.16.3).

El programa empaquetado no tiene consola: si algo fallaba por dentro, el detalle se perdía y solo quedaba la primera
línea del aviso. Aquí se anotan los errores que nadie ha previsto, los de los trabajos (exportaciones, análisis…) y los
cierres de golpe, con la versión y el sistema, en `<configuración>/errores/errores.log`.

No sale del equipo si el usuario no lo envía, y no lleva las rutas de sus archivos: se cambian por «…» y la extensión."""
from __future__ import annotations

import os
import platform
import re
import sys
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

LIMIT = 512 * 1024  # al pasar de aquí se empieza otro y se conserva solo el anterior
_LOCK = threading.Lock()
_LAST: dict[str, tuple[float, int]] = {}  # firma del error -> (cuándo se anotó, repeticiones sin anotar)
_MARK: Path | None = None
_LISTENER = None

_PATHS = (
    # entre comillas: hasta la comilla (la ruta puede llevar espacios)
    re.compile(r"(?P<q>['\"«])(?:[A-Za-z]:[\\/]|\\\\|/|~/)[^'\"»\r\n]*?(?P<ext>\.\w{1,5})?(?P<e>['\"»])"),
    # sin comillas: hasta la última extensión de la línea o, si no la hay, hasta un espacio
    re.compile(r"(?<![\w/\\.])(?:[A-Za-z]:[\\/]|\\\\|/(?=[^\s/]+/)|~/)(?:[^\r\n'\"»:|<>]*(?P<ext>\.\w{1,5})\b|\S+)"))

_MEDIA = (r"\.(?:mp4|m4v|mov|mkv|avi|ts|mts|m2ts|mpe?g|vob|wmv|asf|flv|webm|3gp|mxf|dav|h26[45]|26[45]|g64x?|gif|jpe?g|png|tiff?|bmp|"
          r"webp|hei[cf]|avif|jxl|jxr|dng|gpr|cr[23]|nef|arw|raw|dcm|wav|mp3|m4a|aac|flac|pdf|csv|gpx|srt|json|txt|zip)\b")
_NAMES = (re.compile(r"\([^()\r\n]*?(?P<ext>" + _MEDIA + r")\)", re.I),
          re.compile(r"[^\s'\"«»:|<>()\\/…]+(?P<ext>" + _MEDIA + ")", re.I))
_TAGS = re.compile(r"^\s+[\w.\-]+\s*: (?!.*(?:Video|Audio|Subtitle|Data): ).*$\n?", re.M)


def folder() -> Path:
    from ..paths import config_dir
    return config_dir() / "errores"


def log_path() -> Path:
    return folder() / "errores.log"


def hide_paths(text: str) -> str:
    """Quita del texto las rutas y los nombres de archivo (llevan nombres de personas y de casos) y deja la extensión.
    También las etiquetas del vídeo que FFmpeg escribe entre sus mensajes: pueden llevar el lugar de la grabación."""
    if "Metadata:" in text or "Input #" in text or "Output #" in text:
        text = _TAGS.sub("", text)
    text = _PATHS[0].sub(lambda m: f"{m['q']}…{m['ext'] or ''}{m['e']}", text)
    text = _PATHS[1].sub(lambda m: f"…{m['ext'] or ''}", text)
    text = _NAMES[0].sub(lambda m: f"(…{m['ext']})", text)
    return _NAMES[1].sub(lambda m: f"…{m['ext']}", text)


def _trace(exc: BaseException) -> str:
    """El camino hasta el error: nuestros módulos con su línea, sin la carpeta en que está instalado el programa."""
    out, seen = [], set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        steps = [f"  {Path(f.filename).name}:{f.lineno} {f.name}" for f in traceback.extract_tb(exc.__traceback__)[-25:]]
        out.append("\n".join([*steps, f"  {type(exc).__name__}: {hide_paths(str(exc)).strip()}"[:4000]]))
        exc = exc.__cause__ or (None if exc.__suppress_context__ else exc.__context__)
    return "\n  (causado por)\n".join(out)


def system() -> str:
    from .. import APP_VERSION
    return f"Visor Pericial {APP_VERSION} · {platform.system()} {platform.release()} {platform.machine()}"


def note(kind: str, exc: BaseException | None = None, text: str = "") -> bool:
    """Anota un error. Nunca falla: si no se puede escribir, se sigue. Los repetidos en el mismo minuto se cuentan pero
    no se escriben (un fallo al dibujar puede repetirse cien veces por segundo)."""
    try:
        body = "\n".join(x for x in (hide_paths(text).strip() and "  " + hide_paths(text).strip().replace("\n", "\n  "),
                                     _trace(exc) if exc is not None else "") if x)
        with _LOCK:
            now, key = time.monotonic(), kind + body
            when, times = _LAST.get(key, (-1e9, 0))
            if now - when < 60:
                _LAST[key] = (when, times + 1)
                return False
            if len(_LAST) > 200:
                _LAST.clear()
            _LAST[key] = (now, 0)
            again = f" (se ha repetido {times} veces más)" if times else ""
            f = log_path()
            f.parent.mkdir(parents=True, exist_ok=True)
            if f.exists() and f.stat().st_size > LIMIT:
                os.replace(f, f.with_name("errores_anterior.log"))
            with open(f, "a", encoding="utf-8") as h:
                h.write(f"[{datetime.now():%d-%m-%Y %H:%M:%S}] {kind}{again}\n  {system()}\n{body}\n\n")
        return True
    except Exception:  # noqa: BLE001 - anotar un error no puede provocar otro
        return False


def read() -> str:
    """Todo lo anotado, del más antiguo al más reciente."""
    out = []
    for f in (log_path().with_name("errores_anterior.log"), log_path()):
        try:
            out.append(f.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            pass
    return "".join(out)


def clear() -> None:
    for f in (log_path().with_name("errores_anterior.log"), log_path()):
        try:
            f.unlink(missing_ok=True)
        except OSError:
            pass
    _LAST.clear()


def listen(fn) -> None:
    """`fn()` se llama en el hilo de la ventana cuando ocurre un error inesperado (para avisar)."""
    global _LISTENER
    _LISTENER = fn


def _unexpected(kind: str, exc: BaseException | None):
    if exc is None or isinstance(exc, (KeyboardInterrupt, SystemExit)):
        return
    if note(kind, exc) and _LISTENER is not None:
        try:
            _LISTENER()
        except Exception:  # noqa: BLE001
            pass


def install() -> None:
    """Anota lo que antes solo iba a una consola que no existe, y si la vez anterior se cerró de golpe."""
    before, before_th = sys.excepthook, threading.excepthook

    def hook(tp, exc, tb):
        _unexpected("Error inesperado", exc)
        before(tp, exc, tb)

    def hook_th(args):
        _unexpected("Error inesperado en segundo plano", args.exc_value)
        before_th(args)
    sys.excepthook, threading.excepthook = hook, hook_th
    _open_mark()


def _alive(pid: int) -> bool:
    """¿Sigue en marcha ese proceso? Si no se puede saber, se supone que sí (no se acusa de nada)."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.restype = wintypes.HANDLE
        k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ctypes.get_last_error() != 87  # 87: no existe
        try:
            code = wintypes.DWORD()
            return not k.GetExitCodeProcess(h, ctypes.byref(code)) or code.value == 259  # 259: en marcha
        finally:
            k.CloseHandle(h)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except OSError:
        return True


def _open_mark() -> None:
    """Deja una señal mientras el programa está abierto. Si al abrir hay una de un programa que ya no está en marcha, se
    cerró de golpe (un fallo del controlador gráfico, un corte de luz…): es la única pista que queda de esos cierres."""
    global _MARK
    try:
        d = folder()
        d.mkdir(parents=True, exist_ok=True)
        for f in d.glob("abierto_*.txt"):
            pid = f.stem.split("_")[-1]
            if pid.isdigit() and int(pid) != os.getpid() and not _alive(int(pid)):
                since, _, doing = f.read_text(encoding="utf-8", errors="replace").partition("\n")
                f.unlink(missing_ok=True)
                note("El programa se cerró de golpe la vez anterior", text=f"Abierto el {since}." + (
                    f"\nLo último que se hizo: {doing.strip()}" if doing.strip() else ""))
        _MARK = d / f"abierto_{os.getpid()}.txt"
        _MARK.write_text(f"{datetime.now():%d-%m-%Y %H:%M:%S}\n", encoding="utf-8")
    except Exception:  # noqa: BLE001
        _MARK = None


def doing(what: str) -> None:
    """Lo que se está haciendo, por si el programa se cierra de golpe."""
    if _MARK is None:
        return
    try:
        first = _MARK.read_text(encoding="utf-8").partition("\n")[0]
        _MARK.write_text(f"{first}\n{hide_paths(what)} ({datetime.now():%H:%M:%S})", encoding="utf-8")
    except OSError:
        pass


def closed() -> None:
    """Cierre normal."""
    global _MARK
    if _MARK is not None:
        try:
            _MARK.unlink(missing_ok=True)
        except OSError:
            pass
        _MARK = None
