"""Diagnóstico de rendimiento opcional (Ayuda > Diagnóstico de rendimiento). Auditoría de rendimiento 0.11.0:
medir en el equipo real antes de optimizar el motor de vídeo.

Sin rutas, nombres ni imágenes: solo la extensión del archivo, tiempos y contadores. Una línea JSON por medida en
`<configuración>/diagnostico/sesion_<fecha>.jsonl`:
- `primera_imagen`: ms desde que se pide abrir el archivo hasta la primera imagen pintada con el vídeo ya cargado
  (aproximado: lo que tarda en verse, no lo que tarda mpv en decodificar);
- `reproduccion` (cada 2 s mientras se reproduce, sin contar pausas ni pasos sueltos): fotogramas descartados por
  la salida y por el decodificador en ese intervalo, desfase A/V, decodificador usado, fps estimados y memoria."""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QTimer


def rss_mib() -> float | None:
    """Memoria residente del proceso (MiB), sin dependencias externas."""
    try:
        if sys.platform.startswith("linux"):
            with open("/proc/self/statm") as f:
                return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 2 ** 20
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
            ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.windll.kernel32.GetCurrentProcess(), ctypes.byref(c),
                                                     c.cb)
            return c.WorkingSetSize / 2 ** 20
        import resource  # macOS: máximo alcanzado (bytes)
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2 ** 20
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
        self._last = None  # contadores de la medida anterior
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
        self._t0 = time.perf_counter()
        self._ext = Path(path).suffix.lower()
        self._last = None
        if id(view) not in self._hooked and hasattr(view, "frameSwapped"):
            self._hooked.add(id(view))
            view.frameSwapped.connect(lambda v=view: self._swapped(v))

    def _swapped(self, view):
        if self._t0 is None or view is not getattr(self.win, "view", None):
            return
        p = view.player
        try:
            ready = p.time_pos is not None or p["width"] is not None
        except Exception:
            ready = False
        if ready:
            self._write({"evento": "primera_imagen", "ms": round((time.perf_counter() - self._t0) * 1000, 1),
                         "ext": self._ext})
            self._t0 = None

    def _tick(self):
        p = getattr(self.win, "p", None)
        if p is None:
            return
        try:
            playing = not p.pause and not p.idle_active
        except Exception:
            playing = False
        if not playing:
            self._last = None  # pausas y pasos sueltos no cuentan
            return

        def prop(name):
            try:
                return p[name]
            except Exception:
                return None
        drops, dec = prop("frame-drop-count") or 0, prop("decoder-frame-drop-count") or 0
        if self._last is not None:
            self._write({"evento": "reproduccion", "ext": self._ext,
                         "descartes_salida": drops - self._last[0], "descartes_decodificador": dec - self._last[1],
                         "desfase_av_s": prop("avsync"), "decodificador": prop("hwdec-current") or "software",
                         "fps_estimados": prop("estimated-vf-fps"), "velocidad": prop("speed"),
                         "memoria_mib": round(rss_mib() or 0, 1) or None,
                         "reproductores": len(getattr(self.win, "_views", []) or [])})
        self._last = (drops, dec)
