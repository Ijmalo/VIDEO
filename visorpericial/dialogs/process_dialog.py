"""Recodificar y procesar: perfil, alcance, imagen (recorte, estabilizar, ruido, ajustes), tiempo
(velocidad, fps, invertir) y datos incrustados. Genera siempre un archivo derivado."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox, QTabWidget,
                               QVBoxLayout, QWidget)

from ..ui.decimal_spin import DecimalSpinBox
from .. import media, operations as ops
from ..services import aspect
from .save import ask_file
from ..glossary import explain
from ..media import human_time
from .ops_dialogs import SanitizeCheck, finish, run_with_progress


def _form_page() -> tuple[QWidget, QFormLayout]:
    w = QWidget()
    f = QFormLayout(w)
    return w, f


class ProcessDialog(QDialog):
    def __init__(self, state, case, rng: tuple[float, float, int] | None, view_filters: list[str],
                 visible_rect: tuple[int, int, int, int] | None, tmp_dir: Path, parent=None):
        super().__init__(parent)
        self.state, self.case, self.rng = state, case, rng
        self.view_filters, self.visible_rect, self.tmp_dir = view_filters, visible_rect, tmp_dir
        self.setWindowTitle("Recodificar y procesar")
        self.resize(620, 520)
        vs = media.main_video_stream(state.info or {}) or {}
        self.vw, self.vh = int(vs.get("width") or 0), int(vs.get("height") or 0)
        lay = QVBoxLayout(self)
        lbl = QLabel("Crea un archivo nuevo (derivado). El original no se modifica y todos los parámetros quedan "
                     "en el registro de custodia.")
        lbl.setWordWrap(True)
        lay.addWidget(lbl)
        tabs = QTabWidget()
        lay.addWidget(tabs, 1)

        # ---------------------------------------------------------------- general
        w, f = _form_page()
        self.preset = QComboBox()
        ops.register_hw_presets()
        self.preset.addItems(ops.available_presets())
        f.addRow("Perfil:", self.preset)
        from .ops_dialogs import ModeBar
        self.modebar = ModeBar(self.preset)
        f.addRow(self.modebar)
        self.range = QComboBox()
        self.range.addItem("Vídeo completo", False)
        if rng:
            self.range.addItem(f"Solo el tramo marcado ({human_time(rng[0])} – {human_time(rng[1])})", True)
            self.range.setCurrentIndex(1)
        f.addRow("Alcance:", self.range)
        self.scale = QComboBox()
        self.scale.addItems(list(ops.SCALES))
        f.addRow("Tamaño:", self.scale)
        from .ops_dialogs import VideoQualityRows
        self.qrows = VideoQualityRows(f)
        self.qrows.bind(self.preset)
        self._full = media.fnum((state.info or {}).get("format", {}).get("duration")) or 0.0
        self.audio = QComboBox()
        self.audio.addItem("Según el perfil", "preset")
        self.audio.addItem("Copiar sin recodificar (si no se cambia la velocidad)", "copy")
        self.audio.addItem("Sin audio", "none")
        f.addRow("Audio:", self.audio)
        tabs.addTab(w, "General")

        # ---------------------------------------------------------------- imagen
        w, f = _form_page()
        self.deint = QCheckBox("Desentrelazar (cámaras analógicas, DVR)")
        self.deint.setToolTip(explain("Desentrelazar"))
        f.addRow(self.deint)
        self.crop_on = QCheckBox("Recortar la imagen")
        f.addRow(self.crop_on)
        grid = QGridLayout()
        self.crop_sp = []
        for i, (name, mx, val) in enumerate((("Ancho", self.vw, self.vw), ("Alto", self.vh, self.vh),
                                             ("X", self.vw, 0), ("Y", self.vh, 0))):
            sp = QSpinBox()
            sp.setRange(0 if i >= 2 else 16, max(16, mx))
            sp.setValue(val)
            sp.setSuffix(" px")
            grid.addWidget(QLabel(name), i // 2, (i % 2) * 2)
            grid.addWidget(sp, i // 2, (i % 2) * 2 + 1)
            self.crop_sp.append(sp)
        cw = QWidget()
        cw.setLayout(grid)
        f.addRow(cw)
        self.crop_eff = QLabel()
        self.crop_eff.setObjectName("muted")
        self.crop_eff.setWordWrap(True)
        f.addRow(self.crop_eff)
        for sp in self.crop_sp:
            sp.valueChanged.connect(self._crop_limits)
        self.crop_on.toggled.connect(self._crop_limits)
        self._crop_limits()
        use_zoom = QPushButton("Usar la zona ampliada en el visor")
        use_zoom.setEnabled(visible_rect is not None)
        use_zoom.setToolTip("Recorta exactamente lo que se ve ahora en pantalla con el zoom")
        use_zoom.clicked.connect(self.use_visible)
        f.addRow(use_zoom)
        self.stab = QComboBox()
        self.stab.addItems(list(ops.STABILIZE))
        self.stab.setToolTip(explain("Estabilizar"))
        f.addRow("Estabilizar:", self.stab)
        self.denoise = QComboBox()
        self.denoise.addItems(list(ops.DENOISE))
        self.denoise.setToolTip(explain("Reducir ruido"))
        f.addRow("Reducir ruido:", self.denoise)
        cpu_note = QLabel("Estabilizar, reducir ruido e invertir solo existen para el procesador: con ellos el "
                          "proceso tarda bastante más, en cualquier modo.")
        cpu_note.setObjectName("muted")
        cpu_note.setWordWrap(True)
        f.addRow(cpu_note)
        self.apply_view = QCheckBox("Aplicar los ajustes de imagen del visor (brillo, niveles, curva, nitidez…)")
        self.apply_view.setEnabled(bool(view_filters))
        self.apply_view.setChecked(False)
        f.addRow(self.apply_view)
        tabs.addTab(w, "Imagen")

        # ---------------------------------------------------------------- tiempo
        w, f = _form_page()
        self.speed = QComboBox()
        self.speed.addItems(list(ops.SPEEDS))
        f.addRow("Velocidad:", self.speed)
        self.fps_mode = QComboBox()
        for k, v in ops.FPS_MODES.items():
            self.fps_mode.addItem(k, v)
        self.fps_mode.setToolTip(explain("fps") + "\n\n" + explain("Interpolar"))
        f.addRow("Fotogramas por segundo:", self.fps_mode)
        self.fps = DecimalSpinBox()
        self.fps.setRange(1, 240)
        self.fps.setDecimals(3)
        nominal = media.parse_rate(vs.get("avg_frame_rate")) or 25.0
        self.fps.setValue(round(nominal, 3))
        self.fps.setEnabled(False)
        self.fps_mode.currentIndexChanged.connect(lambda _: self.fps.setEnabled(bool(self.fps_mode.currentData())))
        f.addRow("Nueva frecuencia:", self.fps)
        self.reverse = QCheckBox("Invertir (reproducir hacia atrás). Úselo solo con tramos cortos.")
        f.addRow(self.reverse)
        note = QLabel("La cámara lenta no inventa información: repite o mezcla los fotogramas existentes. "
                      "La interpolación crea fotogramas que no existían y no debe usarse como prueba.")
        note.setObjectName("muted")
        note.setWordWrap(True)
        f.addRow(note)
        tabs.addTab(w, "Tiempo")

        # ---------------------------------------------------------------- datos incrustados
        w, f = _form_page()
        self.ov = {}
        for key, label in (("tiempo", "Tiempo del original (hh:mm:ss.mmm)"), ("fotograma", "Número de fotograma"),
                           ("archivo", "Nombre del archivo original"), ("texto", "Texto libre")):
            cb = QCheckBox(label)
            self.ov[key] = cb
            f.addRow(cb)
        self.ov_text = QLineEdit()
        self.ov_text.setPlaceholderText("p. ej. Atestado 123/2026 · Cámara 2")
        self.ov_text.textChanged.connect(lambda t: self.ov["texto"].setChecked(bool(t.strip())))
        f.addRow("Texto:", self.ov_text)
        self.ov_pos = QComboBox()
        self.ov_pos.addItems(list(ops.OVERLAY_POS))
        f.addRow("Posición:", self.ov_pos)
        self.ov_size = QSpinBox()
        self.ov_size.setRange(0, 200)
        self.ov_size.setSpecialValueText("Automático")
        f.addRow("Tamaño de letra:", self.ov_size)
        w.setToolTip(explain("Datos incrustados"))
        if not ops.has_filter("drawtext"):
            # este FFmpeg no puede escribir texto en el vídeo: la pestaña queda desactivada y se explica
            for wdg in list(self.ov.values()) + [self.ov_text, self.ov_pos, self.ov_size]:
                wdg.setEnabled(False)
            miss = QLabel("El FFmpeg incluido en este equipo no tiene el filtro de texto (drawtext), así que no "
                          "puede incrustar datos en el vídeo.")
            miss.setWordWrap(True)
            f.addRow(miss)
        tabs.addTab(w, "Datos incrustados")

        # la estimación del peso sigue al alcance, recorte, tamaño, velocidad y audio (N-03)
        for sig in (self.range.currentIndexChanged, self.scale.currentIndexChanged, self.speed.currentIndexChanged,
                    self.audio.currentIndexChanged, self.crop_on.toggled):
            sig.connect(self._update_estimate)
        for sp in self.crop_sp:
            sp.valueChanged.connect(self._update_estimate)
        self._update_estimate()

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Procesar")
        bb.accepted.connect(self.go)
        bb.rejected.connect(self.reject)
        row = QHBoxLayout()
        row.addWidget(SanitizeCheck(), 1)  # «Limpiar metadatos», común a todas las exportaciones
        row.addWidget(bb)
        lay.addLayout(row)

    def out_geometry(self) -> tuple[float, int, int, bool]:
        """Duración, ancho, alto y audio del archivo que saldrá, para la estimación del peso."""
        dur = (self.rng[1] - self.rng[0]) if (self.rng and self.range.currentData()) else self._full
        speed = ops.SPEEDS.get(self.speed.currentText()) or 1.0
        dur = dur / speed
        w, h = self.vw, self.vh
        r = self._crop_rect() if self.crop_on.isChecked() else None
        if r:
            w, h = r[0], r[1]
        sc = ops.SCALES.get(self.scale.currentText())
        if w and h and isinstance(sc, int) and sc < w:
            w, h = sc, round(h * sc / w)
        elif w and h and isinstance(sc, float):
            w, h = int(w * sc) // 2 * 2, round(h * sc)
        audio = self.audio.currentData() != "none" and speed >= 0.25
        return dur, w, h, audio

    def _update_estimate(self, *_):
        self.qrows.set_source(*self.out_geometry())

    def use_visible(self):
        if not self.visible_rect:
            return
        w, h, x, y = self.visible_rect
        sw, sh, sx, sy = self.crop_sp
        for sp, v in ((sx, x), (sy, y), (sw, w), (sh, h)):  # primero la posición: limita el tamaño máximo
            sp.setValue(v)
        self.crop_on.setChecked(True)

    def _crop_rect(self) -> tuple[int, int, int, int] | None:
        """Rectángulo que se aplicará de verdad (pares, dentro de la imagen), o None si no es válido."""
        w, h, x, y = (sp.value() for sp in self.crop_sp)
        x, y = x // 2 * 2, y // 2 * 2
        w, h = min(w, self.vw - x) // 2 * 2, min(h, self.vh - y) // 2 * 2
        if w < 16 or h < 16:
            return None
        return w, h, x, y

    def _crop_limits(self, *_):
        """Ancho/alto máximos según la posición, y la posición máxima según el tamaño mínimo (16 px)."""
        sw, sh, sx, sy = self.crop_sp
        for sp in self.crop_sp:
            sp.blockSignals(True)
        sx.setMaximum(max(0, self.vw - 16))
        sy.setMaximum(max(0, self.vh - 16))
        sw.setMaximum(max(16, self.vw - sx.value()))
        sh.setMaximum(max(16, self.vh - sy.value()))
        for sp in self.crop_sp:
            sp.blockSignals(False)
        r = self._crop_rect()
        if not self.crop_on.isChecked():
            self.crop_eff.setText("")
        elif r is None:
            self.crop_eff.setText("⚠ Recorte no válido: debe quedar al menos 16 × 16 px dentro de la imagen.")
        else:
            w, h, x, y = r
            self.crop_eff.setText(f"Se recortará: {w} × {h} px desde ({x}, {y}) hasta ({x + w}, {y + h}) "
                                  f"de {self.vw} × {self.vh} px (medidas pares, como exige el vídeo).")

    def processing(self, start: float | None, start_frame: int) -> ops.Processing:
        crop = None
        if self.crop_on.isChecked():
            r = self._crop_rect()
            if r is None:
                raise ValueError("El recorte no es válido: debe quedar al menos 16 × 16 px dentro de la imagen.")
            if (r[0], r[1]) != (self.vw, self.vh):
                crop = r
        return ops.Processing(
            deinterlace=self.deint.isChecked(), crop=crop, scale=self.scale.currentText(),
            stabilize=self.stab.currentText(), denoise=self.denoise.currentText(),
            view_filters=list(self.view_filters) if self.apply_view.isChecked() else None,
            speed=ops.SPEEDS[self.speed.currentText()],
            fps=self.fps.value() if self.fps_mode.currentData() else None, fps_mode=self.fps_mode.currentData(),
            reverse=self.reverse.isChecked(),
            overlay=[k for k, cb in self.ov.items() if cb.isChecked()] or None,
            overlay_text=self.ov_text.text(), overlay_pos=self.ov_pos.currentText(), overlay_size=self.ov_size.value(),
            sar=aspect.sar(self.state.info, getattr(self.parent(), "aspect", "")),
            start_offset=start or 0.0, start_frame=start_frame, file_name=Path(self.state.path).name,
            **self.qrows.values())

    def go(self):
        preset = self.preset.currentText()
        p = ops.ENCODE_PRESETS[preset]
        use_rng = bool(self.range.currentData() and self.rng)
        start, end = (self.rng[0], self.rng[1]) if use_rng else (None, None)
        start_frame = self.rng[2] if use_rng else 0
        if self.reverse.isChecked():
            # invertir guarda en memoria TODOS los fotogramas del tramo sin comprimir: se calcula cuánto y se
            # avisa antes de bloquear el equipo (auditoría 0.11.1, F-08)
            gb = reverse_memory_gb(self.state.info or {}, start, end)
            if gb > 1.5:
                from PySide6.QtWidgets import QMessageBox
                if QMessageBox.question(
                        self, "Invertir",
                        f"Invertir {'este tramo' if use_rng else 'el vídeo completo'} necesita unos {gb:.0f} GB de "
                        "memoria (todos los fotogramas sin comprimir). Si el equipo no tiene tanta, se quedará "
                        "bloqueado.\n\nMarque un tramo más corto o reduzca el tamaño. ¿Continuar igualmente?") \
                        != QMessageBox.Yes:
                    return
        try:
            pr = self.processing(start, start_frame)
        except ValueError as e:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(self, "Recorte", str(e))
            return
        tag = preset.split(" ")[0].replace(".", "").replace("/", "").lower()
        extra = "_procesado" if pr.describe().keys() - {"scale", "start_offset", "start_frame", "file_name"} else ""
        out = ask_file(self, self.case.sub("recodificados") / f"{Path(self.state.path).stem}_{tag}{extra}{p['ext']}",
                       "Guardar vídeo procesado", [self.state.path])
        if out is None:
            return
        dur = media.fnum((self.state.info or {}).get("format", {}).get("duration"))
        details = {"perfil": preset, "tramo": [start, end] if use_rng else None, "audio": self.audio.currentData(),
                   "procesado": pr.describe()}
        parent, case, state = self.parent(), self.case, self.state
        self.accept()
        details["modo"] = ops.MODE_NAMES[self.modebar.mode]
        run_with_progress(parent, "Procesar vídeo", ops.in_mode(ops.encode, self.modebar.mode), state.path, out,
                          preset, start, end,
                          audio=self.audio.currentData(), duration=dur, processing=pr, tmp_dir=self.tmp_dir,
                          on_done=lambda r, _s=state.source(): finish(parent, case, _s, "Recodificación (derivado)", r, details))


def reverse_memory_gb(info: dict, start: float | None, end: float | None) -> float:
    """Memoria aproximada (GB) que necesita invertir un tramo: ancho × alto × 1,5 bytes (YUV 4:2:0) por
    fotograma × fotogramas del tramo."""
    vs = media.main_video_stream(info) or {}
    w, h = int(vs.get("width") or 1920), int(vs.get("height") or 1080)
    try:
        n, _, d = str(vs.get("avg_frame_rate") or "30/1").partition("/")
        fps = float(n) / float(d or 1) or 30.0
    except (ValueError, ZeroDivisionError):
        fps = 30.0
    dur = (end - start) if (start is not None and end is not None) else \
        (media.fnum((info.get("format") or {}).get("duration")) or 0.0)
    return w * h * 1.5 * fps * dur / 1024 ** 3
