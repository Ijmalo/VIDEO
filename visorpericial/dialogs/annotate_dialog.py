"""Editor «Anotar» (F3/F4): flechas rectas y curvas, formas, dibujo libre, texto, llamadas, sellos,
regla, pixelado, desenfoque y cubierta opaca sobre la imagen corregida de una foto o un fotograma.

- Se abre sin preguntar dónde guardar. El destino se pide al pulsar «Exportar copia».
- Lo que se ve es lo que se exporta: la vista previa y la salida salen de `annotations.render`.
- Las marcas son vectores en el espacio canónico (ver `annotations.model`); el original nunca se toca.
- Historial con QUndoStack; borradores recuperables vinculados al archivo y al fotograma."""
from __future__ import annotations

import json
import os
import math
import shutil
from datetime import datetime
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QAction, QColor, QKeySequence, QPainter, QPen, QBrush, QUndoStack, QImage,
                           QPixmap, QFontMetrics)
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGridLayout,
                               QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox,
                               QPlainTextEdit, QPushButton, QScrollArea, QSlider, QSpinBox, QSplitter,
                               QTabWidget, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ..annotations import geometry as G
from ..annotations import render as R
from ..annotations.commands import StateCommand, snapshot
from ..annotations.model import (BOXED, CURVED, KINDS, LINEAR, PRIVACY, SENSITIVE_TEXT, Mark, MarkDoc,
                                 save_json_atomic)
from ..ui import theme
from ..ui.menu_button import MenuButton

PREVIEW_MAX = 2200            # lado máximo de la base reducida con la que se edita
HANDLE = 6.0                  # radio de los tiradores en pantalla (px); nunca se imprimen

# herramienta → (icono, nombre, tipo de marca que crea)
TOOLS: list[tuple[str, str, str]] = [
    ("select", "mouse-pointer-2", "Seleccionar y mover (V)"),
    ("arrow", "move-up-right", "Flecha (A)"),
    ("curve_arrow", "spline-arrow", "Flecha curva (C)"),
    ("text", "type", "Texto (T)"),
    ("mask", "square-solid", "Cubierta opaca: tapa por completo (M)"),
    ("pixelate", "grid-pixel", "Pixelado (P)"),
    ("rect", "square", "Rectángulo (R)"),
    ("ellipse", "circle", "Elipse (E)"),
    ("ruler", "ruler", "Regla en píxeles (L)"),
]
MORE_TOOLS: list[tuple[str, str, str]] = [
    ("line", "minus-line", "Línea"), ("curve", "spline", "Curva sin punta"),
    ("rrect", "square-round", "Rectángulo redondeado"), ("triangle", "triangle", "Triángulo"),
    ("rhombus", "diamond", "Rombo"), ("star", "star", "Estrella"), ("impact", "zap", "Símbolo de impacto"),
    ("polygon", "pentagon", "Polígono (clic por vértice, doble clic o Intro cierra)"),
    ("freehand", "pencil", "Dibujo libre"), ("highlighter", "highlighter", "Resaltador"),
    ("callout", "message-square", "Llamada (arrastre desde el punto señalado)"),
    ("stamp", "hash", "Sello numerado (1, 2, 3… / A, B… / E1…)"),
    ("blur", "droplets", "Desenfoque"), ("crop", "crop", "Elegir la zona que se exporta"),
]
KEYS = {"V": "select", "A": "arrow", "C": "curve_arrow", "T": "text", "M": "mask", "P": "pixelate",
        "R": "rect", "E": "ellipse", "L": "ruler"}
PALETTE = ["#FFCC00", "#FF3B30", "#34C759", "#0A84FF", "#FFFFFF", "#000000", "#FF9500", "#AF52DE"]
STYLE_KEYS_NO_TEXT = ("color", "width_rel", "opacity", "halo", "halo_color", "dash", "head", "fill", "font_rel",
                      "bold", "align", "bg", "border", "shape", "block_rel", "radius_rel", "mask_shape",
                      "corner_rel", "shadow", "line", "outline")
SENSITIVE_TOOLS = PRIVACY | {"crop"}  # tras usarlas no se recuerda la herramienta al volver a entrar


def _reduce(img: Image.Image, max_side: int = PREVIEW_MAX) -> Image.Image:
    s = min(1.0, max_side / max(img.size))
    if s >= 1.0:
        return img.convert("RGB")
    return img.convert("RGB").resize((max(1, round(img.width * s)), max(1, round(img.height * s))),
                                     Image.Resampling.LANCZOS)


# ====================================================================== lienzo
class Canvas(QWidget):
    changed = Signal()
    selectionChanged = Signal()
    zoomChanged = Signal()

    def __init__(self, ed: "MarksEditor"):
        super().__init__(ed)
        self.ed = ed
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(360, 260)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.zoom, self.off, self.fitted = 1.0, QPointF(0, 0), True
        self.layer: QImage | None = None
        self.drag: dict | None = None          # operación en curso
        self.poly: list[tuple[float, float]] | None = None
        self.hover: tuple[float, float] | None = None
        self.space = False
        self._pan_from = None

    # ---------------------------------------------------------- transformaciones
    @property
    def mp(self) -> G.Mapping:
        return self.ed.view_map

    def fit(self):
        if self.layer is None:
            return
        w, h = self.layer.width(), self.layer.height()
        k = min((self.width() - 16) / max(1, w), (self.height() - 16) / max(1, h))
        self.zoom = max(0.02, k)
        self.off = QPointF((self.width() - w * self.zoom) / 2, (self.height() - h * self.zoom) / 2)
        self.fitted = True
        self.update()
        self.zoomChanged.emit()

    def focus_rect(self, r: QRectF):
        """Encuadre inicial igual al del visor: muestra la zona `r` (píxeles de la capa)."""
        if r.isEmpty():
            return self.fit()
        k = min((self.width() - 16) / r.width(), (self.height() - 16) / r.height())
        self.zoom = max(0.02, k)
        c = r.center()
        self.off = QPointF(self.width() / 2 - c.x() * self.zoom, self.height() / 2 - c.y() * self.zoom)
        self.fitted = False
        self.update()
        self.zoomChanged.emit()

    def set_zoom(self, z: float, anchor: QPointF | None = None):
        anchor = anchor or QPointF(self.width() / 2, self.height() / 2)
        lp = self.to_layer(anchor)
        self.zoom = max(0.02, min(40.0, z))
        self.off = QPointF(anchor.x() - lp[0] * self.zoom, anchor.y() - lp[1] * self.zoom)
        self.fitted = False
        self.update()
        self.zoomChanged.emit()

    def to_layer(self, p: QPointF) -> tuple[float, float]:
        return ((p.x() - self.off.x()) / self.zoom, (p.y() - self.off.y()) / self.zoom)

    def to_widget(self, x: float, y: float) -> QPointF:
        return QPointF(x * self.zoom + self.off.x(), y * self.zoom + self.off.y())

    def canon(self, p: QPointF) -> list[float]:
        u, v = self.mp.from_out(*self.to_layer(p))
        return [u, v]

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.fitted:
            self.fit()

    # ---------------------------------------------------------- pintado
    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(24, 24, 27))
        if self.layer is None:
            p.setPen(QColor(200, 200, 200))
            p.drawText(self.rect(), Qt.AlignCenter, "Preparando la imagen…")
            return
        p.save()
        p.translate(self.off)
        p.scale(self.zoom, self.zoom)
        p.setRenderHint(QPainter.SmoothPixmapTransform, self.zoom < 2)
        p.drawImage(0, 0, self.layer)
        R.paint_marks(p, self.ed.doc.marks, self.mp)
        p.restore()
        self._paint_overlay(p)

    def _paint_overlay(self, p: QPainter):
        """Ayudas que NUNCA se imprimen: zona exportada, tiradores de la marca seleccionada, polígono."""
        p.setRenderHint(QPainter.Antialiasing, True)
        mp = self.mp
        lw, lh = self.layer.width(), self.layer.height()
        crop = self.ed.crop_layer_rect()
        if crop is not None and self.ed.area == "zona":
            tl, br = self.to_widget(crop.left(), crop.top()), self.to_widget(crop.right(), crop.bottom())
            full = QRectF(self.to_widget(0, 0), self.to_widget(lw, lh))
            shade = QColor(0, 0, 0, 140)
            zr = QRectF(tl, br)
            for r in (QRectF(full.left(), full.top(), full.width(), zr.top() - full.top()),
                      QRectF(full.left(), zr.bottom(), full.width(), full.bottom() - zr.bottom()),
                      QRectF(full.left(), zr.top(), zr.left() - full.left(), zr.height()),
                      QRectF(zr.right(), zr.top(), full.right() - zr.right(), zr.height())):
                if r.width() > 0 and r.height() > 0:
                    p.fillRect(r, shade)
            pen = QPen(QColor("#00E5FF"), 1.5, Qt.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawRect(zr)
        # Las ocultaciones se ven tal como saldrán, sin ningún borde de ayuda: solo la marca seleccionada
        # lleva su recuadro fino y sus tiradores.
        sel = self.ed.selected()
        if sel is not None:
            br = R.mark_bounds(sel, mp)
            r = QRectF(self.to_widget(br.left(), br.top()), self.to_widget(br.right(), br.bottom()))
            p.setPen(QPen(QColor("#0A84FF"), 1, Qt.DotLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(r.adjusted(-3, -3, 3, 3))
            for _name, pt in self.handles(sel):
                w = self.to_widget(*pt)
                p.setPen(QPen(QColor("#0A84FF"), 1.5))
                p.setBrush(QBrush(QColor("#FFFFFF") if not sel.locked else QColor("#8E8E93")))
                if _name == "ctrl":
                    p.drawEllipse(w, HANDLE + 1, HANDLE + 1)
                else:
                    p.drawRect(QRectF(w.x() - HANDLE, w.y() - HANDLE, 2 * HANDLE, 2 * HANDLE))
        if self.poly:
            pts = [self.to_widget(*mp.to_out(*q)) for q in self.poly]
            if self.hover:
                pts.append(self.to_widget(*mp.to_out(*self.hover)))
            p.setPen(QPen(QColor("#FFCC00"), 1.5, Qt.DashLine))
            for i in range(len(pts) - 1):
                p.drawLine(pts[i], pts[i + 1])
        if self.ed.compare:
            p.setPen(QColor("#FFFFFF"))
            p.setBrush(QColor(0, 0, 0, 170))
            r = QRectF(10, 10, 300, 24)
            p.drawRoundedRect(r, 6, 6)
            p.drawText(r, Qt.AlignCenter, "Comparando: imagen base sin correcciones")

    # ---------------------------------------------------------- tiradores
    def handles(self, m: Mark) -> list[tuple[str, tuple[float, float]]]:
        mp = self.mp
        if m.kind in LINEAR and len(m.pts) >= 2:
            hs = [("p0", mp.to_out(*m.pts[0])), ("p1", mp.to_out(*m.pts[1]))]
            if m.kind in CURVED and m.ctrl is not None:
                mid = G.quad(mp.to_out(*m.pts[0]), mp.to_out(*m.ctrl), mp.to_out(*m.pts[1]), 0.5)
                hs.append(("ctrl", mid))
            return hs
        if m.kind in ("text", "stamp"):
            return [("p0", mp.to_out(*m.pts[0]))]
        if m.kind == "callout" and len(m.pts) >= 2:
            return [("p0", mp.to_out(*m.pts[0])), ("p1", mp.to_out(*m.pts[1]))]
        if m.kind in BOXED and len(m.pts) >= 2:
            x0, y0, x1, y1 = mp.box_out(m.pts[0], m.pts[1])
            return [("tl", (x0, y0)), ("tr", (x1, y0)), ("br", (x1, y1)), ("bl", (x0, y1))]
        if m.kind == "polygon":
            return [(f"v{i}", mp.to_out(*q)) for i, q in enumerate(m.pts)]
        return []

    def handle_at(self, m: Mark, wp: QPointF) -> str | None:
        for name, pt in reversed(self.handles(m)):
            w = self.to_widget(*pt)
            if abs(w.x() - wp.x()) <= HANDLE + 3 and abs(w.y() - wp.y()) <= HANDLE + 3:
                return name
        return None

    def mark_at(self, wp: QPointF) -> Mark | None:
        lp = self.to_layer(wp)
        tol = 5 / self.zoom
        for m in reversed(self.ed.doc.marks):
            if m.visible and R.hit(m, self.mp, lp, tol):
                return m
        return None

    # ---------------------------------------------------------- ratón
    def mousePressEvent(self, e):
        self.setFocus()
        wp = e.position()
        if e.button() == Qt.MiddleButton or (e.button() == Qt.LeftButton and self.space):
            self._pan_from = (wp, QPointF(self.off))
            self.setCursor(Qt.ClosedHandCursor)
            return
        if e.button() != Qt.LeftButton:
            return
        ed = self.ed
        tool = ed.tool
        c = self.canon(wp)
        if tool == "select":
            sel = ed.selected()
            h = self.handle_at(sel, wp) if sel is not None else None
            if sel is not None and h and not sel.locked:
                self.drag = {"op": "handle", "id": sel.id, "h": h, "before": snapshot(ed)}
                return
            m = self.mark_at(wp)
            ed.select(m.id if m else None)
            if m is not None and not m.locked:
                self.drag = {"op": "move", "id": m.id, "start": wp, "orig": m.clone(), "before": snapshot(ed)}
            return
        if tool == "polygon":
            if self.poly is None:
                self.poly = [c]
            else:
                self.poly.append(c)
            self.update()
            return
        if tool in ("text", "stamp"):
            before = snapshot(ed)
            m = ed.new_mark(tool, [c])
            if tool == "stamp":
                m.text = ed.next_stamp_value()
            else:
                m.text = "Texto"
            ed.add_mark(m, before, f"Añadir {KINDS[tool].lower()}")
            if tool == "text":
                ed.focus_text()
            return
        before = snapshot(ed)
        if tool == "crop":
            self.drag = {"op": "crop", "a": c, "b": c, "before": before}
            return
        m = ed.new_mark(tool, [c, list(c)])
        ed.doc.marks.append(m)
        self.drag = {"op": "create", "id": m.id, "before": before, "start": wp,
                     "trail": [tuple(c)] if tool in ("freehand", "highlighter") else None}
        ed.select(m.id, quiet=True)

    def mouseMoveEvent(self, e):
        wp = e.position()
        if self._pan_from is not None:
            a, off = self._pan_from
            self.off = off + (wp - a)
            self.fitted = False
            self.update()
            return
        ed = self.ed
        c = self.canon(wp)
        if self.poly is not None:
            self.hover = tuple(c)
            self.update()
        d = self.drag
        if d is None:
            if ed.tool == "select":
                sel = ed.selected()
                over = sel is not None and self.handle_at(sel, wp)
                self.setCursor(Qt.SizeAllCursor if over else (Qt.PointingHandCursor if self.mark_at(wp) else Qt.ArrowCursor))
            else:
                self.setCursor(Qt.OpenHandCursor if self.space else Qt.CrossCursor)
            return
        shift = bool(e.modifiers() & Qt.ShiftModifier)
        mp = self.mp
        if d["op"] == "crop":
            d["b"] = c
            ed.set_crop_from(d["a"], d["b"], live=True)
            return
        m = ed.doc.find(d.get("id", ""))
        if m is None:
            return
        if d["op"] == "create":
            if d["trail"] is not None:
                d["trail"].append(tuple(c))
                m.pts = [list(q) for q in d["trail"]]
            else:
                a = mp.to_out(*m.pts[0])
                b = mp.to_out(*c)
                if shift and m.kind in LINEAR:
                    b = G.snap45(a, b)
                elif shift and m.kind in BOXED:
                    s = max(abs(b[0] - a[0]), abs(b[1] - a[1]))
                    b = (a[0] + math.copysign(s, b[0] - a[0]), a[1] + math.copysign(s, b[1] - a[1]))
                m.pts[1] = list(mp.from_out(*b))
                if m.kind in CURVED:
                    m.ctrl = list(mp.from_out(*G.default_ctrl(a, b)))
        elif d["op"] == "move":
            o = d["orig"]
            a0 = self.to_layer(d["start"])
            a1 = self.to_layer(wp)
            dx, dy = a1[0] - a0[0], a1[1] - a0[1]
            if shift:
                dx, dy = (dx, 0) if abs(dx) >= abs(dy) else (0, dy)

            def mv(q):
                x, y = mp.to_out(*q)
                return list(mp.from_out(x + dx, y + dy))
            m.pts = [mv(q) for q in o.pts]
            m.ctrl = mv(o.ctrl) if o.ctrl is not None else None
        elif d["op"] == "handle":
            self._drag_handle(m, d["h"], c, shift)
        ed.marks_changed(live=True)

    def _drag_handle(self, m: Mark, h: str, c, shift: bool):
        mp = self.mp
        if h in ("p0", "p1"):
            i = 0 if h == "p0" else 1
            if m.kind in CURVED and m.ctrl is not None:
                # al mover un extremo la curva conserva su forma relativa
                old = [mp.to_out(*q) for q in m.pts]
                mid = G.quad(old[0], mp.to_out(*m.ctrl), old[1], 0.5)
                rel = (mid[0] - (old[0][0] + old[1][0]) / 2, mid[1] - (old[0][1] + old[1][1]) / 2)
                m.pts[i] = list(c)
                new = [mp.to_out(*q) for q in m.pts]
                nmid = ((new[0][0] + new[1][0]) / 2 + rel[0], (new[0][1] + new[1][1]) / 2 + rel[1])
                m.ctrl = list(mp.from_out(*G.ctrl_through(new[0], nmid, new[1])))
            else:
                if shift and m.kind in LINEAR:
                    a = mp.to_out(*m.pts[1 - i])
                    c = list(mp.from_out(*G.snap45(a, mp.to_out(*c))))
                m.pts[i] = list(c)
        elif h == "ctrl":
            a, b = mp.to_out(*m.pts[0]), mp.to_out(*m.pts[1])
            m.ctrl = list(mp.from_out(*G.ctrl_through(a, mp.to_out(*c), b)))
        elif h in ("tl", "tr", "br", "bl"):
            x0, y0, x1, y1 = mp.box_out(m.pts[0], m.pts[1])
            x, y = mp.to_out(*c)
            if "l" in h:
                x0 = x
            else:
                x1 = x
            if "t" in h:
                y0 = y
            else:
                y1 = y
            m.pts = [list(mp.from_out(x0, y0)), list(mp.from_out(x1, y1))]
        elif h.startswith("v"):
            m.pts[int(h[1:])] = list(c)

    def mouseReleaseEvent(self, e):
        if self._pan_from is not None:
            self._pan_from = None
            self.setCursor(Qt.OpenHandCursor if self.space else Qt.ArrowCursor)
            self.zoomChanged.emit()
            return
        d, self.drag = self.drag, None
        if d is None:
            return
        ed = self.ed
        if d["op"] == "crop":
            ed.set_crop_from(d["a"], d["b"], live=False, before=d["before"])
            ed.set_tool("select")
            return
        m = ed.doc.find(d.get("id", ""))
        if m is None:
            return
        if d["op"] == "create":
            mp = self.mp
            if d["trail"] is not None:
                pts = [mp.to_out(*q) for q in d["trail"]]
                pts = G.simplify(G.smooth(pts, 2), 0.6 / self.zoom)
                m.pts = [list(mp.from_out(*q)) for q in pts]
                tiny = len(pts) < 2
            else:
                a, b = mp.to_out(*m.pts[0]), mp.to_out(*m.pts[1])
                tiny = math.hypot((b[0] - a[0]) * self.zoom, (b[1] - a[1]) * self.zoom) < 4
            if tiny:
                ed.doc.marks.remove(m)
                ed.select(None)
                ed.marks_changed()
                return
            if m.kind == "callout":
                # se arrastra desde el punto señalado hasta donde va el texto
                m.pts = [m.pts[1], m.pts[0]]
                m.text = m.text or "Texto"
            ed.commit(d["before"], f"Añadir {KINDS[m.kind].lower()}")
            ed.select(m.id)
            if m.kind == "callout":
                ed.focus_text()
        else:
            ed.commit(d["before"], "Mover" if d["op"] == "move" else "Editar forma")

    def mouseDoubleClickEvent(self, e):
        if self.ed.tool == "polygon" and self.poly:
            self.finish_poly()
            return
        m = self.mark_at(e.position())
        if m is not None:
            self.ed.select(m.id)
            if m.kind in SENSITIVE_TEXT:
                self.ed.focus_text()

    def finish_poly(self):
        pts, self.poly, self.hover = self.poly or [], None, None
        if len(pts) >= 3:
            before = snapshot(self.ed)
            m = self.ed.new_mark("polygon", [list(q) for q in pts])
            self.ed.add_mark(m, before, "Añadir polígono")
        self.update()

    def wheelEvent(self, e):
        dy = e.angleDelta().y()
        if not dy:
            return
        self.set_zoom(self.zoom * (1.0015 ** dy), e.position())

    def event(self, e):
        from PySide6.QtCore import QEvent
        if e.type() == QEvent.NativeGesture and e.gestureType() == Qt.ZoomNativeGesture:
            self.set_zoom(self.zoom * (1 + e.value()), e.position())
            return True
        return super().event(e)

    def keyPressEvent(self, e):
        k = e.key()
        ed = self.ed
        if k == Qt.Key_Space and not e.isAutoRepeat():
            self.space = True
            self.setCursor(Qt.OpenHandCursor)
            return
        if k == Qt.Key_Escape:
            if self.drag is not None:
                d, self.drag = self.drag, None
                from ..annotations.commands import restore
                restore(ed, d["before"])
                return
            if self.poly is not None:
                self.poly, self.hover = None, None
                self.update()
                return
            ed.set_tool("select")
            return
        if k in (Qt.Key_Return, Qt.Key_Enter) and self.poly is not None:
            self.finish_poly()
            return
        if k in (Qt.Key_Delete, Qt.Key_Backspace):
            ed.delete_selected()
            return
        if k in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down) and ed.selected() is not None:
            step = (10 if e.modifiers() & Qt.ShiftModifier else 1) / self.zoom
            dx = {Qt.Key_Left: -step, Qt.Key_Right: step}.get(k, 0)
            dy = {Qt.Key_Up: -step, Qt.Key_Down: step}.get(k, 0)
            ed.nudge(dx, dy)
            return
        if not e.modifiers() & (Qt.ControlModifier | Qt.MetaModifier | Qt.AltModifier):
            t = KEYS.get(e.text().upper())
            if t:
                ed.set_tool(t)
                return
        super().keyPressEvent(e)

    def keyReleaseEvent(self, e):
        if e.key() == Qt.Key_Space and not e.isAutoRepeat():
            self.space = False
            self.setCursor(Qt.ArrowCursor)
            return
        super().keyReleaseEvent(e)


# ====================================================================== panel de propiedades
class ColorRow(QWidget):
    """Muestras de color, «Transparente» (cuadros) y código hexadecimal. La muestra elegida se resalta.
    Emite el color «#RRGGBB» o «transparent»."""
    picked = Signal(str)
    SIZE, COLS = 22, 5
    # estilo propio de las muestras: sin relleno ni tamaño mínimo del tema (medían 18×34 en lugar de 18×18)
    _SWATCH = ("QToolButton {{ background: {bg}; border: {bw}px solid {bc}; border-radius: 3px; padding: 0; "
               "margin: 0; min-width: {sz}px; max-width: {sz}px; min-height: {sz}px; max-height: {sz}px; "
               "color: {fg}; font-weight: 700; }}")
    _CHECKER = ("qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #ffffff, stop:0.49 #ffffff, stop:0.5 #9a9a9a, "
                "stop:1 #9a9a9a)")

    def __init__(self, parent=None, allow_none: bool = False):
        super().__init__(parent)
        # Dos filas (auditoría 0.10.1, U02): muestras arriba y código hexadecimal abajo, para que quepa en un
        # panel de 250 px sin desplazamiento horizontal.
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(4)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(4)
        grid.setVerticalSpacing(4)
        self._swatches: dict[str, QToolButton] = {}

        def swatch(tip: str) -> QToolButton:
            b = QToolButton()
            b.setFixedSize(self.SIZE, self.SIZE)
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            b.setCheckable(True)  # el lector de pantalla anuncia «marcado»; a la vista, borde y ✓
            return b
        self.clear_btn = swatch("Transparente")
        self.clear_btn.clicked.connect(lambda: self._set(R.TRANSPARENT))
        self._swatches[R.TRANSPARENT] = self.clear_btn
        self.clear_btn.setVisible(allow_none)
        items = [self.clear_btn]
        for c in PALETTE:
            b = swatch(c)
            b.clicked.connect(lambda _=False, c=c: self._set(c))
            self._swatches[c] = b
            items.append(b)
        for i, b in enumerate(items):
            grid.addWidget(b, i // self.COLS, i % self.COLS)
        grid.setColumnStretch(self.COLS, 1)
        outer.addLayout(grid)
        self._paint_swatches(None)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.hex = QLineEdit()
        self.hex.setMaxLength(11)
        fm = QFontMetrics(self.hex.font())
        self.hex.setFixedWidth(fm.horizontalAdvance("#RRGGBBW") + 24)  # cabe «#RRGGBB» entero
        self.hex.setPlaceholderText("#RRGGBB")
        self.hex.setToolTip("Código del color, por ejemplo #FFCC00 (o «transparent»)")
        self.hex.editingFinished.connect(self._hex_done)
        row.addWidget(self.hex)
        more = QToolButton()
        more.setText("…")
        more.setToolTip("Otro color")
        more.setAccessibleName("Otro color")
        more.clicked.connect(self._dialog)
        row.addWidget(more)
        row.addStretch(1)
        outer.addLayout(row)

    def set_allow_none(self, on: bool):
        self.clear_btn.setVisible(on)

    def _paint_swatches(self, cur: str | None):
        cur = (cur or "").upper() if cur and not R.is_clear(cur) else (R.TRANSPARENT if R.is_clear(cur) else None)
        for c, b in self._swatches.items():
            on = (c.upper() if c != R.TRANSPARENT else c) == cur
            light = c == R.TRANSPARENT or QColor(c).lightnessF() > 0.6
            b.setStyleSheet(self._SWATCH.format(bg=self._CHECKER if c == R.TRANSPARENT else c,
                                                bw=3 if on else 1, bc="#0A84FF" if on else "#888",
                                                fg="#000000" if light else "#FFFFFF", sz=self.SIZE - 2 * (3 if on else 1)))
            # la elegida se marca también con ✓ (no solo con el color del borde)
            b.setText("✓" if on else "")
            b.blockSignals(True)
            b.setChecked(on)
            b.blockSignals(False)

    def _set(self, c: str):
        self.set_value(c)
        self.picked.emit(c)

    def _hex_done(self):
        t = self.hex.text().strip()
        if t.lower() == R.TRANSPARENT or t == "":
            if self.clear_btn.isVisible():
                self._set(R.TRANSPARENT)
            return
        if QColor(t).isValid():
            self._set(QColor(t).name().upper())

    def _dialog(self):
        from PySide6.QtWidgets import QColorDialog
        c = QColorDialog.getColor(QColor(self.hex.text() or "#FFCC00"), self, "Color")
        if c.isValid():
            self._set(c.name().upper())

    def set_value(self, c: str | None):
        self.hex.blockSignals(True)
        self.hex.setText("" if not c or R.is_clear(c) else c)
        self.hex.setPlaceholderText("Transparente" if R.is_clear(c) or not c else "#RRGGBB")
        self.hex.blockSignals(False)
        self._paint_swatches(c)


class PropsPanel(QScrollArea):
    def __init__(self, ed: "MarksEditor"):
        super().__init__(ed)
        self.ed = ed
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        w = QWidget()
        self.form = QFormLayout(w)
        self.form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
        # en un panel estrecho la etiqueta pasa encima de su campo en lugar de ensanchar el panel (U02)
        self.form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        self.setWidget(w)
        self._loading = False
        self.title = QLabel()
        self.title.setWordWrap(True)
        self.title.setObjectName("muted")
        self.form.addRow(self.title)
        self.name = QLineEdit()
        self.name.setPlaceholderText("Nombre en la lista de capas (opcional)")
        self.name.editingFinished.connect(lambda: self._set_attr("name", self.name.text().strip()))
        self.text = QPlainTextEdit()
        self.text.setFixedHeight(64)
        self.text.textChanged.connect(lambda: self._set_attr("text", self.text.toPlainText(), merge="text"))
        self.color = ColorRow(allow_none=True)
        self.color.picked.connect(self._line_picked)
        self.width_ = QSpinBox()
        self.width_.setRange(1, 60)
        self.width_.setSuffix(" ‰")
        self.width_.setToolTip("Grosor en milésimas del lado corto de la imagen: se ve igual en cualquier tamaño")
        self.width_.valueChanged.connect(lambda v: self._set_style("width_rel", v / 1000, merge="w"))
        self.opacity = QSlider(Qt.Horizontal)
        self.opacity.setRange(10, 100)
        self.opacity.valueChanged.connect(lambda v: self._set_style("opacity", v / 100, merge="op"))
        self.opacity.setMinimumWidth(60)  # se ajusta al ancho del panel (U02)
        self.dash = QComboBox()
        for k, t in (("solid", "Continuo"), ("dash", "Discontinuo"), ("dot", "Puntos"), ("dashdot", "Raya y punto")):
            self.dash.addItem(t, k)
        self.dash.activated.connect(lambda _i: self._set_style("dash", self.dash.currentData()))
        self.head = QComboBox()
        for k, t in (("end", "Al final"), ("start", "Al principio"), ("both", "En los dos extremos"), ("none", "Ninguna")):
            self.head.addItem(t, k)
        self.head.activated.connect(lambda _i: self._set_style("head", self.head.currentData()))
        self.reverse = QPushButton("Invertir sentido")
        self.reverse.clicked.connect(self.ed.reverse_selected)
        self.halo = QComboBox()
        for k, t in (("", "Sin halo"), ("#000000", "Halo oscuro"), ("#FFFFFF", "Halo claro")):
            self.halo.addItem(t, k)
        self.halo.activated.connect(self._halo)
        self.shadow = QCheckBox("Sombra")
        self.shadow.toggled.connect(lambda b: self._set_style("shadow", b))
        self.fill = ColorRow(allow_none=True)
        self.fill.picked.connect(self._fill_picked)
        self.font = QSpinBox()
        self.font.setRange(8, 200)
        self.font.setSuffix(" ‰")
        self.font.valueChanged.connect(lambda v: self._set_style("font_rel", v / 1000, merge="f"))
        self.bold = QCheckBox("Negrita")
        self.bold.toggled.connect(lambda b: self._set_style("bold", b))
        self.align = QComboBox()
        for k, t in (("left", "Izquierda"), ("center", "Centro"), ("right", "Derecha")):
            self.align.addItem(t, k)
        self.align.activated.connect(lambda _i: self._set_style("align", self.align.currentData()))
        self.bg = ColorRow(allow_none=True)
        self.bg.picked.connect(lambda c: self._set_style("bg", None if R.is_clear(c) else c))
        self.border = QCheckBox("Borde")  # documentos antiguos; la línea de la caja va en «Línea»
        self.border.toggled.connect(lambda b: self._set_style("border", b))
        self.text_color = ColorRow(allow_none=True)
        self.text_color.picked.connect(lambda c: self._set_style("color", c))
        self.shape = QComboBox()
        for k, t in (("circle", "Círculo"), ("square", "Cuadrado"), ("rhombus", "Rombo"), ("tag", "Etiqueta")):
            self.shape.addItem(t, k)
        self.shape.activated.connect(lambda _i: self._set_style("shape", self.shape.currentData()))
        self.stamp_kind = QComboBox()
        for k, t in (("num", "Números 1, 2, 3…"), ("letter", "Letras A, B, C…"), ("code", "Códigos E1, E2…")):
            self.stamp_kind.addItem(t, k)
        self.stamp_kind.activated.connect(lambda _i: self.ed.set_stamp_kind(self.stamp_kind.currentData()))
        self.block = QSpinBox()
        self.block.setRange(3, 120)
        self.block.setSuffix(" ‰")
        self.block.valueChanged.connect(lambda v: self._set_style("block_rel", v / 1000, merge="b"))
        self.radius = QSpinBox()
        self.radius.setRange(2, 120)
        self.radius.setSuffix(" ‰")
        self.radius.valueChanged.connect(lambda v: self._set_style("radius_rel", v / 1000, merge="r"))
        self.mshape = QComboBox()
        self.mshape.addItem("Rectángulo", "rect")
        self.mshape.addItem("Elipse", "ellipse")
        self.mshape.activated.connect(lambda _i: self._set_style("mask_shape", self.mshape.currentData()))
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setObjectName("muted")
        self.rows: dict[str, QWidget] = {}
        for key, label, w in (("name", "Nombre:", self.name), ("text", "Texto:", self.text),
                              ("text_color", "Color del texto:", self.text_color),
                              ("color", "Línea:", self.color), ("width", "Grosor:", self.width_),
                              ("opacity", "Opacidad:", self.opacity), ("dash", "Trazo:", self.dash),
                              ("head", "Punta:", self.head), ("reverse", "", self.reverse),
                              ("halo", "Contorno:", self.halo), ("shadow", "", self.shadow),
                              ("fill", "Relleno:", self.fill),
                              ("font", "Tamaño de letra:", self.font), ("bold", "", self.bold),
                              ("align", "Alineación:", self.align), ("bg", "Relleno:", self.bg),
                              ("border", "", self.border), ("shape", "Forma:", self.shape),
                              ("stamp_kind", "Serie:", self.stamp_kind), ("block", "Tamaño del bloque:", self.block),
                              ("radius", "Radio:", self.radius), ("mshape", "Forma:", self.mshape)):
            self.form.addRow(label, w)
            self.rows[key] = w
        self.form.addRow(self.info)

    def _label(self, key: str, text: str):
        lbl = self.form.labelForField(self.rows[key])
        if lbl is not None:
            lbl.setText(text)

    def _current_kind(self) -> str:
        m = self.ed.selected()
        return m.kind if m is not None else self.ed.tool

    def _line_picked(self, c: str):
        kind = self._current_kind()
        if kind in PRIVACY:
            self._set_style("outline", None if R.is_clear(c) else c)
        elif kind in ("text", "callout"):
            self._set_style("line", c)
        else:
            self._set_style("color", c)

    def _fill_picked(self, c: str):
        kind = self._current_kind()
        if kind == "mask" and R.is_clear(c):
            return
        # en la regla, «sin relleno» es el fondo negro de la medida: la transparencia se guarda explícita
        self._set_style("fill", c if kind == "ruler" or not R.is_clear(c) else None)

    def _shrink_combos(self):
        """Los desplegables no imponen el ancho de su texto más largo (U02): se recortan con «…» y al abrirlos
        se ve la lista completa."""
        for cb in self.widget().findChildren(QComboBox):
            cb.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(8)

    def _show(self, keys: set[str]):
        if not getattr(self, "_combos_done", False):
            self._combos_done = True
            self._shrink_combos()
        for k, w in self.rows.items():
            vis = k in keys
            w.setVisible(vis)
            lbl = self.form.labelForField(w)
            if lbl is not None:
                lbl.setVisible(vis)

    def refresh(self):
        ed = self.ed
        m = ed.selected()
        kind = m.kind if m is not None else ed.tool
        st = m.style if m is not None else ed.tool_style(kind)
        self._loading = True
        try:
            if m is None and kind in ("select", "crop"):
                self.title.setText("Seleccione una marca para ver sus propiedades, o elija una herramienta.")
                self._show(set())
                self.info.setText("")
                return
            self.title.setText((f"{m.label()}" + (" · bloqueada" if m.locked else "")) if m is not None
                               else f"Herramienta: {KINDS.get(kind, kind)} (estilo para las siguientes)")
            # Línea y relleno en todas las herramientas; los dos pueden ser transparentes. En el resaltador
            # el trazo es el propio relleno; en pixelado y desenfoque, el relleno es la propia ocultación.
            keys = {"color", "fill", "opacity"}
            if m is not None:
                keys.add("name")
            if kind in LINEAR or kind in ("rect", "rrect", "ellipse", "triangle", "rhombus", "star", "impact",
                                          "polygon", "freehand", "highlighter", "callout"):
                keys |= {"width"}
            if kind in LINEAR or kind in ("rect", "rrect", "ellipse", "triangle", "rhombus", "star", "impact",
                                          "polygon", "freehand"):
                keys |= {"dash", "halo", "shadow"}
            if kind in ("arrow", "line", "curve_arrow", "curve"):
                keys |= {"head"} | ({"reverse"} if m is not None else set())
            if kind in ("rect", "rrect", "ellipse", "triangle", "rhombus", "star", "impact", "polygon"):
                keys.add("fill")
            if kind in ("text", "callout"):
                keys -= {"fill"}
                keys |= {"font", "bold", "align", "bg", "text_color", "halo"} | ({"text"} if m is not None else set())
            if kind == "stamp":
                keys |= {"font", "shape", "fill", "stamp_kind"} | ({"text"} if m is not None else set())
            if kind == "highlighter":
                keys -= {"fill"}
            if kind in PRIVACY:
                keys -= {"opacity", "fill"}
                keys |= {"mshape", "width"}
                if kind == "pixelate":
                    keys.add("block")
                elif kind == "blur":
                    keys.add("radius")
                else:
                    keys.add("fill")
            self._show(keys)
            self._label("color", "Color:" if kind == "highlighter" else "Línea:")
            self._label("fill", {"arrow": "Relleno (punta):", "curve_arrow": "Relleno (punta):",
                                 "line": "Relleno (punta):", "curve": "Relleno (punta):",
                                 "ruler": "Relleno (medida):", "mask": "Relleno:"}.get(kind, "Relleno:"))
            # Una cubierta opaca transparente dejaría ver lo que tapa: ahí el relleno nunca es transparente.
            self.fill.set_allow_none(kind != "mask")
            self.name.setText(m.name if m is not None else "")
            if m is not None and self.text.toPlainText() != m.text:
                self.text.setPlainText(m.text)
            self.color.set_value(st.get("outline") if kind in PRIVACY else
                                 (st.get("line") if st.get("line") is not None else
                                  (st.get("color") if st.get("border") else R.TRANSPARENT))
                                 if kind in ("text", "callout") else st.get("color"))
            self.text_color.set_value(st.get("color"))
            self.width_.setValue(int(round(float(st.get("width_rel", 0.004)) * 1000)) or 1)
            self.opacity.setValue(int(round(float(st.get("opacity", 1)) * 100)))
            self.dash.setCurrentIndex(max(0, self.dash.findData(st.get("dash", "solid"))))
            self.head.setCurrentIndex(max(0, self.head.findData(st.get("head", "end"))))
            self.halo.setCurrentIndex(max(0, self.halo.findData(st.get("halo_color", "#000000") if st.get("halo") else "")))
            self.shadow.setChecked(bool(st.get("shadow")))
            self.fill.set_value(st.get("fill"))
            self.font.setValue(int(round(float(st.get("font_rel", 0.035)) * 1000)))
            self.bold.setChecked(bool(st.get("bold", True)))
            self.align.setCurrentIndex(max(0, self.align.findData(st.get("align", "left"))))
            self.bg.set_value(st.get("bg"))
            self.border.setChecked(bool(st.get("border")))
            self.shape.setCurrentIndex(max(0, self.shape.findData(st.get("shape", "circle"))))
            self.stamp_kind.setCurrentIndex(max(0, self.stamp_kind.findData(ed.stamp_kind)))
            self.block.setValue(int(round(float(st.get("block_rel", 0.02)) * 1000)))
            self.radius.setValue(int(round(float(st.get("radius_rel", 0.012)) * 1000)))
            self.mshape.setCurrentIndex(max(0, self.mshape.findData(st.get("mask_shape", "rect"))))
            self.info.setText(ed.info_for(m) if m is not None else ed.info_for_tool(kind))
        finally:
            self._loading = False

    def _halo(self, _i):
        c = self.halo.currentData()
        if c:
            self._set_style("halo_color", c)
        self._set_style("halo", bool(c))

    def _set_style(self, key, value, merge: str | None = None):
        if not self._loading:
            self.ed.set_style(key, value, merge)

    def _set_attr(self, key, value, merge: str | None = None):
        if not self._loading:
            self.ed.set_attr(key, value, merge)


# ====================================================================== panel de capas
class LayersPanel(QWidget):
    def __init__(self, ed: "MarksEditor"):
        super().__init__(ed)
        self.ed = ed
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Capa", "", ""])
        self.tree.setRootIsDecorated(True)
        self.tree.header().setStretchLastSection(False)
        self.tree.setColumnWidth(1, 26)
        self.tree.setColumnWidth(2, 26)
        self.tree.header().setSectionResizeMode(0, self.tree.header().ResizeMode.Stretch)
        self.tree.itemClicked.connect(self._clicked)
        self.tree.itemSelectionChanged.connect(self._sel)
        lay.addWidget(self.tree, 1)
        row = QHBoxLayout()
        for icon, tip, slot in (("arrow-up", "Subir (delante)", lambda: ed.reorder(1)),
                                ("arrow-down", "Bajar (detrás)", lambda: ed.reorder(-1)),
                                ("chevron-first", "Al frente", lambda: ed.reorder(10**6)),
                                ("chevron-last", "Al fondo", lambda: ed.reorder(-10**6)),
                                ("copy", "Duplicar (Ctrl+D)", ed.duplicate_selected),
                                ("trash-2", "Borrar (Supr)", ed.delete_selected)):
            b = QToolButton()
            b.setIcon(theme.icon(icon))
            b.setToolTip(tip)
            b.clicked.connect(slot)
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self._loading = False

    def refresh(self):
        self._loading = True
        try:
            self.tree.clear()
            groups = (("Ocultación", [m for m in self.ed.doc.marks if m.kind in PRIVACY]),
                      ("Marcas", [m for m in self.ed.doc.marks if m.kind not in PRIVACY]))
            sel = self.ed.sel_id
            for title, ms in groups:
                top = QTreeWidgetItem([f"{title} ({len(ms)})", "", ""])
                top.setFlags(Qt.ItemIsEnabled)
                self.tree.addTopLevelItem(top)
                for m in reversed(ms):  # la de arriba en la lista es la que se pinta delante
                    it = QTreeWidgetItem([m.label(), "", ""])
                    it.setData(0, Qt.UserRole, m.id)
                    it.setIcon(1, theme.icon("eye" if m.visible else "eye-off"))
                    it.setIcon(2, theme.icon("lock" if m.locked else "unlock"))
                    it.setToolTip(1, "Visible" if m.visible else "Oculta (no se exporta)")
                    it.setToolTip(2, "Bloqueada" if m.locked else "Desbloqueada")
                    top.addChild(it)
                    if m.id == sel:
                        it.setSelected(True)
                top.setExpanded(True)
        finally:
            self._loading = False

    def _clicked(self, it, col):
        mid = it.data(0, Qt.UserRole)
        if not mid:
            return
        if col == 1:
            self.ed.toggle_attr(mid, "visible")
        elif col == 2:
            self.ed.toggle_attr(mid, "locked")

    def _sel(self):
        if self._loading:
            return
        its = self.tree.selectedItems()
        mid = its[0].data(0, Qt.UserRole) if its else None
        if mid:
            self.ed.select(mid)


# ====================================================================== panel de imagen
class ImagePanel(QWidget):
    def __init__(self, ed: "MarksEditor"):
        super().__init__(ed)
        self.ed = ed
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.sliders: dict[str, QSlider] = {}
        for k, t in (("brightness", "Brillo"), ("contrast", "Contraste"), ("gamma", "Gamma"),
                     ("saturation", "Saturación"), ("sharpness", "Nitidez")):
            s = QSlider(Qt.Horizontal)
            s.setRange(-100, 100)
            s.setPageStep(10)
            s.valueChanged.connect(lambda v, k=k: ed.set_image(k, v))
            s.sliderReleased.connect(ed.image_commit)
            form.addRow(t + ":", s)
            self.sliders[k] = s
        lay.addLayout(form)
        rot = QHBoxLayout()
        rot.addWidget(QLabel("Giro:"))
        for icon, tip, d in (("rotate-ccw", "Girar a la izquierda", -90), ("rotate-cw", "Girar a la derecha", 90)):
            b = QToolButton()
            b.setIcon(theme.icon(icon))
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, d=d: ed.rotate(d))
            rot.addWidget(b)
        rot.addStretch(1)
        lay.addLayout(rot)
        note = QLabel("Estas correcciones se suman a las del visor (ya aplicadas a la base). No afectan a las "
                      "marcas, que nunca reciben brillo ni nitidez.")
        note.setWordWrap(True)
        note.setObjectName("muted")
        lay.addWidget(note)
        self.viewer_adj = QLabel()
        self.viewer_adj.setWordWrap(True)
        self.viewer_adj.setObjectName("muted")
        lay.addWidget(self.viewer_adj)
        for t, slot in (("Restablecer ajustes", ed.reset_image), ("Quitar marcas", ed.clear_marks),
                        ("Restaurar todo", ed.restore_all)):
            b = QPushButton(t)
            b.clicked.connect(slot)
            lay.addWidget(b)
        lay.addStretch(1)

    def refresh(self):
        for k, s in self.sliders.items():
            s.blockSignals(True)
            s.setValue(int(self.ed.doc.image.get(k, 0)))
            s.blockSignals(False)


# ====================================================================== diálogo de exportación
CONTENTS = [("todo", "Correcciones actuales + marcas visibles"),
            ("marcas", "Marcas visibles sin correcciones (sobre la base)"),
            ("correcciones", "Solo correcciones, sin marcas"),
            ("limpia", "Evidencia limpia: imagen base sin correcciones ni marcas")]
PROFILES = [("rapida", "Copia rápida con marcas"), ("evidencia", "Evidencia limpia"),
            ("informe", "Informe técnico (con datos impresos)"), ("presentacion", "Presentación (JPG)"),
            ("protegido", "Compartir protegido"), ("personalizado", "Personalizado")]


class ExportDialog(QDialog):
    def __init__(self, ed: "MarksEditor"):
        super().__init__(ed)
        self.ed = ed
        self.setWindowTitle("Exportar copia")
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.profile = QComboBox()
        for k, t in PROFILES:
            self.profile.addItem(t, k)
        form.addRow("Perfil:", self.profile)
        self.content = QComboBox()
        for k, t in CONTENTS:
            self.content.addItem(t, k)
        form.addRow("Contenido:", self.content)
        self.area = QComboBox()
        self.area.addItem("Imagen completa", "completa")
        self.area.addItem("Solo la zona elegida", "zona")
        self.area.setEnabled(ed.crop_frac is not None)
        self.area.setCurrentIndex(1 if ed.area == "zona" and ed.crop_frac is not None else 0)
        form.addRow("Zona:", self.area)
        self.fmt = QComboBox()
        self.fmt.addItems(["PNG", "TIFF", "JPG"])
        form.addRow("Formato:", self.fmt)
        self.quality = QSpinBox()
        self.quality.setRange(60, 100)
        self.quality.setValue(95)
        form.addRow("Calidad JPG:", self.quality)
        self.stamp = QCheckBox("Imprimir los datos del fotograma o la foto")
        form.addRow("", self.stamp)
        self.stamp_pos = QComboBox()
        from .. import operations as ops
        for k, t in ops.STAMP_POSITIONS:
            self.stamp_pos.addItem(t, k)
        form.addRow("Dónde:", self.stamp_pos)
        lay.addLayout(form)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(360, 220)
        self.preview.setStyleSheet("background: #18181b;")
        lay.addWidget(self.preview, 1)
        self.size_lbl = QLabel()
        self.size_lbl.setObjectName("muted")
        self.size_lbl.setWordWrap(True)
        lay.addWidget(self.size_lbl)
        self.warn = QLabel()
        self.warn.setWordWrap(True)
        lay.addWidget(self.warn)
        bb = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.ok = bb.addButton("Elegir destino y exportar…", QDialogButtonBox.AcceptRole)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        from .ops_dialogs import SanitizeCheck
        lay.addWidget(SanitizeCheck())  # «Limpiar metadatos», común a todas las exportaciones
        lay.addWidget(bb)
        if any(m.kind == "mask" and m.visible for m in ed.doc.marks):
            # con cubiertas, se prioriza la salida protegida (se puede cambiar)
            self.profile.setCurrentIndex(self.profile.findData("protegido"))
        self.profile.currentIndexChanged.connect(self._profile)
        for w in (self.content, self.area, self.fmt, self.stamp_pos):
            w.currentIndexChanged.connect(self._update)
        self.stamp.toggled.connect(self._update)
        self._profile()

    def _profile(self):
        k = self.profile.currentData()
        conf = {"rapida": ("todo", "PNG", False), "evidencia": ("limpia", "PNG", False),
                "informe": ("todo", "PNG", True), "presentacion": ("todo", "JPG", False),
                "protegido": ("todo", "PNG", False)}.get(k)
        free = k == "personalizado"
        if conf:
            self.content.setCurrentIndex(self.content.findData(conf[0]))
            self.fmt.setCurrentText(conf[1])
            self.stamp.setChecked(conf[2])
        self.content.setEnabled(free)
        self.fmt.setEnabled(free or k in ("rapida", "presentacion", "informe"))
        if k == "protegido":
            self.fmt.setCurrentText("PNG")
            self.fmt.setEnabled(False)
            # los datos impresos (caso, archivo, huella) identificarían la copia: no se permiten aquí
            self.stamp.setChecked(False)
        self.stamp.setEnabled(k != "protegido")
        self._update()

    def options(self) -> dict:
        return {"profile": self.profile.currentData(), "content": self.content.currentData(),
                "area": self.area.currentData(), "fmt": self.fmt.currentText(), "quality": self.quality.value(),
                "stamp": self.stamp.isChecked() and self.profile.currentData() != "protegido",
                "stamp_pos": self.stamp_pos.currentData(),
                "protected": self.profile.currentData() == "protegido"}

    def _update(self):
        o = self.options()
        self.quality.setEnabled(o["fmt"] == "JPG")
        self.stamp_pos.setEnabled(o["stamp"])
        img, (w, h) = self.ed.export_preview(o, max_side=560)
        self.preview.setPixmap(QPixmap.fromImage(img).scaled(self.preview.size(), Qt.KeepAspectRatio,
                                                               Qt.SmoothTransformation))
        self.size_lbl.setText(f"Tamaño final: {w} × {h} px · "
                              + ("imagen completa" if o["area"] == "completa" else "solo la zona elegida")
                              + (" · con los datos impresos (vista previa con el contenido real)" if o["stamp"] else "")
                              + (" · ⚠ Vista previa incompleta: no se pudieron dibujar los datos impresos; la "
                                 "exportación los imprimirá igualmente o avisará del fallo"
                                 if getattr(self.ed, "preview_incomplete", False) else ""))
        warn = []
        masks = [m for m in self.ed.doc.marks if m.kind in PRIVACY]
        if o["content"] == "limpia":
            warn.append("⚠ La evidencia limpia omite TODAS las marcas" + (" y las ocultaciones: la zona tapada "
                        "quedará visible." if masks else "."))
        problem = self.ed.protected_problem(o) if o["protected"] else None
        if o["protected"]:
            if problem:
                warn.append("⚠ " + problem)
            if any(m.kind in ("pixelate", "blur") and m.visible for m in masks):
                warn.append("El pixelado y el desenfoque son efectos visuales que pueden dejar información "
                            "reconocible: no garantizan la anonimización. Use la cubierta opaca para ocultar.")
            warn.append("Se entrega solo la imagen aplanada, sin ficha .txt ni rutas, y se comprueba la copia "
                        "reabierta. El registro completo queda en el caso.")
        if any(not m.visible for m in masks):
            warn.append("⚠ Hay ocultaciones desactivadas: no se aplicarán.")
        out = self.ed.outside_marks(o)
        if out:
            warn.append(f"⚠ {out} marca(s) quedan total o parcialmente fuera de la zona exportada.")
        self.warn.setText("\n".join(warn))
        self.ok.setEnabled(not problem)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.preview.pixmap() is not None and not self.preview.pixmap().isNull():
            QTimer.singleShot(0, self._update)


# ====================================================================== editor
class MarksEditor(QDialog):
    """Ventana del editor. `host` es la ventana principal (ajustes, caso, registro). `sel` es la selección
    inmutable (services.capture.Selection) y `cap` la base preparada (services.capture.Capture)."""
    exported = Signal(str)

    def __init__(self, host, sel, cap, work_dir: Path, stamp_rows=None):
        super().__init__(host)
        self.host, self.sel, self.cap, self.work = host, sel, cap, Path(work_dir)
        self.stamp_rows = stamp_rows
        self.case = host.case  # el registro va siempre al caso en que se empezó
        self.setWindowTitle(f"Anotar — {sel.label()} · caso «{Path(sel.case_root).name}»")
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        self.settings = host.settings
        self.doc = MarkDoc(source={"kind": sel.kind, "path": sel.src, "sha256": cap.sha, "file_sig": sel.sig,
                                   "width": cap.width, "height": cap.height},
                           frame=sel.frame_dict(),
                           view={"rotation": sel.rotation, "filters": list(sel.filters), "adjustments": sel.adj_desc},
                           case_id=Path(sel.case_root).name)
        self.rot = int(sel.rotation) % 360
        self.crop_frac: list[float] | None = None    # zona a exportar, CANÓNICA [l, t, r, b]
        self.area = "completa"
        if sel.visible:
            self._crop_from_rotated(sel.visible, self.rot)
            self.area = "completa"   # el zoom del visor no recorta la salida por defecto
        self.compare = False
        self.sel_id: str | None = None
        self.stamp_kind = str(self.settings.value("marks/stamp_kind", "num"))
        self.undo = QUndoStack(self)
        self.undo.cleanChanged.connect(lambda _c: self._update_status())
        self._merged_dirty = False
        self._styles = self._load_styles()
        self._merge_key = None
        self._layer_sig = None
        self._last_export: str | None = None
        self.raw_small = _reduce(Image.open(cap.raw))
        self.corr_small = self.raw_small if cap.corrected == cap.raw else _reduce(Image.open(cap.corrected))
        self.small_scale = self.raw_small.width / cap.width
        last = str(self.settings.value("marks/last_tool", "arrow"))
        self.tool = last if last in KINDS and last not in SENSITIVE_TOOLS else "arrow"
        self._build()
        self._relayer(force=True)
        self.set_tool(self.tool)
        self._update_status()
        self.resize(min(1400, int(host.width() * 0.92)) if host.width() > 600 else 1100,
                    min(900, int(host.height() * 0.92)) if host.height() > 500 else 760)
        QTimer.singleShot(0, self._initial_view)
        QTimer.singleShot(0, self._offer_draft)

    # ---------------------------------------------------------- construcción
    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(4)
        bar = QHBoxLayout()
        bar.setSpacing(2)
        self.tool_group = QButtonGroup(self)
        self.tool_group.setExclusive(True)
        self.tool_btns: dict[str, QToolButton] = {}
        for key, icon, tip in TOOLS:
            b = QToolButton()
            b.setIcon(theme.icon(icon))
            b.setToolTip(tip)
            b.setCheckable(True)
            b.setIconSize(QSize(18, 18))
            b.clicked.connect(lambda _=False, k=key: self.set_tool(k))
            self.tool_group.addButton(b)
            bar.addWidget(b)
            self.tool_btns[key] = b
        self.more_btn = MenuButton()
        self.more_btn.setText("Más")
        self.more_btn.setToolTip("Más herramientas: líneas, formas, dibujo libre, llamadas, sellos, desenfoque, zona")
        self.more_btn.setCheckable(True)
        self.more_btn.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self.more_btn)
        for key, icon, tip in MORE_TOOLS:
            a = menu.addAction(theme.icon(icon), tip)
            a.triggered.connect(lambda _=False, k=key: self.set_tool(k))
        self.more_btn.setMenu(menu)
        self.tool_group.addButton(self.more_btn)
        bar.addWidget(self.more_btn)
        bar.addSpacing(10)
        self.undo_act = self.undo.createUndoAction(self, "Deshacer")
        self.undo_act.setShortcut(QKeySequence.Undo)
        self.redo_act = self.undo.createRedoAction(self, "Rehacer")
        self.redo_act.setShortcuts([QKeySequence("Ctrl+Shift+Z"), QKeySequence.Redo])
        self.addAction(self.undo_act)
        self.addAction(self.redo_act)
        # Ctrl+Z / Ctrl+Mayús+Z llegan siempre al editor cuando está delante (en el Mac chocaban con el
        # «Deshacer» de la barra de menús de la ventana principal y no hacía nada; 0.13.0)
        from ..ui import undo_keys
        self._undo_keys = undo_keys.install(self, self.undo.undo, self.undo.redo)
        for act, icon in ((self.undo_act, "undo-2"), (self.redo_act, "redo-2")):
            b = QToolButton()
            b.setDefaultAction(act)
            act.setIcon(theme.icon(icon))
            b.setIconSize(QSize(18, 18))
            bar.addWidget(b)
        dup = QAction(self)
        dup.setShortcut(QKeySequence("Ctrl+D"))
        dup.setShortcutContext(Qt.WidgetShortcut)  # al escribir un texto mandan los atajos del campo
        dup.triggered.connect(self.duplicate_selected)
        self._dup_act = dup
        exp = QAction(self)
        exp.setShortcut(QKeySequence("Ctrl+E"))
        exp.triggered.connect(lambda: self.export_copy())
        self.addAction(exp)
        bar.addSpacing(10)
        self.cmp_btn = QToolButton()
        self.cmp_btn.setIcon(theme.icon("columns"))
        self.cmp_btn.setToolTip("Comparar con la imagen base sin correcciones (las ocultaciones se mantienen)")
        self.cmp_btn.setCheckable(True)
        self.cmp_btn.toggled.connect(self.set_compare)
        bar.addWidget(self.cmp_btn)
        bar.addStretch(1)
        for t, slot in (("Ajustar", lambda: self.canvas.fit()), ("100 %", lambda: self.canvas.set_zoom(1 / self.small_scale))):
            b = QToolButton()
            b.setText(t)
            b.clicked.connect(slot)
            bar.addWidget(b)
        lay.addLayout(bar)

        split = QSplitter(Qt.Horizontal)
        self.canvas = Canvas(self)
        self.canvas.addAction(self._dup_act)
        self.canvas.zoomChanged.connect(self._update_status)
        split.addWidget(self.canvas)
        self.tabs = QTabWidget()
        self.props = PropsPanel(self)
        self.layers = LayersPanel(self)
        self.image_panel = ImagePanel(self)
        self.image_panel.viewer_adj.setText("Correcciones del visor ya aplicadas: " + (self.sel.adj_desc or "ninguna"))
        self.tabs.addTab(self.props, "Propiedades")
        self.tabs.addTab(self.layers, "Capas")
        self.tabs.addTab(self.image_panel, "Imagen")
        self.tabs.setMinimumWidth(250)
        split.addWidget(self.tabs)
        split.setStretchFactor(0, 1)
        split.setSizes([900, 300])
        lay.addWidget(split, 1)

        foot = QHBoxLayout()
        self.zoom_lbl = QLabel()
        self.zoom_lbl.setObjectName("muted")
        foot.addWidget(self.zoom_lbl)
        self.area_combo = QComboBox()
        self.area_combo.addItem("Imagen completa", "completa")
        self.area_combo.addItem("Solo zona elegida", "zona")
        self.area_combo.setToolTip("Qué se exporta. La zona se elige con «Más › Elegir la zona que se exporta»; "
                                   "al entrar es la que se veía ampliada en el visor.")
        self.area_combo.currentIndexChanged.connect(lambda _i: self.set_area(self.area_combo.currentData()))
        foot.addWidget(self.area_combo)
        self.size_lbl = QLabel()
        self.size_lbl.setObjectName("muted")
        foot.addWidget(self.size_lbl)
        self.status = QLabel()
        foot.addWidget(self.status, 1)
        self.back_btn = QPushButton("Volver al visor")
        self.back_btn.setVisible(False)
        self.back_btn.clicked.connect(self.close)
        foot.addWidget(self.back_btn)
        self.draft_btn = QPushButton(theme.icon("save"), "Guardar borrador")
        self.draft_btn.clicked.connect(self.save_draft)
        foot.addWidget(self.draft_btn)
        self.export_btn = QPushButton(theme.icon("download"), "Exportar copia…")
        self.export_btn.setDefault(True)
        self.export_btn.clicked.connect(lambda: self.export_copy())  # clicked pasa «checked»: no es una opción
        foot.addWidget(self.export_btn)
        cancel = QPushButton("Cerrar")
        cancel.clicked.connect(self.close)
        foot.addWidget(cancel)
        lay.addLayout(foot)

    def _initial_view(self):
        """Conserva el encuadre del visor al entrar (sin recortar la salida)."""
        if self.sel.visible:
            l, t, r, b = self.sel.visible
            w, h = self.canvas.layer.width(), self.canvas.layer.height()
            self.canvas.focus_rect(QRectF(l * w, t * h, (r - l) * w, (b - t) * h))
        else:
            self.canvas.fit()

    # ---------------------------------------------------------- mapa y capa
    @property
    def view_map(self) -> G.Mapping:
        return G.Mapping(self.cap.width, self.cap.height, self.rot, None, self.small_scale)

    def export_map(self, area: str, scale: float = 1.0) -> G.Mapping:
        rw, rh = G.rot_dims(self.cap.width, self.cap.height, self.rot)
        crop = G.crop_box(self.rotated_crop(), rw, rh) if area == "zona" and self.crop_frac else None
        return G.Mapping(self.cap.width, self.cap.height, self.rot, crop, scale)

    def rotated_crop(self):
        if not self.crop_frac:
            return None
        l, t, r, b = self.crop_frac
        a = G.rotate_uv(l, t, self.rot)
        c = G.rotate_uv(r, b, self.rot)
        return (min(a[0], c[0]), min(a[1], c[1]), max(a[0], c[0]), max(a[1], c[1]))

    def _crop_from_rotated(self, frac, rot):
        l, t, r, b = frac
        a = G.unrotate_uv(l, t, rot)
        c = G.unrotate_uv(r, b, rot)
        self.crop_frac = [min(a[0], c[0]), min(a[1], c[1]), max(a[0], c[0]), max(a[1], c[1])]

    def crop_layer_rect(self) -> QRectF | None:
        rc = self.rotated_crop()
        if rc is None or self.canvas.layer is None:
            return None
        w, h = self.canvas.layer.width(), self.canvas.layer.height()
        return QRectF(rc[0] * w, rc[1] * h, (rc[2] - rc[0]) * w, (rc[3] - rc[1]) * h)

    def _privacy_sig(self):
        return (tuple(json.dumps(m.to_dict(), sort_keys=True) for m in self.doc.marks if m.kind in PRIVACY),
                json.dumps(self.doc.image, sort_keys=True), self.rot, self.compare)

    def _relayer(self, force: bool = False):
        sig = self._privacy_sig()
        if not force and sig == self._layer_sig:
            return
        self._layer_sig = sig
        base = self.raw_small if self.compare else self.corr_small
        mp = self.view_map
        dimg = None if self.compare else self.doc.image
        # la base corregida y girada se guarda: mover una ocultación solo rehace las ocultaciones (R-08)
        bkey = (id(base), json.dumps(dimg, sort_keys=True), mp.rot, tuple(mp.crop), mp.scale, mp.rw, mp.rh,
                self.compare)
        cache = getattr(self, "_base_cache", None)
        if cache is None or cache[0] != bkey:
            cache = self._base_cache = (bkey, R.image_base(base, dimg, mp, corrections=not self.compare))
        img = R.image_layer(base, dimg, self.doc.marks, mp, corrections=not self.compare, privacy=True,
                            prepared=cache[1])
        self.canvas.layer = R.pil_to_qimage(img)
        self.canvas.update()

    # ---------------------------------------------------------- estado
    def selected(self) -> Mark | None:
        return self.doc.find(self.sel_id) if self.sel_id else None

    def select(self, mid: str | None, quiet: bool = False):
        self.sel_id = mid
        if not quiet:
            self.props.refresh()
            self.layers.refresh()
        self.canvas.update()

    def set_tool(self, tool: str):
        if self.canvas.poly:
            self.canvas.finish_poly()
        self.tool = tool
        b = self.tool_btns.get(tool, self.more_btn)
        b.setChecked(True)
        self.more_btn.setText("Más" if tool in self.tool_btns else KINDS.get(tool, "Zona"))
        if tool not in ("select",) and tool not in SENSITIVE_TOOLS:
            self.settings.setValue("marks/last_tool", tool)
        if tool != "select":
            self.sel_id = None
        self.props.refresh()
        self.layers.refresh()
        self.canvas.setCursor(Qt.ArrowCursor if tool == "select" else Qt.CrossCursor)
        self.canvas.update()
        self.canvas.setFocus()

    def tool_style(self, kind: str) -> dict:
        st = Mark(kind if kind in KINDS else "arrow").style
        st.update(self._styles.get(kind, {}))
        return st

    def _load_styles(self) -> dict:
        try:
            d = json.loads(str(self.settings.value("marks/styles", "{}")))
            return {k: {kk: vv for kk, vv in v.items() if kk in STYLE_KEYS_NO_TEXT}
                    for k, v in d.items() if k in KINDS and isinstance(v, dict)}
        except Exception:
            return {}

    def _remember_style(self, kind: str, key: str, value):
        if key not in STYLE_KEYS_NO_TEXT:
            return
        self._styles.setdefault(kind, {})[key] = value
        self.settings.setValue("marks/styles", json.dumps(self._styles))

    def new_mark(self, kind: str, pts) -> Mark:
        return Mark(kind, [list(p) for p in pts], style=dict(self.tool_style(kind)))

    def next_stamp_value(self) -> str:
        n = self.doc.stamp_next
        self.doc.stamp_next += 1
        if self.stamp_kind == "letter":
            s = ""
            k = n
            while k > 0:
                k, r = divmod(k - 1, 26)
                s = chr(65 + r) + s
            return s
        if self.stamp_kind == "code":
            return f"E{n}"
        return str(n)

    def set_stamp_kind(self, k: str):
        self.stamp_kind = k
        self.settings.setValue("marks/stamp_kind", k)

    # ---------------------------------------------------------- cambios con historial
    def commit(self, before: dict, text: str, merge: str | None = None):
        after = snapshot(self)
        cmd = StateCommand(self, before, after, text)
        self.undo.push(cmd)
        self.marks_changed()

    def add_mark(self, m: Mark, before: dict, text: str):
        self.doc.marks.append(m)
        self.commit(before, text)
        self.select(m.id)

    def marks_changed(self, live: bool = False):
        self._relayer()
        self.canvas.update()
        if not live:
            self.layers.refresh()
            self.props.refresh()
            self._update_status()

    def state_restored(self):
        if self.sel_id and not self.doc.find(self.sel_id):
            self.sel_id = None
        self.image_panel.refresh()
        self.area_combo.setEnabled(self.crop_frac is not None)
        self._relayer()
        self.marks_changed()

    def set_style(self, key, value, merge: str | None = None):
        m = self.selected()
        if m is None:
            if self.tool in KINDS:
                self._remember_style(self.tool, key, value)
            return
        if m.locked:
            return
        before = self._before_merge(merge, m.id)
        m.style[key] = value
        self._remember_style(m.kind, key, value)
        self._finish_merge(before, f"Cambiar {key}", merge, m.id)

    def set_attr(self, key, value, merge: str | None = None):
        m = self.selected()
        if m is None or (m.locked and key != "name") or getattr(m, key) == value:
            return
        before = self._before_merge(merge, m.id)
        setattr(m, key, value)
        self._finish_merge(before, "Editar texto" if key == "text" else "Cambiar nombre", merge, m.id)

    def _before_merge(self, merge, mid):
        """Cambios seguidos del mismo control (deslizar, escribir) forman UN paso del historial."""
        if merge and self._merge_key == (merge, mid) and self.undo.index() == self.undo.count() and self.undo.count():
            cmd = self.undo.command(self.undo.count() - 1)
            return cmd.before if isinstance(cmd, StateCommand) else snapshot(self)
        return snapshot(self)

    def _finish_merge(self, before, text, merge, mid):
        if merge and self._merge_key == (merge, mid) and self.undo.count():
            cmd = self.undo.command(self.undo.count() - 1)
            if isinstance(cmd, StateCommand):
                cmd.after = snapshot(self)
                # el paso fusionado cambió DESPUÉS de guardar: la pila sigue «limpia» pero hay cambios
                self._merged_dirty = self._merged_dirty or self.undo.isClean()
                self.marks_changed(live=True)
                self.layers.refresh()
                return
        self._merge_key = (merge, mid) if merge else None
        self.commit(before, text)

    def toggle_attr(self, mid: str, key: str):
        m = self.doc.find(mid)
        if m is None or (key == "visible" and m.locked):
            return
        before = snapshot(self)
        setattr(m, key, not getattr(m, key))
        self.commit(before, ("Mostrar u ocultar" if key == "visible" else "Bloquear o desbloquear") + f" «{m.label()}»")

    def delete_selected(self):
        m = self.selected()
        if m is None:
            return
        if m.locked:
            self.status.setText("La marca está bloqueada: desbloquéela en «Capas» para borrarla.")
            return
        before = snapshot(self)
        self.doc.marks.remove(m)
        self.sel_id = None
        self.commit(before, f"Borrar «{m.label()}»")

    def duplicate_selected(self):
        m = self.selected()
        if m is None:
            return
        before = snapshot(self)
        c = m.clone(new_id=True)
        c.locked = False
        mp = self.view_map
        d = 12  # desplazamiento visible
        c.pts = [list(mp.from_out(*(lambda q: (q[0] + d, q[1] + d))(mp.to_out(*p)))) for p in c.pts]
        if c.ctrl is not None:
            x, y = mp.to_out(*c.ctrl)
            c.ctrl = list(mp.from_out(x + d, y + d))
        self.doc.marks.insert(self.doc.marks.index(m) + 1, c)
        self.commit(before, "Duplicar")
        self.select(c.id)

    def reorder(self, delta: int):
        m = self.selected()
        if m is None:
            return
        ms = self.doc.marks
        i = ms.index(m)
        same = [k for k, x in enumerate(ms) if (x.kind in PRIVACY) == (m.kind in PRIVACY)]
        # el orden se respeta dentro de cada grupo (ocultación / marcas)
        pos = same.index(i) + delta
        pos = max(0, min(len(same) - 1, pos))
        j = same[pos]
        if j == i:
            return
        before = snapshot(self)
        ms.insert(j, ms.pop(i))
        self.commit(before, "Cambiar orden")

    def nudge(self, dx: float, dy: float):
        m = self.selected()
        if m is None or m.locked:
            return
        before = self._before_merge("nudge", m.id)
        mp = self.view_map

        def mv(q):
            x, y = mp.to_out(*q)
            return list(mp.from_out(x + dx, y + dy))
        m.pts = [mv(q) for q in m.pts]
        if m.ctrl is not None:
            m.ctrl = mv(m.ctrl)
        self._finish_merge(before, "Mover", "nudge", m.id)

    def reverse_selected(self):
        m = self.selected()
        if m is None or m.locked or len(m.pts) < 2:
            return
        before = snapshot(self)
        m.pts = list(reversed(m.pts))   # mismo trazado (el control no cambia), sentido contrario
        self.commit(before, "Invertir sentido")

    def focus_text(self):
        self.tabs.setCurrentWidget(self.props)
        self.props.refresh()
        self.props.text.setFocus()
        self.props.text.selectAll()

    # ---------------------------------------------------------- imagen
    def set_image(self, key: str, value: int):
        before = self._before_merge("img_" + key, "-")
        self.doc.image[key] = int(value)
        if not value:
            self.doc.image.pop(key, None)
        self._finish_merge(before, "Corrección de imagen", "img_" + key, "-")

    def image_commit(self):
        self._merge_key = None

    def rotate(self, d: int):
        before = snapshot(self)
        self.rot = (self.rot + d) % 360
        self.commit(before, "Girar")
        self._relayer(force=True)
        self.canvas.fit()

    def reset_image(self):
        if not self.doc.image and self.rot == self.sel.rotation % 360:
            return
        before = snapshot(self)
        self.doc.image = {}
        turned = self.rot != self.sel.rotation % 360
        self.rot = self.sel.rotation % 360  # también el giro de entrada, en la MISMA orden (se deshace de una vez)
        self.commit(before, "Restablecer ajustes")
        self.image_panel.refresh()
        if turned:
            self._relayer(force=True)
            self.canvas.fit()

    def clear_marks(self):
        ms = [m for m in self.doc.marks if m.kind not in PRIVACY]
        if not ms:
            return
        if QMessageBox.question(self, "Quitar marcas", f"¿Quitar las {len(ms)} marcas explicativas? Las "
                                "ocultaciones se conservan. Se puede deshacer.") != QMessageBox.Yes:
            return
        before = snapshot(self)
        self.doc.marks = [m for m in self.doc.marks if m.kind in PRIVACY or m.locked]
        self.sel_id = None
        self.commit(before, "Quitar marcas")

    def restore_all(self):
        if QMessageBox.question(self, "Restaurar todo", "¿Quitar todas las marcas, ocultaciones, correcciones "
                                "del editor y la zona elegida? Se puede deshacer.") != QMessageBox.Yes:
            return
        before = snapshot(self)
        self.doc.marks = []
        self.doc.image = {}
        self.rot = int(self.sel.rotation) % 360
        self.crop_frac = None
        self.area = "completa"
        self.sel_id = None
        self.commit(before, "Restaurar todo")
        self.image_panel.refresh()
        self._sync_area()

    def set_compare(self, on: bool):
        self.compare = bool(on)
        self._relayer(force=True)

    # ---------------------------------------------------------- zona exportada
    def set_crop_from(self, a, b, live: bool, before: dict | None = None):
        l, t = min(a[0], b[0]), min(a[1], b[1])
        r, bb = max(a[0], b[0]), max(a[1], b[1])
        l, t, r, bb = max(0.0, l), max(0.0, t), min(1.0, r), min(1.0, bb)
        if live:
            self.crop_frac = [l, t, r, bb]
            self.area = "zona"
            self.canvas.update()
            return
        if (r - l) * self.cap.width < 4 or (bb - t) * self.cap.height < 4:
            if before is not None:
                from ..annotations.commands import restore
                restore(self, before)
            return
        self.crop_frac = [l, t, r, bb]
        self.area = "zona"
        self.commit(before or snapshot(self), "Elegir zona")
        self._sync_area()

    def set_area(self, area: str):
        if area == "zona" and not self.crop_frac:
            self.status.setText("Elija la zona con «Más › Elegir la zona que se exporta».")
            area = "completa"
        self.area = area
        self._sync_area()
        self.canvas.update()

    def _sync_area(self):
        self.area_combo.blockSignals(True)
        self.area_combo.setCurrentIndex(1 if self.area == "zona" else 0)
        self.area_combo.blockSignals(False)
        self._update_status()

    # ---------------------------------------------------------- textos de ayuda
    def info_for(self, m: Mark) -> str:
        mp = self.export_map(self.area)
        parts = []
        if m.kind == "ruler" and len(m.pts) >= 2:
            parts.append(f"Distancia: {R.ruler_length_px(m, mp):.1f} px en el ráster de referencia "
                         f"({self.cap.width} × {self.cap.height}, base sin giro). Sin calibración: no es una "
                         "medida métrica.")
        vis = mp.visibility(m.bbox()) if m.kind not in ("text", "callout", "stamp") else "dentro"
        if vis != "dentro":
            parts.append("⚠ Esta marca queda " + ("fuera" if vis == "fuera" else "en parte fuera")
                         + " de la zona que se exporta.")
        if m.kind in ("pixelate", "blur"):
            parts.append("Efecto visual: puede dejar información reconocible. Para ocultar, use la cubierta opaca.")
        if m.locked:
            parts.append("Bloqueada: no se puede mover, cambiar ni borrar.")
        return "\n".join(parts)

    def info_for_tool(self, kind: str) -> str:
        return {"polygon": "Clic para cada vértice; doble clic o Intro para cerrar; Esc cancela.",
                "callout": "Arrastre desde el punto señalado hasta donde va el texto.",
                "stamp": "Cada clic pone el siguiente valor; cambiarlo no renumera los ya puestos.",
                "ruler": "Mide en píxeles de la imagen base, no en metros.",
                "crop": "Arrastre para elegir la zona que se exporta (las marcas de fuera se conservan)."}.get(kind, "")

    def _update_status(self):
        mp = self.export_map(self.area)
        z = self.canvas.zoom * self.small_scale
        self.zoom_lbl.setText(f"{z * 100:.0f} %")
        self.size_lbl.setText(f"Salida: {int(mp.out_w)} × {int(mp.out_h)} px")
        n = len([m for m in self.doc.marks if m.visible])
        self.area_combo.setEnabled(self.crop_frac is not None)
        msg = f"{n} marca(s)"
        if self._last_export:
            msg += f" · exportado {Path(self._last_export).name}"
        if self.has_changes():
            msg += " · cambios sin guardar"
        self.status.setText(msg)

    # ---------------------------------------------------------- exportación
    def outside_marks(self, o: dict) -> int:
        if o["area"] != "zona":
            return 0
        mp = self.export_map("zona")
        return sum(1 for m in self.doc.marks if m.visible and m.kind not in ("text", "callout", "stamp")
                   and mp.visibility(m.bbox()) != "dentro")

    def _render_opts(self, o: dict) -> tuple[bool, bool, bool, bool]:
        """(usar base corregida, correcciones del editor, marcas, ocultaciones)"""
        c = o["content"]
        if c == "limpia":
            return False, False, False, False
        if c == "marcas":
            return False, False, True, True
        if c == "correcciones":
            return True, True, False, True
        return True, True, True, True

    def export_preview(self, o: dict, max_side: int = 560):
        corr, edit, marks, priv = self._render_opts(o)
        full = self.export_map(o["area"])
        s = min(1.0, max_side / max(full.out_w, full.out_h, 1)) * 1.0
        base = self.corr_small if corr else self.raw_small
        k = self.small_scale
        # a la escala de la base reducida y después ajustado al tamaño de la vista previa
        mp = G.Mapping(self.cap.width, self.cap.height, self.rot, full.crop if o["area"] == "zona" else None, k)
        img = R.image_layer(base, self.doc.image if edit else None, self.doc.marks, mp, edit, priv)
        q = R.pil_to_qimage(img)
        if marks:
            p = QPainter(q)
            R.paint_marks(p, self.doc.marks, mp)
            p.end()
        if s < 1:
            q = q.scaled(int(full.out_w * s) or 1, int(full.out_h * s) or 1, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        size = (int(full.out_w), int(full.out_h))
        self.preview_incomplete = False
        if o.get("stamp") and self.stamp_rows and not o.get("protected"):
            q, size = self._stamped_preview(q, o, size)
        return q, size

    def _stamped_preview(self, q, o: dict, size):
        """Vista previa con los datos impresos de verdad (mismas filas) y el tamaño final real.

        Todo en memoria (auditoría 0.10.1, V08): el tamaño final sale de las métricas del texto, sin crear ni
        guardar un lienzo del tamaño de salida, y el sello se dibuja solo sobre la miniatura. Si algo falla, la
        vista previa queda marcada como incompleta y el diálogo lo dice."""
        from .. import operations as ops
        self.preview_incomplete = False
        rows, title = self.stamp_data(o)
        key = (size, o["stamp_pos"], tuple(rows), title)
        cache = getattr(self, "_stamp_size_cache", {})
        if len(cache) > 32:
            cache.clear()
        try:
            if key not in cache:
                cache[key] = tuple(ops.stamp_size(size, rows, o["stamp_pos"], title))
                self._stamp_size_cache = cache
            out = ops.stamp_qimage(q, rows, o["stamp_pos"], title)
            if out is None or out.isNull():
                raise RuntimeError("sello vacío")
            return out, cache[key]
        except Exception:
            self.preview_incomplete = True
            return q, cache.get(key, size)

    def protected_problem(self, o: dict) -> str | None:
        """Motivo por el que no se puede entregar una copia protegida, o None."""
        hidden = [m for m in self.doc.marks if m.kind in PRIVACY and not m.visible]
        if hidden:
            return (f"Hay {len(hidden)} ocultación(es) desactivada(s): actívelas o bórrelas antes de compartir "
                    "(una zona que se quería tapar quedaría visible).")
        if not self.protected_regions(o):
            return ("Compartir protegido exige al menos una cubierta opaca visible dentro de la zona exportada "
                    "(el pixelado y el desenfoque no cuentan como protección).")
        return None

    def protected_regions(self, o: dict, marks=None, mp=None) -> list:
        """Cubiertas opacas efectivas en coordenadas de salida: (marca, caja, color, forma o None)."""
        mp = mp or self.export_map(o["area"])
        out = []
        for m in (marks if marks is not None else self.doc.marks):
            if m.kind != "mask" or not m.visible or len(m.pts) < 2:
                continue
            box = R.privacy_box(m, mp, int(mp.out_w), int(mp.out_h))
            if box is None:
                continue
            c = QColor(m.style.get("fill") or m.style.get("color") or "#000000")
            shape = None
            if m.style.get("mask_shape") == "ellipse":
                # la comprobación usa la elipse geométrica exacta, calculada aparte de la máscara que pinta: si
                # la pintura se equivocara de forma (como en A01), la comprobación ya no lo confirmaría
                shape = R.ellipse_reference(m, mp, box)
            out.append((m, box, (c.red(), c.green(), c.blue()), shape))
        return out

    def effective(self, o: dict, marks=None, image=None) -> dict:
        """Descripción ÚNICA de lo que lleva de verdad la salida: la usan la ficha, el registro y el sello."""
        corr, edit, with_marks, priv = self._render_opts(o)
        marks = marks if marks is not None else self.doc.marks
        image = image if image is not None else self.doc.image
        mp = self.export_map(o["area"])
        counts, partial = {}, 0
        for m in marks:
            if not m.visible:
                continue
            is_priv = m.kind in PRIVACY
            if (is_priv and not priv) or (not is_priv and not with_marks):
                continue
            vis = mp.visibility(m.bbox()) if o["area"] == "zona" else "dentro"
            if vis == "fuera":
                continue
            if vis != "dentro":
                partial += 1
            counts[m.kind] = counts.get(m.kind, 0) + 1
        priv_n = sum(v for k, v in counts.items() if k in PRIVACY)
        marks_n = sum(v for k, v in counts.items() if k not in PRIVACY)
        if o["content"] == "limpia":
            kind = "COPIA DERIVADA sin marcas ni ocultaciones ni ajustes (evidencia limpia)"
        else:
            parts = []
            if marks_n:
                parts.append("con marcas")
            if priv_n:
                parts.append("con ocultaciones")
            if corr and (self.sel.filters or (edit and R.has_adjust(image))):
                parts.append("con ajustes de imagen")
            kind = "COPIA DERIVADA " + (", ".join(parts) if parts else "sin marcas")
        return {"marcas": counts, "ocultaciones": priv_n, "marcas_parciales": partial,
                "ajustes_visor": (self.sel.adj_desc or "ninguno") if corr else "no aplicados",
                "filtros_visor": list(self.sel.filters) if corr else [],
                "ajustes_editor": (dict(image) or "ninguno") if edit else "no aplicados",
                "descripcion": kind}

    def stamp_data(self, o: dict, eff: dict | None = None) -> tuple[list, str]:
        """Filas y título de los datos impresos DERIVADOS de lo que lleva de verdad la salida (`effective`), para
        que la banda nunca diga «con marcas» en una copia limpia (auditoría 0.10.1, A03). Lo usan la vista
        previa y la exportación."""
        eff = eff or self.effective(o)
        desc = eff["descripcion"]
        n_marks = sum(v for k, v in eff["marcas"].items() if k not in PRIVACY)
        if n_marks and eff["ocultaciones"]:
            title = "imagen con marcas y ocultaciones"
        elif n_marks:
            title = "imagen con marcas"
        elif eff["ocultaciones"]:
            title = "imagen con ocultaciones"
        else:
            title = "copia derivada sin marcas"
        rows = [r for r in (self.stamp_rows(o) if self.stamp_rows else []) if r[0] != "Contenido"]
        rows.append(("Contenido", desc[0].lower() + desc[1:] if desc.startswith("COPIA") else desc))
        return rows, "Visor Pericial · " + title

    def suggested_name(self, o: dict) -> str:
        stem = Path(self.sel.src).stem
        tag = {"todo": "_ajustada_marcas" if (self.sel.filters or R.has_adjust(self.doc.image)) else "_marcas",
               "marcas": "_marcas", "correcciones": "_ajustada", "limpia": "_limpia"}[o["content"]]
        ext = {"PNG": ".png", "TIFF": ".tiff", "JPG": ".jpg"}[o["fmt"]]
        if o["protected"]:
            return "imagen_protegida" + ext  # nombre neutro: ni el archivo ni el caso se deducen del nombre
        if self.sel.kind == "video":
            stem += f"_f{self.sel.ordinal:06d}"
        return stem + tag + ext

    def export_copy(self, options: dict | None = None, out: Path | None = None):
        """Pide opciones y destino, y exporta en segundo plano. Si se cancela o falla, el editor sigue."""
        if self.canvas.poly:
            self.canvas.finish_poly()
        if options is None:
            dlg = ExportDialog(self)
            if not dlg.exec():
                return
            options = dlg.options()
        o = options
        masks = [m for m in self.doc.marks if m.kind in PRIVACY and m.visible]
        if o["content"] in ("limpia",) and masks:
            if QMessageBox.question(self, "Exportar copia",
                                    "Hay zonas ocultadas y esta variante las mostrará sin ocultar. ¿Seguro que quiere "
                                    "exportarla?") != QMessageBox.Yes:
                return
        if o["protected"]:
            o = dict(o, stamp=False)
            why = self.protected_problem(o)
            if why:
                QMessageBox.information(self, "Compartir protegido", why)
                return
        from .save import ask_file
        if out is None:
            folder = self.case.sub("marcas") if not o["protected"] else self.case.sub("compartir")
            out = ask_file(self, folder / self.suggested_name(o), "Exportar copia", [self.sel.src])
            if out is None:
                return  # cancelado: el editor se conserva
        from .ops_dialogs import run_with_progress
        job = self._export_job(o, Path(out))
        run_with_progress(self, "Exportando copia con marcas", job, on_done=lambda res: self._exported(res, o))

    def _export_job(self, o: dict, out: Path):
        """Prepara un trabajo independiente del estado vivo del editor (copias profundas). Todo se comprueba en
        temporales (imagen, cubiertas, ficha, origen) antes de publicar; ver services.export_bundle.publish."""
        from .. import operations as ops
        from ..services import export_bundle as EB
        from ..services.capture import verify_source
        sel, cap = self.sel, self.cap
        if o["protected"] and o.get("stamp"):
            raise RuntimeError("Compartir protegido no admite datos impresos.")
        marks = [m.clone() for m in self.doc.marks]
        image = dict(self.doc.image)
        corr, edit, with_marks, priv = self._render_opts(o)
        mp = self.export_map(o["area"])
        work = self.work
        doc_snapshot = self.doc.to_dict()
        eff = self.effective(o, marks, image)
        stamp_rows, stamp_title = self.stamp_data(o, eff) if (o["stamp"] and self.stamp_rows) else (None, "")
        regions = self.protected_regions(o, marks, mp) if o["protected"] else []
        if o["protected"]:
            why = self.protected_problem(o)
            if why:
                raise RuntimeError(why)
        details = self._details(o, eff)
        rot = self.rot
        sanitize = ops.SANITIZE  # la preferencia al lanzar la exportación (R03)

        def sidecar_text(digest, checks):
            lines = [f"Imagen: {out.name}", f"SHA-256 imagen: {digest}",
                     f"Origen: {sel.src}", f"SHA-256 origen: {cap.sha}",
                     f"Exportado: {datetime.now().astimezone().isoformat(timespec='seconds')}",
                     f"Contenido: {details['contenido']}"]
            if sel.kind == "video":
                lines += [f"Fotograma: {sel.ordinal}", f"Tiempo: {sel.t:.6f} s",
                          f"PTS (como ffprobe): {sel.pts:.6f} s",
                          "Numeración: " + ("índice exacto" if sel.index_exact else "índice provisional")]
            lines += [f"Ajustes del visor: {eff['ajustes_visor']}",
                      f"Correcciones del editor: {eff['ajustes_editor']}", f"Giro: {rot}°",
                      f"Zona: {details['zona'] if isinstance(details['zona'], str) else 'recorte'}",
                      f"Marcas aplicadas: {eff['marcas'] or 'ninguna'}",
                      f"Ocultaciones aplicadas: {eff['ocultaciones']}",
                      f"{eff['descripcion']}: no es el original.",
                      "Comprobaciones: " + "; ".join(checks)]
            return "\n".join(lines) + "\n"

        def job(progress=None, cancelled=None):
            ops.check_source(sel.src, sel.sig)
            base = Image.open(cap.corrected if corr else cap.raw)
            base.load()
            q = R.compose(base, image if edit else None, marks, mp, corrections=edit, with_marks=with_marks,
                          privacy=priv)
            if stamp_rows:
                # sellado en memoria (antes: PIL → PNG en disco → QImage → PNG en disco → PIL; auditoría 0.11.1,
                # R-04). Mismo resultado: la imagen se pasa a RGB de 32 bits como al leer el PNG.
                from PySide6.QtGui import QImage
                q = ops.stamp_qimage(q.convertToFormat(QImage.Format_RGB32), stamp_rows, o["stamp_pos"],
                                     stamp_title)
                img = R.qimage_to_pil(q).convert("RGB")
            else:
                img = R.qimage_to_pil(q)
            if cancelled and cancelled():
                raise RuntimeError("Operación cancelada")

            def verify(tmp_path):
                if not o["protected"]:
                    return []
                others = [m for m in marks if m.kind not in PRIVACY and m.visible] if with_marks else []

                def repaint(pil):
                    q2 = R.pil_to_qimage(pil)
                    pp = QPainter(q2)
                    R.paint_marks(pp, others, mp)
                    pp.end()
                    return R.qimage_to_pil(q2)
                bad = EB.verify_cover(tmp_path, [r[1] for r in regions], [r[2] for r in regions],
                                      repaint if others else None, shapes=[r[3] for r in regions])
                if bad or not regions:
                    raise RuntimeError("La comprobación de la copia protegida ha fallado: alguna cubierta no tapa "
                                       "el 100 % de su zona. No se ha entregado nada.")
                n_ell = sum(1 for r in regions if r[3] is not None)
                return [f"{len(regions)} cubierta(s) opaca(s) comprobadas al 100 % en la copia reabierta"
                        + (f" ({n_ell} elíptica(s), comprobadas con su forma)" if n_ell else "")]

            def before_commit():
                # el origen sigue siendo EXACTAMENTE el que se preparó (huella completa)
                verify_source(sel.src, sel.sig, cap.sha, None, cancelled)

            pub = EB.publish(img, out, o["fmt"], o["quality"], protect=[sel.src], cancelled=cancelled,
                             verify=verify, before_commit=before_commit,
                             sidecar=None if o["protected"] else sidecar_text, sanitize=sanitize)
            outs = [pub.path] + ([pub.sidecar] if pub.sidecar else [])
            res = ops.Result(outs, ["Visor Pericial", "marcas", sel.src])
            if sanitize:
                res.sanitized = True  # ya limpia antes de la huella: no se vuelve a tocar después de publicar
                res.notes = "Metadatos eliminados de la copia (EXIF, GPS, XMP, IPTC, fechas, cámara y comentarios)."

            res.hashes = {pub.path: pub.sha256}
            res.published = pub
            res.doc = doc_snapshot
            res.details = dict(details, tamano=list(pub.size), comprobaciones=pub.checks)
            res.mode = "pericial (procesador)"
            return res
        return job

    def _details(self, o: dict, eff: dict) -> dict:
        d = {
            "contenido": dict(CONTENTS)[o["content"]], "perfil": dict(PROFILES)[o["profile"]],
            "formato": o["fmt"] + (f" calidad {o['quality']}" if o["fmt"] == "JPG" else ""),
            "zona": "imagen completa" if o["area"] == "completa" else
                    {"recorte_canonico": [round(v, 6) for v in (self.crop_frac or [])]},
            "giro": self.rot, "ajustes_visor": eff["ajustes_visor"], "filtros_visor": eff["filtros_visor"],
            "ajustes_editor": eff["ajustes_editor"], "marcas": eff["marcas"], "ocultaciones": eff["ocultaciones"],
            "marcas_parciales": eff["marcas_parciales"] or None, "descripcion": eff["descripcion"],
            "version_render": self.doc.to_dict().get("render_version"), "datos_impresos": bool(o["stamp"]),
            "estado": "Entrega completada" if self.case.writable else "Registro pendiente",
        }
        if self.sel.kind == "video":
            d.update(fotograma=self.sel.ordinal, tiempo=self.sel.t, pts=self.sel.pts, pista=self.sel.stream_index,
                     indice="exacto" if self.sel.index_exact else "provisional",
                     mismo_pts_que_anteriores=self.sel.tie_skip or None)
        if self.cap.notes:
            d["notas"] = self.cap.notes
        return d

    def _exported(self, res, o: dict):
        from ..dialogs.ops_dialogs import finish
        from ..state import SourceRef
        pub = res.published
        finish(self, self.case, SourceRef(self.sel.src, self.cap.sha), "Imagen con marcas", res, res.details)
        pending = not self.case.writable
        self._last_export = pub.path
        # la copia exportada es plana: las marcas editables se conservan además como borrador
        self.save_draft()
        self._update_status()
        self.back_btn.setVisible(True)
        self.status.setText(f"Exportado: {Path(pub.path).name}. " + (
            "⚠ Registro pendiente: el caso no admite escritura; se guardará al poder." if pending else
            "Entrega completada. Puede seguir editando o volver al visor."))
        self.exported.emit(pub.path)

    # ---------------------------------------------------------- borradores
    def draft_path(self) -> Path:
        from ..paths import config_dir
        return config_dir() / "borradores_marcas" / f"{self.sel.key()}.json"

    def save_draft(self) -> bool:
        d = self.doc.to_dict()
        d["editor"] = {"rot": self.rot, "crop": self.crop_frac, "area": self.area,
                       "saved": datetime.now().astimezone().isoformat(timespec="seconds")}
        try:
            save_json_atomic(self.draft_path(), d)
        except OSError as e:
            QMessageBox.critical(self, "Guardar borrador", f"No se pudo guardar el borrador: {e}")
            return False
        self._merged_dirty = False
        self.undo.setClean()
        self._update_status()
        self.status.setText("Borrador guardado (se recupera al volver a marcar este archivo y fotograma).")
        return True

    def _set_aside_draft(self, p: Path, why: str) -> Path | None:
        """Un borrador que no se puede aplicar se aparta con otro nombre (nunca se borra ni se pisa luego al
        guardar el nuevo)."""
        dest = p.with_name(f"{p.stem}_{why}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json")
        n = 1
        while dest.exists():
            dest = dest.with_name(f"{dest.stem}_{n}.json")
            n += 1
        try:
            os.replace(p, dest)
            return dest
        except OSError:
            return None

    def draft_problem(self, doc: MarkDoc) -> str | None:
        """Motivo por el que un borrador no corresponde a esta imagen (o None si corresponde)."""
        s0, s1 = doc.source.get("sha256"), self.cap.sha
        if s0 and s1 and s0 != s1:
            return "otra huella SHA-256"
        if doc.source.get("width") != self.cap.width or doc.source.get("height") != self.cap.height:
            return "otro tamaño de imagen"
        if self.sel.kind == "video":
            f = doc.frame or {}
            if f.get("stream_index") != self.sel.stream_index or f.get("ordinal") != self.sel.ordinal:
                return "otra pista o fotograma"
            p0, p1 = f.get("pts_seconds"), self.sel.pts
            if p0 is None or p1 is None or abs(float(p0) - float(p1)) > 1e-6:
                return "otro PTS"
            if int(f.get("tie_ordinal") or 0) != int(self.sel.tie_skip or 0):
                return "otro fotograma entre los de igual tiempo"
        if int((doc.view or {}).get("rotation") or 0) % 360 != int(self.sel.rotation or 0) % 360:
            return "otro giro de entrada"
        return None

    def _offer_draft(self):
        p = self.draft_path()
        if not p.is_file():
            old = self.draft_path().with_name(f"{self.sel.key(legacy=True)}.json")  # versiones anteriores
            if not old.is_file():
                return
            p = old
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            doc = MarkDoc.from_dict(d)
        except Exception as e:  # noqa: BLE001
            kept = self._set_aside_draft(p, "ilegible")
            QMessageBox.information(self, "Borrador", f"Hay un borrador de esta imagen que no se puede leer ({e}). "
                                    "Se conserva sin aplicarlo" + (f" como «{kept.name}»." if kept else "."))
            return
        why = self.draft_problem(doc)
        if why:
            kept = self._set_aside_draft(p, "incompatible")
            QMessageBox.information(self, "Borrador", f"Hay un borrador para esta ruta y fotograma, pero no "
                                    f"corresponde a esta imagen ({why}). Se conserva sin aplicarlo"
                                    + (f" como «{kept.name}»." if kept else "."))
            return
        when = (d.get("editor") or {}).get("saved", "")
        box = QMessageBox(QMessageBox.Question, "Borrador",
                          f"Hay un borrador de esta imagen guardado el {when[:16].replace('T', ' ')} con "
                          f"{len(doc.marks)} marca(s). ¿Recuperarlo?", parent=self)
        rec = box.addButton("Recuperar", QMessageBox.AcceptRole)
        box.addButton("Empezar de nuevo", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is not rec:
            return
        before = snapshot(self)
        self.doc.marks, self.doc.image, self.doc.stamp_next = doc.marks, doc.image, doc.stamp_next
        ed = d.get("editor") or {}
        self.rot = int(ed.get("rot", self.rot)) % 360
        self.crop_frac = ed.get("crop")
        self.area = ed.get("area", "completa") if self.crop_frac else "completa"
        self.commit(before, "Recuperar borrador")
        self._merged_dirty = False
        self.undo.setClean()
        self.image_panel.refresh()
        self._sync_area()
        self._relayer(force=True)

    # ---------------------------------------------------------- cierre
    def has_changes(self) -> bool:
        """Una única referencia: la revisión guardada de la pila de deshacer (más los pasos fusionados tras
        guardar). Exportar una copia plana no guarda el documento editable: lo hace save_draft."""
        try:
            return (not self.undo.isClean()) or self._merged_dirty
        except RuntimeError:  # pila ya destruida al cerrar
            return False

    def closeEvent(self, e):
        if self.has_changes():
            box = QMessageBox(QMessageBox.Question, "Anotar",
                              "Hay cambios sin exportar ni guardar como borrador.", parent=self)
            save = box.addButton("Guardar borrador", QMessageBox.AcceptRole)
            discard = box.addButton("Descartar", QMessageBox.DestructiveRole)
            box.addButton("Volver", QMessageBox.RejectRole)
            box.exec()
            b = box.clickedButton()
            if b is save:
                if not self.save_draft():
                    e.ignore()
                    return
            elif b is not discard:
                e.ignore()
                return
        shutil.rmtree(self.work, ignore_errors=True)  # temporales propios
        from ..ui import undo_keys
        undo_keys.remove_key_filter(getattr(self, "_undo_keys", None))
        if getattr(self.host, "marks_editor", None) is self:
            self.host.marks_editor = None
        # No se llama a QDialog.closeEvent: este llama a reject(), que aquí vuelve a pedir close(); Qt corta
        # esa vuelta y deja la ventana abierta (el botón «Cerrar» no cerraba). Se acepta el cierre aquí.
        e.accept()

    def reject(self):
        self.close()  # Esc y «Cerrar» pasan por la misma comprobación de cambios

