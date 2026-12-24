"""Buscar los momentos con movimiento: actividad a lo largo del vídeo y lista de tramos (0.16.0)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QPushButton, QSplitter, QVBoxLayout)

from ..media import human_time
from ..services import motion
from ..ui import theme
from ..ui.time_plot import Series, TimePlot

LEVELS = (("alta", "Alta: también cosas pequeñas o lejanas"), ("media", "Media"), ("baja", "Baja: solo lo grande o cercano"))
LONG = 20 * 60   # a partir de aquí se propone la búsqueda rápida


class MotionOptions(QDialog):
    """Qué buscar, antes de empezar."""

    def __init__(self, parent, duration: float, zoomed: bool):
        super().__init__(parent)
        self.setWindowTitle("Buscar momentos con movimiento")
        lay = QVBoxLayout(self)
        intro = QLabel("Para grabaciones largas de una cámara fija: encuentra los momentos en que algo se mueve, para no tener "
                       "que verla entera.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        form = QFormLayout()
        self.mode = QComboBox()
        self.mode.addItem("Completa: 5 imágenes por segundo", False)
        self.mode.addItem("Rápida: solo fotogramas clave (puede saltarse algo breve)", True)
        self.mode.setCurrentIndex(1 if duration > LONG else 0)
        form.addRow("Búsqueda:", self.mode)
        self.zone = QCheckBox("Solo en la zona ampliada que se ve en pantalla" if zoomed else
                              "Solo en una zona (amplíela antes con la rueda o con Mayús + arrastrar)")
        self.zone.setEnabled(zoomed)
        self.zone.setChecked(zoomed)
        form.addRow("Zona:", self.zone)
        lay.addLayout(form)
        bb = QDialogButtonBox()
        bb.addButton("Buscar", QDialogButtonBox.AcceptRole)
        bb.addButton("Cancelar", QDialogButtonBox.RejectRole)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)


class MotionDialog(QDialog):
    def __init__(self, win, act, path: str):
        super().__init__(win)
        self.win, self.act, self.path = win, act, path
        self.found: list[tuple[float, float]] = []
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle(f"Momentos con movimiento: {Path(path).name}")
        self.resize(760, 480)
        lay = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(QLabel("Sensibilidad:"))
        self.level = QComboBox()
        for key, text in LEVELS:
            self.level.addItem(text, key)
        saved = str(win.settings.value("motion/level", "alta"))
        self.level.setCurrentIndex(max(0, self.level.findData(saved)))
        self.level.currentIndexChanged.connect(lambda _i: (win.settings.setValue("motion/level", self.level.currentData()),
                                                           self.update_spans()))
        row.addWidget(self.level)
        row.addStretch(1)
        self.count = QLabel()
        row.addWidget(self.count)
        lay.addLayout(row)
        split = QSplitter(Qt.Vertical)
        self.plot = TimePlot()
        self.plot.timeRequested.connect(win.seek_abs)
        split.addWidget(self.plot)
        self.list = QListWidget()
        self.list.setToolTip("Un clic lleva al inicio de ese momento")
        self.list.itemClicked.connect(self._go)
        self.list.itemActivated.connect(self._go)
        split.addWidget(self.list)
        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 3)
        lay.addWidget(split, 1)
        text = act.notes + ["Es una ayuda para saber dónde mirar, no una prueba de que en el resto no ocurra nada: un "
                            "movimiento muy pequeño, lento o tapado puede no detectarse."
                            + (" La búsqueda rápida, además, puede saltarse lo que dure menos de dos o tres segundos."
                               if act.fast else "")]
        note = QLabel("\n".join(text))
        note.setWordWrap(True)
        note.setObjectName("muted")
        lay.addWidget(note)
        row = QHBoxLayout()
        row.addStretch(1)
        self.buttons = []
        for text, tip, slot in (
                ("Marcadores al inicio de cada uno", "Añade un marcador temporal en el inicio de cada momento", self._markers),
                ("Añadir a los segmentos", "Pone cada momento en la lista de segmentos, para exportarlos juntos o por separado",
                 self._segments)):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setAutoDefault(False)
            b.clicked.connect(slot)
            row.addWidget(b)
            self.buttons.append(b)
        lay.addLayout(row)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(100)
        self.update_spans()

    def update_spans(self):
        thr = motion.LEVELS[self.level.currentData()]
        self.found = self.act.spans(thr)
        c = theme.colors()
        self.plot.set_data([Series("Parte de la imagen que cambia", "%", c["accent"], self.act.ts, self.act.vs, 2, line=thr)],
                           self.win.duration_seconds(), self.found)
        self.list.clear()
        for a, b in self.found:
            it = QListWidgetItem(f"{human_time(a)}  a  {human_time(b)}     ({b - a:.1f} s)")
            it.setData(Qt.UserRole, a)
            self.list.addItem(it)
        total = sum(b - a for a, b in self.found)
        self.count.setText(f"{len(self.found)} momentos, {human_time(total)[:8]} en total" if self.found else
                           "No se ha encontrado movimiento con esta sensibilidad")
        for b in self.buttons:
            b.setEnabled(bool(self.found))
        self.win.show_motion(self.path, self.found)

    def refresh(self):
        if self.win.state.path != self.path:
            self.close()
            return
        self.plot.set_time(self.win.current_time())

    def _go(self, it):
        self.win.seek_abs(it.data(Qt.UserRole))

    def _markers(self):
        self.win.motion_to_markers(self.path, self.found)

    def _segments(self):
        self.win.motion_to_segments(self.path, self.found)
