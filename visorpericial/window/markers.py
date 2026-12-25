"""Marcadores temporales, su panel y la cronología del caso. Parte de la ventana principal (ver mainwindow.py)."""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QMessageBox

from .. import media
from ..media import human_time
from ..ui.feedback import toast


class MarkersMixin:
    # ================================================================== marcadores
    def show_markers(self):
        """Muestra el panel izquierdo en la pestaña «Marcadores» (solo en modo Pericial)."""
        if self.ui_mode != "pericial":
            self.set_ui_mode("pericial")
        self.set_files_visible(True)
        self.left_tabs.setCurrentWidget(self.markers_panel)

    def _build_markers_panel(self):
        """Marcadores (F5): el almacén y el estado del caso. Su lista va en la pestaña «Marcadores» del
        panel izquierdo (ver _build_files_panel)."""
        from ..library.markers import MarkerStore
        self.marker_store = MarkerStore(self.case.root)
        self._mk_prev = self._markers_snapshot()
        self.markers_panel.set_store(self.marker_store)
        self._marker_back: list[tuple[str, float]] = []
        from ..library.case_state import CaseState
        self.case_state = CaseState(self.case.root)
        self.files.model.classify_hook = lambda e: self.case_state.apply(e)
        self.files.model.classified.connect(self._store_classification)
        self._case_state_problems()
        self.timeline.thumb_fn = self._timeline_thumb
        self._reload_measures()
        self._reload_work()
        self._build_histogram_dock()
        self._remember_case(str(self.case.root))
        self._session_timer = QTimer(self)
        self._session_timer.setInterval(60_000)
        self._session_timer.timeout.connect(self.keep_work)
        self._session_timer.timeout.connect(self.save_session)
        self._session_timer.start()

    def _timeline_thumb(self, t: float):
        s = self.strips.get(self.state.path) if self.state.path else None
        if s is None:
            return None, ""
        img = s.image_near(t)
        return img, "Vista previa aproximada (tira de miniaturas), no el fotograma exacto"

    def _reload_markers(self):
        from ..library.markers import MarkerStore
        if not hasattr(self, "markers_panel"):
            return
        self.marker_store = MarkerStore(self.case.root)
        self._mk_prev = self._markers_snapshot()
        self.markers_panel.set_store(self.marker_store)
        from ..library.case_state import CaseState
        self.case_state = CaseState(self.case.root)
        for e in self.files.model.entries:  # la clasificación es de cada caso (apply parte de cero, nota incluida)
            self.case_state.apply(e)
            self.files.model.touch(e)
        self._case_state_problems()
        self._reload_measures()
        self._reload_work()
        self._markers_changed()

    def _store_classification(self, e):
        if not self.case_state.store(e) and self.case_state.last_error:
            toast(self, "Clasificación", self.case_state.last_error, level="warn", timeout_ms=0)

    def _markers_changed(self):
        if not hasattr(self, "marker_store"):
            return
        self._markers_undo_note()
        ms = self.marker_store.for_path(self.state.path) if self.state.path and not self.state.is_image else []
        self.timeline.set_user_markers([(m.t, "#FF3B30" if m.mismatch else m.colour,
                                         ("⚠ " + m.name + " (identidad incompatible)") if m.mismatch else m.name)
                                        for m in ms])
        paths = {}
        for m in self.marker_store.items:
            k = os.path.abspath(m.path)
            paths[k] = paths.get(k, 0) + 1
        model = self.files.model
        for e in model.entries:
            n = paths.get(os.path.abspath(e.path), 0)
            if (e.markers or 0) != n:
                e.markers = n
                model.touch(e)
        self.markers_panel.set_current_path(self.state.path)
        self._refresh_meas_list()

    def add_marker(self):
        """Marcador temporal en el instante actual (N). Se puede renombrar, clasificar y comentar en el panel."""
        from ..library.markers import TemporalMarker
        if not self.state.path or self.state.is_image:
            self.statusBar().showMessage("Los marcadores temporales se ponen en un vídeo", 3000)
            return
        idx = self.state.index
        i = self.current_frame()
        t = self._target_time()
        if t is None:
            return
        if 0 <= i < len(idx):
            t = idx.times[i]
        info = self.state.info or {}
        m = TemporalMarker(path=self.state.path, t=float(t), ordinal=i if 0 <= i < len(idx) else None,
                           pts=round(t + media.start_time(info), 6), sha256=self.sha_of(self.state.path),
                           sig=self.state.file_sig, exact_index=bool(getattr(idx, "exact", False)))
        self.marker_store.add(m)
        self.markers_panel.refresh()
        self._markers_changed()
        self.statusBar().showMessage(f"Marcador «{m.name}» en {human_time(m.t)}"
                                     + (" (provisional)" if m.provisional else ""), 4000)

    def go_marker(self, m):
        """Abre el archivo del marcador en su instante; «Volver» regresa al punto anterior."""
        if self.state.path:
            self._marker_back.append((self.state.path, self._target_time() or 0.0))
            self.markers_panel.back_btn.setEnabled(True)
        self._goto_file_time(m.path, m.t)

    def _goto_file_time(self, path: str, t: float):
        if not Path(path).is_file():
            QMessageBox.information(self, "Marcadores", f"El archivo ya no está disponible:\n{path}")
            return
        if self.state.path and os.path.abspath(self.state.path) == os.path.abspath(path):
            self._pause_for_step()
            self.seek_abs(t)
            return
        e = self.files.model.by_path(path)
        if e is not None:
            self.open_entry(e, start_t=t)
        else:
            self.open_file(path, new_tab=False, start_t=t)

    def marker_back(self):
        if not self._marker_back:
            return
        path, t = self._marker_back.pop()
        self.markers_panel.back_btn.setEnabled(bool(self._marker_back))
        self._goto_file_time(path, t)

    def marker_step(self, d: int):
        if not self.state.path or self.state.is_image:
            return
        t = self._target_time() or 0.0
        ms = self.marker_store.for_path(self.state.path)
        cand = [m for m in ms if (m.t > t + 1e-4 if d > 0 else m.t < t - 1e-4)]
        if not cand:
            self.statusBar().showMessage("No hay más marcadores en esa dirección", 2500)
            return
        m = cand[0] if d > 0 else cand[-1]
        self._pause_for_step()
        self.seek_abs(m.t)
        self.statusBar().showMessage(f"Marcador «{m.name}» · {human_time(m.t)}", 3000)

    def _apply_timeline_scale(self):
        on = getattr(self, "ord_act", None) is not None and self.ord_act.isChecked()
        idx = self.state.index
        self.timeline.set_ordinal_scale(list(idx.times) if on and self.state.path and not self.state.is_image
                                        and len(idx) > 1 else None)

    def _verify_markers(self):
        self._apply_timeline_scale()
        if not hasattr(self, "marker_store") or not self.state.path or self.state.is_image:
            return
        idx = self.state.index
        self.marker_store.verify(self.state.path, self.sha_of(self.state.path), self.state.file_sig,
                                 bool(getattr(idx, "exact", False)), list(idx.times) if len(idx) else None)
        self.markers_panel.refresh()
        self._markers_changed()

    # ================================================================== cronología
    def show_chronology(self):
        from ..dialogs.f5_dialogs import ChronologyDialog
        if not self.state.path or self.state.is_image:
            QMessageBox.information(self, "Cronología", "Abra el vídeo cuya cronología quiere ver.")
            return
        if not self.marker_store.for_path(self.state.path):
            QMessageBox.information(self, "Cronología", "Este archivo no tiene marcadores. Añádalos con N.")
            return
        ChronologyDialog(self, self.marker_store, self.state.path).exec()
