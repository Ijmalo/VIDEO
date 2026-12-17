"""Jog/Shuttle (F7): rueda de avance fino fotograma a fotograma y lanzadera de velocidad proporcional que vuelve
al centro (y pausa) al soltarla."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDial, QHBoxLayout, QLabel, QSlider, QWidget

# velocidades de la lanzadera, de menor a mayor (en cada sentido)
SHUTTLE = [0.1, 0.25, 0.5, 1.0, 2.0, 4.0, 8.0]


def shuttle_speed(v: int) -> float:
    """Posición de la lanzadera (−100…100) → velocidad con signo (0 en la zona muerta central)."""
    if abs(v) < 8:
        return 0.0
    k = min(len(SHUTTLE) - 1, int((abs(v) - 8) / (92 / len(SHUTTLE))))
    return SHUTTLE[k] if v > 0 else -SHUTTLE[k]


class JogShuttle(QWidget):
    step = Signal(int)          # rueda: +1 / −1 fotograma por muesca
    shuttle = Signal(float)     # lanzadera: velocidad con signo; 0 al soltar

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.dial = QDial()
        self.dial.setWrapping(True)
        self.dial.setRange(0, 23)
        self.dial.setNotchesVisible(True)
        self.dial.setFixedSize(34, 34)
        self.dial.setToolTip("Jog: gire para avanzar o retroceder fotograma a fotograma")
        self.dial.setAccessibleName("Rueda de avance fino")
        self.dial.setFocusPolicy(Qt.TabFocus)
        self._last = 0
        self.dial.valueChanged.connect(self._dial)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(-100, 100)
        self.slider.setFixedWidth(110)
        self.slider.setToolTip("Shuttle: desplace a la derecha o a la izquierda; la velocidad crece con la distancia "
                               "y al soltar vuelve al centro y se detiene")
        self.slider.setAccessibleName("Lanzadera de velocidad")
        self.slider.setFocusPolicy(Qt.TabFocus)
        self.slider.valueChanged.connect(self._slide)
        self.slider.sliderReleased.connect(self.release)
        self.label = QLabel("")
        self.label.setMinimumWidth(42)
        for w in (self.dial, self.slider, self.label):
            lay.addWidget(w)
        self._speed = 0.0

    def _dial(self, v: int):
        d = v - self._last
        if d > 12:
            d -= 24
        elif d < -12:
            d += 24
        self._last = v
        if d:
            self.step.emit(1 if d > 0 else -1)

    def _slide(self, v: int):
        sp = shuttle_speed(v)
        if sp != self._speed:
            self._speed = sp
            self.label.setText("" if sp == 0 else f"{sp:+g}×")
            self.shuttle.emit(sp)

    def release(self):
        self.slider.blockSignals(True)
        self.slider.setValue(0)
        self.slider.blockSignals(False)
        self._speed = 0.0
        self.label.setText("")
        self.shuttle.emit(0.0)

    def keyReleaseEvent(self, e):
        if self.slider.hasFocus() and e.key() in (Qt.Key_Left, Qt.Key_Right) and not e.isAutoRepeat():
            self.release()
        super().keyReleaseEvent(e)
