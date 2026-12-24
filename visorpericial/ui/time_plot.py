"""Gráfico de uno o varios valores a lo largo del vídeo, con el instante que se está viendo (0.16.0).

Lo usan los datos de la cámara (velocidad, aceleración) y la búsqueda de movimiento. Un clic pide ir a ese instante."""
from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass, field

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from . import theme

LEFT = 46


@dataclass
class Series:
    name: str
    unit: str
    color: str
    ts: list[float]
    vs: list[float]
    decimals: int = 0
    gap: float = 5.0            # con más segundos sin datos, la línea se corta
    line: float | None = None   # valor de referencia (umbral)
    top: float = field(default=0.0)

    def __post_init__(self):
        peak = max([abs(v) for v in self.vs] + [self.line or 0.0, 1e-9])
        step = 10 ** (len(str(int(peak))) - 1) if peak >= 1 else 0.1
        while step * 4 < peak:
            step *= 2
        self.top = max(step * -(-peak // step), step)


class TimePlot(QWidget):
    timeRequested = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.series: list[Series] = []
        self.spans: list[tuple[float, float]] = []   # tramos destacados
        self.duration = 0.0
        self.now: float | None = None
        self.setMinimumHeight(120)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)

    def set_data(self, series: list[Series], duration: float, spans=None):
        self.series = [s for s in series if s.ts]
        self.duration = max([duration or 0.0] + [s.ts[-1] for s in self.series])
        self.spans = list(spans or [])
        self.setMinimumHeight(max(120, 96 * len(self.series)))
        self.update()

    def set_time(self, t: float | None):
        if t != self.now:
            self.now = t
            self.update()

    # ---- geometría: un carril por valor
    def _lanes(self) -> list[QRectF]:
        n = max(1, len(self.series))
        h = (self.height() - 18) / n
        return [QRectF(LEFT, i * h + 18, max(10, self.width() - LEFT - 10), max(10, h - 24)) for i in range(n)]

    def _x(self, a: QRectF, t: float) -> float:
        return a.left() + t / self.duration * a.width() if self.duration else a.left()

    def _t(self, x: float) -> float:
        a = self._lanes()[0]
        return min(1.0, max(0.0, (x - a.left()) / a.width())) * self.duration

    def paintEvent(self, _):
        c = theme.colors()
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(c["panel"]))
        text, muted = QColor(c["text"]), QColor(c["muted"])
        f = p.font()
        f.setPixelSize(11)
        p.setFont(f)
        if not self.series or not self.duration:
            p.setPen(muted)
            p.drawText(self.rect(), Qt.AlignCenter, "Sin datos")
            return
        lanes = self._lanes()
        full = QRectF(lanes[0].left(), lanes[0].top(), lanes[0].width(), lanes[-1].bottom() - lanes[0].top())
        shade = QColor(c["accent"])
        shade.setAlpha(50)
        for a, b in self.spans:
            x0, x1 = self._x(full, a), self._x(full, b)
            p.fillRect(QRectF(x0, full.top(), max(2.0, x1 - x0), full.height()), shade)
        grid = QColor(muted)
        grid.setAlpha(70)
        for s, a in zip(self.series, lanes):
            p.setPen(QPen(grid, 1))
            for v in (0.0, s.top / 2, s.top):
                y = a.bottom() - v / s.top * a.height()
                p.setPen(QPen(grid, 1))
                p.drawLine(QPointF(a.left(), y), QPointF(a.right(), y))
                p.setPen(muted)
                p.drawText(QRectF(0, y - 8, LEFT - 5, 16), Qt.AlignRight | Qt.AlignVCenter, f"{v:g}")
            p.setPen(text)
            p.drawText(QRectF(a.left(), a.top() - 17, a.width(), 15), Qt.AlignLeft | Qt.AlignVCenter, f"{s.name} ({s.unit})")
            if s.line is not None:
                y = a.bottom() - s.line / s.top * a.height()
                p.setPen(QPen(QColor(c["warn"]), 1, Qt.DashLine))
                p.drawLine(QPointF(a.left(), y), QPointF(a.right(), y))
            self._draw_line(p, s, a)
        if self.now is not None:
            x = self._x(full, min(self.now, self.duration))
            p.setPen(QPen(text, 1))
            p.drawLine(QPointF(x, full.top()), QPointF(x, full.bottom()))

    def _draw_line(self, p: QPainter, s: Series, a: QRectF):
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(QPen(QColor(s.color), 1.6))
        y = lambda v: a.bottom() - min(max(v, 0.0), s.top) / s.top * a.height()  # noqa: E731
        cols = int(a.width())
        if len(s.ts) > 3 * cols:
            # más datos que píxeles: por columna, el mínimo y el máximo, para que ningún pico se pierda
            bins: dict[int, list[float]] = {}
            for t, v in zip(s.ts, s.vs):
                b = bins.setdefault(int(self._x(a, t)), [v, v])
                b[0], b[1] = min(b[0], v), max(b[1], v)
            for x, (lo, hi) in bins.items():
                p.drawLine(QPointF(x + .5, y(lo)), QPointF(x + .5, y(hi) - 1))
        else:
            for t0, v0, t1, v1 in zip(s.ts, s.vs, s.ts[1:], s.vs[1:]):
                if t1 - t0 <= s.gap:
                    p.drawLine(QPointF(self._x(a, t0), y(v0)), QPointF(self._x(a, t1), y(v1)))
            if len(s.ts) == 1:
                p.drawEllipse(QPointF(self._x(a, s.ts[0]), y(s.vs[0])), 2, 2)
        p.setRenderHint(QPainter.Antialiasing, False)

    # ---- ratón
    def mouseMoveEvent(self, e):
        if not self.series or not self.duration:
            return
        from ..media import human_time
        t = self._t(e.position().x())
        rows = [human_time(t)]
        for s in self.series:
            i = min(range(max(0, bisect_left(s.ts, t) - 1), min(len(s.ts), bisect_left(s.ts, t) + 1)),
                    key=lambda k: abs(s.ts[k] - t), default=None)
            if i is not None and abs(s.ts[i] - t) <= s.gap:
                rows.append(f"{s.name}: {s.vs[i]:.{s.decimals}f} {s.unit}")
        QToolTip.showText(e.globalPosition().toPoint(), "\n".join(rows) + "\nClic para ir a este instante", self)
        if e.buttons() & Qt.LeftButton:
            self.timeRequested.emit(t)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.duration:
            self.timeRequested.emit(self._t(e.position().x()))
