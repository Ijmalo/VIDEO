"""Editor de anotaciones sobre un fotograma o una foto: flechas, rectángulos, elipses, texto y
medidas en píxeles. El original no se toca: se guarda una copia anotada."""
from __future__ import annotations

import math
import sys
from pathlib import Path

from PySide6.QtCore import QLineF, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QImage, QKeySequence, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (QButtonGroup, QColorDialog, QDialog, QGraphicsEllipseItem, QGraphicsItem,
                               QGraphicsItemGroup, QGraphicsLineItem, QGraphicsPathItem, QGraphicsRectItem,
                               QGraphicsScene, QGraphicsSimpleTextItem, QGraphicsView, QHBoxLayout, QInputDialog,
                               QLabel, QPushButton, QSpinBox, QToolButton, QVBoxLayout)

from ..ui import theme

TOOLS = [("select", "mouse-pointer-2", "Seleccionar y mover (Supr borra)"),
         ("arrow", "move-up-right", "Flecha"),
         ("rect", "square", "Rectángulo"),
         ("ellipse", "circle", "Elipse"),
         ("text", "type", "Texto"),
         ("measure", "ruler", "Medir distancia en píxeles")]

COLORS = ["#ff3b30", "#ffcc00", "#34c759", "#0a84ff", "#ffffff", "#000000"]


def _arrow_path(a: QPointF, b: QPointF, width: float) -> QPainterPath:
    path = QPainterPath(a)
    line = QLineF(a, b)
    if line.length() < 1:
        return path
    head = max(10.0, width * 4)
    ang = math.atan2(-(b.y() - a.y()), b.x() - a.x())
    # La línea termina en la base de la punta para que no asome por delante.
    base = QPointF(b.x() - math.cos(ang) * head * 0.8, b.y() + math.sin(ang) * head * 0.8)
    path.lineTo(base)
    p1 = QPointF(b.x() - math.cos(ang - math.pi / 7) * head, b.y() + math.sin(ang - math.pi / 7) * head)
    p2 = QPointF(b.x() - math.cos(ang + math.pi / 7) * head, b.y() + math.sin(ang + math.pi / 7) * head)
    path.addPolygon(QPolygonF([b, p1, p2, b]))
    return path


class _View(QGraphicsView):
    def __init__(self, dlg: "AnnotateDialog"):
        super().__init__(dlg.scene)
        self.dlg = dlg
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setBackgroundBrush(QColor(20, 20, 22))
        self._start: QPointF | None = None
        self._item = None
        self._fitted = True

    def fit(self):
        self.fitInView(self.scene().sceneRect(), Qt.KeepAspectRatio)
        self._fitted = True

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._fitted:
            self.fit()

    def wheelEvent(self, e):
        k = 1.25 if e.angleDelta().y() > 0 else 0.8
        self.scale(k, k)
        self._fitted = False

    def _clamp(self, p: QPointF) -> QPointF:
        r = self.scene().sceneRect()
        return QPointF(min(max(p.x(), r.left()), r.right()), min(max(p.y(), r.top()), r.bottom()))

    def mousePressEvent(self, e):
        tool = self.dlg.tool
        if tool == "select" or e.button() != Qt.LeftButton:
            return super().mousePressEvent(e)
        p = self._clamp(self.mapToScene(e.position().toPoint()))
        if tool == "text":
            self.dlg.add_text(p)
            return
        self._start = p
        self._item = self.dlg.new_shape(tool, p)

    def mouseMoveEvent(self, e):
        if self._item is not None and self._start is not None:
            p = self._clamp(self.mapToScene(e.position().toPoint()))
            if e.modifiers() & Qt.ShiftModifier and self.dlg.tool in ("arrow", "measure"):
                # Mayús: línea horizontal o vertical.
                d = p - self._start
                p = QPointF(p.x(), self._start.y()) if abs(d.x()) > abs(d.y()) else QPointF(self._start.x(), p.y())
            self.dlg.update_shape(self._item, self._start, p)
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._item is not None:
            self.dlg.finish_shape(self._item)
            self._item = None
            self._start = None
            return
        super().mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.dlg.delete_selected()
            return
        super().keyPressEvent(e)


class AnnotateDialog(QDialog):
    """Abre `image_path` y permite anotarlo. Tras aceptar, `render_image()` devuelve la imagen anotada."""

    def __init__(self, image_path: str, title: str = "Anotar imagen", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(1100, 760)
        self.image = QImage(image_path)
        self.scene = QGraphicsScene(self)
        self.scene.addPixmap(QPixmap.fromImage(self.image)).setZValue(-1)
        self.scene.setSceneRect(QRectF(self.image.rect()))
        self.tool = "arrow"
        self.color = QColor(COLORS[0])
        self.items: list[QGraphicsItem] = []
        base = max(2, round(max(self.image.width(), self.image.height()) / 400))

        lay = QVBoxLayout(self)
        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        for key, ico, tip in TOOLS:
            b = QToolButton()
            b.setCheckable(True)
            b.setIcon(theme.icon(ico))
            b.setIconSize(QSize(theme.ICON, theme.ICON))
            b.setObjectName("icon")
            b.setFixedSize(theme.CTRL, theme.CTRL)
            b.setToolTip(tip)
            b.setChecked(key == self.tool)
            b.clicked.connect(lambda _=False, k=key: self.set_tool(k))
            self.group.addButton(b)
            bar.addWidget(b)
        bar.addSpacing(12)
        self.swatches = []
        for c in COLORS:
            s = QToolButton()
            s.setFixedSize(22, 22)
            s.setCheckable(True)
            s.setChecked(c == COLORS[0])
            s.setToolTip("Color")
            s.setStyleSheet(f"QToolButton{{background:{c};border:1px solid #888;border-radius:11px}}"
                            f"QToolButton:checked{{border:3px solid #0a84ff}}")
            s.clicked.connect(lambda _=False, col=c, btn=s: self.set_color(QColor(col), btn))
            self.swatches.append(s)
            bar.addWidget(s)
        more = QToolButton()
        more.setIcon(theme.icon("palette"))
        more.setObjectName("icon")
        more.setFixedSize(theme.CTRL, theme.CTRL)
        more.setToolTip("Otro color…")
        more.clicked.connect(self.pick_color)
        bar.addWidget(more)
        bar.addSpacing(12)
        bar.addWidget(QLabel("Grosor"))
        self.width_spin = QSpinBox()
        self.width_spin.setRange(1, 60)
        self.width_spin.setValue(base)
        bar.addWidget(self.width_spin)
        bar.addWidget(QLabel("Texto"))
        self.font_spin = QSpinBox()
        self.font_spin.setRange(6, 400)
        self.font_spin.setValue(max(12, base * 8))
        bar.addWidget(self.font_spin)
        bar.addStretch(1)
        for ico, tip, slot in (("undo-2", "Deshacer la última anotación (Cmd+Z)" if sys.platform == "darwin" else "Deshacer la última anotación (Ctrl+Z)", self.undo),
                               ("trash-2", "Borrar todas las anotaciones", self.clear),
                               ("scan", "Ver la imagen completa", lambda: self.view.fit())):
            b = QToolButton()
            b.setIcon(theme.icon(ico))
            b.setObjectName("icon")
            b.setFixedSize(theme.CTRL, theme.CTRL)
            b.setToolTip(tip)
            b.clicked.connect(slot)
            bar.addWidget(b)
        lay.addLayout(bar)

        self.view = _View(self)
        lay.addWidget(self.view, 1)
        hint = QLabel("Arrastre para dibujar · Mayús: línea recta · Rueda: ampliar · "
                      "Con «Seleccionar» puede mover o borrar (Supr) cada anotación. El original no se modifica.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        cancel = QPushButton("Cancelar")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Guardar copia anotada")
        save.setObjectName("primary")
        save.setDefault(True)
        save.clicked.connect(self.accept)
        bottom.addWidget(cancel)
        bottom.addWidget(save)
        lay.addLayout(bottom)

    # ------------------------------------------------------------------ estado
    def set_tool(self, key: str):
        self.tool = key
        self.view.setDragMode(QGraphicsView.RubberBandDrag if key == "select" else QGraphicsView.NoDrag)
        self.view.setCursor(Qt.ArrowCursor if key == "select" else Qt.CrossCursor)

    def set_color(self, c: QColor, btn=None):
        self.color = c
        for s in self.swatches:
            s.setChecked(s is btn)
        for it in self.scene.selectedItems():
            self._recolor(it, c)

    def pick_color(self):
        c = QColorDialog.getColor(self.color, self, "Color")
        if c.isValid():
            self.set_color(c)

    def _pen(self) -> QPen:
        p = QPen(self.color, self.width_spin.value())
        p.setCapStyle(Qt.RoundCap)
        p.setJoinStyle(Qt.RoundJoin)
        return p

    def _font(self) -> QFont:
        f = QFont()
        f.setPixelSize(self.font_spin.value())
        f.setBold(True)
        return f

    @staticmethod
    def _recolor(it, c: QColor):
        items = it.childItems() if isinstance(it, QGraphicsItemGroup) else [it]
        for x in items:
            if isinstance(x, QGraphicsSimpleTextItem):
                x.setBrush(QBrush(c))
            elif hasattr(x, "pen"):
                pen = x.pen()
                pen.setColor(c)
                x.setPen(pen)
                if isinstance(x, QGraphicsPathItem):
                    x.setBrush(QBrush(c))

    # ------------------------------------------------------------------ formas
    def new_shape(self, tool: str, p: QPointF):
        pen = self._pen()
        if tool == "rect":
            it = QGraphicsRectItem(QRectF(p, p))
        elif tool == "ellipse":
            it = QGraphicsEllipseItem(QRectF(p, p))
        elif tool == "arrow":
            it = QGraphicsPathItem(_arrow_path(p, p, pen.widthF()))
            it.setBrush(QBrush(self.color))
        else:  # measure
            line = QGraphicsLineItem(QLineF(p, p))
            line.setPen(pen)
            label = self._outlined_text("")
            g = QGraphicsItemGroup()
            g.addToGroup(line)
            g.addToGroup(label)
            g.line, g.label = line, label
            self.scene.addItem(g)
            return g
        it.setPen(pen)
        self.scene.addItem(it)
        return it

    def update_shape(self, it, a: QPointF, b: QPointF):
        if isinstance(it, (QGraphicsRectItem, QGraphicsEllipseItem)):
            it.setRect(QRectF(a, b).normalized())
        elif isinstance(it, QGraphicsPathItem):
            it.setPath(_arrow_path(a, b, it.pen().widthF()))
        else:
            it.line.setLine(QLineF(a, b))
            d = QLineF(a, b).length()
            it.label.setText(f"{d:.1f} px")
            mid = (a + b) / 2
            it.label.setPos(mid + QPointF(8, -it.label.boundingRect().height() - 4))

    def finish_shape(self, it):
        r = it.childrenBoundingRect() if isinstance(it, QGraphicsItemGroup) else it.boundingRect()
        if r.width() < 3 and r.height() < 3:
            self.scene.removeItem(it)
            return
        self._register(it)

    def _outlined_text(self, text: str) -> QGraphicsSimpleTextItem:
        t = QGraphicsSimpleTextItem(text)
        t.setFont(self._font())
        t.setBrush(QBrush(self.color))
        outline = QColor(0, 0, 0) if self.color.lightness() > 100 else QColor(255, 255, 255)
        t.setPen(QPen(outline, max(1.0, self.font_spin.value() / 18)))
        return t

    def add_text(self, p: QPointF):
        text, ok = QInputDialog.getText(self, "Texto", "Texto de la anotación:")
        if not ok or not text.strip():
            return
        t = self._outlined_text(text.strip())
        t.setPos(p)
        self.scene.addItem(t)
        self._register(t)

    def _register(self, it):
        it.setFlag(QGraphicsItem.ItemIsMovable, True)
        it.setFlag(QGraphicsItem.ItemIsSelectable, True)
        self.items.append(it)

    def delete_selected(self):
        for it in self.scene.selectedItems():
            if it in self.items:
                self.items.remove(it)
            self.scene.removeItem(it)

    def undo(self):
        if self.items:
            self.scene.removeItem(self.items.pop())

    def clear(self):
        while self.items:
            self.scene.removeItem(self.items.pop())

    def keyPressEvent(self, e):
        if e.matches(QKeySequence.Undo):
            self.undo()
            return
        super().keyPressEvent(e)

    # ------------------------------------------------------------------ salida
    def annotation_count(self) -> int:
        return len(self.items)

    def measurements(self) -> list[str]:
        return [it.label.text() for it in self.items if isinstance(it, QGraphicsItemGroup)]

    def render_image(self) -> QImage:
        self.scene.clearSelection()
        out = QImage(self.image.size(), QImage.Format_RGB32)
        out.fill(Qt.black)
        p = QPainter(out)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        self.scene.render(p, QRectF(out.rect()), self.scene.sceneRect())
        p.end()
        return out

    def save(self, out: Path) -> Path:
        img = self.render_image()
        if not img.save(str(out)):
            raise RuntimeError(f"No se pudo guardar {out}")
        return out
