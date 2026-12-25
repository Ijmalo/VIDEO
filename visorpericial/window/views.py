"""Reproductores: uno por pestaña, con un tope; copias preparadas para ver y carga del archivo en mpv. Parte de la
ventana principal (ver mainwindow.py)."""
from __future__ import annotations

import os
import time
from pathlib import Path

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QMessageBox

from .. import operations as ops
from ..player import MpvWidget
from ..ui.feedback import toast


class ViewsMixin:
    # ================================================================== reproductores (uno por pestaña)
    MAX_PLAYERS = 8

    def _max_players(self) -> int:
        """Tope de reproductores según el perfil de rendimiento (auditoría de rendimiento 0.11.0: 8 reproductores
        con 200 MiB de caché hacia atrás cada uno suman hasta 1,6 GiB de límites)."""
        from ..services import perf
        return max(1, min(self.MAX_PLAYERS, perf.resolve(getattr(self, "perf_key", "auto")).players))

    def _set_back_cache(self, v, active: bool):
        """La pestaña visible conserva 200 MiB de caché hacia atrás (retroceder sin releer); las demás, poca."""
        from ..services import perf
        try:
            v.player["demuxer-max-back-bytes"] = (200 * perf.MiB if active else
                                                   perf.resolve(getattr(self, "perf_key", "auto")).back_cache_inactive)
        except Exception:
            pass

    def _new_view(self) -> MpvWidget:
        """Crea un reproductor. Sus señales solo cuentan mientras es el visible."""
        v = MpvWidget(self, hwdec="auto-safe" if self.settings.value("hwdec", True, bool) else "no")
        v.loaded_path = None  # lo último que se le mandó cargar (para saber si al volver ya está listo)
        v.last_used = time.monotonic()
        v.setContextMenuPolicy(Qt.CustomContextMenu)

        def only_visible(slot):
            return lambda *a: slot(*a) if self.view is v else None
        v.customContextMenuRequested.connect(only_visible(self._view_menu))
        v.fileDropped.connect(only_visible(self._drop_one))
        v.swipeStep.connect(only_visible(self._swipe_step))
        v.zoomChanged.connect(only_visible(self._zoom_changed))
        v.seekSettled.connect(only_visible(self._seek_settled), Qt.QueuedConnection)
        v.pauseChanged.connect(only_visible(self._tick), Qt.QueuedConnection)  # el refresco en pausa es lento
        v.magnifierChanged.connect(only_visible(lambda on: self._mag_changed(on)))
        self._views.append(v)
        return v

    def _use_view(self, v: MpvWidget):
        """Pasa a mostrar el reproductor `v` (el de la pestaña elegida). El anterior se pausa y conserva su
        archivo, posición y zoom; los ajustes globales (volumen, silencio, velocidad) pasan al nuevo."""
        if v is self.view:
            return
        old = self.view
        try:
            old.player.pause = True
            if getattr(self, "compare_file", None):
                old.player["lavfi-complex"] = ""  # la comparación es de la pestaña que se deja
                # sin la composición, ese reproductor se queda sin imagen: al volver se carga de nuevo el
                # archivo en su punto (0.13.4: la pestaña quedaba en negro)
                old.loaded_path = None
        except Exception:
            pass
        old.set_magnifier(False)
        if self.view_stack.indexOf(v) < 0:
            self.view_stack.addWidget(v)
        self.view = v
        self.p = v.player
        v.last_used = time.monotonic()
        self._set_back_cache(old, False)
        self._set_back_cache(v, True)
        self.view_stack.setCurrentWidget(v)
        self.hud.setParent(v)
        self.hud.move(12, 12)
        try:
            self.p.volume = self.vol.value()
            self.p.mute = self.mute_btn.isChecked()
            self.p.speed = self.speed.currentData() or 1.0
        except Exception:
            pass
        if self.mag_btn.isChecked():
            v.set_magnifier(True)

    def _drop_view(self, v: MpvWidget | None):
        """Libera un reproductor (pestaña cerrada o expulsado por el límite de memoria)."""
        if v is None or v is self.view or v not in self._views:
            return
        self._views.remove(v)
        for d in self.docs:
            if d.get("view") is v:
                d["view"] = None
        self.view_stack.removeWidget(v)
        v.shutdown()
        v.deleteLater()

    def _view_for_doc(self, i: int) -> MpvWidget:
        """Reproductor de la pestaña `i`: el suyo si lo tiene; si no, uno nuevo (o el visible si la pestaña
        actual se queda sin él). Respeta MAX_PLAYERS liberando el menos usado."""
        d = self.docs[i]
        v = d.get("view")
        if v is not None and v in self._views:
            return v
        used = {id(x.get("view")) for x in self.docs if x.get("view") is not None}
        free = [x for x in self._views if id(x) not in used]
        if free:
            v = free[0]
        else:
            if len(self._views) >= self._max_players():
                victims = sorted((x for x in self._views if x is not self.view), key=lambda x: x.last_used)
                if victims:
                    self._drop_view(victims[0])
            v = self._new_view()
            self.view_stack.addWidget(v)
        v.loaded_path = None
        d["view"] = v
        return v

    def _loadfile(self, path: str, **kw):
        """loadfile en el reproductor visible, anotando qué tiene cargado."""
        self.view.loaded_path = path
        self.view.set_blank(False)
        if getattr(self, "diag", None) is not None:
            self.diag.on_load(path, self.view)
        try:  # «start» va en los tiempos del índice (ver _time_base)
            if self._bases.get(path):
                kw["start"] = f"{max(0.0, float(kw['start']) + self._bases[path]):.6f}"
        except (KeyError, ValueError):  # sin inicio, o en porcentaje
            pass
        try:  # la primera vez aún no se sabe: se corrige en cuanto se sepa (ver _tick)
            self._start_fix = (path, float(kw["start"])) if path not in self._bases else None
        except (KeyError, ValueError):
            self._start_fix = None
        self.p.loadfile(path, **kw)

    # ================================================================== carga en el visor y copias para ver
    def _view_limits(self) -> tuple[int, int]:
        """Tamaño máximo de la vista de fotos. Sin tarjeta gráfica (máquina virtual, escritorio remoto)
        las fotos enormes se reducen más para que la ventana siga fluida."""
        if getattr(self.view, "software_gl", False):
            return 8192, 40_000_000
        return ops.VIEW_MAX_SIDE, ops.VIEW_MAX_PIXELS

    def _view_ready(self, src: str, res):
        view_path, full = res
        if self.state.path != src:
            if view_path != src:
                Path(view_path).unlink(missing_ok=True)
            return
        self.state.view_path = view_path
        self.state.view_full = full
        if view_path != src:
            self._trim_view_copies(view_path)
        self._loadfile(view_path)
        QTimer.singleShot(200, self._photo_bar_update)
        if full:
            toast(self, f"Foto de {full[0] * full[1] / 1e6:.0f} MP: vista reducida para ir fluido",
                  "Exportaciones, ficha técnica y huella usan siempre el original.", level="accent")
        note = ops.view_note(src)
        if note:
            toast(self, "Sobre lo que se ve", note, level="warn")

    VIEW_COPIES_MAX = 1_500_000_000  # bytes de copias para el visor que se guardan en la sesión

    def _trim_view_copies(self, newest: str):
        """Borra las copias para el visor más antiguas si entre todas ocupan demasiado (pasando muchas fotos giradas
        o HEIC). Nunca las de las pestañas abiertas; si se vuelve a una foto, su copia se prepara otra vez."""
        copies = self._view_copies = [p for p in getattr(self, "_view_copies", []) if p != newest] + [newest]
        used = {newest} | {(d.get("state") or {}).get("view_path") for d in self.docs}

        def size(p):
            try:
                return os.path.getsize(p)
            except OSError:
                return 0
        total = sum(size(p) for p in copies)
        for p in list(copies):
            if total <= self.VIEW_COPIES_MAX:
                break
            if p in used:
                continue
            total -= size(p)
            try:
                os.unlink(p)
            except OSError:  # en uso (Windows): se intenta la próxima vez
                continue
            copies.remove(p)

    def _view_failed(self, src: str, msg: str):
        if self.state.path == src:
            QMessageBox.warning(self, "Abrir", f"No se pudo decodificar la imagen: {msg}")
