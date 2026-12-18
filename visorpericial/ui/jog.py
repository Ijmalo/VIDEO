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


class _SpringSlider(QSlider):
    """Deslizador con muelle: cualquier forma de soltarlo (ratón sobre el asa o sobre el carril, tecla, pérdida
    de foco, ocultación) lo devuelve al centro (auditoría 0.10.1, V05: un clic en el carril o la tecla Fin lo
    dejaban desplazado y el vídeo seguía a 0,1× o a 8×)."""

    def __init__(self, on_release):
        super().__init__(Qt.Horizontal)
        self._on_release = on_release

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        self._on_release()

    def keyReleaseEvent(self, e):
        super().keyReleaseEvent(e)
        if not e.isAutoRepeat():
            self._on_release()

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        if self.value():
            self._on_release()

    def hideEvent(self, e):
        super().hideEvent(e)
        if self.value():
            self._on_release()

    def wheelEvent(self, e):
        e.ignore()  # la rueda del ratón no deja la lanzadera desplazada (sin soltar no hay vuelta al centro)


class JogShuttle(QWidget):
    step = Signal(int)          # rueda: fotogramas con signo (una muesca = 1)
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
        self.slider = _SpringSlider(self.release)
        self.slider.setRange(-100, 100)
        self.slider.setFixedWidth(110)
        self.slider.setToolTip("Shuttle: desplace a la derecha o a la izquierda; la velocidad crece con la distancia "
                               "y al soltar vuelve al centro y se detiene")
        self.slider.setAccessibleName("Lanzadera de velocidad")
        self.slider.setFocusPolicy(Qt.TabFocus)
        self.slider.valueChanged.connect(self._slide)
        self.label = QLabel("")
        self.label.setMinimumWidth(42)
        for w in (self.dial, self.slider, self.label):
            lay.addWidget(w)
        self._speed = 0.0

    def _dial(self, v: int):
        # el giro completo, por el camino más corto de la rueda (24 muescas): de 0 a 5 son +5 y de 23 a 0, +1
        d = v - self._last
        if d > 12:
            d -= 24
        elif d < -12:
            d += 24
        self._last = v
        if d:
            self.step.emit(d)

    def _slide(self, v: int):
        sp = shuttle_speed(v)
        if sp != self._speed:
            self._speed = sp
            self.label.setText("" if sp == 0 else f"{sp:+g}×")
            self.shuttle.emit(sp)

    def release(self):
        """Vuelve al centro y pide pausa (velocidad 0)."""
        if self.slider.isSliderDown():
            return  # se sigue arrastrando
        was = self._speed != 0 or self.slider.value() != 0
        self.reset()
        if was:
            self.shuttle.emit(0.0)

    def reset(self):
        """Centro sin avisar (cambio de documento: la ventana ya restablece velocidad y sentido)."""
        self.slider.blockSignals(True)
        self.slider.setValue(0)
        self.slider.blockSignals(False)
        self._speed = 0.0
        self.label.setText("")
