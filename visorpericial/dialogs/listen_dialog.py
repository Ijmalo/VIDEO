"""Mejorar la escucha: ruido, zumbido, banda de la voz, ecualizador y volumen, oyéndolo mientras se ajusta (0.16.0)."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QPushButton, QSlider,
                               QVBoxLayout, QWidget)

from ..services import listen

PRESETS = (("Voces con ruido de fondo", "Quita ruido constante (viento, motor, ventilador) y deja la banda de la voz",
            {"denoise": 20, "low": 200, "high": 4000, "level": 1, "gain": 6}),
           ("Grabación muy baja", "Sube mucho el volumen y acerca lo que suena lejos",
            {"denoise": 10, "level": 2, "gain": 12}),
           ("Zumbido eléctrico", "Quita el zumbido de 50 Hz de los cables y sus múltiplos", {"hum": 50}))


class ListenDialog(QDialog):
    """No bloquea la ventana principal: el vídeo se maneja con normalidad mientras se ajusta."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle("Mejorar la escucha")
        lay = QVBoxLayout(self)
        intro = QLabel("Cambia solo lo que se oye. El archivo original y las demás exportaciones no se tocan.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        row = QHBoxLayout()
        self.preset_buttons = []
        for text, tip, vals in PRESETS:
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setAutoDefault(False)
            b.clicked.connect(lambda _=False, v=vals: self._preset(v))
            row.addWidget(b)
            self.preset_buttons.append(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.on = QCheckBox("Oír con la mejora (quite la marca para comparar con el original)")
        self.on.toggled.connect(self._changed)
        lay.addWidget(self.on)
        self.box = QWidget()
        form = QFormLayout(self.box)
        form.setContentsMargins(0, 0, 0, 0)
        self.denoise, w = self._slider(0, 30, "−{} dB", "No")
        form.addRow("Reducir el ruido:", w)
        noise = QWidget()
        h = QHBoxLayout(noise)
        h.setContentsMargins(0, 0, 0, 0)
        self.noise_info = QLabel()
        self.noise_info.setObjectName("muted")
        self.noise_info.setWordWrap(True)
        h.addWidget(self.noise_info, 1)
        self.from_range = QPushButton("Tomarlo del tramo marcado")
        self.from_range.setAutoDefault(False)
        self.from_range.setToolTip("Marque con I y O un trozo donde solo se oiga el ruido, sin voces. Es lo más preciso.")
        self.from_range.clicked.connect(lambda: self.win.measure_noise(True))
        h.addWidget(self.from_range)
        form.addRow("Ruido medido:", noise)
        self.hum = self._combo(listen.HUMS)
        form.addRow("Quitar zumbido:", self.hum)
        self.voice = self._combo(listen.VOICE_BANDS)
        form.addRow("Frecuencias:", self.voice)
        self.eq = []
        for hz, name in listen.EQ_BANDS:
            s, w = self._slider(-12, 12, "{:+d} dB", "0 dB")
            s.setToolTip(f"Alrededor de {hz} Hz")
            self.eq.append(s)
            form.addRow(name + ":", w)
        self.level = self._combo(listen.LEVELS)
        form.addRow("Igualar el volumen:", self.level)
        self.gain, w = self._slider(0, 30, "+{} dB", "No")
        form.addRow("Subir el volumen:", w)
        self.channel = self._combo(listen.CHANNELS)
        form.addRow("Canal:", self.channel)
        lay.addWidget(self.box)
        row = QHBoxLayout()
        self.reset = QPushButton("Quitar todo")
        self.reset.setAutoDefault(False)
        self.reset.clicked.connect(self._reset)
        row.addWidget(self.reset)
        row.addStretch(1)
        self.save = QPushButton("Guardar copia…")
        self.save.setAutoDefault(False)
        self.save.setToolTip("Guarda el sonido, o el vídeo con el sonido, tal como se oye ahora. Queda anotado en el registro.")
        self.save.clicked.connect(self.win.export_listen)
        row.addWidget(self.save)
        lay.addLayout(row)
        self._loading = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self._apply)
        self._seen = self._now()
        self._watch = QTimer(self)  # otra pestaña, otro archivo u otra pista: los mandos son los suyos
        self._watch.timeout.connect(self._refresh)
        self._watch.start(400)
        self.load()

    def _now(self) -> tuple:
        return self.win.state.path, self.win.can_listen(), self.win.audio_channels()

    def _refresh(self):
        now = self._now()
        if now != self._seen:
            if now[0] != self._seen[0]:
                self._timer.stop()  # lo que quedaba por aplicar era para el vídeo anterior
            self._seen = now
            self.load()

    # ---------------------------------------------------------------- controles
    def _slider(self, lo: int, hi: int, fmt: str, zero: str):
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        s = QSlider(Qt.Horizontal)
        s.setRange(lo, hi)
        s.setMinimumWidth(240)
        lab = QLabel(zero)
        lab.setMinimumWidth(58)
        s.valueChanged.connect(lambda v: lab.setText(fmt.format(v) if v else zero))
        s.valueChanged.connect(self._changed)
        h.addWidget(s, 1)
        h.addWidget(lab)
        return s, w

    def _combo(self, items) -> QComboBox:
        c = QComboBox()
        for key, text in items:
            c.addItem(text, key)
        c.currentIndexChanged.connect(self._changed)
        return c

    def load(self):
        """Pone los controles como están los ajustes del vídeo que se está viendo."""
        if self._timer.isActive():
            return  # se está moviendo un mando: enseguida se aplica y se vuelve aquí
        s = listen.normal(self.win.listen_settings())
        self._loading = True
        self.on.setChecked(bool(s["on"]))
        self.denoise.setValue(int(s["denoise"]))
        self.hum.setCurrentIndex(max(0, self.hum.findData(s["hum"])))
        band = [b for b, _t in listen.VOICE_BANDS]
        self.voice.setCurrentIndex(band.index((s["low"], s["high"])) if (s["low"], s["high"]) in band else 0)
        for sl, v in zip(self.eq, s["eq"]):
            sl.setValue(v)
        self.level.setCurrentIndex(max(0, self.level.findData(s["level"])))
        self.gain.setValue(int(s["gain"]))
        self.channel.setCurrentIndex(max(0, self.channel.findData(s["channel"])))
        self._loading = False
        ok = self.win.can_listen()
        for w in (self.box, self.on, *self.preset_buttons):
            w.setEnabled(ok)
        stereo = self.win.audio_channels() >= 2
        self.channel.setEnabled(stereo)
        self.channel.setToolTip("" if stereo else "Esta grabación tiene un solo canal")
        self.noise_info.setText("Este archivo no tiene audio." if not ok else
                                f"Medido {s['profile_from']}." if s["profile"] else "Se mide solo al reducir el ruido.")
        self.save.setEnabled(ok and listen.changes(s))
        self.reset.setEnabled(listen.changes(s))

    def _changed(self, *_):
        if not self._loading:
            if self.sender() is not self.on and not self.on.isChecked():
                self._loading = True
                self.on.setChecked(True)  # mover un mando sin oír el cambio no serviría de nada
                self._loading = False
            self._timer.start()

    def _reset(self):
        self._timer.stop()
        self.win.set_listen({})

    def _apply(self):
        if self.win.state.path != self._seen[0]:
            self._refresh()
            return
        low, high = self.voice.currentData()
        self.win.set_listen(dict(
            self.win.listen_settings(), on=self.on.isChecked(), denoise=self.denoise.value(), hum=self.hum.currentData(),
            low=low, high=high, eq=[s.value() for s in self.eq], level=self.level.currentData(), gain=self.gain.value(),
            channel=self.channel.currentData()))

    def _preset(self, vals: dict):
        self._timer.stop()
        old = self.win.listen_settings()
        self.win.set_listen(dict({"profile": old.get("profile"), "profile_from": old.get("profile_from"),
                                  "channel": old.get("channel", "")}, on=True, **vals))
