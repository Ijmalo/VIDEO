"""Diagnóstico de rendimiento opcional (Ayuda > Diagnóstico de rendimiento). Auditoría de rendimiento 0.11.0:
medir en el equipo real antes de optimizar el motor de vídeo.

Sin rutas, nombres ni imágenes: solo la extensión del archivo, tiempos y contadores. Una línea JSON por medida en
`<configuración>/diagnostico/sesion_<fecha>.jsonl`:
- `primera_imagen`: ms desde que se pide abrir el archivo hasta la primera imagen pintada con el vídeo ya cargado
  (aproximado: lo que tarda en verse, no lo que tarda mpv en decodificar);
- `reproduccion` (cada 2 s mientras se reproduce, desde la primera imagen del archivo): fotogramas descartados
  por la salida y por el decodificador en ese intervalo, desfase A/V, decodificador usado, fps estimados y memoria
  (`memoria_mib`, la actual; en macOS, si no se puede leer, `memoria_pico_mib`, el máximo alcanzado)."""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QTimer


def _mac_resident() -> float | None:
    """macOS: memoria residente ACTUAL (task_info con MACH_TASK_BASIC_INFO), en bytes."""
    import ctypes

    class TimeValue(ctypes.Structure):
        _fields_ = [("seconds", ctypes.c_int), ("microseconds", ctypes.c_int)]

    class MTBI(ctypes.Structure):
        _pack_ = 4
        _fields_ = [("virtual_size", ctypes.c_uint64), ("resident_size", ctypes.c_uint64),
                    ("resident_size_max", ctypes.c_uint64), ("user_time", TimeValue), ("system_time", TimeValue),
                    ("policy", ctypes.c_int), ("suspend_count", ctypes.c_int)]
    libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
    task = ctypes.c_uint.in_dll(libc, "mach_task_self_")
    info = MTBI()
    count = ctypes.c_uint(ctypes.sizeof(MTBI) // 4)
    if libc.task_info(task, 20, ctypes.byref(info), ctypes.byref(count)) != 0:  # 20 = MACH_TASK_BASIC_INFO
        return None
    return float(info.resident_size)


def memory_mib() -> tuple[float | None, str]:
    """Memoria del proceso en MiB y qué es: «actual» (residente ahora) o «pico» (máximo alcanzado, solo si en macOS
    no se puede leer la actual). Revisión de 8425432: en macOS se anotaba el máximo como si fuera la actual."""
    try:
        if sys.platform.startswith("linux"):
            with open("/proc/self/statm") as f:
                return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 2 ** 20, "actual"
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            class PMC(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
                    (n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                                                   "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage",
                                                   "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]
            c = PMC()
            c.cb = ctypes.sizeof(PMC)
            # con los tipos declarados: sin ellos el identificador del proceso llegaba cortado a 32 bits, la llamada
            # fallaba y en Windows la memoria salía siempre 0 (0.16.2)
            k, ps = ctypes.WinDLL("kernel32"), ctypes.WinDLL("psapi")
            k.GetCurrentProcess.restype = wintypes.HANDLE
            ps.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
            if not ps.GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(c), c.cb):
                return None, "actual"
            return c.WorkingSetSize / 2 ** 20, "actual"
        if sys.platform == "darwin":
            try:
                cur = _mac_resident()
            except Exception:
                cur = None
            if cur:
                return cur / 2 ** 20, "actual"
        import resource  # último recurso (macOS): máximo alcanzado, en bytes
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2 ** 20, "pico"
    except Exception:
        return None, "actual"


def rss_mib() -> float | None:
    return memory_mib()[0]


def _prop(p, name: str):
    """Propiedad de mpv (en python-mpv, `p[nombre]` lee la OPCIÓN, no la propiedad: daba siempre vacío)."""
    try:
        return getattr(p, name.replace("-", "_"))
    except Exception:
        return None


class Diag(QObject):
    def __init__(self, win, folder: Path):
        super().__init__(win)
        self.win = win
        self.folder = Path(folder)
        self.on = False
        self._file = None
        self._t0 = None
        self._ext = ""
        self._last = None  # contadores de la medida anterior (salida, decodificador, instante)
        self._load = None  # (ruta, reproductor) del último archivo abierto
        self.timer = QTimer(self)
        self.timer.setInterval(2000)
        self.timer.timeout.connect(self._tick)
        self._hooked: set[int] = set()

    def set_enabled(self, on: bool):
        self.on = bool(on)
        if self.on:
            self.folder.mkdir(parents=True, exist_ok=True)
            self._file = self.folder / f"sesion_{datetime.now():%Y%m%d_%H%M%S}.jsonl"
            self._write({"evento": "inicio", "sistema": sys.platform, "python": sys.version.split()[0]})
            self.timer.start()
        else:
            self.timer.stop()

    def _write(self, d: dict):
        if not self.on or self._file is None:
            return
        d = {"t": round(time.time(), 3), **d}
        try:
            with open(self._file, "a", encoding="utf-8") as f:
                f.write(json.dumps(d, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def on_load(self, path: str, view):
        if not self.on:
            return
        # la primera imagen se mide para ESTE archivo en ESTE reproductor (no la de un archivo anterior)
        self._t0 = time.perf_counter()
        self._load = (path, view)
        self._ext = Path(path).suffix.lower()
        self._last = None  # los contadores empiezan con la primera imagen del archivo
        if id(view) not in self._hooked and hasattr(view, "frameSwapped"):
            self._hooked.add(id(view))
            view.frameSwapped.connect(lambda v=view: self._swapped(v))

    def _swapped(self, view):
        if self._t0 is None or self._load is None:
            return
        path, lview = self._load
        if view is not lview or view is not getattr(self.win, "view", None):
            return
        p = view.player
        try:
            same = getattr(view, "loaded_path", path) == path and _prop(p, "path") == path
            ready = same and (p.time_pos is not None or _prop(p, "width") is not None)
        except Exception:
            ready = False
        if ready:
            self._write({"evento": "primera_imagen", "ms": round((time.perf_counter() - self._t0) * 1000, 1),
                         "ext": self._ext})
            self._t0 = None
            # los 2 primeros segundos también cuentan: la referencia es este instante
            self._last = self._counts(p) + (time.perf_counter(),)
            self.timer.start()

    @staticmethod
    def _counts(p) -> tuple:
        return (_prop(p, "frame-drop-count") or 0, _prop(p, "decoder-frame-drop-count") or 0)

    def _tick(self):
        p = getattr(self.win, "p", None)
        if p is None:
            return
        try:
            playing = not p.pause and not p.idle_active
        except Exception:
            playing = False
        now = time.perf_counter()
        drops, dec = self._counts(p)
        if playing and self._last is not None:
            def prop(name):
                return _prop(p, name)
            mem, kind = memory_mib()
            self._write({"evento": "reproduccion", "ext": self._ext, "intervalo_s": round(now - self._last[2], 2),
                         "descartes_salida": drops - self._last[0], "descartes_decodificador": dec - self._last[1],
                         "desfase_av_s": prop("avsync"), "decodificador": prop("hwdec-current") or "software",
                         "fps_estimados": prop("estimated-vf-fps"), "velocidad": prop("speed"),
                         ("memoria_mib" if kind == "actual" else "memoria_pico_mib"):
                             round(mem, 1) if mem else None,
                         "reproductores": len(getattr(self.win, "_views", []) or [])})
        # la referencia se toma también en pausa: al reanudar, el primer intervalo ya cuenta (en pausa no hay
        # descartes que sumar)
        self._last = (drops, dec, now)
