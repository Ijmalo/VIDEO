"""Botón que abre un menú, con su flecha dibujada (0.16.2).

La flecha era el símbolo «▾» dentro del texto. La letra de Windows (Segoe UI) no lo tiene, y buscarlo obligaba a cargar
todas las letras instaladas: cerca de medio segundo de cada arranque."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPolygonF
from PySide6.QtWidgets import QToolButton

from . import theme


class MenuButton(QToolButton):
    ARROW = 7   # ancho de la flecha
    ROOM = 4    # lo que se ensancha el botón para ella

    def _arrow(self) -> bool:
        return bool(self.text()) and self.toolButtonStyle() != Qt.ToolButtonIconOnly

    def sizeHint(self) -> QSize:
        s = super().sizeHint()
        return s + QSize(self.ROOM, 0) if self._arrow() else s

    def minimumSizeHint(self) -> QSize:
        s = super().minimumSizeHint()
        return s + QSize(self.ROOM, 0) if self._arrow() else s

    def paintEvent(self, e):
        super().paintEvent(e)
        if not self._arrow():
            return
        c = theme.colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(c["text"] if self.isEnabled() else c["muted"]))
        x, y, a = self.width() - self.ARROW - 8.0, self.height() / 2 - 1.5, self.ARROW
        p.drawPolygon(QPolygonF([QPointF(x, y), QPointF(x + a, y), QPointF(x + a / 2, y + a / 2 + 0.5)]))
        p.end()
