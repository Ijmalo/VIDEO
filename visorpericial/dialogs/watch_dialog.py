"""Carpeta vigilada: cada vídeo nuevo que aparezca en la carpeta se procesa con un perfil
(recodificar o cambiar de formato) y la salida queda en el caso con su registro."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QListWidget,
                               QPushButton, QVBoxLayout)

from .. import jobs, operations as ops
from .save import ask_dir
from ..hashing import file_hashes

REMUX = "Solo cambiar a MP4 sin recodificar"
REMUX_MKV = "Solo cambiar a MKV sin recodificar"


class WatchDialog(QDialog):
    def __init__(self, case, parent=None):
        super().__init__(parent)
        self.case = case
        self.setWindowTitle("Carpeta vigilada")
        self.resize(620, 440)
        self.folder: Path | None = None
        self.out_dir: Path | None = None
        self.seen: dict[str, int] = {}     # ruta -> tamaño visto en la última comprobación
        self.done: set[str] = set()
        self.busy = False
        self.queue: list[str] = []
        lay = QVBoxLayout(self)
        intro = QLabel("Mientras esta ventana esté activa, cada vídeo nuevo que se copie en la carpeta se procesa "
                       "automáticamente. Los archivos de la carpeta no se modifican; las salidas van al caso y quedan "
                       "en el registro de custodia.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        form = QFormLayout()
        row = QHBoxLayout()
        self.folder_lbl = QLabel("—")
        self.folder_lbl.setWordWrap(True)
        pick = QPushButton("Elegir…")
        pick.clicked.connect(self.pick)
        row.addWidget(self.folder_lbl, 1)
        row.addWidget(pick)
        form.addRow("Carpeta:", row)
        self.action = QComboBox()
        ops.register_hw_presets()
        self.action.addItems([REMUX, REMUX_MKV] + ops.available_presets())
        form.addRow("Qué hacer:", self.action)
        lay.addLayout(form)
        self.log = QListWidget()
        lay.addWidget(self.log, 1)
        bottom = QHBoxLayout()
        self.toggle = QPushButton("Empezar a vigilar")
        self.toggle.setObjectName("primary")
        self.toggle.setCheckable(True)
        self.toggle.toggled.connect(self.set_active)
        bottom.addStretch(1)
        bottom.addWidget(self.toggle)
        lay.addLayout(bottom)
        self.timer = QTimer(self)
        self.timer.setInterval(3000)
        self.timer.timeout.connect(self.scan)

    def pick(self):
        d = QFileDialog.getExistingDirectory(self, "Carpeta a vigilar")
        if d:
            self.folder = Path(d)
            self.folder_lbl.setText(d)
            # lo que ya está en la carpeta no se procesa: solo lo que llegue después
            self.done = {str(p) for p in self.folder.iterdir() if p.is_file()}

    def set_active(self, on: bool):
        if on and not self.folder:
            self.toggle.setChecked(False)
            self.pick()
            if not self.folder:
                return
            self.toggle.setChecked(True)
            return
        if on and not self.out_dir:
            self.out_dir = ask_dir(self, self.case.root, "¿Dónde guardar lo que se procese?")
            if not self.out_dir:
                self.toggle.setChecked(False)
                return
        self.toggle.setText("Detener" if on else "Empezar a vigilar")
        if on:
            self.timer.start()
            self.log.addItem(f"Vigilando {self.folder}")
        else:
            self.timer.stop()
            self.out_dir = None  # al volver a empezar se pregunta otra vez dónde guardar
            self.log.addItem("Vigilancia detenida")

    def scan(self):
        if not self.folder or not self.folder.exists():
            return
        for p in self.folder.iterdir():
            k = str(p)
            if not p.is_file() or k in self.done or p.suffix.lower() not in ops.VIDEO_EXTS or p.name.startswith("."):
                continue
            size = p.stat().st_size
            if self.seen.get(k) == size and size > 0:   # tamaño estable: terminó de copiarse
                self.done.add(k)
                self.queue.append(k)
                self.log.addItem(f"Nuevo: {p.name}")
            else:
                self.seen[k] = size
        self._next()

    def _next(self):
        if self.busy or not self.queue:
            return
        src = self.queue.pop(0)
        self.busy = True
        act = self.action.currentText()
        stem = Path(src).stem
        if act in (REMUX, REMUX_MKV):
            ext = ".mp4" if act == REMUX else ".mkv"
            out = ops.unique_path(self.out_dir / f"{stem}_remux{ext}")
            fn, args, kw = ops.remux, (src, out), {}
        else:
            out = ops.unique_path(self.out_dir /
                                  f"{stem}_{act.split(' ')[0].replace('.', '').lower()}{ops.ENCODE_PRESETS[act]['ext']}")
            fn, args, kw = ops.encode, (src, out, act), {}

        def work(progress=None, cancelled=None):
            h = file_hashes(src)
            r = fn(*args, progress=progress, cancelled=cancelled, **kw)
            return h, r

        def ok(res):
            h, r = res
            self.case.log("Carpeta vigilada: " + act, entrada=src, entrada_sha256=h.get("sha256"),
                          salidas=ops.outputs_with_hash(r.outputs), comando=r.command)
            self.log.addItem(f"✔ {Path(src).name} → {Path(r.outputs[0]).name}")
            self.busy = False
            self._next()

        def fail(msg):
            self.log.addItem(f"✖ {Path(src).name}: {msg.splitlines()[-1] if msg else 'error'}")
            self.busy = False
            self._next()

        self._job = jobs.start(work, on_done=ok, on_fail=fail)

    # Cerrar la ventana solo la oculta: la vigilancia sigue activa hasta pulsar «Detener».
