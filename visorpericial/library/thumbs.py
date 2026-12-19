"""Miniaturas de la lista de archivos, bajo demanda y con memoria acotada.

Solo se piden las de las filas visibles (más un pequeño margen); se generan con prioridad baja en el
planificador y se guardan en una LRU con tope en bytes que forma parte del presupuesto del perfil de
rendimiento. Nunca se decodifica una carpeta entera."""
from __future__ import annotations

import os
import subprocess
from collections import OrderedDict

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QImage

from .. import media, tools

SIZE = 160  # lado mayor de la miniatura (px)


def make_thumb(path: str, size: int = SIZE, progress=None, cancelled=None) -> QImage | None:
    """Miniatura de una foto (Pillow, con orientación EXIF y lectura reducida) o de un vídeo (FFmpeg,
    un fotograma cerca del principio). Se ejecuta en un hilo de trabajo: devuelve QImage, nunca QPixmap."""
    if media.is_image(path):
        try:
            from PIL import ImageOps

            from ..operations import open_image
            im = open_image(path)
            try:
                im.draft("RGB", (size * 2, size * 2))  # JPEG: decodifica ya reducido (mucho más rápido)
            except Exception:
                pass
            im = ImageOps.exif_transpose(im)
            im.thumbnail((size, size))
            im = im.convert("RGB")
            data = im.tobytes("raw", "RGB")
            q = QImage(data, im.width, im.height, im.width * 3, QImage.Format_RGB888)
            return q.copy()
        except Exception:
            return None
    try:
        cmd = [tools.ffmpeg(), "-v", "error", "-nostdin", "-ss", "0.5", "-i", path, "-map", "0:V:0?", "-frames:v",
               "1", "-vf", f"scale='min({size},iw)':-2", "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "5", "pipe:1"]
        r = tools.run(cmd, timeout=20, check=False)
        if not r.stdout:
            cmd[cmd.index("-ss") + 1] = "0"
            r = tools.run(cmd, timeout=20, check=False)
        q = QImage.fromData(r.stdout, "JPG") if r.stdout else QImage()
        return None if q.isNull() else q
    except (subprocess.TimeoutExpired, tools.Cancelled, OSError, RuntimeError):
        return None


class ThumbCache(QObject):
    ready = Signal(int)  # id de la entrada con miniatura nueva

    def __init__(self, scheduler, budget: int = 16 * 1024 * 1024, parent=None):
        super().__init__(parent)
        self.sched = scheduler
        self.budget = budget
        self._img: OrderedDict[int, QImage] = OrderedDict()
        self._failed: set[int] = set()
        self._pm: dict[int, object] = {}
        self._pending: OrderedDict[int, object] = OrderedDict()
        self.max_pending = 48
        self.enabled = True

    def bytes(self) -> int:
        return sum(i.sizeInBytes() for i in self._img.values())

    def get(self, entry):
        """Miniatura lista para pintar (QPixmap, convertida una sola vez: con QImage, Qt la convertía en cada
        repintado al desplazar la lista; auditoría 0.11.1, R-05) o None mientras se calcula."""
        img = self._img.get(entry.id)
        if img is not None:
            self._img.move_to_end(entry.id)
            pm = self._pm.get(entry.id)
            if pm is None:
                from PySide6.QtGui import QPixmap
                pm = self._pm[entry.id] = QPixmap.fromImage(img)
            return pm
        if self.enabled and entry.id not in self._failed and entry.id not in self._pending and not entry.missing:
            self._request(entry)
        return None

    def _request(self, entry):
        from ..services import scheduler as S
        # la petición más reciente es la que el usuario está viendo: las viejas que aún no empezaron se anulan
        while len(self._pending) >= self.max_pending:
            old_id, t = self._pending.popitem(last=False)
            if not t.running:
                t.cancel()
        path, eid = entry.path, entry.id
        t = self.sched.submit(make_thumb, path, priority=S.OPPORTUNISTIC, tag=("thumb", eid), name="miniatura",
                              on_done=lambda img, eid=eid: self._done(eid, img),
                              on_fail=lambda _m, eid=eid: self._fail(eid))
        self._pending[eid] = t

    def _done(self, eid: int, img):
        self._pending.pop(eid, None)
        if img is None or img.isNull():
            self._failed.add(eid)
            return
        self._img[eid] = img
        self._pm.pop(eid, None)
        while self.bytes() > self.budget and len(self._img) > 1:
            old, _i = self._img.popitem(last=False)
            self._pm.pop(old, None)
        self.ready.emit(eid)

    def _fail(self, eid: int):
        self._pending.pop(eid, None)
        self._failed.add(eid)

    def cancel_all(self):
        for _eid, t in list(self._pending.items()):
            t.cancel()
        self._pending.clear()

    def clear(self):
        self.cancel_all()
        self._img.clear()
        self._pm.clear()
        self._failed.clear()

    def forget(self, eid: int):
        self._img.pop(eid, None)
        self._pm.pop(eid, None)
        self._failed.discard(eid)


def file_size(path: str) -> int | None:
    try:
        return os.path.getsize(path)
    except OSError:
        return None
