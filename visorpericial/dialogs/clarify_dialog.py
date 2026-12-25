"""Aclarar una matrícula u otro detalle: marcar la zona, unir los fotogramas y comparar con uno suelto (0.17.0)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QFormLayout, QGraphicsScene, QGraphicsView,
                               QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QSizePolicy, QSlider, QSpinBox,
                               QSplitter, QVBoxLayout, QWidget)

from .. import jobs
from ..media import human_time
from ..services import clarify
from ..ui import theme


def to_pixmap(rgb) -> QPixmap:
    h, w = rgb.shape[:2]
    return QPixmap.fromImage(QImage(rgb.tobytes(), w, h, w * 3, QImage.Format_RGB888).copy())


class QuadView(QGraphicsView):
    """El fotograma con las cuatro esquinas de la zona. Arrastrar: marcar; las esquinas se mueven una a una."""
    changed = Signal()
    GRIP = 14

    def __init__(self, rgb, par: float = 1.0, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.item = self.scene().addPixmap(to_pixmap(rgb))
        self.item.setTransformationMode(Qt.SmoothTransformation)
        self.size_px = (rgb.shape[1], rgb.shape[0])
        self.par = par
        self.quad: list[QPointF] = []
        self.active = -1          # esquina que se mueve con las flechas
        self._drag = None
        self._fitted = QRectF(self.item.boundingRect())
        self.setMouseTracking(True)
        self.setMinimumSize(360, 220)
        self.setBackgroundBrush(QColor("#111"))
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setAccessibleName("Fotograma: marque la matrícula")
        self.setToolTip("Arrastre un recuadro sobre la matrícula y lleve cada esquina a su sitio.\n"
                        "Rueda: ampliar. Botón derecho: mover la imagen. Doble clic: verla entera.\n"
                        "Flechas: mover la última esquina tocada un cuarto de píxel.")

    # ------------------------------------------------------------------ vista
    def show_rect(self, r: QRectF):
        self._fitted = QRectF(r)
        self.resetTransform()
        self.scale(self.par, 1.0)
        view = self.viewport().rect()
        k = min(view.width() / max(1.0, r.width() * self.par), view.height() / max(1.0, r.height()))
        self.scale(k, k)
        self.centerOn(r.center())

    def show_all(self):
        self.show_rect(QRectF(self.item.boundingRect()))

    def show_zone(self):
        r = QPolygonF(self.quad).boundingRect()
        self.show_rect(r.adjusted(-r.width() * .5, -r.height() * .9, r.width() * .5, r.height() * .9))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.show_rect(self._fitted)

    def wheelEvent(self, e):
        k = 1.2 ** (e.angleDelta().y() / 120)
        now = self.transform().m22()
        if 0.05 < now * k < 60:
            self.scale(k, k)
            self._fitted = self.mapToScene(self.viewport().rect()).boundingRect()

    def mouseDoubleClickEvent(self, _e):
        self.show_all()

    # ------------------------------------------------------------------ esquinas
    def points(self) -> list[tuple[float, float]]:
        return [(p.x(), p.y()) for p in self.quad]

    def set_points(self, pts):
        self.quad = [self._in(QPointF(x, y)) for x, y in pts]
        self.viewport().update()
        self.changed.emit()

    def _in(self, p: QPointF) -> QPointF:
        w, h = self.size_px
        return QPointF(min(max(p.x(), 0.0), w), min(max(p.y(), 0.0), h))

    def _corner_at(self, pos) -> int:
        best, dist = -1, self.GRIP
        for i, p in enumerate(self.quad):
            d = (QPointF(self.mapFromScene(p)) - QPointF(pos)).manhattanLength()
            if d <= dist:
                best, dist = i, d
        return best

    def mousePressEvent(self, e):
        pos = e.position().toPoint()
        if e.button() in (Qt.RightButton, Qt.MiddleButton):
            self._drag = ("vista", pos)
            self.viewport().setCursor(Qt.ClosedHandCursor)
        elif e.button() == Qt.LeftButton:
            i, p = self._corner_at(pos), self.mapToScene(pos)
            if i >= 0:
                self.active, self._drag = i, ("esquina", i)
            elif self.quad and QPolygonF(self.quad).containsPoint(p, Qt.OddEvenFill):
                self._drag = ("zona", p, list(self.quad))
            else:
                self._drag = ("nueva", self._in(p), list(self.quad))
        self.viewport().update()

    def mouseMoveEvent(self, e):
        pos = e.position().toPoint()
        if self._drag is None:
            over = self._corner_at(pos) >= 0
            self.viewport().setCursor(Qt.SizeAllCursor if over else Qt.CrossCursor)
            return
        kind, p = self._drag[0], self.mapToScene(pos)
        if kind == "vista":
            d = pos - self._drag[1]
            self._drag = ("vista", pos)
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - d.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - d.y())
            return
        if kind == "esquina":
            self.quad[self._drag[1]] = self._in(p)
        elif kind == "zona":
            d = p - self._drag[1]
            self.quad = [self._in(q + d) for q in self._drag[2]]
        else:
            r = QRectF(self._drag[1], self._in(p)).normalized()
            self.quad = [r.topLeft(), r.topRight(), r.bottomRight(), r.bottomLeft()]
        self.viewport().update()

    def mouseReleaseEvent(self, _e):
        drag, self._drag = self._drag, None
        self.viewport().setCursor(Qt.CrossCursor)
        if drag is None or drag[0] == "vista":
            self._fitted = self.mapToScene(self.viewport().rect()).boundingRect()
            return
        if drag[0] == "nueva":
            if clarify.check_quad(self.points()):  # un clic suelto no borra lo que ya estaba marcado
                self.quad = drag[2]
                self.viewport().update()
                return
            self.active = 0
            self.show_zone()  # de cerca, para colocar bien las esquinas
        self.viewport().update()
        self.changed.emit()

    def keyPressEvent(self, e):
        step = {Qt.Key_Left: (-.25, 0), Qt.Key_Right: (.25, 0), Qt.Key_Up: (0, -.25), Qt.Key_Down: (0, .25)}.get(e.key())
        if step and 0 <= self.active < len(self.quad):
            self.quad[self.active] = self._in(self.quad[self.active] + QPointF(*step))
            self.viewport().update()
            self.changed.emit()
            return
        super().keyPressEvent(e)

    def drawForeground(self, painter, _rect):
        if len(self.quad) != 4:
            return
        painter.save()
        painter.resetTransform()
        painter.setRenderHint(QPainter.Antialiasing)
        pts = [QPointF(self.mapFromScene(p)) for p in self.quad]
        for color, width in ((QColor(0, 0, 0, 170), 4), (QColor(theme.colors()["accent"]), 2)):
            painter.setPen(QPen(color, width))
            painter.setBrush(Qt.NoBrush)
            painter.drawPolygon(QPolygonF(pts))
        for i, p in enumerate(pts):
            painter.setBrush(QColor(theme.colors()["accent"]) if i == self.active else QColor("white"))
            painter.drawEllipse(p, 5, 5)
        painter.restore()


class Picture(QLabel):
    """Imagen que se ajusta al hueco sin deformarse."""

    def __init__(self, empty: str):
        super().__init__(empty)
        self._pix: QPixmap | None = None
        self._empty = empty
        self.setAlignment(Qt.AlignCenter)
        self.setWordWrap(True)
        self.setMinimumSize(260, 70)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.setStyleSheet("background:#111;color:#bbb;padding:4px")

    def sizeHint(self):
        return QSize(420, 150)

    def show_image(self, rgb):
        self._pix = None if rgb is None else to_pixmap(rgb)
        if self._pix is None:
            self.setText(self._empty)
        else:
            self._fit()

    def _fit(self):
        self.setPixmap(self._pix.scaled(self.contentsRect().size() - QSize(8, 8), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._pix is not None:
            self._fit()


class ClarifyDialog(QDialog):
    """`ctx`: lo que identifica el fotograma, fijado al abrir (ver window/clarify.py)."""

    def __init__(self, win, src: clarify.Source, ref: int, frame, ctx: dict):
        super().__init__(win)
        self.win, self.src, self.ref, self.ctx = win, src, ref, ctx
        self.stack: clarify.Stack | None = None
        self.result: dict | None = None
        self._gather = self._combine = None
        self._again = False
        self._closed = False
        self._filling = False
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle(f"Aclarar matrícula o detalle: {Path(src.path).name}, fotograma {ref}")
        room = win.screen().availableGeometry().size() if win.screen() else QSize(1280, 800)
        self.resize(min(1180, room.width() - 40), min(740, room.height() - 60))
        lay = QVBoxLayout(self)
        self.help = QLabel("1. Arrastre un recuadro sobre la matrícula y lleve cada esquina a la esquina de la placa.   "
                           "2. Pulse «Unir fotogramas».")
        self.help.setWordWrap(True)
        lay.addWidget(self.help)

        split = QSplitter(Qt.Horizontal)
        self.view = QuadView(frame, ctx.get("par", 1.0))
        self.view.changed.connect(self._zone_changed)
        split.addWidget(self.view)
        right = QWidget()
        col = QVBoxLayout(right)
        col.setContentsMargins(0, 0, 0, 0)
        self.single_lbl = QLabel("Un solo fotograma")
        self.single = Picture("Aquí se verá un fotograma suelto, para comparar.")
        self.out_lbl = QLabel("Fotogramas unidos")
        self.out = Picture("Aquí se verá el resultado.")
        for w in (self.single_lbl, self.single, self.out_lbl, self.out):
            col.addWidget(w, 1 if isinstance(w, Picture) else 0)
        split.addWidget(right)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setSizes([640, 460])
        split.setChildrenCollapsible(False)
        lay.addWidget(split, 1)

        low = QHBoxLayout()
        form = QFormLayout()
        row = QHBoxLayout()
        self.before, self.after = QSpinBox(), QSpinBox()
        n = len(src.times)
        for box, room_, name in ((self.before, ref, "Fotogramas anteriores"), (self.after, n - 1 - ref, "Fotogramas posteriores")):
            box.setRange(0, min(clarify.MAX_SIDE_FRAMES, room_))
            box.setValue(min(12, room_))
            box.setAccessibleName(name)
            box.valueChanged.connect(self._zone_changed)
        for w in (self.before, QLabel("antes y"), self.after, QLabel("después")):
            row.addWidget(w)
        row.addStretch(1)
        form.addRow("Fotogramas:", row)
        self.method = QComboBox()
        for key, text in clarify.METHODS:
            self.method.addItem(text, key)
        form.addRow("Unir con:", self.method)
        self.shape = QComboBox()
        self.shape.addItem("No enderezar", None)
        for key, text, _r in clarify.SHAPES:
            self.shape.addItem(f"Enderezar: {text[0].lower()}{text[1:]}", key)
        self.shape.setCurrentIndex(max(0, self.shape.findData(str(win.settings.value("clarify/shape", "larga")))))
        form.addRow("Forma:", self.shape)
        low.addLayout(form, 2)
        form = QFormLayout()
        self.scale = QComboBox()
        for k in clarify.SCALES:
            self.scale.addItem(f"{k} veces", k)
        self.scale.setCurrentIndex(self.scale.findData(4))
        form.addRow("Ampliar:", self.scale)
        self.sharpen = QSlider(Qt.Horizontal)
        self.sharpen.setRange(0, 100)
        self.sharpen.setAccessibleName("Nitidez")
        form.addRow("Nitidez:", self.sharpen)
        self.stretch = QCheckBox("Aumentar el contraste")
        form.addRow("", self.stretch)
        low.addLayout(form, 1)
        col = QVBoxLayout()
        self.list_lbl = QLabel("Fotogramas que se unen")
        col.addWidget(self.list_lbl)
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.setMaximumHeight(120)
        self.list.setToolTip("Quite la marca a los que salgan mal. Al elegir uno se ve suelto arriba.\nEl porcentaje dice "
                             "cuánto se parece al conjunto; no es la probabilidad de acertar la matrícula.")
        self.list.itemChanged.connect(self._option_changed)
        self.list.currentRowChanged.connect(self._show_single)
        col.addWidget(self.list)
        low.addLayout(col, 2)
        lay.addLayout(low)

        self.status = QLabel()
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        note = QLabel("El resultado es una copia derivada. No inventa nada, pero unir fotogramas mal colocados puede dejar trazos "
                      "dobles o falsos: dé por bueno solo lo que también se intuya en los fotogramas sueltos.")
        note.setWordWrap(True)
        note.setObjectName("muted")
        lay.addWidget(note)
        row = QHBoxLayout()
        row.addStretch(1)
        self.go = QPushButton("Unir fotogramas")
        self.go.setDefault(True)
        self.go.clicked.connect(lambda: self.run())
        self.save_btn = QPushButton("Guardar…")
        self.save_btn.setAutoDefault(False)
        self.save_btn.clicked.connect(lambda: self.win.save_clarified(self))
        close = QPushButton("Cerrar")
        close.setAutoDefault(False)
        close.clicked.connect(self.close)
        for b in (self.go, self.save_btn, close):
            row.addWidget(b)
        lay.addLayout(row)
        self.method.currentIndexChanged.connect(self._option_changed)
        self.shape.currentIndexChanged.connect(self._option_changed)
        self.scale.currentIndexChanged.connect(self._option_changed)
        self.sharpen.valueChanged.connect(self._option_changed)
        self.stretch.toggled.connect(self._option_changed)
        self._zone_changed()
        vis = ctx.get("visible")
        if vis:
            w, h = self.view.size_px
            self.view._fitted = QRectF(vis[0] * w, vis[1] * h, (vis[2] - vis[0]) * w, (vis[3] - vis[1]) * h)
        self.view.setFocus()

    # ------------------------------------------------------------------ estado
    def _zone_changed(self, *_):
        """Otra zona u otros fotogramas: lo calculado ya no vale."""
        if self._gather is not None:
            self._gather.cancel()
        self.stack = self.result = None
        self._filling = True
        self.list.clear()
        self._filling = False
        self.single.show_image(None)
        self.out.show_image(None)
        self.single_lbl.setText("Un solo fotograma")
        self.out_lbl.setText("Fotogramas unidos")
        bad = clarify.check_quad(self.view.points())
        self.status.setText(bad or "Zona marcada. Pulse «Unir fotogramas».")
        self._buttons()

    def _buttons(self):
        self.go.setEnabled(self._gather is None and not clarify.check_quad(self.view.points()))
        self.save_btn.setEnabled(self.result is not None and self._combine is None)

    def used(self) -> list[int]:
        return [i for i in range(self.list.count()) if self.list.item(i).checkState() == Qt.Checked]

    def options(self) -> dict:
        key = self.shape.currentData()
        return {"method": self.method.currentData(), "scale": self.scale.currentData(), "straighten": key is not None,
                "ratio": next((r for k, _t, r in clarify.SHAPES if k == key), None), "sharpen": self.sharpen.value(),
                "stretch": self.stretch.isChecked()}

    # ------------------------------------------------------------------ buscar la zona en los demás fotogramas
    def run(self):
        if self._gather is not None or clarify.check_quad(self.view.points()):
            return
        from .. import operations as ops
        sig = self.ctx.get("sig")

        def work(*a, progress=None, cancelled=None):
            ops.check_source(self.src.path, sig)
            res = clarify.gather(*a, progress=progress, cancelled=cancelled)
            ops.check_source(self.src.path, sig)
            return res

        def done(stack, job_quad=self.view.points()):
            self._gather = None
            if self._closed:
                return
            if job_quad != self.view.points():
                self._zone_changed()
                return
            self.stack = stack
            self._fill()
            self._recombine()

        def fail(m):
            self._gather = None
            if self._closed:
                return
            self._buttons()
            if "cancelad" not in m.lower():
                self.status.setText(m)
            elif self.stack is None:
                self.status.setText("Zona marcada. Pulse «Unir fotogramas».")
        self.status.setText("Buscando la zona en los fotogramas de alrededor…")
        self._gather = self.win.tasks.start("Buscando la matrícula en cada fotograma", work, self.src, self.ref, self.view.points(),
                                            self.before.value(), self.after.value(), self.ctx.get("par", 1.0),
                                            on_done=done, on_fail=fail)
        self._buttons()

    def _fill(self):
        self._filling = True
        self.list.clear()
        for i, s in enumerate(self.stack.shots):
            text = f"{s.ordinal}   {human_time(s.t)}   "
            text += "referencia" if i == self.stack.ref else s.why if s.warp is None else f"{s.score * 100:.0f} %" + (f", {s.why}" if s.why else "")
            it = QListWidgetItem(text)
            it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable if s.warp is not None else Qt.NoItemFlags)
            it.setCheckState(Qt.Unchecked if s.why else Qt.Checked)
            self.list.addItem(it)
        self._filling = False
        self.list.scrollToItem(self.list.item(self.stack.ref), QAbstractItemView.PositionAtCenter)

    # ------------------------------------------------------------------ unirlos
    def _option_changed(self, *_):
        if self._filling or self.stack is None:
            return
        self._recombine()

    def _recombine(self):
        """Vuelve a unir con las opciones de ahora. Si ya se está uniendo, se repite al terminar con lo último elegido."""
        if self._combine is not None:
            self._again = True
            return
        use = self.used()
        if not use:
            self.result = None
            self.out.show_image(None)
            self.status.setText("Marque al menos un fotograma.")
            self._buttons()
            return
        stack = self.stack

        def done(res):
            self._combine = None
            if self._closed:
                return
            if stack is not self.stack or self._again:
                self._again = False
                if self.stack is not None:
                    self._recombine()
                return
            self.result = res
            self.out.show_image(res["image"])
            self._show_single(self.list.currentRow())
            n = len(use)
            self.out_lbl.setText(f"{n} fotogramas unidos" if n > 1 else "Un fotograma: no hay nada que unir")
            self.status.setText(self.summary(use))
            self._buttons()

        def fail(m):
            self._combine = None
            self._again = False
            if not self._closed:
                self.result = None
                self.status.setText(m)
                self._buttons()
        self._again = False
        self._combine = jobs.start(clarify.combine, stack, use, on_done=done, on_fail=fail, **self.options())
        self._buttons()

    def summary(self, use) -> str:
        shots = self.stack.shots
        out = [i for i, s in enumerate(shots) if s.why]
        text = f"Unidos {len(use)} de {len(shots)} fotogramas buscados."
        if out:
            text += f" Apartados {len(out)}: {', '.join(sorted({shots[i].why for i in out}))}."
        if len(use) < 4:
            text += " ⚠ Son muy pocos: apenas mejora a un fotograma suelto."
        return " ".join([text, *self.stack.notes, *self.ctx.get("notes", [])])

    def _show_single(self, row: int):
        if self._filling or self.result is None or self.stack is None:
            return
        if row < 0 or row == self.stack.ref or self.stack.shots[row].warp is None:
            self.single.show_image(self.result["single"])
            self.single_lbl.setText(f"Un solo fotograma: {self.stack.shots[self.stack.ref].ordinal} (el de referencia)")
            return
        o = {**self.options(), "sharpen": 0, "stretch": False}
        self.single.show_image(clarify.combine(self.stack, [row], **o)["image"])
        self.single_lbl.setText(f"Un solo fotograma: {self.stack.shots[row].ordinal}")

    def closeEvent(self, e):
        self._closed = True
        for j in (self._gather, self._combine):
            if j is not None:
                j.cancel()
        if self.shape.currentData() is not None:
            self.win.settings.setValue("clarify/shape", self.shape.currentData())
        super().closeEvent(e)
