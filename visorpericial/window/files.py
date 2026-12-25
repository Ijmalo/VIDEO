"""La lista de archivos: abrir desde ella, pasar al siguiente y avanzar sola. Parte de la ventana principal (ver
mainwindow.py)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QDockWidget, QFileDialog, QInputDialog, QMessageBox, QTabWidget, QVBoxLayout, QWidget

from .. import privacy
from ..ui import theme
from ..ui.feedback import toast
from .common import MOD, VIDEO_FILTER


class FilesMixin:
    # ================================================================== panel de la lista
    def _build_files_panel(self):
        """Panel izquierdo ÚNICO con pestañas «Archivos» y «Marcadores». Un solo botón (y Ctrl+B) lo oculta
        entero; antes eran dos paneles sueltos y el botón solo ocultaba el de archivos. No se puede soltar
        ni mover: así no quedan distribuciones a medias guardadas de una versión a otra."""
        from ..library.markers_panel import MarkersPanel
        from ..library.panel import FilesPanel
        dock = QDockWidget("", self)
        dock.setObjectName("left_dock")
        dock.setTitleBarWidget(QWidget())
        dock.setFeatures(QDockWidget.NoDockWidgetFeatures)
        # se pide cada vez (theme.icon la guarda): así cambia con el tema
        self.files = FilesPanel(self.sched, self.settings, self, icon_fn=lambda e: theme.icon(
            "file-image" if e.kind == "foto" else "file-video", size=16))
        self.files.openRequested.connect(self.open_entry)
        self.markers_panel = MarkersPanel(self)
        self.markers_panel.addRequested.connect(self.add_marker)
        self.markers_panel.openRequested.connect(self.go_marker)
        self.markers_panel.backRequested.connect(self.marker_back)
        self.markers_panel.chronologyRequested.connect(self.show_chronology)
        self.markers_panel.changed.connect(self._markers_changed)
        self.left_tabs = QTabWidget()
        self.left_tabs.setDocumentMode(True)
        self.left_tabs.addTab(self.files, "Archivos")
        self.left_tabs.addTab(self.markers_panel, "Marcadores")
        panel = QWidget()
        panel.setObjectName("panel")
        panel.setAttribute(Qt.WA_StyledBackground, True)
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(0, 4, 0, 0)
        pl.addWidget(self.left_tabs)
        panel.setMinimumWidth(220)  # mínimo explícito: el contenido no obliga a ensanchar la ventana
        dock.setWidget(panel)
        dock.setMinimumWidth(220)
        self.files_dock = dock
        self.markers_dock = dock  # el mismo panel (pestaña «Marcadores»)
        self.addDockWidget(Qt.LeftDockWidgetArea, dock)
        dock.visibilityChanged.connect(lambda _on: self.files_btn.setChecked(dock.isVisible()))
        self.files_btn.clicked.connect(lambda on: self.set_files_visible(on))

    # ================================================================== lista de reproducción
    def open_playlist(self):
        """Varios archivos elegidos a mano: lista explícita en ese orden (panel «Archivos»)."""
        last = self.settings.value("last_dir", str(Path.home()))
        files, _ = QFileDialog.getOpenFileNames(self, "Lista de reproducción", last, VIDEO_FILTER)
        if files:
            self.settings.setValue("last_dir", str(Path(files[0]).parent))
            self._open_many(files)
            self.set_files_visible(True)
            self.statusBar().showMessage(f"Lista: 1 de {len(files)} · Av Pág o {MOD}+Mayús+→ siguiente", 6000)

    def playlist_step(self, d: int):
        self.file_step(d)

    # ================================================================== lista común y pestaña de exploración (F2)
    def open_entry(self, e, pin: bool = False, start_t=None):
        """Abre una entrada de la lista. Un clic: en la pestaña de exploración (se reutiliza); doble clic o
        «Fijar»: en una pestaña propia, que ya no se sustituye al pasar de archivo."""
        if e is None:
            return
        if not Path(e.path).is_file() and not self._missing_entry(e):
            return
        p = str(Path(e.path).resolve())
        for i, d in enumerate(self.docs):
            if d["path"] == p:
                if i != self._cur_doc:
                    self.doc_tabs.setCurrentIndex(i)
                if pin:
                    self._pin_tab(i)
                self.files.set_current(e.id)
                if start_t is not None:
                    QTimer.singleShot(250, lambda: (self.state.path == p) and (self._pause_for_step(),
                                                                                self.seek_abs(float(start_t))))
                return
        start = start_t if start_t is not None else self._nav_start_time(e)
        ex = next((i for i, d in enumerate(self.docs) if d.get("explore")), None)
        if ex is None:
            self._remember_pos()
            self.open_file(p, new_tab=True, start_t=start)
            self.docs[self._cur_doc]["explore"] = not pin
        elif ex == self._cur_doc:
            self.open_file(p, new_tab=False, start_t=start)
            self.docs[ex]["explore"] = not pin
        else:
            # la pestaña de exploración está detrás: se cambia su contenido sin cargar el anterior
            self._remember_pos()
            self._save_doc()
            gone = self.docs[ex]
            self.strips.drop(gone.get("path", ""))
            self.docs[ex] = {"path": p, "explore": not pin, "start_t": start, "view": gone.get("view")}
            self.doc_tabs.setTabText(ex, Path(p).name)
            self.doc_tabs.setTabToolTip(ex, privacy.shown(p))
            self.doc_tabs.setCurrentIndex(ex)
        self._set_tab_look(self._cur_doc)
        self.files.set_current(e.id)

    def _remember_pos(self):
        """Guarda la última posición del archivo que se deja (para «volver a la última posición»)."""
        if not getattr(self, "files", None) or not self.state.path or self.state.is_image:
            return
        e = self.files.model.by_path(self.state.path)
        if e is None:
            return
        try:
            e.last_pos = self._target_time()
            dur = self.p.duration
            if dur:
                e.meta["duration"] = float(dur)
        except Exception:
            pass
        self._last_left = (e.last_pos, e.meta.get("duration"))
        if getattr(self, "case_state", None) is not None:
            if not self.case_state.visit(e.path, e.last_pos, self.privacy_mode()) and self.case_state.last_error:
                self.statusBar().showMessage(self.case_state.last_error, 8000)

    def _nav_start_time(self, e):
        """Dónde empezar el archivo al que se pasa, según la preferencia (y nunca en fotos)."""
        if e.kind == "foto":
            return None
        mode = str(self.settings.value("nav/start", "inicio"))
        t_prev, d_prev = None, None
        if self.state.path and not self.state.is_image:
            try:
                t_prev, d_prev = self._target_time(), self.p.duration
            except Exception:
                pass
        if mode == "ultima":
            return e.last_pos
        if mode == "relativo" and t_prev:
            return float(t_prev)
        if mode == "porcentaje" and t_prev and d_prev:
            return f"{max(0.0, min(100.0, 100.0 * t_prev / d_prev)):.4f}%"
        return None

    def _nav_source(self) -> str | None:
        """Colección por la que se navega desde el archivo visible (U06): «lista» si está en la lista de
        archivos; si no, «carpeta» para una foto (las fotos de su carpeta). El contador, las flechas, Inicio/Fin
        y las ayudas usan SIEMPRE esta misma colección."""
        if not self.state.path:
            return None
        fl = getattr(self, "files", None)
        if fl is not None and fl.contains(self.state.path):
            return "lista"
        return "carpeta" if self.state.is_image else None

    def file_step(self, d: int) -> bool:
        """Archivo anterior/siguiente en el orden filtrado de la lista (fotos y vídeos juntos). Una foto que no
        está en la lista pasa a la foto vecina de su carpeta, como dice su contador."""
        if self._nav_source() == "carpeta":
            return self.photo_step(d)
        fl = getattr(self, "files", None)
        if fl is None or not fl.model.entries:
            self.statusBar().showMessage("La lista está vacía: abra una carpeta o varios archivos", 4000)
            return False
        e = fl.neighbor(self.state.path, d)
        if e is None:
            self.statusBar().showMessage("No hay más archivos en la lista" if fl.visible() else
                                         "Ningún archivo de la lista pasa el filtro", 3000)
            return False
        self.open_entry(e)
        return True

    def file_edge(self, last: bool):
        if self._nav_source() == "carpeta":
            self.photo_go(-1 if last else 0)
            return
        e = self.files.edge(last)
        if e is not None:
            self.open_entry(e)

    def _focus_file_search(self):
        self.set_files_visible(True)
        self.files.focus_search()

    def _missing_entry(self, e) -> bool:
        """El archivo de la lista no está (¿unidad retirada?): buscarlo, reintentar o saltar."""
        e.refresh_stat()
        self.files.model.touch(e)
        if not e.missing:
            return True
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Archivo no disponible")
        box.setText(f"No se encuentra:\n{e.path}")
        box.setInformativeText("Puede que la unidad se haya retirado o que el archivo se haya movido. Nada se ha "
                               "borrado de la lista.")
        find = box.addButton("Buscar el archivo…", QMessageBox.AcceptRole)
        retry = box.addButton("Reintentar", QMessageBox.ActionRole)
        box.addButton("Saltar", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is find:
            f, _ = QFileDialog.getOpenFileName(self, f"¿Dónde está {e.name}?", str(Path(e.path).parent), VIDEO_FILTER)
            if f and self.files.model.relocate(e, f):
                return True
            return False
        if box.clickedButton() is retry:
            e.refresh_stat()
            self.files.model.touch(e)
            return not e.missing
        return False

    def _set_photo_secs(self):
        v, ok = QInputDialog.getInt(self, "Fotos al pasar solo", "Segundos que se muestra cada foto al pasar solo de "
                                    "un archivo a otro (0 = saltar las fotos):",
                                    int(self.settings.value("playback/photo_secs", 3)), 0, 120)
        if ok:
            self.settings.setValue("playback/photo_secs", v)

    def _at_end(self):
        """Fin de un vídeo reproduciéndose: según la preferencia, quedarse, repetir o pasar al siguiente."""
        mode = str(self.settings.value("playback/at_end", "parar"))
        if mode == "parar":
            return
        if mode == "repetir":
            self.seek_now(0.0)
            self.p.pause = False
            return
        self._advance_auto(wrap=mode == "repetir_lista")

    def _advance_auto(self, wrap: bool):
        fl = self.files
        secs = int(self.settings.value("playback/photo_secs", 3))
        cur, tries = self.state.path, 0
        vis = fl.visible()
        while tries < len(vis) + 1:
            tries += 1
            e = fl.neighbor(cur, 1)
            if e is None and wrap:
                e = fl.edge(False)
                if e is not None and e.path == self.state.path and e.kind == "video":
                    self.seek_now(0.0)
                    self.p.pause = False
                    return
            if e is None:
                self.statusBar().showMessage("Fin de la lista", 4000)
                return
            if e.kind == "foto" and secs <= 0:
                cur = e.path
                continue
            self._autoplay = e.kind == "video"
            prev = Path(self.state.path).name if self.state.path else ""
            self.open_entry(e)
            toast(self, "Archivo siguiente", f"{e.name}. Es un archivo independiente de «{prev}»: su tiempo empieza "
                                             "de nuevo y no se enlaza con el anterior sin comprobarlo.")
            if e.kind == "foto":
                path = e.path
                QTimer.singleShot(secs * 1000, lambda: self.state.path and str(Path(path).resolve()) ==
                                  self.state.path and self._advance_auto(wrap))
            return
