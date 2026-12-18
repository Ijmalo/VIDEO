"""Línea de tiempo: regla de tiempos, cabezal, tramo con asas arrastrables, fotogramas clave
y repetidos, y zoom propio (Ctrl + rueda) para trabajar fotograma a fotograma en vídeos largos."""
from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QWidget

from .media import human_time
from .ui import theme

M = 10  # margen lateral


class Timeline(QWidget):
    seekRequested = Signal(float)
    scrubRequested = Signal(float)  # posición mientras se arrastra (puede ser aproximada)
    rangeEdited = Signal(object, object)  # tiempos de entrada y salida (arrastrando las asas)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(56)
        self.setMaximumHeight(56)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.NoFocus)
        self.duration = 0.0
        self.position = 0.0
        self.in_t: float | None = None
        self.out_t: float | None = None
        self.key_times: list[float] = []
        self.marks: list[float] = []
        self.scenes: list[float] = []
        self.wave: list[float] = []          # picos de audio 0..1
        self.wave_step = 0.0                 # segundos por pico
        self.events: list[tuple[float, float, str]] = []   # (inicio, fin, color)
        self.measure: list[float] = []
        self.user_markers: list[tuple[float, str, str]] = []  # (tiempo, color, nombre) — marcadores del perito
        self.thumb_fn = None   # t → (QImage | None, texto de estado): miniatura bajo el puntero (F5)
        self._thumb_pop = None
        self.view0 = 0.0  # ventana visible (zoom de la línea de tiempo)
        self.view1 = 0.0
        self._hover: float | None = None
        self._drag: str | None = None  # "seek" | "in" | "out"
        self.last_handle: str | None = None  # última asa soltada
        self.setToolTip("Clic o arrastrar: ir a ese punto · Arrastrar las asas naranjas: ajustar el tramo · "
                        "Ctrl + rueda: ampliar la línea de tiempo")

    # ------------------------------------------------------------------ datos
    def set_duration(self, d: float):
        self.duration = max(0.0, d or 0.0)
        self.view0, self.view1 = 0.0, self.duration
        self.update()

    def set_position(self, t: float):
        if self._drag is not None:
            return  # mientras se arrastra, el cabezal sigue al ratón (o al asa), no a mpv
        self.position = t or 0.0
        if self.view1 > self.view0 and not (self.view0 <= self.position <= self.view1) and self._drag is None:
            span = self.view1 - self.view0
            self.view0 = max(0.0, min(self.duration - span, self.position - span * 0.1))
            self.view1 = self.view0 + span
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

    def set_scenes(self, times: list[float]):
        self.scenes = times
        self.update()

    def set_wave(self, peaks: list[float], step: float):
        self.wave, self.wave_step = peaks, step
        h = 84 if peaks else 56  # con onda, una banda alta para que se vea bien
        self.setMinimumHeight(h)
        self.setMaximumHeight(h)
        self.update()

    def set_events(self, events: list[tuple[float, float, str]]):
        self.events = events
        self.update()

    def set_user_markers(self, items: list[tuple[float, str, str]]):
        self.user_markers = list(items)
        self.update()

    def _show_thumb(self, x: float):
        """Miniatura bajo el puntero, encima de la línea de tiempo (de la tira ya calculada, sin decodificar)."""
        from PySide6.QtWidgets import QLabel
        if self.thumb_fn is None or self._hover is None:
            return self._hide_thumb()
        img, status = self.thumb_fn(self._hover)
        if img is None:
            return self._hide_thumb()
        from PySide6.QtGui import QPixmap
        if self._thumb_pop is None:
            self._thumb_pop = QLabel(self.window())
            self._thumb_pop.setAttribute(Qt.WA_TransparentForMouseEvents)
            self._thumb_pop.setStyleSheet("background: rgba(0,0,0,200); color: white; border-radius: 4px; padding: 3px;")
        pm = QPixmap.fromImage(img).scaledToWidth(160, Qt.SmoothTransformation)
        lab = self._thumb_pop
        lab.setPixmap(pm)
        lab.setToolTip(status)
        lab.resize(pm.width() + 6, pm.height() + 6)
        g = self.mapTo(self.window(), QPointF(x, 0).toPoint())
        lab.move(int(min(max(0, g.x() - lab.width() / 2), self.window().width() - lab.width())),
                 int(max(0, g.y() - lab.height() - 4)))
        lab.show()
        lab.raise_()

    def _hide_thumb(self):
        if self._thumb_pop is not None:
            self._thumb_pop.hide()

    def set_measure(self, times: list[float]):
        self.measure = times
        self.update()

    # ------------------------------------------------------------------ geometría
    def _span(self) -> float:
        return max(1e-6, self.view1 - self.view0)

    # Escala: «tiempo» (proporcional a los intervalos reales, por defecto) o «fotograma» (uniforme por
    # número de orden: cada fotograma ocupa lo mismo aunque el vídeo tenga saltos o PTS iguales).
    def set_ordinal_scale(self, times: list[float] | None):
        self.ord_times = list(times) if times else None
        self.update()

    def _u(self, t: float) -> float:
        """Tiempo → posición continua en la escala activa."""
        ot = getattr(self, "ord_times", None)
        if not ot:
            return t
        import bisect
        i = bisect.bisect_right(ot, t) - 1
        if i < 0:
            return 0.0
        if i >= len(ot) - 1:
            return float(len(ot) - 1)
        a, b = ot[i], ot[i + 1]
        return i + ((t - a) / (b - a) if b > a else 0.0)

    def _inv_u(self, u: float) -> float:
        ot = getattr(self, "ord_times", None)
        if not ot:
            return u
        i = int(max(0, min(len(ot) - 1, math.floor(u))))
        if i >= len(ot) - 1:
            return ot[-1]
        return ot[i] + (ot[i + 1] - ot[i]) * (u - i)

    def _x(self, t: float) -> float:
        u0, u1 = self._u(self.view0), self._u(self.view1)
        return M + (self.width() - 2 * M) * (self._u(t) - u0) / max(1e-9, u1 - u0)

    def _t(self, x: float) -> float:
        if not self.duration:
            return 0.0
        u0, u1 = self._u(self.view0), self._u(self.view1)
        u = u0 + (x - M) / max(1, self.width() - 2 * M) * (u1 - u0)
        return max(0.0, min(self.duration, self._inv_u(u)))

    def _track(self) -> QRectF:
        return QRectF(M, 26, self.width() - 2 * M, 42 if self.wave else 14)

    # ------------------------------------------------------------------ dibujo
    def paintEvent(self, _):
        c = theme.colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(c["panel"]))
        tr = self._track()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(c["panel2"]))
        p.drawRoundedRect(tr, 4, 4)
        if not self.duration:
            p.end()
            return
        if getattr(self, "ord_times", None):
            f0 = QFont(self.font())
            f0.setPointSize(theme.FONT_S - 2)
            p.setFont(f0)
            p.setPen(QColor("#f59e0b"))
            p.drawText(QRectF(self.width() - 170, 2, 160, 14), Qt.AlignRight | Qt.AlignVCenter,
                       "escala por fotograma (no por tiempo)")
        # regla
        f = QFont(self.font())
        f.setPointSize(theme.FONT_S - 2)
        p.setFont(f)
        span = self._span()
        target = span / max(1, (self.width() - 2 * M) / 90)
        steps = [0.04, 0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600]
        step = next((s for s in steps if s >= target), steps[-1])
        t0 = math.floor(self.view0 / step) * step
        p.setPen(QPen(QColor(c["muted"]), 1))
        t = t0
        while t <= self.view1 + 1e-9:
            if t >= self.view0 - 1e-9:
                x = self._x(t)
                p.drawLine(QPointF(x, 16), QPointF(x, 22))
                label = human_time(t) if step < 1 else human_time(t, ms=False)
                if step >= 1 and label.startswith("00:"):
                    label = label[3:]
                p.drawText(QRectF(x + 3, 2, 90, 14), Qt.AlignLeft | Qt.AlignVCenter, label)
            t += step
        p.setClipRect(QRectF(M - 6, 0, self.width() - 2 * M + 12, self.height()))
        # tramo
        if self.in_t is not None or self.out_t is not None:
            a = self.in_t if self.in_t is not None else 0.0
            b = self.out_t if self.out_t is not None else self.duration
            col = QColor(c["range"])
            col.setAlpha(110)
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            p.drawRect(QRectF(self._x(a), tr.top() - 2, max(2, self._x(b) - self._x(a)), tr.height() + 4))
            p.setBrush(QColor(c["range"]))
            for tt, sign in ((a, 1), (b, -1)):
                x = self._x(tt)
                p.drawRect(QRectF(x - (0 if sign > 0 else 3), tr.top() - 4, 3, tr.height() + 8))
                p.drawPolygon(QPolygonF([QPointF(x, tr.bottom() + 4), QPointF(x + 7 * sign, tr.bottom() + 4),
                                         QPointF(x, tr.bottom() + 11)]))
        # forma de onda del audio
        if self.wave and self.wave_step > 0:
            wc = QColor(c["accent"])
            wc.setAlpha(190)
            p.setPen(QPen(wc, 1))
            mid, half = tr.center().y(), tr.height() / 2 - 1
            x0, x1 = int(max(tr.left(), self._x(self.view0))), int(min(tr.right(), self._x(self.view1)))
            for xi in range(x0, x1 + 1):
                ta, tb = self._t(xi), self._t(xi + 1)
                i0, i1 = int(ta / self.wave_step), max(int(ta / self.wave_step) + 1, int(tb / self.wave_step))
                seg = self.wave[max(0, i0):min(len(self.wave), i1)]
                if seg:
                    h = max(seg) * half
                    p.drawLine(QPointF(xi, mid - h), QPointF(xi, mid + h))
        # eventos detectados (silencio, negro, congelado)
        for a, b, color in self.events:
            if b < self.view0 or a > self.view1:
                continue
            col = QColor(color)
            col.setAlpha(120)
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            xa, xb = self._x(max(a, self.view0)), self._x(min(b, self.view1))
            p.drawRect(QRectF(xa, tr.bottom() - 6, max(2.0, xb - xa), 6))
        # reproducido
        played = QColor(c["accent"])
        played.setAlpha(160)
        p.setBrush(played)
        p.setPen(Qt.NoPen)
        px = max(tr.left(), min(tr.right(), self._x(self.position)))
        p.drawRoundedRect(QRectF(tr.left(), tr.top() + 4, px - tr.left(), tr.height() - 8), 3, 3)
        # fotogramas clave
        visible_keys = [k for k in self.key_times if self.view0 <= k <= self.view1]
        if visible_keys and len(visible_keys) < 3000:
            p.setPen(QPen(QColor(c["muted"]), 1))
            for k in visible_keys:
                x = self._x(k)
                p.drawLine(QPointF(x, tr.bottom() - 4), QPointF(x, tr.bottom()))
        # repetidos
        vis_marks = [m for m in self.marks if self.view0 <= m <= self.view1]
        if vis_marks:
            p.setPen(QPen(QColor(c["alert"]), 1))
            for m in vis_marks[:6000]:
                x = self._x(m)
                p.drawLine(QPointF(x, tr.top()), QPointF(x, tr.top() + 4))
        # cambios de escena
        if self.scenes:
            p.setPen(QPen(QColor("#a78bfa"), 2))
            for sc in self.scenes:
                if self.view0 <= sc <= self.view1:
                    x = self._x(sc)
                    p.drawLine(QPointF(x, tr.top() - 2), QPointF(x, tr.bottom() + 2))
        # puntos de medición A y B
        for name, mt in zip("AB", self.measure):
            if mt is not None and self.view0 <= mt <= self.view1:
                x = self._x(mt)
                p.setPen(QPen(QColor("#22d3ee"), 2))
                p.drawLine(QPointF(x, tr.top()), QPointF(x, self.height() - 4))
                p.drawText(QRectF(x + 3, tr.bottom() + 1, 14, 14), Qt.AlignLeft, name)
        # marcadores temporales del perito (banderines arriba)
        for mt, color, _name in self.user_markers:
            if self.view0 <= mt <= self.view1:
                x = self._x(mt)
                p.setPen(QPen(QColor(color), 2))
                p.drawLine(QPointF(x, tr.top() - 3), QPointF(x, tr.bottom()))
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(color))
                p.drawPolygon(QPolygonF([QPointF(x, tr.top() - 6), QPointF(x + 7, tr.top() - 3), QPointF(x, tr.top())]))
        # cabezal
        x = self._x(self.position)
        p.setPen(QPen(QColor(c["text"]), 2))
        p.drawLine(QPointF(x, 14), QPointF(x, self.height() - 4))
        p.setBrush(QColor(c["text"]))
        p.setPen(Qt.NoPen)
        p.drawPolygon(QPolygonF([QPointF(x - 5, 12), QPointF(x + 5, 12), QPointF(x, 18)]))
        if self._hover is not None and self._drag is None:
            p.setPen(QPen(QColor(c["muted"]), 1, Qt.DashLine))
            hx = self._x(self._hover)
            p.drawLine(QPointF(hx, 22), QPointF(hx, self.height() - 4))
            # tiempo bajo el puntero
            txt = human_time(self._hover)
            f = QFont(p.font())
            f.setPointSizeF(max(7.0, f.pointSizeF() * 0.85))
            p.setFont(f)
            tw = p.fontMetrics().horizontalAdvance(txt) + 8
            tx = min(max(0.0, hx + 6), self.width() - tw)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 170))
            p.drawRoundedRect(QRectF(tx, 24, tw, 16), 3, 3)
            p.setPen(QColor(255, 255, 255))
            p.drawText(QRectF(tx, 24, tw, 16), Qt.AlignCenter, txt)
        # indicador de zoom
        if self.view1 - self.view0 < self.duration - 1e-6:
            p.setClipping(False)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(c["border"]))
            w = self.width() - 2 * M
            p.drawRect(QRectF(M + w * self.view0 / self.duration, self.height() - 4,
                              max(4, w * (self.view1 - self.view0) / self.duration), 3))
        p.end()

    # ------------------------------------------------------------------ ratón
    def _handle_at(self, x: float) -> str | None:
        """Asa bajo el puntero; si las dos están juntas gana la más cercana (y, empatadas, la de salida
        cuando se pulsa a la derecha), así siempre se puede agarrar cualquiera de las dos."""
        best, best_d = None, 7.0
        for name, t in (("in", self.in_t), ("out", self.out_t)):
            if t is None:
                continue
            d = abs(self._x(t) - x)
            if d < best_d or (d == best_d and name == "out" and x >= self._x(t)):
                best, best_d = name, d
        return best

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton or not self.duration:
            return
        h = self._handle_at(e.position().x())
        self._drag = h or "seek"
        self._moved = False
        if self._drag == "seek":
            self.position = self._t(e.position().x())
            self.seekRequested.emit(self.position)
            self.update()

    def mouseMoveEvent(self, e):
        x = e.position().x()
        self._hover = self._t(x) if self.duration else None
        self.setCursor(Qt.SizeHorCursor if self._handle_at(x) or self._drag in ("in", "out") else Qt.ArrowCursor)
        if self._drag is None:
            self._show_thumb(x)
        else:
            self._hide_thumb()
        if self._drag == "seek":
            t = self._t(x)
            if t != self.position:
                self._moved = True
                self.position = t
                self.scrubRequested.emit(t)
        elif self._drag == "in":
            t = min(self._t(x), self.out_t if self.out_t is not None else self.duration)
            if t != self.in_t:
                self.in_t = self.position = t
                self.scrubRequested.emit(t)
        elif self._drag == "out":
            t = max(self._t(x), self.in_t if self.in_t is not None else 0.0)
            if t != self.out_t:
                self.out_t = self.position = t
                self.scrubRequested.emit(t)
        self.update()

    def mouseReleaseEvent(self, e):
        drag = self._drag
        self._drag = None
        if drag in ("in", "out"):
            self.last_handle = drag
            self.rangeEdited.emit(self.in_t, self.out_t)
            # Al soltar, la ventana principal ajusta el asa a un fotograma y va a ese fotograma exacto.
        elif drag == "seek" and getattr(self, "_moved", False):
            self.seekRequested.emit(self.position)  # al soltar tras arrastrar: fotograma exacto
        self.update()

    def leaveEvent(self, e):
        self._hide_thumb()
        self._hover = None
        self.update()

    def _zoom_at(self, x: float, k: float):
        """Escala la parte visible por k (<1 amplía) dejando fijo el instante bajo x."""
        anchor = self._t(x)
        span = max(0.08, min(self.duration, self._span() * k))
        v0 = anchor - (anchor - self.view0) * span / self._span()
        v0 = max(0.0, min(self.duration - span, v0))
        self.view0, self.view1 = v0, v0 + span
        self.update()

    def event(self, e):
        # Trackpad del Mac: pellizcar amplía la línea de tiempo hacia el puntero.
        if e.type() == QEvent.NativeGesture and e.gestureType() == Qt.ZoomNativeGesture and self.duration:
            k = 1.0 + e.value()
            if k > 0:
                self._zoom_at(e.position().x(), 1.0 / k)
            e.accept()
            return True
        return super().event(e)

    def wheelEvent(self, e):
        if not self.duration:
            return
        if e.modifiers() & (Qt.ControlModifier | Qt.MetaModifier):
            # rueda con Ctrl/Cmd, o pellizco del trackpad en Windows (llega como Ctrl + rueda)
            self._zoom_at(e.position().x(), 0.8 ** (e.angleDelta().y() / 120.0))
            e.accept()
        elif self.view1 - self.view0 < self.duration:
            ad = e.angleDelta()
            delta = ad.x() if abs(ad.x()) > abs(ad.y()) else -ad.y()  # trackpad horizontal o rueda
            d = delta / 120.0 * self._span() * 0.1
            span = self._span()
            self.view0 = max(0.0, min(self.duration - span, self.view0 + d))
            self.view1 = self.view0 + span
            self.update()
            e.accept()

    def reset_zoom(self):
        self.view0, self.view1 = 0.0, self.duration
        self.update()
