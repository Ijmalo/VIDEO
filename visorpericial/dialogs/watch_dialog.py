"""Carpeta vigilada: cada vídeo nuevo que aparezca en la carpeta se procesa con un perfil
(recodificar o cambiar de formato) y la salida queda en el caso con su registro."""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QListWidget,
                               QMessageBox, QPushButton, QVBoxLayout)

from .. import jobs, operations as ops
from .save import ask_dir
from ..hashing import file_hashes

REMUX = "Solo cambiar a MP4 sin recodificar"
REMUX_MKV = "Solo cambiar a MKV sin recodificar"


def _inside(child: Path, parent: Path | None) -> bool:
    """True si `child` es la carpeta `parent` o está dentro de ella (también por enlaces)."""
    if parent is None:
        return False
    try:
        c, p = child.resolve(), parent.resolve()
        return c == p or p in c.parents or os.path.samefile(c, p)
    except OSError:
        return False


def _readable(p: Path) -> bool:
    try:
        with open(p, "rb") as f:
            f.read(1)
        return True
    except OSError:
        return False


class WatchDialog(QDialog):
    def __init__(self, case, parent=None):
        super().__init__(parent)
        self.case = case
        self.setWindowTitle("Carpeta vigilada")
        self.resize(620, 440)
        self.folder: Path | None = None
        self.out_dir: Path | None = None
        self.seen: dict[str, tuple] = {}   # ruta -> (tamaño, fecha) y cuántas veces seguidas sin cambiar
        self.stable: dict[str, int] = {}
        self.produced: set[str] = set()    # salidas propias: nunca se vuelven a procesar
        # ruta -> (tamaño, fecha) de la versión ya procesada: si una cámara reutiliza el nombre con un vídeo
        # distinto, la firma cambia y se procesa como archivo nuevo
        self.processed: dict[str, tuple] = {}
        self.busy = False
        self.queue: list[tuple[str, object]] = []  # (archivo, caso en que se detectó)
        lay = QVBoxLayout(self)
        intro = QLabel("Mientras la vigilancia esté en marcha (aunque cierre esta ventana; se indica abajo en la "
                       "ventana principal), cada vídeo nuevo que se copie en la carpeta se procesa automáticamente. "
                       "Los archivos de la carpeta no se modifican; las salidas van a otra carpeta y quedan en el "
                       "registro de custodia. Pulse «Detener» para pararla.")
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
            self.processed = {}
            for p in self.folder.iterdir():
                try:
                    if p.is_file():
                        st = p.stat()
                        self.processed[str(p)] = (st.st_size, st.st_mtime_ns)
                except OSError:
                    pass

    def set_active(self, on: bool):
        if on and not self.folder:
            self.toggle.setChecked(False)
            self.pick()
            if not self.folder:
                return
            self.toggle.setChecked(True)
            return
        if on and not self.out_dir:
            while True:
                self.out_dir = ask_dir(self, self.case.root, "¿Dónde guardar lo que se procese?")
                if not self.out_dir:
                    self.toggle.setChecked(False)
                    return
                if not _inside(self.out_dir, self.folder):
                    break
                QMessageBox.warning(self, "Carpeta vigilada", "Las salidas no pueden guardarse en la carpeta vigilada "
                                                              "(ni dentro de ella): se volverían a procesar. Elija "
                                                              "otra carpeta.")
        self.toggle.setText("Detener" if on else "Empezar a vigilar")
        if on:
            self.timer.start()
            self.log.addItem(f"Vigilando {self.folder}")
            if self.queue:
                self.log.addItem(f"Se reanudan {len(self.queue)} archivo(s) en espera")
            self._next()
        else:
            self.timer.stop()
            self.out_dir = None  # al volver a empezar se pregunta otra vez dónde guardar
            pend = f" ({len(self.queue)} en espera: se procesarán al reanudar)" if self.queue else ""
            self.log.addItem("Vigilancia detenida" + (" — el archivo en curso termina" if self.busy else "") + pend)
        win = self.parent()
        if win is not None and hasattr(win, "set_watch_indicator"):
            win.set_watch_indicator(self.folder if on else None)

    def active(self) -> bool:
        return self.timer.isActive()

    def scan(self):
        if not self.folder or not self.folder.exists():
            return
        for p in self.folder.iterdir():
            k = str(p)
            if (not p.is_file() or k in self.produced or p.suffix.lower() not in ops.VIDEO_EXTS
                    or p.name.startswith(".")):
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            sig = (st.st_size, st.st_mtime_ns)
            if self.processed.get(k) == sig or any(q == k for q, _c in self.queue):
                continue  # esa misma versión ya se procesó o está en espera
            if self.seen.get(k) == sig and st.st_size > 0:
                self.stable[k] = self.stable.get(k, 0) + 1
            else:
                self.seen[k], self.stable[k] = sig, 0
            # terminado de copiar: mismo tamaño y fecha en dos comprobaciones seguidas (≈ 6 s) y se puede abrir
            if self.stable[k] >= 2 and _readable(p):
                again = k in self.processed
                self.processed[k] = sig
                self.queue.append((k, self.case))  # el caso se fija al detectarlo
                self.log.addItem(("Nueva versión (mismo nombre, contenido distinto): " if again else "Nuevo: ")
                                 + p.name)
        self._next()

    def _next(self):
        # detenida: lo que quede en la cola espera a que se reanude (antes fallaba sin carpeta de salida)
        if self.busy or not self.queue or not self.active() or self.out_dir is None:
            return
        src, case = self.queue.pop(0)  # el registro va al caso en que se detectó el archivo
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

        self.produced.add(str(out))

        sanitize = ops.SANITIZE  # «Limpiar metadatos» también aquí (revisión 0.11.0, R01)

        def work(progress=None, cancelled=None):
            h = file_hashes(src)
            r = fn(*args, progress=progress, cancelled=cancelled, **kw)
            if sanitize:
                try:
                    ops.sanitize_result(r)
                except Exception:
                    for o in r.outputs:  # copia nueva de este trabajo: no se deja como si estuviera limpia
                        Path(o).unlink(missing_ok=True)
                    raise
            return h, r, ops.outputs_with_hash(r.outputs)  # huellas también en segundo plano

        def ok(res):
            h, r, outs = res
            self.produced.update(r.outputs)
            from .ops_dialogs import sanitize_details
            case.log("Carpeta vigilada: " + act, entrada=src, entrada_sha256=h.get("sha256"),
                     salidas=outs, comando=r.command, detalles=sanitize_details(r, None))
            self.log.addItem(f"✔ {Path(src).name} → {Path(r.outputs[0]).name}")
            self.busy = False
            self._next()

        def fail(msg):
            self.log.addItem(f"✖ {Path(src).name}: {msg.splitlines()[-1] if msg else 'error'}")
            self.processed.pop(src, None)  # podrá volver a intentarse si se vuelve a copiar
            self.seen.pop(src, None)
            self.busy = False
            self._next()

        self._job = jobs.start(work, on_done=ok, on_fail=fail)

    # Cerrar la ventana solo la oculta: la vigilancia sigue activa hasta pulsar «Detener».
