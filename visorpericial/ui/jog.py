"""Jog/Shuttle (F7): rueda de avance fino fotograma a fotograma y lanzadera de velocidad proporcional que vuelve
al centro (y pausa) al soltarla."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSlider, QWidget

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


class JogWheel(QWidget):
    """Rueda de avance fino dibujada como una cinta horizontal con marcas: se arrastra a izquierda o derecha (con
    el ratón o el trackpad) y cada 8 píxeles es un fotograma. También con la rueda del ratón y con ← →. Sustituye
    al QDial (pomo en relieve de manejo errático: había que describir círculos de 17 px; auditoría 0.11.1, U-02).
    Conserva la interfaz del QDial que se usaba: valor de 0 a 23 que da la vuelta y `valueChanged`."""
    valueChanged = Signal(int)
    PX = 8  # píxeles de arrastre por fotograma

    def __init__(self, parent=None):
        super().__init__(parent)
        self._v = 0
        self._n = 24
        self._drag_x: float | None = None
        self._acc = 0.0
        self._wheel = 0
        self._phase = 0.0  # desplazamiento visual de las marcas
        self.setFixedSize(72, 26)
        self.setCursor(Qt.SizeHorCursor)
        self.setFocusPolicy(Qt.TabFocus)

    # interfaz compatible con QDial
    def setWrapping(self, _on: bool):
        pass

    def setRange(self, lo: int, hi: int):
        self._n = hi - lo + 1

    def setNotchesVisible(self, _on: bool):
        pass

    def value(self) -> int:
        return self._v

    def setValue(self, v: int):
        v = int(v) % self._n
        if v != self._v:
            old = self._v
            self._v = v
            d = v - old
            if d > self._n // 2:
                d -= self._n
            elif d < -self._n // 2:
                d += self._n
            self._phase = (self._phase + d * self.PX) % 64
            self.update()
            self.valueChanged.emit(v)

    def _steps(self, k: int):
        if k:
            self.setValue(self._v + k)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag_x = e.position().x()
            self._acc = 0.0
            self.update()

    def mouseMoveEvent(self, e):
        if self._drag_x is None:
            return
        x = e.position().x()
        self._acc += x - self._drag_x
        self._drag_x = x
        k = int(self._acc / self.PX)
        if k:
            self._acc -= k * self.PX
            # de uno en uno: cada paso es un fotograma y la ventana los recibe todos
            for _ in range(abs(k)):
                self._steps(1 if k > 0 else -1)

    def mouseReleaseEvent(self, _e):
        self._drag_x = None
        self.update()

    def wheelEvent(self, e):
        d = e.angleDelta().x() or e.angleDelta().y()
        self._wheel += d
        while abs(self._wheel) >= 120:
            s = 1 if self._wheel > 0 else -1
            self._wheel -= 120 * s
            self._steps(s)
        e.accept()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Right, Qt.Key_Up):
            self._steps(1)
        elif e.key() in (Qt.Key_Left, Qt.Key_Down):
            self._steps(-1)
        else:
            super().keyPressEvent(e)

    def paintEvent(self, _e):
        from . import theme
        c = theme.colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        g = QLinearGradient(r.topLeft(), r.topRight())
        base = QColor(c["panel2"])
        g.setColorAt(0.0, base.darker(140))
        g.setColorAt(0.5, base.lighter(115))
        g.setColorAt(1.0, base.darker(140))
        p.setPen(QPen(QColor(c["accent"] if (self.hasFocus() or self._drag_x is not None) else c["border"]), 1))
        p.setBrush(g)
        p.drawRoundedRect(r, 6, 6)
        p.setClipRect(r.adjusted(2, 2, -2, -2))
        mid = r.center().x()
        x = r.left() - 64 + self._phase
        while x < r.right() + 8:
            # las marcas se aprietan hacia los bordes (efecto de rueda) y se apagan
            dist = abs(x - mid) / (r.width() / 2)
            a = max(0, int(200 * (1 - dist ** 2)))
            if a:
                col = QColor(c["text"])
                col.setAlpha(a)
                p.setPen(QPen(col, 1))
                p.drawLine(QPointF(x, r.top() + 6), QPointF(x, r.bottom() - 6))
            x += self.PX
        p.setPen(QPen(QColor(c["accent"]), 2))
        p.drawLine(QPointF(mid, r.top() + 3), QPointF(mid, r.bottom() - 3))
        p.end()


class JogShuttle(QWidget):
    step = Signal(int)          # rueda: fotogramas con signo (una muesca = 1)
    shuttle = Signal(float)     # lanzadera: velocidad con signo; 0 al soltar

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.dial = JogWheel()
        self.dial.setRange(0, 23)
        self.dial.setToolTip("Jog: arrastre a la derecha o a la izquierda (o use la rueda) para avanzar o "
                             "retroceder fotograma a fotograma")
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
