"""Línea de tiempo con cabezal, marcas de entrada/salida y fotogramas clave."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget


class Timeline(QWidget):
    seekRequested = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(38)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMouseTracking(True)
        self.duration = 0.0
        self.position = 0.0
        self.in_t: float | None = None
        self.out_t: float | None = None
        self.key_times: list[float] = []
        self.marks: list[float] = []  # fotogramas repetidos/saltos (opcional)
        self._hover: float | None = None
        self._dragging = False

    def set_duration(self, d: float):
        self.duration = max(0.0, d or 0.0)
        self.update()

    def set_position(self, t: float):
        self.position = t or 0.0
        self.update()

    def set_range(self, a: float | None, b: float | None):
        self.in_t, self.out_t = a, b
        self.update()

    def set_keyframes(self, times: list[float]):
        self.key_times = times
        self.update()

    def set_marks(self, times: list[float]):
        self.marks = times
        self.update()

    def _x(self, t: float) -> float:
        m = 8
        return m + (self.width() - 2 * m) * (t / self.duration if self.duration else 0)

    def _t(self, x: float) -> float:
        m = 8
        if not self.duration:
            return 0.0
        return max(0.0, min(self.duration, (x - m) / max(1, self.width() - 2 * m) * self.duration))

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        h = self.height()
        track = QRectF(8, h / 2 - 5, self.width() - 16, 10)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(60, 60, 66))
        p.drawRoundedRect(track, 4, 4)
        if self.duration:
            # rango de entrada/salida
            if self.in_t is not None or self.out_t is not None:
                a = self.in_t if self.in_t is not None else 0.0
                b = self.out_t if self.out_t is not None else self.duration
                p.setBrush(QColor(255, 170, 0, 150))
                p.drawRect(QRectF(self._x(a), track.top() - 3, max(2, self._x(b) - self._x(a)), track.height() + 6))
            # progreso
            p.setBrush(QColor(40, 140, 255))
            p.drawRoundedRect(QRectF(track.left(), track.top(), self._x(self.position) - track.left(), track.height()), 4, 4)
            # fotogramas clave
            if self.key_times and len(self.key_times) < 4000:
                p.setPen(QPen(QColor(220, 220, 220, 120), 1))
                for t in self.key_times:
                    x = self._x(t)
                    p.drawLine(int(x), int(track.bottom() + 2), int(x), int(track.bottom() + 6))
            if self.marks:
                p.setPen(QPen(QColor(255, 70, 70, 200), 1))
                for t in self.marks[:5000]:
                    x = self._x(t)
                    p.drawLine(int(x), int(track.top() - 6), int(x), int(track.top() - 2))
            # cabezal
            x = self._x(self.position)
            p.setPen(QPen(QColor(255, 255, 255), 2))
            p.drawLine(int(x), 2, int(x), h - 2)
            if self._hover is not None:
                p.setPen(QPen(QColor(255, 255, 255, 90), 1))
                hx = self._x(self._hover)
                p.drawLine(int(hx), 4, int(hx), h - 4)
        p.end()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.duration:
            self._dragging = True
            self.seekRequested.emit(self._t(e.position().x()))

    def mouseMoveEvent(self, e):
        self._hover = self._t(e.position().x()) if self.duration else None
        if self.duration:
            from .media import human_time
            self.setToolTip(human_time(self._hover))
        if self._dragging:
            self.seekRequested.emit(self._t(e.position().x()))
        self.update()

    def mouseReleaseEvent(self, e):
        self._dragging = False

    def leaveEvent(self, e):
        self._hover = None
        self.update()
