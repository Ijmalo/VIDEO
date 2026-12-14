"""Ventana principal."""
from __future__ import annotations

import tempfile
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSettings, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDockWidget, QFileDialog, QFormLayout, QHBoxLayout,
                               QInputDialog, QLabel, QMainWindow, QMessageBox, QProgressBar, QPushButton, QSlider,
                               QToolBar, QToolButton, QVBoxLayout, QWidget)

from . import APP_NAME, APP_VERSION, jobs, media, operations as ops, tools
from .custody import CaseFolder
from .dialogs.info_dialog import InfoDialog
from .dialogs.ops_dialogs import (CutDialog, EncodeDialog, GotoDialog, LogDialog, PhotoDialog, RemuxDialog, finish,
                                  run_with_progress)
from .hashing import file_hashes
from .media import human_time
from .paths import config_dir, default_cases_dir
from .player import MpvWidget
from .state import MediaState
from .timeline import Timeline

VIDEO_FILTER = ("Vídeos e imágenes (*.mp4 *.mov *.mkv *.avi *.mts *.m2ts *.ts *.mpg *.mpeg *.wmv *.asf *.flv *.webm "
                "*.3gp *.m4v *.dav *.264 *.h264 *.265 *.h265 *.hevc *.mjpeg *.mjpg *.vob *.mxf *.ogv *.dv *.rm "
                "*.rmvb *.y4m *.jpg *.jpeg *.png *.tif *.tiff *.bmp *.gif *.webp *.heic *.heif *.avif);;"
                "Todos los archivos (*)")

SPEEDS = [0.05, 0.1, 0.25, 0.5, 1.0, 1.5, 2.0, 4.0]


class MainWindow(QMainWindow):
    def __init__(self, initial: str | None = None):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1400, 860)
        self.settings = QSettings(str(config_dir() / "settings.ini"), QSettings.IniFormat)
        self.state = MediaState()
        self.tmp = Path(tempfile.mkdtemp(prefix="visorpericial_"))
        self.in_f: int | None = None
        self.out_f: int | None = None
        self._jobs: list = []
        self._info_dlg = None
        self.case = self._load_case()

        # --- visor
        self.view = MpvWidget(self, hwdec="auto-safe" if self.settings.value("hwdec", True, bool) else "no")
        self.view.fileDropped.connect(self.open_file)
        self.view.zoomChanged.connect(lambda z: self.zoom_lbl.setText(f"Zoom {z * 100:.0f} %"))
        self.view.cursorVideoPos.connect(self._cursor_pos)
        self.hint = QLabel("Arrastre aquí un vídeo o una fotografía\n\no pulse «Abrir» (Ctrl+O)", self.view)
        self.hint.setAlignment(Qt.AlignCenter)
        self.hint.setStyleSheet("color:#9aa3b2;font-size:20px;background:transparent")
        self.p = self.view.player

        # --- línea de tiempo y controles
        self.timeline = Timeline()
        self.timeline.seekRequested.connect(self.seek_abs)
        self.frame_lbl = QLabel("—")
        self.frame_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.frame_lbl.setStyleSheet("font-family:Menlo,Consolas,monospace;font-size:13px")
        self.range_lbl = QLabel("")
        self.range_lbl.setStyleSheet("color:#ffb000")

        ctr = QHBoxLayout()

        def btn(text, tip, slot, w=None):
            b = QToolButton()
            b.setText(text)
            b.setToolTip(tip)
            b.clicked.connect(slot)
            b.setMinimumHeight(32)
            if w:
                b.setMinimumWidth(w)
            ctr.addWidget(b)
            return b

        btn("⏮", "Ir al inicio (Inicio)", lambda: self.goto_frame(0), 36)
        btn("−10", "Retroceder 10 fotogramas (Mayús+←)", lambda: self.step(-10), 40)
        btn("◀|", "Fotograma anterior (←)", lambda: self.step(-1), 40)
        self.play_btn = btn("▶", "Reproducir / pausa (Espacio)", self.toggle_play, 48)
        btn("|▶", "Fotograma siguiente (→)", lambda: self.step(1), 40)
        btn("+10", "Avanzar 10 fotogramas (Mayús+→)", lambda: self.step(10), 40)
        btn("⏭", "Ir al final (Fin)", lambda: self.goto_frame(len(self.state.index) - 1), 36)
        ctr.addSpacing(10)
        self.speed = QComboBox()
        for s in SPEEDS:
            self.speed.addItem(f"{s:g}×", s)
        self.speed.setCurrentIndex(SPEEDS.index(1.0))
        self.speed.currentIndexChanged.connect(lambda _: setattr(self.p, "speed", self.speed.currentData()))
        self.speed.setToolTip("Velocidad de reproducción")
        ctr.addWidget(self.speed)
        ctr.addSpacing(10)
        btn("[ Entrada", "Marcar entrada del tramo (I)", self.mark_in)
        btn("Salida ]", "Marcar salida del tramo (O)", self.mark_out)
        btn("✕", "Quitar tramo", self.clear_range, 28)
        ctr.addWidget(self.range_lbl)
        ctr.addStretch(1)
        self.mute = QCheckBox("Silencio")
        self.mute.toggled.connect(lambda v: setattr(self.p, "mute", v))
        ctr.addWidget(self.mute)

        central = QWidget()
        cl = QVBoxLayout(central)
        cl.setContentsMargins(4, 4, 4, 4)
        cl.addWidget(self.view, 1)
        cl.addWidget(self.timeline)
        cl.addWidget(self.frame_lbl)
        cl.addLayout(ctr)
        self.setCentralWidget(central)

        self._build_toolbar()
        self._build_adjust_dock()
        self._build_menu()
        self._build_status()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(50)
        self._set_enabled(False)
        if initial:
            QTimer.singleShot(200, lambda: self.open_file(initial))

    # ================================================================== construcción
    def _build_toolbar(self):
        tb = QToolBar("Principal")
        tb.setMovable(False)
        tb.setIconSize(QSize(20, 20))
        tb.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.addToolBar(tb)

        def act(text, tip, slot, shortcut=None):
            a = QAction(text, self)
            a.setToolTip(tip + (f" ({QKeySequence(shortcut).toString(QKeySequence.NativeText)})" if shortcut else ""))
            if shortcut:
                a.setShortcut(shortcut)
            a.triggered.connect(slot)
            tb.addAction(a)
            return a

        act("📂 Abrir", "Abrir vídeo o fotografía", self.choose_file, QKeySequence.Open)
        self.info_btn = QPushButton("ℹ  FICHA TÉCNICA")
        self.info_btn.setToolTip("Formato, códec, frecuencia real, CFR/VFR, duplicados, EXIF y huella (F)")
        self.info_btn.setStyleSheet("QPushButton{background:#1f6feb;color:white;font-weight:bold;padding:6px 16px;"
                                    "border-radius:6px;font-size:14px} QPushButton:disabled{background:#3a3f4b;"
                                    "color:#888}")
        self.info_btn.clicked.connect(self.show_info)
        tb.addWidget(self.info_btn)
        tb.addSeparator()
        self.a_frame = act("🖼 Exportar fotograma", "Guardar el fotograma actual (original, sin ajustes)",
                           self.export_frame, "Ctrl+E")
        self.a_seq = act("🎞 Exportar tramo como imágenes", "Guardar todos los fotogramas del tramo marcado",
                         self.export_sequence)
        self.a_cut = act("✂ Recortar sin pérdida", "Guardar el tramo marcado sin recodificar", self.cut, "Ctrl+K")
        self.a_remux = act("⇄ Cambiar formato", "Cambiar de contenedor (MP4, MKV, MOV…) sin recodificar", self.remux)
        self.a_enc = act("⚙ Recodificar", "Convertir a otro códec (crea un archivo derivado)", self.encode)
        tb.addSeparator()
        act("📷 Convertir fotos", "HEIC → JPG/PNG/TIFF conservando EXIF", self.photos)
        act("📋 Registro", "Registro de cadena de custodia del caso", self.show_log)

    def _build_adjust_dock(self):
        dock = QDockWidget("Imagen (solo en pantalla)", self)
        dock.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable)
        w = QWidget()
        form = QFormLayout(w)
        self.sliders = {}
        for prop, label in (("brightness", "Brillo"), ("contrast", "Contraste"), ("gamma", "Gamma"),
                            ("saturation", "Saturación")):
            s = QSlider(Qt.Horizontal)
            s.setRange(-100, 100)
            s.setValue(0)
            val = QLabel("0")
            val.setMinimumWidth(32)
            s.valueChanged.connect(lambda v, p=prop, l=val: (setattr(self.p, p, v), l.setText(str(v))))
            row = QHBoxLayout()
            row.addWidget(s)
            row.addWidget(val)
            rw = QWidget()
            rw.setLayout(row)
            form.addRow(label, rw)
            self.sliders[prop] = s
        self.sharpen = QSlider(Qt.Horizontal)
        self.sharpen.setRange(0, 20)
        self.sharpen.valueChanged.connect(self._apply_filters)
        form.addRow("Nitidez", self.sharpen)
        self.histeq = QCheckBox("Ecualizar histograma (zonas oscuras)")
        self.histeq.toggled.connect(self._apply_filters)
        form.addRow(self.histeq)
        self.deint = QCheckBox("Desentrelazar")
        self.deint.toggled.connect(lambda v: setattr(self.p, "deinterlace", "yes" if v else "no"))
        form.addRow(self.deint)
        self.gray = QCheckBox("Escala de grises")
        self.gray.toggled.connect(self._apply_filters)
        form.addRow(self.gray)
        rot = QComboBox()
        for d in (0, 90, 180, 270):
            rot.addItem(f"{d}°", d)
        rot.currentIndexChanged.connect(lambda _: setattr(self.p, "video_rotate", rot.currentData()))
        self.rot = rot
        form.addRow("Girar vista", rot)
        reset = QPushButton("Restablecer imagen")
        reset.clicked.connect(self.reset_adjust)
        form.addRow(reset)
        zrow = QHBoxLayout()
        for text, slot in (("−", self.view.zoom_out), ("1:1", self.view.reset_view), ("+", self.view.zoom_in)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            zrow.addWidget(b)
        zw = QWidget()
        zw.setLayout(zrow)
        form.addRow("Zoom", zw)
        tip = QLabel("Rueda: ampliar hacia el puntero · Arrastrar: mover · Mayús+arrastrar: ampliar zona · "
                     "Doble clic: ver todo")
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#8b93a1;font-size:11px")
        form.addRow(tip)
        # Archivo
        self.file_lbl = QLabel("—")
        self.file_lbl.setWordWrap(True)
        self.file_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.hash_bar = QProgressBar()
        self.hash_bar.setFormat("Huella SHA-256 %p %")
        self.hash_bar.hide()
        self.ana_bar = QProgressBar()
        self.ana_bar.setFormat("Análisis de fotogramas %p %")
        self.ana_bar.hide()
        form.addRow(QLabel("<b>Archivo</b>"))
        form.addRow(self.file_lbl)
        form.addRow(self.hash_bar)
        form.addRow(self.ana_bar)
        self.verdict_lbl = QLabel("")
        self.verdict_lbl.setWordWrap(True)
        form.addRow(self.verdict_lbl)
        dock.setWidget(w)
        dock.setMinimumWidth(300)
        self.addDockWidget(Qt.RightDockWidgetArea, dock)

    def _build_menu(self):
        mb = self.menuBar()
        m = mb.addMenu("&Archivo")
        m.addAction("Abrir…", self.choose_file, QKeySequence.Open)
        m.addAction("Ficha técnica", self.show_info, "F")
        m.addAction("Verificar integridad del original (recalcular huella)", self.verify_hash)
        m.addSeparator()
        m.addAction("Salir", self.close, QKeySequence.Quit)
        c = mb.addMenu("&Caso")
        c.addAction("Nuevo caso…", self.new_case)
        c.addAction("Abrir carpeta de caso…", self.choose_case)
        c.addAction("Mostrar carpeta del caso", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.case.root))))
        c.addAction("Registro de custodia…", self.show_log)
        v = mb.addMenu("&Ver")
        v.addAction("Ir a fotograma…", self.goto_dialog, "Ctrl+G")
        v.addAction("Ampliar", self.view.zoom_in, "+")
        v.addAction("Reducir", self.view.zoom_out, "-")
        v.addAction("Ver todo (zoom 1:1)", self.view.reset_view, "0")
        hw = QAction("Decodificación por hardware (requiere reiniciar)", self, checkable=True)
        hw.setChecked(self.settings.value("hwdec", True, bool))
        hw.toggled.connect(lambda val: self.settings.setValue("hwdec", val))
        v.addAction(hw)
        h = mb.addMenu("A&yuda")
        h.addAction("Atajos de teclado", self.show_keys)
        h.addAction(f"Acerca de {APP_NAME}", self.about)

    def _build_status(self):
        sb = self.statusBar()
        self.case_lbl = QLabel()
        self.pix_lbl = QLabel("")
        self.zoom_lbl = QLabel("Zoom 100 %")
        sb.addWidget(self.case_lbl, 1)
        sb.addPermanentWidget(self.pix_lbl)
        sb.addPermanentWidget(self.zoom_lbl)
        self._update_case_lbl()

    # ================================================================== caso
    def _load_case(self) -> CaseFolder:
        d = self.settings.value("case_dir", "")
        if not d:
            d = str(default_cases_dir() / datetime.now().strftime("Caso_%Y-%m-%d"))
            self.settings.setValue("case_dir", d)
        return CaseFolder(d)

    def _update_case_lbl(self):
        self.case_lbl.setText(f"Carpeta del caso: {self.case.root}")

    def new_case(self):
        name, ok = QInputDialog.getText(self, "Nuevo caso", "Nombre o número del caso:")
        if not ok or not name.strip():
            return
        base = QFileDialog.getExistingDirectory(self, "¿Dónde crear la carpeta del caso?", str(default_cases_dir()))
        if not base:
            return
        safe = "".join(ch for ch in name.strip() if ch not in '<>:"/\\|?*')
        self._set_case(str(Path(base) / safe))

    def choose_case(self):
        d = QFileDialog.getExistingDirectory(self, "Carpeta del caso", str(self.case.root))
        if d:
            self._set_case(d)

    def _set_case(self, d: str):
        self.case = CaseFolder(d)
        self.settings.setValue("case_dir", d)
        self._update_case_lbl()

    # ================================================================== abrir
    def choose_file(self):
        last = self.settings.value("last_dir", str(Path.home()))
        f, _ = QFileDialog.getOpenFileName(self, "Abrir", last, VIDEO_FILTER)
        if f:
            self.settings.setValue("last_dir", str(Path(f).parent))
            self.open_file(f)

    def open_file(self, path: str):
        if not path or not Path(path).is_file():
            return
        for j in self._jobs:
            j.cancel()
        self._jobs = []
        self.state.reset()
        self.state.path = str(Path(path).resolve())
        self.state.is_image = media.is_image(path)
        self.state.opened_at = datetime.now().astimezone().isoformat(timespec="seconds")
        self.in_f = self.out_f = None
        self.timeline.set_range(None, None)
        self.timeline.set_keyframes([])
        self.timeline.set_marks([])
        self.range_lbl.setText("")
        self.view.reset_view()
        view_path = self.state.path
        if Path(path).suffix.lower() in media.PILLOW_ONLY_EXTS:
            try:
                view_path = str(ops.image_to_temp_png(path, self.tmp))
            except Exception as e:  # noqa: BLE001
                QMessageBox.warning(self, "Abrir", f"No se pudo decodificar la imagen: {e}")
        self.state.view_path = view_path
        self.p.pause = True
        self.p.loadfile(view_path)
        self.hint.hide()
        self.setWindowTitle(f"{Path(path).name} — {APP_NAME}")
        self.file_lbl.setText(f"<b>{Path(path).name}</b><br><span style='color:#8b93a1'>{Path(path).parent}</span>")
        self.verdict_lbl.setText("")
        self._set_enabled(True)
        self.state.changed.emit()

        # huella
        self.hash_bar.setValue(0)
        self.hash_bar.show()
        self._jobs.append(jobs.start(file_hashes, self.state.path, on_done=self._hash_done,
                                     on_progress=lambda v: self.hash_bar.setValue(int(v * 100)),
                                     on_fail=lambda m: self.hash_bar.setFormat("Error: " + m)))
        # características
        self._jobs.append(jobs.start(self._probe_job, self.state.path, on_done=self._probe_done,
                                     on_fail=self._probe_failed))

    @staticmethod
    def _probe_job(path, progress=None, cancelled=None):
        info = None
        try:
            info = media.probe(path)
        except Exception as e:  # noqa: BLE001
            info = {"error": str(e)}
        idx = media.FrameIndex()
        if not media.is_image(path) and info and "error" not in info:
            try:
                idx = media.packet_index(path, info)
            except Exception:
                pass
        exif = tools.exiftool_json(path)
        basic = ops.pillow_exif(path) if media.is_image(path) and not exif else None
        return path, info, idx, exif, basic

    def _probe_done(self, res):
        path, info, idx, exif, basic = res
        if path != self.state.path:
            return
        self.state.info = info if info and "error" not in info else None
        self.state.exif = exif
        self.state.exif_basic = basic
        if not self.state.analysis:
            self.state.index = idx
        self.timeline.set_keyframes([idx.times[k] for k in idx.keyframes if k < len(idx.times)])
        self.state.changed.emit()
        if info and "error" in info and not self.state.is_image:
            QMessageBox.warning(self, "Abrir", "FFmpeg no reconoce este archivo:\n" + info["error"])
            return
        if not self.state.is_image and self.state.info and media.main_video_stream(self.state.info):
            self.ana_bar.setValue(0)
            self.ana_bar.show()
            self.state.analysis_running = True
            self._jobs.append(jobs.start(media.analyze_frames, path, self.state.info, on_done=self._analysis_done,
                                         on_fail=self._analysis_failed, on_progress=self._analysis_progress))

    def _probe_failed(self, msg):
        QMessageBox.warning(self, "Abrir", msg)

    def _analysis_progress(self, v):
        self.ana_bar.setValue(int(v * 100))
        self.state.analysisProgress.emit(v)

    def _analysis_done(self, a):
        self.ana_bar.hide()
        self.state.analysis_running = False
        if a.cancelled or not self.state.path:
            return
        self.state.analysis = a
        if a.count:
            self.state.index = a.to_index()
        self.timeline.set_marks([t for t, d in zip(a.times, a.near_dup) if d])
        level, text = a.verdict()
        color = {"ok": "#1f9d55", "aviso": "#d98e04", "alerta": "#d64545"}[level]
        self.verdict_lbl.setText(f"<span style='color:{color}'>●</span> {text}")
        self.state.changed.emit()
        st = a.stats()
        self.case.log("Análisis de fotogramas", entrada=self.state.path, entrada_sha256=self.state.sha256,
                      detalles={k: st.get(k) for k in ("frames", "nominal_fps", "real_fps", "fps_from_median", "cfr",
                                                       "exact_duplicates", "near_duplicates", "gaps")})

    def _analysis_failed(self, msg):
        self.ana_bar.hide()
        self.state.analysis_running = False
        self.state.analysis_error = msg
        self.state.changed.emit()

    def _hash_done(self, h):
        self.hash_bar.hide()
        if not h:
            return
        self.state.hashes = h
        self.file_lbl.setText(self.file_lbl.text().split("<br><span style='font-family")[0] +
                              f"<br><span style='font-family:Menlo,Consolas,monospace;font-size:10px'>SHA-256: "
                              f"{h['sha256']}</span>")
        self.case.log("Archivo abierto (solo lectura)", entrada=self.state.path, entrada_sha256=h["sha256"],
                      detalles={"md5": h["md5"], "tamaño_bytes": Path(self.state.path).stat().st_size})
        self.state.changed.emit()

    def verify_hash(self):
        if not self.state.sha256:
            return
        path, before = self.state.path, self.state.sha256

        def done(h):
            ok = h and h["sha256"] == before
            self.case.log("Verificación de integridad", entrada=path, entrada_sha256=h["sha256"] if h else None,
                          detalles={"sha256_al_abrir": before, "coincide": bool(ok)})
            (QMessageBox.information if ok else QMessageBox.critical)(
                self, "Integridad", "La huella coincide: el original no ha cambiado." if ok
                else "¡La huella NO coincide con la calculada al abrir!")

        run_with_progress(self, "Recalculando huella", file_hashes, path, on_done=done)

    # ================================================================== reproducción
    def _set_enabled(self, on: bool):
        for a in (self.a_frame, self.a_seq, self.a_cut, self.a_remux, self.a_enc):
            a.setEnabled(on)
        self.info_btn.setEnabled(on)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.hint.setGeometry(self.view.rect())

    def showEvent(self, e):
        super().showEvent(e)
        self.hint.setGeometry(self.view.rect())

    def _time(self) -> float | None:
        try:
            return self.p.time_pos
        except Exception:
            return None

    def current_frame(self) -> int:
        t = self._time()
        if t is None:
            return -1
        return self.state.index.frame_at(t)

    def _tick(self):
        if not self.state.path:
            return
        t = self._time()
        try:
            dur = self.p.duration or 0.0
            paused = self.p.pause
        except Exception:
            return
        self.play_btn.setText("▶" if paused else "⏸")
        if self.timeline.duration != dur:
            self.timeline.set_duration(dur)
        if t is None:
            return
        self.timeline.set_position(t)
        idx = self.state.index
        if self.state.is_image:
            self.frame_lbl.setText("Imagen fija")
            return
        st = media.start_time(self.state.info) if self.state.info else 0.0
        if len(idx):
            i = idx.frame_at(t)
            ftype = idx.types[i] if idx.types and i < len(idx.types) else ("I" if idx.is_key(i) else "")
            key = " clave" if idx.is_key(i) else ""
            d = idx.duration_of(i)
            dup = ""
            a = self.state.analysis
            if a and i < len(a.near_dup) and a.near_dup[i]:
                dup = "  ⚠ repetido" if a.exact_dup[i] else "  ⚠ sin cambios"
            exact = "" if idx.exact else " (índice provisional)"
            self.frame_lbl.setText(
                f"Fotograma {i:>6} / {len(idx) - 1}   ·   {human_time(t)}   ·   t = {t:.6f} s   ·   "
                f"PTS {t + st:.6f}   ·   duración {d * 1000:.2f} ms   ·   tipo {ftype}{key}{dup}{exact}")
        else:
            self.frame_lbl.setText(f"{human_time(t)}   ·   t = {t:.6f} s")

    def toggle_play(self):
        if self.state.path:
            self.p.pause = not self.p.pause

    def seek_abs(self, t: float):
        try:
            self.p.seek(t, "absolute", "exact")
        except Exception:
            pass

    def goto_frame(self, i: int):
        idx = self.state.index
        if not len(idx):
            return
        i = max(0, min(i, len(idx) - 1))
        self.p.pause = True
        self.seek_abs(idx.times[i])

    def step(self, n: int):
        if not self.state.path or self.state.is_image:
            return
        self.p.pause = True
        if not len(self.state.index):
            try:
                self.p.command("frame-step" if n > 0 else "frame-back-step")
            except Exception:
                pass
            return
        if n == 1:
            try:
                self.p.command("frame-step")
                return
            except Exception:
                pass
        self.goto_frame(self.current_frame() + n)

    def goto_dialog(self):
        n = len(self.state.index)
        if not n:
            return
        d = GotoDialog(n, self.current_frame(), self)
        if d.exec():
            self.goto_frame(d.spin.value())

    def mark_in(self):
        if len(self.state.index):
            self.in_f = self.current_frame()
            if self.out_f is not None and self.out_f < self.in_f:
                self.out_f = None
            self._update_range()

    def mark_out(self):
        if len(self.state.index):
            self.out_f = self.current_frame()
            if self.in_f is not None and self.in_f > self.out_f:
                self.in_f = None
            self._update_range()

    def clear_range(self):
        self.in_f = self.out_f = None
        self._update_range()

    def _range(self) -> tuple[int, int] | None:
        n = len(self.state.index)
        if not n or (self.in_f is None and self.out_f is None):
            return None
        return (self.in_f if self.in_f is not None else 0, self.out_f if self.out_f is not None else n - 1)

    def _update_range(self):
        r = self._range()
        idx = self.state.index
        if not r:
            self.timeline.set_range(None, None)
            self.range_lbl.setText("")
            return
        a, b = r
        ta, tb = idx.times[a], idx.times[b] + idx.duration_of(b)
        self.timeline.set_range(idx.times[a], tb)
        self.range_lbl.setText(f"Tramo: fotogramas {a}–{b} ({b - a + 1} fotogramas, {tb - ta:.3f} s)")

    def keyPressEvent(self, e):
        k, mod = e.key(), e.modifiers()
        big = bool(mod & Qt.ShiftModifier)
        if k == Qt.Key_Space:
            self.toggle_play()
        elif k == Qt.Key_Right:
            self.step(10 if big else 1)
        elif k == Qt.Key_Left:
            self.step(-10 if big else -1)
        elif k == Qt.Key_Up:
            self.seek_abs((self._time() or 0) + 1.0)
        elif k == Qt.Key_Down:
            self.seek_abs(max(0.0, (self._time() or 0) - 1.0))
        elif k == Qt.Key_Home:
            self.goto_frame(0)
        elif k == Qt.Key_End:
            self.goto_frame(len(self.state.index) - 1)
        elif k == Qt.Key_I:
            self.mark_in()
        elif k == Qt.Key_O:
            self.mark_out()
        else:
            super().keyPressEvent(e)

    # ================================================================== imagen
    def _apply_filters(self, *_):
        filters = []
        if self.histeq.isChecked():
            filters.append("lavfi=[histeq=strength=0.25]")
        if self.sharpen.value():
            amt = self.sharpen.value() / 10.0
            filters.append(f"lavfi=[unsharp=5:5:{amt:.2f}:5:5:0]")
        if self.gray.isChecked():
            filters.append("lavfi=[hue=s=0]")
        try:
            self.p.vf = ",".join(filters)
        except Exception as e:  # noqa: BLE001
            self.statusBar().showMessage(f"Filtro no disponible: {e}", 5000)

    def reset_adjust(self):
        for s in self.sliders.values():
            s.setValue(0)
        self.sharpen.setValue(0)
        self.histeq.setChecked(False)
        self.gray.setChecked(False)
        self.deint.setChecked(False)
        self.rot.setCurrentIndex(0)
        self.view.reset_view()

    def view_eq(self) -> tuple[int, int, int, int]:
        return tuple(self.sliders[k].value() for k in ("brightness", "contrast", "gamma", "saturation"))

    def _cursor_pos(self, pos):
        self.pix_lbl.setText(f"Píxel x={pos[0]} y={pos[1]}" if pos else "")

    # ================================================================== operaciones
    def _need_video(self) -> bool:
        if not self.state.path:
            return False
        if self.state.is_image:
            QMessageBox.information(self, APP_NAME, "Esta función es para vídeo. Para fotos use «Convertir fotos».")
            return False
        if not len(self.state.index):
            QMessageBox.information(self, APP_NAME, "Espere a que termine de leerse el archivo.")
            return False
        return True

    def show_info(self):
        if not self.state.path:
            return
        if self._info_dlg is None:
            self._info_dlg = InfoDialog(self.state, self.case, self)
        self._info_dlg.case = self.case
        self._info_dlg.refresh()
        self._info_dlg.show()
        self._info_dlg.raise_()

    def export_frame(self):
        if not self.state.path:
            return
        if self.state.is_image:
            self.photos()
            return
        if not self._need_video():
            return
        fmt, ok = QInputDialog.getItem(self, "Exportar fotograma", "Formato:", list(ops.IMAGE_FORMATS), 0, False)
        if not ok:
            return
        ext = ops.IMAGE_FORMATS[fmt]
        idx = self.state.index
        i = self.current_frame()
        t = idx.times[i]
        out = ops.unique_path(self.case.sub("fotogramas") / f"{Path(self.state.path).stem}_f{i:06d}{ext}")
        vs = media.main_video_stream(self.state.info or {}) or {}

        def done(res):
            sidecar = out.with_suffix(out.suffix + ".txt")
            from .hashing import sha256
            sidecar.write_text(
                f"Origen: {self.state.path}\nSHA-256 origen: {self.state.sha256}\nFotograma: {i}\n"
                f"Tiempo: {human_time(t)} ({t:.6f} s)\nImagen: {out.name}\nSHA-256 imagen: {sha256(str(out))}\n"
                f"Exportado: {datetime.now().astimezone().isoformat(timespec='seconds')}\n"
                f"Sin ajustes de imagen (fotograma original decodificado)\n", encoding="utf-8")
            res.outputs.append(str(sidecar))
            finish(self, self.case, self.state, "Exportación de fotograma", res, {"fotograma": i, "tiempo": t})

        run_with_progress(self, "Exportar fotograma",
                          lambda progress=None, cancelled=None: ops.export_frame(self.state.path, out, t,
                                                                                 idx.duration_of(i), vs.get("index")),
                          on_done=done)

    def export_sequence(self):
        if not self._need_video():
            return
        r = self._range()
        if not r:
            QMessageBox.information(self, "Exportar tramo", "Marque antes la entrada (I) y la salida (O) del tramo.")
            return
        a, b = r
        if b - a > 3000 and QMessageBox.question(self, "Exportar tramo",
                                                 f"Se van a crear {b - a + 1} imágenes. ¿Continuar?") != QMessageBox.Yes:
            return
        fmt, ok = QInputDialog.getItem(self, "Exportar tramo", "Formato:", list(ops.IMAGE_FORMATS), 0, False)
        if not ok:
            return
        ext = ops.IMAGE_FORMATS[fmt]
        idx = self.state.index
        stem = Path(self.state.path).stem
        out_dir = self.case.sub("fotogramas") / f"{stem}_f{a:06d}-f{b:06d}"
        out_dir.mkdir(parents=True, exist_ok=True)
        run_with_progress(self, "Exportar tramo como imágenes", ops.export_sequence, self.state.path, out_dir, stem,
                          ext, idx.times[a], idx.times[b], a, idx.duration_of(a),
                          on_done=lambda res: finish(self, self.case, self.state, "Exportación de secuencia", res,
                                                     {"desde": a, "hasta": b}))

    def cut(self):
        if not self._need_video():
            return
        r = self._range()
        if not r:
            QMessageBox.information(self, "Recortar", "Marque la entrada (I) y la salida (O) del tramo que quiere "
                                                      "guardar.")
            return
        CutDialog(self.state, self.case, r[0], r[1], self).exec()

    def remux(self):
        if self._need_video():
            RemuxDialog(self.state, self.case, self).exec()

    def encode(self):
        if not self._need_video():
            return
        r = self._range()
        rng = None
        if r:
            idx = self.state.index
            rng = (idx.times[r[0]], idx.times[r[1]] + idx.duration_of(r[1]))
        EncodeDialog(self.state, self.case, rng, self.view_eq(), self).exec()

    def photos(self):
        initial = [self.state.path] if self.state.is_image and self.state.path else []
        PhotoDialog(self.case, initial, self).exec()

    def show_log(self):
        LogDialog(self.case, self).exec()

    # ================================================================== ayuda
    def show_keys(self):
        QMessageBox.information(self, "Atajos de teclado", (
            "Espacio: reproducir / pausa\n← / →: fotograma anterior / siguiente\nMayús + ← / →: 10 fotogramas\n"
            "↑ / ↓: ±1 segundo\nInicio / Fin: primer / último fotograma\nCtrl+G: ir a un fotograma\n"
            "I / O: marcar entrada / salida del tramo\nCtrl+E: exportar fotograma\nCtrl+K: recortar sin pérdida\n"
            "F: ficha técnica\nRueda del ratón: zoom · Mayús+arrastrar: ampliar zona · Doble clic: ver todo"))

    def about(self):
        QMessageBox.about(self, APP_NAME, (
            f"<b>{APP_NAME} {APP_VERSION}</b><br>Reproductor, analizador y conversor de vídeo para peritos.<br><br>"
            f"Motor de vídeo: libmpv · FFmpeg {tools.ffmpeg_version()}<br>"
            f"exiftool: {tools.exiftool_version() or 'no incluido'}<br>"
            f"Configuración: {config_dir()}"))

    def closeEvent(self, e):
        jobs.cancel_all()
        self.timer.stop()
        self.view.shutdown()
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)
        super().closeEvent(e)
