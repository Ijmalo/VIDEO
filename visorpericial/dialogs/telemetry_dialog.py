"""Datos de la cámara junto al vídeo: velocidad, posición, hora GPS y aceleración (0.16.0)."""
from __future__ import annotations

import math
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (QCheckBox, QDialog, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QSplitter,
                               QVBoxLayout, QWidget)

from .. import geo
from ..media import human_time
from ..services import telemetry
from ..ui import theme
from ..ui.time_plot import Series, TimePlot


class RouteView(QWidget):
    """Recorrido dibujado a escala, con el norte arriba. No usa Internet."""

    def __init__(self, tel, parent=None):
        super().__init__(parent)
        self.setMinimumSize(200, 160)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setToolTip("Recorrido según el GPS de la cámara, con el norte arriba. Verde: inicio.")
        pts = tel.points
        k = math.cos(math.radians(pts[0].lat)) if pts else 1.0
        # metros respecto al primer punto
        self.xy = [((p.lon - pts[0].lon) * k * 111320, (p.lat - pts[0].lat) * 110574) for p in pts]
        self.here: int | None = None

    def set_index(self, i: int | None):
        if i != self.here:
            self.here = i
            self.update()

    def paintEvent(self, _):
        c = theme.colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.fillRect(self.rect(), QColor(c["panel"]))
        if not self.xy:
            p.setPen(QColor(c["muted"]))
            p.drawText(self.rect(), Qt.AlignCenter, "Sin posición GPS")
            return
        xs, ys = [x for x, _y in self.xy], [y for _x, y in self.xy]
        w, h = max(max(xs) - min(xs), 5.0), max(max(ys) - min(ys), 5.0)
        s = min((self.width() - 32) / w, (self.height() - 44) / h)
        ox = (self.width() - (max(xs) - min(xs)) * s) / 2 - min(xs) * s
        oy = (self.height() - 14 + (max(ys) - min(ys)) * s) / 2 + min(ys) * s
        pos = [QPointF(ox + x * s, oy - y * s) for x, y in self.xy]
        p.setPen(QPen(QColor(c["accent"]), 2))
        p.drawPolyline(QPolygonF(pos))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#3fb950"))
        p.drawEllipse(pos[0], 4, 4)
        if self.here is not None and self.here < len(pos):
            p.setBrush(QColor(c["text"]))
            p.drawEllipse(pos[self.here], 6, 6)
            p.setBrush(QColor(c["accent"]))
            p.drawEllipse(pos[self.here], 4, 4)
        # escala gráfica: la mayor cifra redonda que cabe en un tercio del ancho
        room = self.width() / 3 / s
        e = 10 ** math.floor(math.log10(room))
        bar = next(k * e for k in (5, 2, 1) if k * e <= room)
        y = self.height() - 8
        p.setPen(QPen(QColor(c["muted"]), 2))
        p.drawLine(QPointF(10, y), QPointF(10 + bar * s, y))
        f = p.font()
        f.setPixelSize(11)
        p.setFont(f)
        p.drawText(QRectF(10, y - 18, 160, 15), Qt.AlignLeft, f"{bar:g} m" if bar < 1000 else f"{bar / 1000:g} km")


class TelemetryDialog(QDialog):
    """Ventana que acompaña al vídeo: muestra la medida del instante que se ve."""

    def __init__(self, win, tel, path: str):
        super().__init__(win)
        self.win, self.tel, self.path = win, tel, path
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle(f"Datos de la cámara: {Path(path).name}")
        self.resize(760, 560)
        lay = QVBoxLayout(self)
        head = QHBoxLayout()
        self.speed_lbl = QLabel("—")
        self.speed_lbl.setStyleSheet("font-size:30px;font-weight:600")
        self.speed_lbl.setMinimumWidth(170)
        head.addWidget(self.speed_lbl)
        self.detail_lbl = QLabel("—")
        self.detail_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.detail_lbl.setWordWrap(True)
        head.addWidget(self.detail_lbl, 1)
        lay.addLayout(head)

        self.plot = TimePlot()
        c = theme.colors()
        series = []
        pts = [p for p in tel.points if p.speed is not None]
        if pts:
            series.append(Series("Velocidad según la cámara", "km/h", c["accent"], [p.t for p in pts], [p.speed for p in pts], 1))
        elif any(p.calc is not None for p in tel.points):
            pts = [p for p in tel.points if p.calc is not None]
            series.append(Series("Velocidad calculada con las posiciones", "km/h", c["accent"], [p.t for p in pts],
                                 [p.calc for p in pts], 1))
        if tel.accel:
            series.append(Series("Aceleración (1 = en reposo)", "g", "#f0a020", [t for t, _g in tel.accel],
                                 [g for _t, g in tel.accel], 2, 1.0))
        self.plot.set_data(series, win.duration_seconds())
        self.plot.timeRequested.connect(win.seek_abs)
        split = QSplitter(Qt.Horizontal)
        split.addWidget(self.plot)
        self.route = RouteView(tel) if tel.points else None
        if self.route:
            split.addWidget(self.route)
            split.setStretchFactor(0, 3)
            split.setStretchFactor(1, 2)
        lay.addWidget(split, 1)

        grid = QGridLayout()
        for i, (k, v) in enumerate(telemetry.summary(tel)):
            a, b = QLabel(k), QLabel(v)
            a.setObjectName("muted")
            b.setTextInteractionFlags(Qt.TextSelectableByMouse)
            grid.addWidget(a, i // 2, i % 2 * 2)
            grid.addWidget(b, i // 2, i % 2 * 2 + 1)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        lay.addLayout(grid)
        self.notes = QLabel("\n".join(tel.notes + ["Son datos anotados por la cámara. El GPS suele ir retrasado hasta un "
                                                   "segundo o más respecto a la imagen y falla en túneles y entre edificios: "
                                                   "contrástelos antes de usarlos en un informe."]))
        self.notes.setWordWrap(True)
        self.notes.setObjectName("muted")
        lay.addWidget(self.notes)

        row = QHBoxLayout()
        self.over = QCheckBox("Mostrar sobre el vídeo")
        self.over.setChecked(win.tel_on_video())
        self.over.toggled.connect(win.set_tel_on_video)
        self.over.setEnabled(bool(tel.points))
        row.addWidget(self.over)
        row.addStretch(1)
        self.buttons = {}
        for key, text, tip, slot in (
                ("map", "Ver este punto en el mapa", "Abre OpenStreetMap en el navegador: necesita Internet y envía las "
                 "coordenadas a esa página", self._map),
                ("gpx", "Guardar recorrido (GPX)…", "Para abrirlo en Google Earth, QGIS u otro programa de mapas", self._gpx),
                ("csv", "Guardar datos (CSV)…", "Una fila por medida, con su fotograma", self._csv)):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setAutoDefault(False)
            b.setEnabled(bool(tel.points))
            b.clicked.connect(slot)
            row.addWidget(b)
            self.buttons[key] = b
        lay.addLayout(row)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(100)
        self.refresh()

    def refresh(self):
        if self.win.state.path != self.path:
            self.close()  # ya se está viendo otro archivo
            return
        t = self.win.current_time()
        self.plot.set_time(t)
        p = self.tel.at(t)
        g = self.tel.accel_at(t)
        if self.route:
            self.route.set_index(self.tel.points.index(p) if p else None)
        self.buttons["map"].setEnabled(bool(p))
        if p and p.speed is not None:
            self.speed_lbl.setText(f"{p.speed:.1f} km/h")
        elif p and p.calc is not None:
            self.speed_lbl.setText(f"≈ {p.calc:.1f} km/h")
        else:
            self.speed_lbl.setText("—" if self.tel.points else f"{g:.2f} g" if g is not None else "—")
        if not p:
            self.detail_lbl.setText("Sin medida del GPS en este instante" if self.tel.points
                                    else "Esta cámara no grabó posición ni velocidad, solo el acelerómetro")
            return
        out = [geo.decimal({"lat": p.lat, "lon": p.lon}) + (f"  ·  {p.alt:.0f} m de altitud" if p.alt is not None else "")]
        if p.when:
            out.append(f"{p.when:%d/%m/%Y %H:%M:%S} UTC")
        more = []
        if p.calc is not None and p.speed is not None:
            more.append(f"según las posiciones: {p.calc:.1f} km/h")
        if g is not None:
            more.append(f"aceleración: {g:.2f} g")
        more.append(f"medida tomada en {human_time(p.t)}")
        out.append("  ·  ".join(more))
        self.detail_lbl.setText("\n".join(out))

    def _map(self):
        p = self.tel.at(self.win.current_time())
        if p:
            QDesktopServices.openUrl(QUrl(geo.osm_url({"lat": p.lat, "lon": p.lon})))

    def _csv(self):
        self.win.export_telemetry(self.tel, "csv")

    def _gpx(self):
        self.win.export_telemetry(self.tel, "gpx")
