"""Gráfico del intervalo entre fotogramas (Δt) de todo el vídeo.

Una cámara estable dibuja una línea plana; los picos son saltos o fotogramas perdidos y las zonas
rojas, fotogramas congelados (sin cambios respecto al anterior). Un clic pide saltar a ese fotograma.
"""
from __future__ import annotations

import statistics

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPalette, QPen
from PySide6.QtWidgets import QToolTip, QWidget

LINE = QColor("#4c8dff")
SPIKE = QColor("#f0a020")
FROZEN = QColor(214, 69, 69, 150)


class IntervalPlot(QWidget):
    frameRequested = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(130)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Intervalo entre fotogramas. Clic para ir a ese fotograma.")
        self.deltas: list[float] = []  # deltas[i] = t[i] - t[i-1]; deltas[0] = 0
        self.frozen: list[bool] = []
        self.median = 0.0
        self.top = 0.0

    # ------------------------------------------------------------------ datos
    def set_data(self, times: list[float], frozen: list[bool] | None = None):
        n = len(times)
        self.deltas = [0.0] + [times[i] - times[i - 1] for i in range(1, n)]
        self.frozen = list(frozen or [False] * n)[:n]
        pos = [d for d in self.deltas[1:] if d > 0]
        self.median = statistics.median(pos) if pos else 0.0
        if pos:
            srt = sorted(pos)
            p99 = srt[min(len(srt) - 1, int(len(srt) * 0.995))]
            biggest = srt[-1]
            # escala que deja ver tanto la línea normal como los saltos (sin que uno enorme aplaste todo)
            self.top = max(self.median * 2.5, min(biggest, max(p99, self.median) * 1.6)) * 1.08
        else:
            self.top = 0.0
        self.update()

    def is_spike(self, i: int) -> bool:
        return self.median > 0 and i > 0 and self.deltas[i] > self.median * 1.5

    # ------------------------------------------------------------------ geometría
    def _area(self) -> QRectF:
        return QRectF(62, 10, max(10, self.width() - 72), max(10, self.height() - 30))

    def frame_at_x(self, x: float) -> int | None:
        n = len(self.deltas)
        if not n:
            return None
        a = self._area()
        f = (x - a.left()) / a.width()
        return max(0, min(n - 1, int(round(f * (n - 1)))))

    def _bins(self, cols: int) -> list[tuple]:
        """Una columna por píxel (mín., máx., ¿salto?, ¿congelado?); se calcula una vez por tamaño."""
        key = (id(self.deltas), len(self.deltas), cols)
        if getattr(self, "_bins_key", None) == key:
            return self._bins_cache
        n, out = len(self.deltas), []
        lim = self.median * 1.5 if self.median > 0 else float("inf")
        per = n / cols
        for c in range(cols):
            i0 = max(1, int(c * per))
            i1 = min(n, max(i0 + 1, int((c + 1) * per)))
            seg = self.deltas[i0:i1]
            if not seg:
                continue
            fr = self.frozen[i0:i1]
            out.append((min(seg), max(seg), max(seg) > lim, any(fr)))
        self._bins_key, self._bins_cache = key, out
        return out

    # ------------------------------------------------------------------ dibujo
    def paintEvent(self, _):
        # colores del tema (claro u oscuro), no blanco fijo
        pal = self.palette()
        TEXT = pal.color(QPalette.WindowText)
        GRID = QColor(TEXT)
        GRID.setAlpha(45)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, False)
        a = self._area()
        p.fillRect(self.rect(), pal.color(QPalette.Base))
        n = len(self.deltas)
        if n < 2 or self.top <= 0:
            p.setPen(TEXT)
            p.drawText(self.rect(), Qt.AlignCenter, "Sin datos de intervalos (falta el análisis de fotogramas)")
            return
        # rejilla: 0, intervalo normal y el máximo de la escala
        p.setPen(QPen(GRID, 1))
        for v in (0.0, self.median, self.top):
            y = a.bottom() - v / self.top * a.height()
            p.drawLine(QPointF(a.left(), y), QPointF(a.right(), y))
            p.setPen(TEXT)
            p.drawText(QRectF(0, y - 8, a.left() - 4, 16), Qt.AlignRight | Qt.AlignVCenter, f"{v * 1000:.0f} ms" if v * 1000 >= 10 or v == 0 else f"{v * 1000:.1f} ms")
            p.setPen(QPen(GRID, 1))
        cols = max(1, int(a.width()))
        for c, (dmin, dmax, spike, frozen) in enumerate(self._bins(cols)):
            x = a.left() + c + 0.5
            if frozen:
                p.setPen(QPen(FROZEN, 1))
                p.drawLine(QPointF(x, a.top()), QPointF(x, a.bottom()))
            y1 = a.bottom() - min(dmax, self.top) / self.top * a.height()
            y0 = a.bottom() - min(dmin, self.top) / self.top * a.height()
            if spike:  # el salto se dibuja como una barra bien visible desde la línea normal
                ym = a.bottom() - min(self.median, self.top) / self.top * a.height()
                p.setPen(QPen(SPIKE, 3))
                p.drawLine(QPointF(x, max(ym, y0)), QPointF(x, y1))
                y1 = min(y0, ym)
            p.setPen(QPen(LINE, 1))
            p.drawLine(QPointF(x, y0), QPointF(x, min(y1, y0 - 1)))
        p.setPen(TEXT)
        p.drawText(QRectF(a.left(), a.bottom() + 2, a.width(), 16), Qt.AlignLeft, "fotograma 0")
        p.drawText(QRectF(a.left(), a.bottom() + 2, a.width(), 16), Qt.AlignRight, f"{n - 1}")
        p.drawText(QRectF(a.left(), a.bottom() + 2, a.width(), 16), Qt.AlignHCenter,
                   "línea azul: normal · ▮ naranja: salto o pérdida · ▒ rojo: congelado")

    # ------------------------------------------------------------------ ratón
    def mouseMoveEvent(self, e):
        i = self.frame_at_x(e.position().x())
        if i is None:
            return
        d = self.deltas[i]
        txt = f"Fotograma {i} · intervalo {d * 1000:.2f} ms"
        if self.is_spike(i):
            txt += f" (≈ {d / self.median:.1f}× lo normal)"
        if i < len(self.frozen) and self.frozen[i]:
            txt += " · congelado"
        near = self._nearest_spike(i)
        if near is not None and near != i:
            txt += f"\nSalto más cercano: fotograma {near} ({self.deltas[near] * 1000:.1f} ms)"
        QToolTip.showText(e.globalPosition().toPoint(), txt + "\nClic para ir a este fotograma", self)

    def _nearest_spike(self, i: int) -> int | None:
        a = self._area()
        r = max(1, int(len(self.deltas) / max(1.0, a.width()) * 3))
        near = [j for j in range(max(0, i - r), min(len(self.deltas), i + r + 1)) if self.is_spike(j)]
        return max(near, key=lambda j: self.deltas[j]) if near else None

    def mousePressEvent(self, e):
        # va exactamente al fotograma bajo el puntero (el mismo que anuncia la ayuda emergente)
        if e.button() != Qt.LeftButton:
            return
        i = self.frame_at_x(e.position().x())
        if i is not None:
            self.frameRequested.emit(i)
