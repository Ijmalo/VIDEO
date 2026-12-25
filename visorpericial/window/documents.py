"""Abrir archivos y pestañas: lo que se guarda de cada una y cómo se recupera. Parte de la ventana principal (ver
mainwindow.py)."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSize, QTimer
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QTabBar

from .. import APP_NAME, media, operations as ops, privacy
from ..dialogs.info_dialog import InfoDialog
from ..glossary import explain
from ..hashing import file_sig
from ..media import human_size
from ..ui import theme
from .common import MOD, VIDEO_FILTER
from .widgets import _tb


class DocumentsMixin:
    # ================================================================== abrir
    MAX_OPEN = 20  # archivos a la vez (cada uno en su pestaña)

    def _drop_one(self, path: str):
        # el visor avisa de cada archivo soltado: se agrupan y se abren juntos
        self._drop_buf = getattr(self, "_drop_buf", [])
        self._drop_buf.append(path)
        if len(self._drop_buf) == 1:
            QTimer.singleShot(0, self._drop_flush)

    def _drop_flush(self):
        paths, self._drop_buf = self._drop_buf, []  # se vacía antes: un fallo al abrir no lo deja atascado
        self._open_many(paths, siblings=False)

    def open_from_system(self, paths: list[str]):
        """Archivos que pide abrir el sistema: «Abrir con» o doble clic en el Finder del Mac (0.13.4). Los que
        llegan casi a la vez se abren juntos; con un diálogo abierto se espera a que se cierre."""
        self._sys_buf = getattr(self, "_sys_buf", []) + [p for p in paths if p]
        if not hasattr(self, "_sys_timer"):
            self._sys_timer = QTimer(self, singleShot=True, interval=150, timeout=self._sys_flush)
        self._sys_timer.start()

    def _sys_flush(self):
        if QApplication.activeModalWidget() is not None:
            self._sys_timer.start()
            return
        paths, self._sys_buf = self._sys_buf, []
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()
        self._open_many(paths, siblings=False)

    def _open_many(self, paths: list[str], siblings: bool | None = None):
        """Abrir desde el diálogo, arrastrando o desde recientes (F2):
        - un archivo: se abre él solo y se añade a la lista. Solo desde «Abrir…» y con la opción «Mostrar los
          demás archivos de su carpeta» activada (desactivada por defecto) se listan también sus vecinos;
          arrastrando, nunca;
        - una carpeta: la lista muestra su contenido;
        - varios: lista explícita en el orden elegido (sin añadir vecinos) y se abre el primero.
        Nunca se abre una pestaña por archivo: se recorre la lista en la pestaña de exploración."""
        paths = [p for p in paths if p]
        if not paths:
            return
        if len(paths) == 1:
            p = paths[0]
            if Path(p).is_dir():
                self.files.open_folder(p, self.files.sub_chk.isChecked())
                self.set_files_visible(True)
                return
            if not Path(p).is_file():
                self.statusBar().showMessage(f"No se encuentra el archivo: {Path(p).name}", 5000)
                return
            sib = (str(self.settings.value("files/siblings", "false")).lower() == "true") if siblings is None \
                else siblings
            if sib and not self.files.contains(p):
                self.files.open_folder(str(Path(p).parent), False, select=p)
            else:
                self.files.add_paths([p], manual=bool(self.files.model.manual_order), quiet=True)
            e = self.files.model.by_path(p)
            if e is not None:
                self.open_entry(e)
            else:
                self.open_file(p)
            return
        self.files.thumbs.clear()
        self.files.model.clear()
        entries = self.files.add_paths(paths, manual=True)
        if entries:
            self.open_entry(entries[0])
        if any(Path(p).is_dir() for p in paths):
            self.set_files_visible(True)

    def choose_file(self, tabs: bool = False):
        last = self.settings.value("last_dir", str(Path.home()))
        title = ("Abrir en pestañas nuevas (puede elegir varios: cada uno en su pestaña)" if tabs else
                 "Abrir (puede elegir varios: se recorren con la lista de archivos)")
        files, _ = QFileDialog.getOpenFileNames(self, title, last, VIDEO_FILTER)
        if files:
            self.settings.setValue("last_dir", str(Path(files[0]).parent))
            if tabs:
                self._open_in_tabs(files)
            else:
                self._open_many(files)

    def choose_file_tabs(self):
        """Botón + y «Abrir en pestaña nueva»: cada archivo elegido en su propia pestaña fija (como antes),
        y además se añaden a la lista de archivos."""
        self.choose_file(tabs=True)

    def _open_in_tabs(self, paths: list[str]):
        paths = [p for p in paths if p and Path(p).is_file()]
        if not paths:
            return
        self.files.add_paths(paths, manual=bool(self.files.model.manual_order), quiet=True)
        for p in paths:
            self.open_file(p, new_tab=True)
            self._set_tab_look(self._cur_doc)
        e = self.files.model.by_path(paths[-1])
        if e is not None:
            self.files.set_current(e.id)

    # ================================================================== pestañas
    def open_file(self, path: str, new_tab: bool = True, start_t=None):
        """Abre un archivo en una pestaña nueva (o en la actual con new_tab=False, p. ej. al pasar
        de una foto a la siguiente). Si ya está abierto, va a su pestaña. `start_t`: segundos o «NN%»."""
        if not path or not Path(path).is_file():
            return
        p = str(Path(path).resolve())
        for i, d in enumerate(self.docs):
            if d["path"] == p:
                if i != self._cur_doc:
                    self.doc_tabs.setCurrentIndex(i)
                return
        if new_tab or self._cur_doc < 0:
            if self._cur_doc >= 0:
                self._save_doc()
            self.docs.append({"path": p, "start_t": start_t})
            self._switching = True
            i = self.doc_tabs.addTab(theme.icon("file-image" if media.is_image(p) else "file-video", size=16),
                                     Path(p).name)
            self.doc_tabs.setTabToolTip(i, privacy.shown(p))
            close = _tb(icon="x", tip=f"Cerrar pestaña ({MOD}+W)", name="small")
            close.setIconSize(QSize(14, 14))
            close.clicked.connect(lambda _=False, b=close: self.close_doc(self._tab_of_button(b)))
            self.doc_tabs.setTabButton(i, QTabBar.RightSide, close)
            self.doc_tabs.setCurrentIndex(i)
            self._switching = False
            self._cur_doc = i
            self._use_view(self._view_for_doc(i))  # la pestaña nueva tiene su propio reproductor
        else:
            i = self._cur_doc
            self._remember_pos()
            self.docs[i] = {"path": p, "explore": self.docs[i].get("explore", False), "start_t": start_t,
                            "view": self.docs[i].get("view")}
            self.doc_tabs.setTabText(i, Path(p).name)
            self.doc_tabs.setTabToolTip(i, privacy.shown(p))
            self.doc_tabs.setTabIcon(i, theme.icon("file-image" if media.is_image(p) else "file-video", size=16))
        self.tabs_hint.setVisible(not self.docs)
        self._load(p, {"start_t": start_t} if start_t is not None else None)
        self._set_tab_look(self._cur_doc)

    _STATE_KEYS = ("path", "view_path", "is_image", "info", "index", "analysis", "analysis_error", "hashes", "exif",
                   "exif_basic", "opened_at", "gps", "view_full", "file_sig")

    def _tab_of_button(self, b) -> int:
        for i in range(self.doc_tabs.count()):
            if self.doc_tabs.tabButton(i, QTabBar.RightSide) is b:
                return i
        return -1

    def _tab_step(self, d: int):
        n = self.doc_tabs.count()
        if n > 1:
            self.doc_tabs.setCurrentIndex((self.doc_tabs.currentIndex() + d) % n)

    def _save_doc(self):
        """Guarda lo hecho en la pestaña actual para recuperarlo al volver a ella."""
        i = self._cur_doc
        if not (0 <= i < len(self.docs)) or not self.state.path:
            return
        st = self.state
        self.docs[i] = {
            "path": st.path, "explore": self.docs[i].get("explore", False), "view": self.docs[i].get("view"),
            "state": {k: getattr(st, k) for k in self._STATE_KEYS},
            "ui": {"in_f": self.in_f, "out_f": self.out_f, "segments": list(self.segments),
                   "scenes": list(self.scenes), "events": list(self.events), "meas": dict(self.meas),
                   "src": self.meas_src.text(),
                   "t": self._target_time() or 0.0, "zoom": self.view._zoom, "pan": list(self.view._pan),
                   "aspect": self.aspect, "rot": self.rot.currentIndex(), "adj": self._get_adjust()},
        }

    def _switch_doc(self, i: int):
        if self._switching or i == self._cur_doc or not (0 <= i < len(self.docs)):
            return
        self._remember_pos()
        self._save_doc()
        self._cur_doc = i
        self._use_view(self._view_for_doc(i))
        self._load(self.docs[i]["path"], self.docs[i])

    def _doc_moved(self, a: int, b: int):
        self.docs.insert(b, self.docs.pop(a))
        self._cur_doc = self.doc_tabs.currentIndex()

    def close_doc(self, i: int | None = None):
        i = self._cur_doc if i is None or i is False else i
        if not (0 <= i < len(self.docs)):
            return
        if i != self._cur_doc:
            self._save_doc()
        gone = self.docs.pop(i)
        # la copia temporal de la vista (HEIC, RAW…) y las miniaturas de esa pestaña ya no hacen falta
        vp = self.state.view_path if i == self._cur_doc else (gone.get("state") or {}).get("view_path")
        if vp and Path(vp).parent == Path(self.tmp) and Path(vp) != Path(gone.get("path", "")):
            try:
                Path(vp).unlink(missing_ok=True)
            except OSError:
                pass
        self.strips.drop(gone.get("path", ""))
        self._switching = True
        self.doc_tabs.removeTab(i)
        self._switching = False
        self.tabs_hint.setVisible(not self.docs)
        if not self.docs:
            self._cur_doc = -1
            for v in list(self._views):
                self._drop_view(v)  # todos menos el visible, que se queda vacío
            self._unload()
            return
        if i == self._cur_doc:
            self._cur_doc = -1
            j = self.doc_tabs.currentIndex()
            self._cur_doc = j
            self._use_view(self._view_for_doc(j))
            self._drop_view(gone.get("view"))
            self._load(self.docs[j]["path"], self.docs[j])
        else:
            self._drop_view(gone.get("view"))
            self._cur_doc = self.doc_tabs.currentIndex()

    def _blank_counters(self):
        """Fotograma, tiempo, Δ y tipo a cero: hasta que se sepan los del archivo nuevo no se enseñan los del
        anterior (0.14.1)."""
        self.frame_spin.blockSignals(True)
        self.frame_spin.setValue(0)
        self.frame_spin.blockSignals(False)
        self.total_lbl.setText("/ –")
        self.time_chip.setText("00:00:00.000")
        self.time_chip.setToolTip(self.TIME_TIP + "\n\n" + explain("PTS"))
        self.delta_chip.setText("Δ —")
        self.type_chip.setText("—")
        self.dup_chip.hide()
        self.hud.setText("")
        self._tick_sig = None

    def _show_unreadable(self):
        """El archivo abierto no se puede ver: ni imagen ni datos del anterior, y nada que exportar (0.14.1)."""
        self.state.unreadable = True
        try:
            self.p.command("stop")
        except Exception:
            pass
        self.view.loaded_path = None
        self.view.set_blank(True)
        self._blank_counters()
        self._set_enabled(True)
        self._update_status_chips()

    def _unload(self):
        self.keep_work()
        self._work_path = None
        for j in self._jobs:
            j.cancel()
        self._jobs = []
        try:
            self.p.command("stop")
        except Exception:
            pass
        self.state.reset()
        self._seek_reset()
        if self._info_dlg is not None:
            self._info_dlg.hide()
        self.view.set_scrub_image(None)
        self.welcome.show()
        self.hud.hide()
        self._set_enabled(False)
        self.setWindowTitle(APP_NAME)
        self.file_name.setText("Ningún archivo abierto")
        self.file_dir.setText("")
        self.file_meta.setText("")
        self.gps_lbl.hide()
        self.hash_lbl.setText("—")
        self.verdict_lbl.setText("—")
        self._refresh_welcome()
        self._apply_mode()
        self.state.changed.emit()

    def _load(self, path: str, restore: dict | None = None):
        if not path or not Path(path).is_file():
            return
        self.keep_work()  # lo marcado en el archivo que se deja
        self._work_path = None
        for j in self._jobs:
            j.cancel()
        self._jobs = []
        # Vuelta a una pestaña cuyo reproductor ya tiene cargado su archivo: no se vuelve a abrir, se
        # conservan fotograma, zoom y encuadre tal como estaban (cambio inmediato).
        saved0 = (restore or {}).get("state") or {}
        warm = bool(saved0.get("view_path")) and self.view.loaded_path == saved0.get("view_path")
        self._reverse_off()
        self.state.reset()
        self.state.path = str(Path(path).resolve())
        self._new_generation()
        self.state.is_image = media.is_image(path)
        self.state.opened_at = datetime.now().astimezone().isoformat(timespec="seconds")
        self.state.file_sig = file_sig(self.state.path)
        self._add_recent(self.state.path)
        self.in_f = self.out_f = None
        self.segments = []
        self.seg_list.clear()
        self.timeline.set_segments([])
        self.scenes = []
        self.timeline.set_scenes([])
        self.events = []
        self._seek_reset()
        self.timeline.set_events([])
        self.timeline.set_wave([], 0.0)
        self._schedule_wave()
        self.clear_measure()
        self.meas_src.clear()
        self._blank_counters()
        if self.compare_file:
            self.compare_file = None
            try:
                self.p["lavfi-complex"] = ""
            except Exception:
                pass
        self.loop_btn.setChecked(False)
        if hasattr(self, "jog"):
            self.jog.reset()  # la lanzadera no arrastra la velocidad al documento nuevo (V05)
        self.timeline.set_range(None, None)
        self.timeline.set_keyframes([])
        self.timeline.set_marks([])
        self._update_range()
        if not warm:
            self.view.reset_view()
        view_path = self.state.path
        saved = (restore or {}).get("state")
        if saved and saved.get("view_path") and Path(saved["view_path"]).is_file():
            view_path = saved["view_path"]
        elif self.state.is_image and ops.image_view_needs_work(self.state.path, *self._view_limits()):
            # HEIC, RAW, fotos giradas o enormes: la copia para el visor se prepara en segundo plano
            # para que la ventana no se congele (una RAW de 100 MP tarda varios segundos).
            view_path = None
            src = self.state.path
            self.tasks.start("Preparando la vista de la foto",
                             lambda progress=None, cancelled=None, src=src: ops.image_view(src, self.tmp,
                                                                                           *self._view_limits()),
                             on_done=lambda res, src=src: self._view_ready(src, res),
                             on_fail=lambda m, src=src: self._view_failed(src, m))
        self.rot.setCurrentIndex(0)
        self.set_aspect("")
        # Los ajustes de imagen son de cada archivo: al abrir uno nuevo se empieza sin ajustes y al
        # volver a una pestaña se recuperan los suyos.
        self._set_adjust(((restore or {}).get("ui") or {}).get("adj"))
        self.gps_lbl.hide()
        self._apply_mode()
        self.state.view_path = view_path
        self.p.pause = True
        ui = (restore or {}).get("ui") or {}
        if warm:
            pass  # ya cargado en su reproductor, en el mismo punto
        elif view_path is None:
            try:
                self.p.command("stop")
            except Exception:
                pass
        elif ui.get("t"):
            self._loadfile(view_path, start=f"{ui['t']:.6f}")
        elif (restore or {}).get("start_t") is not None and not self.state.is_image:
            st0 = restore["start_t"]
            self._pending_start = st0
            self._loadfile(view_path, start=st0 if isinstance(st0, str) else f"{float(st0):.6f}")
        else:
            self._loadfile(view_path)
        self._playing_intent = False
        if getattr(self, "_autoplay", False) and not self.state.is_image and view_path:
            self._autoplay = False
            self.p.pause = False
        if hasattr(self, "files"):
            self.files.set_current_path(self.state.path)
        if hasattr(self, "marker_store"):
            self._markers_changed()
        self._apply_timeline_scale()
        self.welcome.hide()
        self.hud.setVisible(self.hud_act.isChecked() or self._tel_shown())
        self.setWindowTitle(f"{Path(path).name} — {APP_NAME}")
        self.file_name.setText(Path(path).name)
        self.file_dir.setText("(carpeta oculta: modo privacidad)" if self.privacy_mode() else str(Path(path).parent))
        self.file_meta.setText(human_size(Path(path).stat().st_size))
        self.hash_lbl.setText("calculando…")
        self.verdict_lbl.setText("—")
        self._set_enabled(True)
        self.state.changed.emit()

        self._update_status_chips()
        if saved:
            self._restore_doc(saved, ui, warm)
            if warm:
                self._zoom_changed(self.view.zoom_factor())
            return
        # Solo lo imprescindible para ver y navegar: la ficha básica (ffprobe). La huella, el índice de
        # paquetes, los metadatos ampliados, la tira de miniaturas y el análisis esperan a que el usuario
        # se quede en el archivo (y se cancelan si pasa al siguiente). Ver _after_probe. En Ver y Editar la
        # huella no se calcula sola: se pide al exportar o al pasar a Pericial (N-01, revisión 0.12.0).
        self._auto_hash()
        # Pasando archivos deprisa (otra carga hace menos de 150 ms), la ficha espera 120 ms: si llega el
        # siguiente, se cancela antes de lanzar ffprobe y solo se lee la del archivo donde uno se detiene. Un clic
        # aislado la pide al instante (auditoría de rendimiento 0.11.0: 100 pasos lanzaban 100 ffprobe).
        import time as _t
        now = _t.monotonic()
        rapid = now - getattr(self, "_last_load_t", 0.0) < 0.15
        self._last_load_t = now
        self._submit_doc(self._probe_job, self.state.path, priority=self._S.VIEW, name="ficha básica",
                         on_done=self._probe_done, on_fail=lambda m: QMessageBox.warning(self, "Abrir", m),
                         delay_ms=120 if rapid else 0)

    def _restore_doc(self, saved: dict, ui: dict, warm: bool = False):
        """Vuelve a una pestaña: recupera huella, análisis, tramos y vista sin recalcular nada
        (lo que no hubiera terminado se calcula ahora)."""
        st = self.state
        for k in self._STATE_KEYS:
            if k != "view_path":
                setattr(st, k, saved.get(k))
        if st.index is None:
            st.index = media.FrameIndex()
        self._apply_mode()
        if st.hashes:
            self.hash_lbl.setText(st.hashes["sha256"])
        else:
            self._auto_hash()
        if st.info is None and not st.exif_basic and not st.exif:
            self._submit_doc(self._probe_job, st.path, priority=self._S.VIEW, name="ficha básica",
                             on_done=self._probe_done, on_fail=lambda m: QMessageBox.warning(self, "Abrir", m))
        else:
            self._update_file_meta()
            self._show_gps()
            idx = st.index
            self.timeline.set_keyframes([idx.times[k] for k in idx.keyframes if k < len(idx.times)])
            if st.analysis:
                self._show_analysis(st.analysis)
            self._after_probe(restoring=True)
        self.in_f, self.out_f = ui.get("in_f"), ui.get("out_f")
        self.segments = list(ui.get("segments") or [])
        self._refresh_segments()
        self._update_range()
        self.scenes = list(ui.get("scenes") or [])
        self.timeline.set_scenes(self.scenes)
        self.events = list(ui.get("events") or [])
        self.timeline.set_events([(a, b, self.EVENT_KINDS[k][1]) for a, b, k in self.events])
        self.meas = dict(ui.get("meas") or {"a": None, "b": None})
        self.meas_src.setText(ui.get("src") or "")
        if len(st.index):
            self._work_path = st.path  # la pestaña ya trae lo suyo: no se vuelve a leer del caso
        self._update_measure()
        self.set_aspect(ui.get("aspect") or "")
        self.rot.setCurrentIndex(ui.get("rot") or 0)
        if ui.get("zoom") and not warm:
            def view():
                self.view._zoom, self.view._pan = ui["zoom"], list(ui.get("pan") or [0.0, 0.0])
                self.view._apply_view()
            QTimer.singleShot(150, view)
        self.state.changed.emit()
        if st.is_image:
            QTimer.singleShot(200, self._photo_bar_update)

    def _pin_tab(self, i: int | None = None):
        i = self._cur_doc if i is None or i is False else i
        if 0 <= i < len(self.docs) and self.docs[i].get("explore"):
            self.docs[i]["explore"] = False
            self._set_tab_look(i)
            self.statusBar().showMessage("Pestaña fijada: ya no se sustituye al pasar de archivo", 4000)

    def _set_tab_look(self, i: int):
        if not (0 <= i < len(self.docs)) or i >= self.doc_tabs.count():
            return
        d = self.docs[i]
        name = Path(d["path"]).name
        ex = bool(d.get("explore"))
        self.doc_tabs.setTabText(i, ("◌ " if ex else "") + name)
        self.doc_tabs.setTabToolTip(i, privacy.shown(d["path"]) + ("\n\nPestaña de exploración: se reutiliza al pasar de archivo. "
                                                     "Doble clic en la lista o «Fijar pestaña» para conservarla."
                                                     if ex else ""))

    # ================================================================== ficha técnica
    def show_info(self):
        if not self.state.path:
            return
        if self._info_dlg is None:
            self._info_dlg = InfoDialog(self.state, self.case, self)
            self._info_dlg.shownChanged.connect(self._info_shown)
        self._info_dlg.case = self.case
        # la ficha ampliada necesita los metadatos y, en vídeo, el análisis: se piden ahora
        self.ensure_hash()
        if self.state.exif is None and self.state.gps is None:
            self.sched.cancel(lambda t: t.tag == self._doc_tag() and t.name == "metadatos" and not t.running)
            self._submit_doc(self._meta_job, self.state.path, self.state.info, self.state.is_image,
                             priority=self._S.EXPLICIT, name="metadatos",
                             on_done=lambda r: (self._meta_done(r), self._info_dlg and self._info_dlg.refresh()))
        self.request_analysis(quiet=True)
        self._info_dlg.refresh()
        self._info_dlg.show()
        self._info_dlg.raise_()

    def hide_info(self):
        if self._info_dlg is not None:
            self._info_dlg.hide()

    def toggle_info(self):
        if self._info_dlg is not None and self._info_dlg.isVisible():
            self.hide_info()
        else:
            self.show_info()

    def _info_shown(self, on: bool):
        if self.info_btn.isChecked() != on:
            self.info_btn.setChecked(on)

    def _dup_badge_toggled(self, on: bool):
        self.settings.setValue("dup_badge", on)
        # Si el aviso está desactivado no se reserva su hueco en la barra.
        sp = self.dup_chip.sizePolicy()
        sp.setRetainSizeWhenHidden(on)
        self.dup_chip.setSizePolicy(sp)
        if not on:
            self.dup_chip.hide()
