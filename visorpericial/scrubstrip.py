"""Tira de miniaturas para arrastrar por la línea de tiempo sin saltos.

Mientras se arrastra, la imagen que se ve es la miniatura más cercana (instantánea); al soltar o al
quedarse quieto el ratón, mpv coloca el fotograma exacto. Las miniaturas se generan en segundo plano,
con prioridad baja y decodificación por hardware cuando la hay. La memoria está limitada: cada tira
tiene como máximo MAX_FRAMES miniaturas pequeñas y solo se guardan las de las últimas pestañas usadas."""
from __future__ import annotations

import bisect
import shutil
import subprocess
import sys
import threading
from collections import OrderedDict

from . import tools
from .operations import vsel as _vsel

MAX_FRAMES = 3000          # ~30-60 MB como mucho por tira
HEIGHT = 288               # alto de las miniaturas (px)
DENSE_LIMIT = 30000        # por encima de estos fotogramas se usan solo fotogramas clave (rápido)
KEEP = 4                   # tiras guardadas a la vez (pestañas recientes)

_BELOW_NORMAL = 0x00004000  # BELOW_NORMAL_PRIORITY_CLASS (Windows)


class Strip:
    def __init__(self, path: str, duration: float, fps: float):
        self.path = path
        self.duration = max(0.0, duration or 0.0)
        native = fps if fps and fps > 0 else 25.0
        frames = self.duration * native
        self.keyframes_only = frames > DENSE_LIMIT
        rate = min(native, MAX_FRAMES / self.duration) if self.duration > 0 else native
        if self.keyframes_only:
            rate = min(rate, 2.0)
        self.rate = max(rate, 0.05)
        self.times: list[float] = []
        self.jpegs: list[bytes] = []
        self.done = False
        self.failed = False
        self.lock = threading.Lock()
        self._images: OrderedDict[int, object] = OrderedDict()

    # ------------------------------------------------------------------ consulta
    max_bytes = 0  # tope de esta tira (lo fija la caché según el perfil de rendimiento); 0 = sin tope
    _jpeg_bytes = 0

    @property
    def bytes(self) -> int:
        """Coste en memoria: las miniaturas comprimidas y las ya decodificadas (≈ ancho × alto × 4)."""
        dec = sum(img.sizeInBytes() for img in self._images.values()) if self._images else 0
        return self._jpeg_bytes + dec

    def covered_until(self) -> float:
        with self.lock:
            return self.times[-1] if self.times else -1.0

    def max_gap(self) -> float:
        return 1.5 / self.rate + 0.05

    def index_near(self, t: float) -> int | None:
        with self.lock:
            n = len(self.times)
            if not n:
                return None
            i = bisect.bisect_right(self.times, t) - 1
            i = max(0, min(i, n - 1))
            # el fotograma visible en t es el último que empieza antes de t
            if abs(self.times[i] - t) > self.max_gap() and not (self.done and i == n - 1):
                return None
            return i

    def image_near(self, t: float):
        """QImage de la miniatura que corresponde a t, o None si aún no está."""
        i = self.index_near(t)
        if i is None:
            return None
        img = self._images.get(i)
        if img is None:
            from PySide6.QtGui import QImage
            img = QImage.fromData(self.jpegs[i], "JPG")
            if img.isNull():
                return None
            self._images[i] = img
            while len(self._images) > 24:
                self._images.popitem(last=False)
        else:
            self._images.move_to_end(i)
        return img

    # ------------------------------------------------------------------ generación
    def command(self, start: float) -> list[str]:
        cmd = [tools.ffmpeg(), "-hide_banner", "-loglevel", "error", "-nostdin", "-hwaccel", "auto"]
        if self.keyframes_only:
            cmd += ["-skip_frame", "nokey"]
        if start > 0:
            cmd += ["-ss", f"{start:.3f}"]
        cmd += ["-i", self.path, "-map", _vsel(self.path), "-an", "-sn", "-dn",
                "-vf", f"fps={self.rate:.6f}{':start_time=0' if start > 0 else ''},scale=-2:'min({HEIGHT},ih)'",
                "-c:v", "mjpeg", "-q:v", "6", "-threads", "2", "-f", "image2pipe", "pipe:1"]
        return cmd

    def build(self, progress=None, cancelled=None):
        """Genera (o continúa) la tira. Se ejecuta en un hilo aparte."""
        start = self.covered_until() + 1.0 / self.rate if self.times else 0.0
        if self.duration and start >= self.duration:
            self.done = True
            return self
        kw = {"stdout": subprocess.PIPE, "stderr": subprocess.DEVNULL}
        if sys.platform == "win32":
            proc = subprocess.Popen(self.command(start), stdin=subprocess.DEVNULL,
                                    creationflags=tools.NO_WINDOW | _BELOW_NORMAL, **kw)
        else:
            # prioridad baja con «nice» delante (no preexec_fn, que no es seguro con varios hilos)
            nice = shutil.which("nice")
            pre = [nice, "-n", "10"] if nice else []
            proc = subprocess.Popen(pre + self.command(start), stdin=subprocess.DEVNULL, **kw)
        tools._track(proc)  # se detiene al cancelar el trabajo (cambio de archivo)
        buf = b""
        n = 0
        try:
            while True:
                if cancelled and cancelled():
                    return self
                chunk = proc.stdout.read(65536)
                if not chunk:
                    break
                buf += chunk
                while True:
                    a = buf.find(b"\xff\xd8")
                    if a < 0:
                        buf = b""
                        break
                    b = buf.find(b"\xff\xd9", a + 2)
                    if b < 0:
                        buf = buf[a:]
                        break
                    jpg = buf[a:b + 2]
                    buf = buf[b + 2:]
                    t = start + n / self.rate
                    n += 1
                    with self.lock:
                        self.times.append(t)
                        self.jpegs.append(jpg)
                        self._jpeg_bytes += len(jpg)
                    if self.max_bytes and self._jpeg_bytes > self.max_bytes:
                        # tope de memoria del perfil: la tira se queda hasta aquí (después, mpv busca
                        # el fotograma al soltar, como siempre)
                        self.done = True
                        return self
                    if progress and self.duration and n % 25 == 0:
                        progress(min(1.0, t / self.duration))
            proc.wait()
            if proc.returncode not in (0, None) and not self.times:
                self.failed = True
            self.done = True
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        return self


class StripCache:
    """Tiras de las últimas pestañas usadas, con un tope conjunto en bytes (LRU por coste): al pasar del
    tope se quitan las usadas hace más tiempo, nunca la del archivo visible."""

    def __init__(self, keep: int = KEEP, budget: int = 96 * 1024 * 1024):
        self.keep = keep
        self.budget = budget
        self._d: OrderedDict[str, Strip] = OrderedDict()

    def get(self, path: str) -> Strip | None:
        s = self._d.get(path)
        if s is not None:
            self._d.move_to_end(path)
        return s

    def put(self, strip: Strip):
        strip.max_bytes = int(self.budget * 0.8)
        self._d[strip.path] = strip
        self._d.move_to_end(strip.path)
        self.trim(keep=strip.path)

    def trim(self, keep: str | None = None):
        while len(self._d) > max(1, self.keep):
            oldest = next(iter(self._d))
            if oldest == keep:  # nunca la que se acaba de guardar (F-14)
                self._d.move_to_end(oldest)
                if next(iter(self._d)) == keep:
                    break
                continue
            self._d.pop(oldest)
        for path in list(self._d):
            if self.total_bytes() <= self.budget:
                break
            if path != keep:
                self._d.pop(path, None)
        s = self._d.get(keep) if keep else None
        if s is not None:
            s.max_bytes = int(self.budget * 0.8)

    def clear(self, keep: str | None = None):
        for path in list(self._d):
            if path != keep:
                self._d.pop(path, None)

    def drop(self, path: str):
        self._d.pop(path, None)

    def total_bytes(self) -> int:
        return sum(s.bytes for s in self._d.values())
