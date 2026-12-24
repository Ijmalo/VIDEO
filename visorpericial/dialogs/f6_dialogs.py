"""F6: comparador original/ajustado, histograma, sensibilidad de mediciones, gestor de casos, plantilla de
datos impresos y verificación del manifiesto."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFormLayout, QHBoxLayout, QHeaderView, QLabel, QListWidget, QListWidgetItem,
                               QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..ui.decimal_spin import DecimalSpinBox
from ..media import human_time


# ====================================================================== comparador
class CompareView(QWidget):
    """Dos imágenes del MISMO tamaño con zoom y desplazamiento vinculados."""

    MODES = [("vertical", "Cortinilla vertical"), ("horizontal", "Cortinilla horizontal"),
             ("lado", "Lado a lado"), ("pulsar", "Pulsar para ver el original")]

    def __init__(self, a: QImage, b: QImage, parent=None):
        super().__init__(parent)
        self.a, self.b = a, b          # a = original, b = ajustada
        self.mode = "vertical"
        self.split = 0.5
        self.zoom, self.off, self.fitted = 1.0, QPointF(0, 0), True
        self.hold = False
        self._drag = None
        self.setMouseTracking(True)
        self.setMinimumSize(480, 320)
        self.setFocusPolicy(Qt.StrongFocus)

    def fit(self):
        w, h = self.a.width(), self.a.height()
        cols = 2 if self.mode == "lado" else 1
        k = min((self.width() / cols - 10) / max(1, w), (self.height() - 10) / max(1, h))
        self.zoom = max(0.02, k)
        self.off = QPointF((self.width() / cols - w * self.zoom) / 2, (self.height() - h * self.zoom) / 2)
        self.fitted = True
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.fitted:
            self.fit()

    def set_mode(self, m: str):
        self.mode = m
        self.fit()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(20, 20, 22))
        p.setRenderHint(QPainter.SmoothPixmapTransform, self.zoom < 2)
        W, H = self.width(), self.height()

        def draw(img, ox=0.0, clip: QRectF | None = None):
            p.save()
            if clip is not None:
                p.setClipRect(clip)
            p.translate(self.off.x() + ox, self.off.y())
            p.scale(self.zoom, self.zoom)
            p.drawImage(0, 0, img)
            p.restore()
        if self.mode == "lado":
            draw(self.a, 0, QRectF(0, 0, W / 2, H))
            draw(self.b, W / 2, QRectF(W / 2, 0, W / 2, H))
            p.setPen(QPen(QColor("#ffffff"), 1))
            p.drawLine(QPointF(W / 2, 0), QPointF(W / 2, H))
            labels = [(QRectF(8, 8, 120, 22), "Original"), (QRectF(W / 2 + 8, 8, 120, 22), "Ajustada")]
        elif self.mode == "pulsar":
            draw(self.a if self.hold else self.b)
            labels = [(QRectF(8, 8, 260, 22), "Original (suelte para ver la ajustada)" if self.hold
                       else "Ajustada (mantenga pulsado para ver el original)")]
        else:
            draw(self.b)
            if self.mode == "vertical":
                x = W * self.split
                draw(self.a, 0, QRectF(0, 0, x, H))
                p.setPen(QPen(QColor("#ffffff"), 2))
                p.drawLine(QPointF(x, 0), QPointF(x, H))
            else:
                y = H * self.split
                draw(self.a, 0, QRectF(0, 0, W, y))
                p.setPen(QPen(QColor("#ffffff"), 2))
                p.drawLine(QPointF(0, y), QPointF(W, y))
            labels = [(QRectF(8, 8, 200, 22), "Original ◀ ▶ Ajustada" if self.mode == "vertical"
                       else "Original arriba · ajustada abajo")]
        fm = p.fontMetrics()
        for r, t in labels:
            r = QRectF(r.x(), r.y(), fm.horizontalAdvance(t) + 16, max(22, fm.height() + 6))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 170))
            p.drawRoundedRect(r, 5, 5)
            p.setPen(QColor("#ffffff"))
            p.drawText(r, Qt.AlignCenter, t)

    def mousePressEvent(self, e):
        if self.mode == "pulsar" and e.button() == Qt.LeftButton:
            self.hold = True
            self.update()
            return
        if e.button() == Qt.LeftButton and self.mode in ("vertical", "horizontal") and not (e.modifiers() & Qt.ShiftModifier):
            self._drag = "split"
        else:
            self._drag = ("pan", e.position(), QPointF(self.off))
        self.mouseMoveEvent(e)

    def mouseMoveEvent(self, e):
        if self._drag == "split":
            self.split = max(0.0, min(1.0, (e.position().x() / max(1, self.width())) if self.mode == "vertical"
                                      else (e.position().y() / max(1, self.height()))))
            self.update()
        elif isinstance(self._drag, tuple):
            _k, a, off = self._drag
            self.off = off + (e.position() - a)
            self.fitted = False
            self.update()

    def mouseReleaseEvent(self, _e):
        self._drag = None
        if self.hold:
            self.hold = False
            self.update()

    def wheelEvent(self, e):
        dy = e.angleDelta().y()
        if not dy:
            return
        c = e.position()
        cols = 2 if self.mode == "lado" else 1
        if cols == 2 and c.x() > self.width() / 2:
            c = QPointF(c.x() - self.width() / 2, c.y())
        lx, ly = (c.x() - self.off.x()) / self.zoom, (c.y() - self.off.y()) / self.zoom
        self.zoom = max(0.02, min(40.0, self.zoom * (1.0015 ** dy)))
        self.off = QPointF(c.x() - lx * self.zoom, c.y() - ly * self.zoom)
        self.fitted = False
        self.update()


class CompareDialog(QDialog):
    def __init__(self, parent, raw_path: str, corr_path: str, title: str, rot: int = 0):
        super().__init__(parent)
        self.setWindowTitle(f"Comparar original y ajustada — {title}")
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        from PIL import Image
        from ..annotations import render as R
        a = Image.open(raw_path).convert("RGB")
        b = Image.open(corr_path).convert("RGB")
        if rot:
            a, b = R.geometry_step(a, rot, None), R.geometry_step(b, rot, None)
        lay = QVBoxLayout(self)
        row = QHBoxLayout()
        self.mode = QComboBox()
        for k, t in CompareView.MODES:
            self.mode.addItem(t, k)
        row.addWidget(QLabel("Modo:"))
        row.addWidget(self.mode)
        fit = QPushButton("Ajustar")
        row.addWidget(fit)
        row.addStretch(1)
        lay.addLayout(row)
        self.view = CompareView(R.pil_to_qimage(a), R.pil_to_qimage(b), self)
        self.mode.currentIndexChanged.connect(lambda _i: self.view.set_mode(self.mode.currentData()))
        fit.clicked.connect(self.view.fit)
        lay.addWidget(self.view, 1)
        note = QLabel("Las dos imágenes se extraen del mismo fotograma: la original sin ajustes y la ajustada con la "
                      "misma cadena de filtros del visor (FFmpeg). Rueda: ampliar las dos a la vez; Mayús + arrastrar: "
                      "desplazar.")
        note.setWordWrap(True)
        note.setObjectName("muted")
        lay.addWidget(note)
        self.resize(1100, 760)


# ====================================================================== histograma
class Histogram(QWidget):
    """Histograma de luminancia y RGB del fotograma visible, con recortes en negros y blancos.
    Solo se calcula con el panel visible y como mucho unas pocas veces por segundo."""

    def __init__(self, grab, parent=None, request=None):
        super().__init__(parent)
        self.grab = grab            # grab(True) -> (None, clave); grab() -> (imagen, clave)
        self.request = request      # request(done): lo mismo sin esperar a mpv; `done(imagen)` llega después
        self._asked = 0.0           # cuándo se pidió la que está en camino
        self.hist = None
        self.channels = {"L": True, "R": False, "G": False, "B": False}
        self.clip = (0.0, 0.0)
        self.setMinimumHeight(140)
        self._key = None
        self.timer = QTimer(self)
        self.timer.setInterval(350)
        self.timer.timeout.connect(self.refresh)

    def showEvent(self, e):
        super().showEvent(e)
        self.timer.start()
        self.refresh()

    def hideEvent(self, e):
        super().hideEvent(e)
        self.timer.stop()

    def refresh(self, force: bool = False):
        if not self.isVisible():
            return
        # Primero solo la clave (instante, archivo, ajustes): si no cambió, no se copia el fotograma. Antes se
        # copiaba entero (4K: 33 MB; 100 MP: 400 MB) cada 350 ms aunque el vídeo estuviera en pausa (auditoría
        # 0.11.1, R-01). Reproduciendo, como mucho una copia por segundo (solo cambia el instante).
        import time
        try:
            _none, key = self.grab(True)
        except TypeError:
            key = None
        if key is not None and not force:
            if key == self._key:
                return
            only_time = (self._key is not None and len(key) == len(self._key)
                         and tuple(key[1:]) == tuple(self._key[1:]))
            if only_time and time.monotonic() - getattr(self, "_last_grab", 0.0) < 1.0:
                return
        now = time.monotonic()
        if self.request is not None:
            if now - self._asked < 3.0:
                return  # ya hay una en camino; si se perdió, se pide otra a los 3 s
            self._asked = self._last_grab = now

            def done(img, key=key):
                self._asked = 0.0
                self._set_image(img, key, force)
            try:
                self.request(done)
            except Exception:  # noqa: BLE001 — sin reproductor
                done(None)
            return
        self._last_grab = now
        self._set_image(*self.grab(), force)

    def _set_image(self, img, key, force: bool = False):
        if img is None:
            self.hist = None
            self._key = None
            self.update()
            return
        if key == self._key and not force:
            return
        self._key = key
        small = img.scaled(320, 320, Qt.KeepAspectRatio, Qt.FastTransformation).convertToFormat(QImage.Format_RGB888)
        from ..annotations import render as R  # con Pillow: se carga al usarlo, no al arrancar (0.16.2)
        pil = R.qimage_to_pil(small)
        r, g, b = pil.split()
        lum = pil.convert("L")
        self.hist = {"L": lum.histogram(), "R": r.histogram(), "G": g.histogram(), "B": b.histogram()}
        n = max(1, pil.width * pil.height)
        h = self.hist["L"]
        self.clip = (100.0 * h[0] / n, 100.0 * h[255] / n)
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(24, 24, 27))
        if not self.hist:
            p.setPen(QColor(160, 160, 160))
            p.drawText(self.rect(), Qt.AlignCenter, "Sin imagen")
            return
        W, H = self.width(), self.height() - 16
        cols = {"L": QColor(230, 230, 230, 170), "R": QColor(255, 80, 80, 140), "G": QColor(80, 220, 80, 140),
                "B": QColor(90, 140, 255, 150)}
        peak = max(max(self.hist[k][1:255]) for k, on in self.channels.items() if on) or 1
        for k, on in self.channels.items():
            if not on:
                continue
            path = QPainterPath(QPointF(0, H))
            for i, v in enumerate(self.hist[k]):
                path.lineTo(QPointF(i * W / 255.0, H - min(1.0, v / peak) * (H - 4)))
            path.lineTo(QPointF(W, H))
            p.setPen(Qt.NoPen)
            p.setBrush(cols[k])
            p.drawPath(path)
        texts = [f"Negros recortados {self.clip[0]:.1f} %", f"Blancos recortados {self.clip[1]:.1f} %"]
        if sum(p.fontMetrics().horizontalAdvance(t) for t in texts) > W - 24:  # en el panel no caben: se pisaban
            texts = [f"Negros {self.clip[0]:.1f} %", f"Blancos {self.clip[1]:.1f} %"]
        p.setPen(QColor("#f59e0b") if self.clip[0] > 0.5 else QColor(150, 150, 150))
        p.drawText(QRectF(4, H, W / 2, 16), Qt.AlignLeft, texts[0])
        p.setPen(QColor("#f59e0b") if self.clip[1] > 0.5 else QColor(150, 150, 150))
        p.drawText(QRectF(W / 2, H, W / 2 - 4, 16), Qt.AlignRight, texts[1])


class LevelsHistogram(Histogram):
    """Histograma del panel de ajustes, que además se edita: se arrastran los tiradores de negro (izquierda),
    blanco (derecha) y medios tonos (gamma, en medio) y se mueven los controles de Negro, Blanco y Gamma.
    Doble clic: restablece los niveles."""
    HANDLE = 9

    def __init__(self, grab, black, white, gamma, parent=None, request=None):
        super().__init__(grab, parent, request)
        self.black, self.white, self.gamma = black, white, gamma  # QSlider (0–60, 40–100, −100–100)
        self.setMinimumHeight(96)
        self.setMaximumHeight(130)
        self.setMouseTracking(True)
        self.setToolTip("Histograma de la imagen visible. Arrastre los triángulos para ajustar negro, medios tonos "
                        "(gamma) y blanco. Doble clic: restablecer los niveles.\nNegros y Blancos: parte de la imagen "
                        "que es negro o blanco puro y ha perdido el detalle (recortada).")
        self._drag = None
        for s in (black, white, gamma):
            s.valueChanged.connect(self.update)

    # posiciones (0–1) de los tiradores
    def _pos(self) -> dict:
        b, w = self.black.value() / 100.0, self.white.value() / 100.0
        t = min(0.95, max(0.05, 0.5 - self.gamma.value() / 200.0))  # gamma > 0 aclara: el tirador va a la izquierda
        return {"black": b, "white": w, "gamma": b + (w - b) * t}

    def _x(self, f: float) -> float:
        return f * (self.width() - 1)

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        H = self.height() - 16
        pos = self._pos()
        # zona fuera de los niveles, sombreada
        p.fillRect(QRectF(0, 0, self._x(pos["black"]), H), QColor(0, 0, 0, 110))
        p.fillRect(QRectF(self._x(pos["white"]), 0, self.width() - self._x(pos["white"]), H), QColor(0, 0, 0, 110))
        for k, col in (("black", QColor(20, 20, 20)), ("gamma", QColor(140, 140, 140)), ("white", QColor(245, 245, 245))):
            x = self._x(pos[k])
            p.setPen(QPen(QColor(120, 120, 120, 160), 1, Qt.DashLine))
            p.drawLine(QPointF(x, 0), QPointF(x, H))
            tri = QPainterPath(QPointF(x, H - self.HANDLE))
            tri.lineTo(QPointF(x - self.HANDLE * 0.7, H))
            tri.lineTo(QPointF(x + self.HANDLE * 0.7, H))
            tri.closeSubpath()
            p.setPen(QPen(QColor("#f59e0b") if self._drag == k else QColor(200, 200, 200), 1))
            p.setBrush(col)
            p.drawPath(tri)

    def _nearest(self, x: float) -> str:
        pos = self._pos()
        return min(pos, key=lambda k: abs(self._x(pos[k]) - x))

    def mousePressEvent(self, e):
        self._drag = self._nearest(e.position().x())
        self._move(e.position().x())

    def mouseMoveEvent(self, e):
        if self._drag:
            self._move(e.position().x())
        else:
            near = abs(self._x(self._pos()[self._nearest(e.position().x())]) - e.position().x()) < 10
            self.setCursor(Qt.SizeHorCursor if near else Qt.ArrowCursor)

    def mouseReleaseEvent(self, _e):
        self._drag = None
        self.update()

    def mouseDoubleClickEvent(self, _e):
        self.black.setValue(0)
        self.white.setValue(100)
        self.gamma.setValue(0)

    def _move(self, x: float):
        f = min(1.0, max(0.0, x / max(1, self.width() - 1)))
        if self._drag == "black":
            self.black.setValue(round(f * 100))
        elif self._drag == "white":
            self.white.setValue(round(f * 100))
        elif self._drag == "gamma":
            b, w = self.black.value() / 100.0, self.white.value() / 100.0
            t = (f - b) / max(0.01, w - b)
            self.gamma.setValue(int(round(min(100, max(-100, (0.5 - t) * 200)))))
        self.update()


class HistogramPanel(QWidget):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        self.hist = Histogram(self._grab, self, self._request)
        lay.addWidget(self.hist, 1)
        row = QHBoxLayout()
        for k, t in (("L", "Luminancia"), ("R", "R"), ("G", "G"), ("B", "B")):
            c = QCheckBox(t)
            c.setChecked(self.hist.channels[k])
            c.toggled.connect(lambda on, k=k: (self.hist.channels.__setitem__(k, on), self.hist.update()))
            row.addWidget(c)
        row.addStretch(1)
        lay.addLayout(row)
        self.src_lbl = QLabel()
        self.src_lbl.setWordWrap(True)
        self.src_lbl.setObjectName("muted")
        lay.addWidget(self.src_lbl)

    def _request(self, done):
        self._explain()
        self.win.view.grab_small(done)

    def _explain(self):
        w = self.win
        shaders = bool(getattr(w.view, "shader_src", None))
        self.src_lbl.setText("Muestra: imagen decodificada a resolución original"
                             + (" ANTES de los ajustes (los aplica la tarjeta gráfica al mostrarla)." if shaders else
                                (" con los ajustes del visor." if w.view_filter_chain() else " (sin ajustes).")))

    def _grab(self, key_only: bool = False):
        w = self.win
        if not w.state.path:
            self.src_lbl.setText("")
            return None, None
        try:
            key = (w.p.time_pos, w.state.path, tuple(w.view_filter_chain()))
        except Exception:
            key = None
        if key_only:
            return None, key
        self._explain()
        return w.view.grab_current_frame(), key


# ====================================================================== sensibilidad
class SensitivityDialog(QDialog):
    def __init__(self, parent, times: list[float], a: int, b: int, dist: float, title: str):
        super().__init__(parent)
        from ..services import measurements as MS
        self.MS, self.times, self.a, self.b, self.dist = MS, times, a, b, dist
        self.setWindowTitle(f"Sensibilidad — {title}")
        self.resize(720, 520)
        lay = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(QLabel("Mover A y B por separado ±"))
        self.k = QSpinBox()
        self.k.setRange(1, 5)
        self.k.valueChanged.connect(self.refresh)
        row.addWidget(self.k)
        row.addWidget(QLabel("fotogramas"))
        row.addStretch(1)
        lay.addLayout(row)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        lay.addWidget(self.summary)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["A", "B", "ΔA", "ΔB", "Δt (s)", "km/h"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        lay.addWidget(self.table, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        bb.accepted.connect(self.accept)
        lay.addWidget(bb)
        self.refresh()

    def result(self) -> dict:
        return self.MS.sensitivity(self.times, self.a, self.b, self.dist, self.k.value())

    def refresh(self):
        r = self.result()
        self.table.setRowCount(0)
        for f in r["filas"]:
            i = self.table.rowCount()
            self.table.insertRow(i)
            vals = [str(f["a"]), str(f["b"]), f"{f['da']:+d}", f"{f['db']:+d}", f"{f['dt']:.6f}",
                    "—" if f["kmh"] is None else f"{f['kmh']:.2f}"]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if f["da"] == 0 and f["db"] == 0:
                    it.setBackground(QColor(60, 90, 140))
                self.table.setItem(i, c, it)
        lines = [r["nota"]]
        if r["kmh_min"] is not None:
            lines.append(f"Velocidad entre <b>{r['kmh_min']:.2f}</b> y <b>{r['kmh_max']:.2f} km/h</b>; "
                         f"Δt entre {r['dt_min']:.6f} y {r['dt_max']:.6f} s.")
        elif not self.dist:
            lines.append("Indique la distancia para ver la velocidad.")
        if r["excluidas"]:
            lines.append(f"{len(r['excluidas'])} combinación(es) excluida(s): "
                         + ", ".join(f"A{d1:+d} B{d2:+d} ({why})" for d1, d2, why in r["excluidas"][:6]))
        self.summary.setText("<br>".join(lines))


# ====================================================================== gestor de casos
class CaseManagerDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Gestor de casos")
        self.resize(760, 440)
        lay = QVBoxLayout(self)
        self.active = QLabel()
        self.active.setWordWrap(True)
        lay.addWidget(self.active)
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(lambda _it: self._open())
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        for t, slot in (("Abrir / continuar", self._open), ("Nuevo caso…", win.new_case),
                        ("Abrir otra carpeta…", win.choose_case), ("Quitar de la lista", self._forget)):
            b = QPushButton(t)
            b.clicked.connect(lambda _=False, s=slot: (s(), self.refresh()))
            row.addWidget(b)
        row.addStretch(1)
        close = QPushButton("Cerrar")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        lay.addLayout(row)
        self.refresh()

    def refresh(self):
        w = self.win
        self.active.setText(f"Caso activo: <b>{Path(str(w.case.root)).name}</b> — {w.case.root}")
        self.list.clear()
        for root in w.known_cases():
            p = Path(root)
            info = self.case_summary(p)
            it = QListWidgetItem(f"{p.name}    ·    {info}")
            it.setData(Qt.UserRole, str(p))
            it.setToolTip(str(p))
            if Path(str(w.case.root)).resolve() == p.resolve() if p.exists() else False:
                it.setForeground(QColor("#22c55e"))
            self.list.addItem(it)

    @staticmethod
    def case_summary(p: Path) -> str:
        import hashlib
        from ..paths import config_dir
        if not p.exists():
            return "⚠ carpeta no disponible"
        parts = []
        log = p / "registro_custodia.jsonl"
        if log.exists():
            try:
                n = sum(1 for ln in open(log, "rb") if ln.strip())
                parts.append(f"{n} asientos")
            except OSError:
                parts.append("registro ilegible")
        key = hashlib.sha256(str(p.resolve()).encode()).hexdigest()[:16]
        q = config_dir() / "pendientes_custodia" / f"{key}.jsonl"
        if q.exists():
            parts.append("⚠ anotaciones pendientes de guardar")
        if (p / "sesion.json").exists():
            parts.append("sesión guardada")
        for f, label in (("marcadores.json", "marcadores"), ("mediciones.json", "mediciones")):
            if (p / f).exists():
                parts.append(label)
        return " · ".join(parts) or "vacío"

    def _sel(self) -> str | None:
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it else None

    def _open(self):
        root = self._sel()
        if root and Path(root).exists():
            self.win._set_case(root)
            self.win.offer_session_restore()

    def _forget(self):
        root = self._sel()
        if root:
            self.win.forget_case(root)


# ====================================================================== plantilla de datos impresos
class StampTemplateDialog(QDialog):
    """Tipografía, márgenes, fondo y orden de los datos impresos. Se guarda en la configuración y se aplica a
    todas las exportaciones con datos impresos (fotogramas, secuencias e imágenes con marcas)."""

    def __init__(self, win):
        super().__init__(win)
        from .. import operations as ops
        self.win, self.ops = win, ops
        self.setWindowTitle("Plantilla de datos impresos")
        lay = QVBoxLayout(self)
        form = QFormLayout()
        st = ops.stamp_style()
        self.scale = DecimalSpinBox()
        self.scale.setRange(0.5, 3.0)
        self.scale.setSingleStep(0.1)
        self.scale.setValue(st["font_scale"])
        form.addRow("Tamaño de letra (×):", self.scale)
        self.margin = DecimalSpinBox()
        self.margin.setRange(0.3, 3.0)
        self.margin.setSingleStep(0.1)
        self.margin.setValue(st["margin_scale"])
        form.addRow("Márgenes (×):", self.margin)
        self.alpha = QSpinBox()
        self.alpha.setRange(30, 100)
        self.alpha.setSuffix(" %")
        self.alpha.setValue(int(st["bg_alpha"] * 100))
        form.addRow("Opacidad del recuadro:", self.alpha)
        lay.addLayout(form)
        lay.addWidget(QLabel("Orden de los datos (arrastre para cambiarlo):"))
        self.order = QListWidget()
        self.order.setDragDropMode(QAbstractItemView.InternalMove)
        labels = {k: label for k, label, _d in ops.STAMP_FIELDS}
        for k in st["order"]:
            if k in labels:
                it = QListWidgetItem(labels[k])
                it.setData(Qt.UserRole, k)
                self.order.addItem(it)
        lay.addWidget(self.order, 1)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumHeight(160)
        lay.addWidget(self.preview)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel | QDialogButtonBox.RestoreDefaults)
        bb.accepted.connect(self.go)
        bb.rejected.connect(self.reject)
        bb.button(QDialogButtonBox.RestoreDefaults).clicked.connect(self._defaults)
        b = QPushButton("Vista previa")
        b.clicked.connect(self._preview)
        bb.addButton(b, QDialogButtonBox.ActionRole)
        lay.addWidget(bb)
        self._preview()

    def values(self) -> dict:
        return {"font_scale": self.scale.value(), "margin_scale": self.margin.value(),
                "bg_alpha": self.alpha.value() / 100.0,
                "order": [self.order.item(i).data(Qt.UserRole) for i in range(self.order.count())]}

    def _defaults(self):
        self.scale.setValue(1.0)
        self.margin.setValue(1.0)
        self.alpha.setValue(80)
        self.order.clear()
        for k, label, _d in self.ops.STAMP_FIELDS:
            it = QListWidgetItem(label)
            it.setData(Qt.UserRole, k)
            self.order.addItem(it)

    def _preview(self):
        import tempfile
        from PySide6.QtGui import QPixmap
        d = Path(tempfile.mkdtemp(prefix="vp_plantilla_"))
        try:
            from PIL import Image
            Image.new("RGB", (640, 360), (70, 90, 110)).save(d / "a.png")
            rows = [("Fotograma", "1245"), ("Tiempo", "00:00:41.500"), ("Archivo", "CAM02.mp4")]
            self.ops.stamp_image(str(d / "a.png"), d / "b.png", rows, "inf_izq", "Vista previa",
                                 style=self.values())
            self.preview.setPixmap(QPixmap(str(d / "b.png")).scaledToWidth(420, Qt.SmoothTransformation))
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    def go(self):
        self.ops.set_stamp_style(self.values())
        self.accept()


def show_manifest_result(parent, res: dict):
    from PySide6.QtWidgets import QMessageBox
    txt = (f"{len(res['coinciden'])} de {res['total']} derivados coinciden con su huella."
           + (f"\n\nCAMBIADOS ({len(res['cambiados'])}):\n" + "\n".join(res["cambiados"][:20]) if res["cambiados"] else "")
           + (f"\n\nNO ENCONTRADOS ({len(res['faltan'])}):\n" + "\n".join(res["faltan"][:20]) if res["faltan"] else "")
           + (f"\n\n{res['sustituidas']} versión(es) anterior(es) sustituidas no se comprueban (constan en el "
              "manifiesto)." if res.get("sustituidas") else "")
           + ("".join("\n\n⚠ " + a for a in res.get("avisos") or [])))
    if res["cambiados"] or res["faltan"] or not res["total"]:
        QMessageBox.critical(parent, "Verificación del manifiesto", txt)
    else:
        QMessageBox.information(parent, "Verificación del manifiesto", txt)


def human(t: float) -> str:
    return human_time(t)
