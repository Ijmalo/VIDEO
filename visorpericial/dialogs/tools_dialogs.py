"""Diálogos de la versión 0.3: unir vídeos, girar sin recodificar, conversión por lotes
y exportación de fotograma con datos impresos."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QListWidget, QMessageBox, QPushButton, QRadioButton,
                               QLayout, QVBoxLayout, QWidget)

from .. import media, operations as ops
from .save import ask_dir, ask_file
from ..hashing import sha256, sha256_stable
from .ops_dialogs import SanitizeCheck, finish, run_with_progress

VIDEO_FILES = "Vídeos (" + " ".join("*" + e for e in sorted(media.VIDEO_EXTS)) + ");;Todos (*)"


class FileListWidget(QVBoxLayout):
    """Lista ordenable de archivos con botones Añadir / Subir / Bajar / Quitar."""

    def __init__(self, initial: list[str] | None = None):
        super().__init__()
        self.list = QListWidget()
        for f in initial or []:
            self.list.addItem(f)
        self.addWidget(self.list, 1)
        row = QHBoxLayout()
        for text, slot in (("Añadir…", self._add), ("Subir", lambda: self._move(-1)), ("Bajar", lambda: self._move(1)),
                           ("Quitar", self._remove)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        row.addStretch(1)
        self.addLayout(row)

    def _add(self):
        files, _ = QFileDialog.getOpenFileNames(None, "Añadir vídeos", "", VIDEO_FILES)
        for f in files:
            self.list.addItem(f)

    def _move(self, d: int):
        r = self.list.currentRow()
        if r < 0 or not (0 <= r + d < self.list.count()):
            return
        it = self.list.takeItem(r)
        self.list.insertItem(r + d, it)
        self.list.setCurrentRow(r + d)

    def _remove(self):
        for it in self.list.selectedItems():
            self.list.takeItem(self.list.row(it))

    def files(self) -> list[str]:
        return [self.list.item(i).text() for i in range(self.list.count())]


class _Base(QDialog):
    def _buttons(self, lay, ok_text: str):
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(ok_text)
        bb.button(QDialogButtonBox.Ok).setObjectName("primary")
        bb.accepted.connect(self.go)
        bb.rejected.connect(self.reject)
        lay.addWidget(SanitizeCheck())  # «Limpiar metadatos», común a todas las exportaciones
        lay.addWidget(bb)


def _log_many(case, action: str, res: ops.Result, inputs: list[str], details: dict | None = None,
              modo: str | None = None):
    """Las huellas de los originales (pueden ser varios GB) se calculan en segundo plano y la
    entrada del registro se escribe al terminar, sin congelar la ventana."""
    from .. import jobs
    known = getattr(res, "hashes", None) or {}

    pre = getattr(res, "src_hashes", None) or {}

    unverified = set(getattr(res, "unverified", None) or [])

    def out_entry(p):
        # huella tomada al publicar; una salida que cambió después no se vuelve a leer: queda sin verificar
        if p in unverified:
            return {"archivo": p, "sha256": None, "estado": "sin verificar: modificada después de crearla"}
        return {"archivo": p, "sha256": known[p] if p in known else sha256(p)}

    def work(progress=None, cancelled=None):
        # huella de la versión que se procesó (calculada en el propio trabajo del lote, antes de procesarla, y
        # comprobada antes de publicar la copia); solo se lee el original si no se calculó entonces
        return ([pre.get(f) or sha256(f) for f in inputs], [out_entry(p) for p in res.outputs])

    def write(r):
        shas, outs = r
        from .ops_dialogs import sanitize_details
        case.log(action, entrada=" | ".join(inputs), entrada_sha256=" | ".join(shas), salidas=outs,
                 comando=res.command, detalles=sanitize_details(res, details),
                 modo=modo or getattr(res, "mode", "") or None)
    jobs.start(work, on_done=write)


class JoinDialog(_Base):
    def __init__(self, case, initial: list[str] | None = None, parent=None):
        super().__init__(parent)
        self.case = case
        self.setWindowTitle("Unir vídeos")
        self.resize(640, 440)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Vídeos en el orden en que se unirán:"))
        self.files = FileListWidget(initial)
        lay.addLayout(self.files, 1)
        self.lossless = QRadioButton("Sin pérdida (todos con el mismo códec, tamaño y pistas; p. ej. trozos de una "
                                     "misma cámara)")
        self.reenc = QRadioButton("Recodificar a H.264 (vídeos distintos; se ajustan al tamaño del primero)")
        self.lossless.setChecked(True)
        lay.addWidget(self.lossless)
        lay.addWidget(self.reenc)
        self._buttons(lay, "Unir")

    def go(self):
        files = self.files.files()
        if len(files) < 2:
            QMessageBox.information(self, "Unir vídeos", "Añada al menos dos vídeos.")
            return
        lossless = self.lossless.isChecked()
        if lossless:
            from PySide6.QtWidgets import QApplication
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                why = ops.check_concat_compatible(files)
            finally:
                QApplication.restoreOverrideCursor()
            if why:
                if QMessageBox.question(self, "Unir vídeos", why + "\n\n¿Recodificar a H.264?") != QMessageBox.Yes:
                    return
                lossless = False
        ext = Path(files[0]).suffix if lossless else ".mp4"
        out = ask_file(self, self.case.sub("unidos") / f"{Path(files[0]).stem}_unido_{len(files)}{ext}",
                       "Guardar vídeo unido", files)
        if out is None:
            return
        base = ops.concat_lossless if lossless else ops.concat_reencode

        def fn(files, out, progress=None, cancelled=None):
            # la duración total (para la barra de progreso) se mide ya en segundo plano
            dur = sum(media.fnum(media.probe(f).get("format", {}).get("duration"), 0.0) or 0.0 for f in files)
            return base(files, out, progress=progress, cancelled=cancelled, duration=dur)
        parent, case = self.parent(), self.case
        self.accept()

        def done(res):
            _log_many(case, "Unión de vídeos" + (" sin pérdida" if lossless else " (recodificado)"), res, files)
            from ..ui.feedback import toast
            toast(parent, "Vídeos unidos", Path(res.outputs[0]).name + (f"\n{res.notes}" if res.notes else ""),
                  level="warn" if res.notes else "ok", folder=str(out.parent), timeout_ms=0 if res.notes else 9000)

        run_with_progress(parent, "Uniendo vídeos", fn, files, out, on_done=done)


class RotateDialog(_Base):
    def __init__(self, state, case, parent=None):
        super().__init__(parent)
        self.state, self.case = state, case
        self.setWindowTitle("Girar sin recodificar")
        lay = QVBoxLayout(self)
        lbl = QLabel("Marca el vídeo para que los reproductores lo muestren girado. La imagen no se recodifica "
                     "(funciona con MP4 y MOV).")
        lbl.setWordWrap(True)
        lay.addWidget(lbl)
        form = QFormLayout()
        self.rot = QComboBox()
        self.rot.addItems(list(ops.ROTATIONS))
        form.addRow("Giro:", self.rot)
        lay.addLayout(form)
        self._buttons(lay, "Girar")

    def go(self):
        deg = ops.ROTATIONS[self.rot.currentText()]
        ext = Path(self.state.path).suffix.lower()
        ext = ext if ext in (".mp4", ".mov", ".m4v") else ".mp4"
        out = ask_file(self, self.case.sub("conversiones") / f"{Path(self.state.path).stem}_girado{ext}",
                       "Guardar vídeo girado", [self.state.path])
        if out is None:
            return
        dur = media.fnum((self.state.info or {}).get("format", {}).get("duration"))
        self.accept()
        run_with_progress(self.parent(), "Girando", ops.rotate_lossless, self.state.path, out, deg, duration=dur,
                          on_done=lambda r, _s=self.state.source(): finish(self.parent(), self.case, _s, "Giro sin recodificar", r,
                                                   {"giro": self.rot.currentText()}))


class BatchEncodeDialog(_Base):
    def __init__(self, case, initial: list[str] | None = None, parent=None):
        super().__init__(parent)
        self.case = case
        self.setWindowTitle("Recodificar varios vídeos")
        self.resize(640, 480)
        ops.register_hw_presets()
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Archivos (se procesan uno detrás de otro):"))
        self.files = FileListWidget(initial)
        lay.addLayout(self.files, 1)
        form = QFormLayout()
        self.preset = QComboBox()
        self.preset.addItems(ops.available_presets())
        form.addRow("Perfil:", self.preset)
        from .ops_dialogs import ModeBar
        self.modebar = ModeBar(self.preset)
        form.addRow(self.modebar)
        self.scale = QComboBox()
        self.scale.addItems(list(ops.SCALES))
        form.addRow("Tamaño:", self.scale)
        from .ops_dialogs import VideoQualityRows
        self.qrows = VideoQualityRows(form)
        self.qrows.bind(self.preset)
        self.deint = QCheckBox("Desentrelazar")
        form.addRow(self.deint)
        lay.addLayout(form)
        self._buttons(lay, "Recodificar")

    def go(self):
        files = self.files.files()
        if not files:
            return
        preset, scale, deint = self.preset.currentText(), self.scale.currentText(), self.deint.isChecked()
        qv = self.qrows.values()
        ext = ops.ENCODE_PRESETS[preset]["ext"]
        out_dir = ask_dir(self, self.case.sub("recodificados"), "¿Dónde guardar los vídeos recodificados?")
        if out_dir is None:
            return
        parent, case, mode = self.parent(), self.case, self.modebar.mode
        self.accept()

        def work(progress=None, cancelled=None):
            done, errors = [], []
            for i, f in enumerate(files):
                if cancelled and cancelled():
                    break
                try:
                    out = ops.unique_path(out_dir / f"{Path(f).stem}_recodificado{ext}")
                    dur = media.fnum(media.probe(f).get("format", {}).get("duration"))

                    def sub(v, i=i):
                        if progress:
                            progress((i + v) / len(files))
                    h0 = sha256_stable(f, cancelled=cancelled)  # versión que se va a procesar
                    with ops.source_bound(f, h0, cancelled):  # se publica solo si el original no cambió
                        r = ops.encode(f, out, preset, scale=scale, deinterlace=deint, duration=dur, progress=sub,
                                       cancelled=cancelled, **qv)
                    r.src_hashes = {f: h0}
                    done.append((f, r))
                except Exception as e:  # noqa: BLE001
                    errors.append(f"{Path(f).name}: {ops.short_error(e)}")
            return done, errors

        def on_done(res):
            done, errors = res
            for f, r in done:
                _log_many(case, "Recodificación por lotes (derivado)", r, [f], {"perfil": preset, "escala": scale,
                                                                                "desentrelazado": deint, **qv}, modo=mode)
            from ..ui.feedback import toast
            toast(parent, f"{len(done)} de {len(files)} archivos recodificados", "; ".join(errors[:3]),
                  level="warn" if errors else "ok", folder=str(out_dir), timeout_ms=0 if errors else 9000)

        run_with_progress(parent, f"Recodificando {len(files)} archivos", ops.in_mode(work, mode), on_done=on_done)


class BatchRemuxDialog(_Base):
    """Cambiar el contenedor de muchos vídeos a la vez, copiando los flujos sin recodificar."""

    def __init__(self, case, initial: list[str] | None = None, parent=None):
        super().__init__(parent)
        self.case = case
        self.setWindowTitle("Cambiar el contenedor de varios vídeos")
        self.resize(640, 480)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Vídeos (se procesan uno detrás de otro). La imagen y el sonido se copian tal cual: "
                             "no se pierde calidad y es muy rápido."))
        self.files = FileListWidget(initial)
        lay.addLayout(self.files, 1)
        form = QFormLayout()
        self.container = QComboBox()
        for k, v in ops.CONTAINERS.items():
            self.container.addItem(k, v)
        form.addRow("Nuevo formato:", self.container)
        self.fix = QCheckBox("Reparar marcas de tiempo (vídeos de DVR o dañados)")
        form.addRow(self.fix)
        lay.addLayout(form)
        self._buttons(lay, "Convertir")

    def go(self):
        files = self.files.files()
        if not files:
            return
        ext, fix = self.container.currentData(), self.fix.isChecked()
        out_dir = ask_dir(self, self.case.sub("conversiones"), "¿Dónde guardar los vídeos convertidos?")
        if out_dir is None:
            return
        parent, case = self.parent(), self.case
        self.accept()

        def work(progress=None, cancelled=None):
            done, errors = [], []
            for i, f in enumerate(files):
                if cancelled and cancelled():
                    break
                try:
                    out = ops.unique_path(out_dir / f"{Path(f).stem}{ext}")
                    if out.resolve() == Path(f).resolve():
                        out = ops.unique_path(out_dir / f"{Path(f).stem}_remux{ext}")
                    info = media.probe(f)
                    dur = media.fnum(info.get("format", {}).get("duration"))
                    raw = info.get("format", {}).get("format_name", "") in media.RAW_STREAM_FORMATS
                    vs = media.main_video_stream(info) or {}
                    fps = (media.parse_rate(vs.get("r_frame_rate")) or 25.0) if raw else None

                    def sub(v, i=i):
                        if progress:
                            progress((i + v) / len(files))
                    h0 = sha256_stable(f, cancelled=cancelled)  # versión que se va a procesar
                    with ops.source_bound(f, h0, cancelled):  # se publica solo si el original no cambió
                        r = ops.remux(f, out, input_fps=fps, duration=dur, progress=sub, cancelled=cancelled,
                                      fix_timestamps=fix)
                    r.src_hashes = {f: h0}
                    done.append((f, r))
                except Exception as e:  # noqa: BLE001
                    errors.append(f"{Path(f).name}: {ops.short_error(e)}")
            return done, errors

        def on_done(res):
            done, errors = res
            for f, r in done:
                _log_many(case, "Cambio de contenedor por lotes (derivado)", r, [f],
                          {"formato": ext, "reparar_marcas": fix})
            from ..ui.feedback import toast
            lost = sorted({n for _f, r in done if r.dropped for n in r.notes.splitlines()[:1]})[:2]
            text = "\n".join((["; ".join(errors[:3])] if errors else []) + lost)
            toast(parent, f"{len(done)} de {len(files)} vídeos convertidos", text, folder=str(out_dir),
                  level="warn" if text else "ok", timeout_ms=0 if text else 9000)

        run_with_progress(parent, f"Convirtiendo {len(files)} vídeos", work, on_done=on_done)


class StampOptions(QWidget):
    """Qué datos se imprimen en los fotogramas exportados y dónde. Se recuerda la última elección."""

    def __init__(self, parent=None, settings=None, has_date: bool = True, case_root=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QGridLayout, QGroupBox, QLineEdit
        import hashlib
        self.settings = settings
        # el texto propio (nº de atestado, perito…) es de cada CASO: se guarda aparte para cada carpeta de caso
        # y nunca pasa a las imágenes de otro caso
        self.text_key = ("stamp/text_" + hashlib.sha1(str(case_root).encode("utf-8")).hexdigest()[:16]
                         if case_root else None)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        form = QFormLayout()
        self.pos = QComboBox()
        for k, label in ops.STAMP_POSITIONS:
            self.pos.addItem(label, k)
        form.addRow("Dónde:", self.pos)
        self.text = QLineEdit()
        self.text.setPlaceholderText("Opcional, p. ej. «Atestado 123/2026 · Perito: …»")
        form.addRow("Texto propio:", self.text)
        lay.addLayout(form)
        box = QGroupBox("Datos que se imprimen")
        g = QGridLayout(box)
        self.checks: dict[str, QCheckBox] = {}
        for n, (k, label, default) in enumerate(ops.STAMP_FIELDS):
            c = QCheckBox(label)
            c.setChecked(default)
            if k == "fecha" and not has_date:
                c.setChecked(False)
                c.setEnabled(False)
                c.setToolTip("El vídeo no tiene fecha de grabación en sus metadatos")
            elif k == "fecha":
                c.setToolTip("Fecha de los metadatos + tiempo del fotograma. Muchos DVR guardan la hora en que se "
                             "exportó o copió el archivo, no la de grabación: compruébela con el reloj de la imagen.")
            elif k == "pts":
                c.setToolTip("Tiempo de presentación absoluto del archivo, el mismo valor que pts_time de ffprobe.")
            self.checks[k] = c
            g.addWidget(c, n // 2, n % 2)
        lay.addWidget(box)
        self.date_warn = QLabel(
            "⚠ <b>Fecha de grabación: compruébela antes de usarla.</b> Sale de los metadatos del archivo y "
            "muchos DVR, cámaras de vigilancia y programas guardan ahí la hora en que se <b>exportó o copió</b> "
            "el archivo, no la de grabación (puede diferir horas o días). Compárela con el reloj impreso en la "
            "imagen y con el nombre del archivo. En la imagen se imprime como «sin verificar».")
        self.date_warn.setWordWrap(True)
        self.date_warn.setTextFormat(Qt.RichText)
        self.date_warn.setStyleSheet("QLabel{background:rgba(224,161,0,0.18);border:1px solid #e0a100;"
                                     "border-radius:6px;padding:6px}")
        lay.addWidget(self.date_warn)
        self.checks["fecha"].toggled.connect(self._date_warn_vis)
        self._load()
        self._date_warn_vis()

    def _date_warn_vis(self, *_):
        self.date_warn.setVisible(self.checks["fecha"].isChecked() and self.checks["fecha"].isEnabled())

    def _load(self):
        s = self.settings
        if s is None:
            return
        pos = s.value("stamp/pos")
        i = self.pos.findData(pos) if pos else -1
        if i >= 0:
            self.pos.setCurrentIndex(i)
        self.text.setText((s.value(self.text_key, "") or "") if self.text_key else "")
        saved = s.value("stamp/fields")
        if saved is not None:
            keys = set(saved if isinstance(saved, list) else str(saved).split(","))
            for k, c in self.checks.items():
                if c.isEnabled():
                    c.setChecked(k in keys)

    def save(self):
        if self.settings is not None:
            self.settings.setValue("stamp/pos", self.position())
            if self.text_key:
                self.settings.setValue(self.text_key, self.text.text())
            self.settings.remove("stamp/text")  # el antiguo texto común a todos los casos
            self.settings.setValue("stamp/fields", ",".join(self.fields()))

    def fields(self) -> list[str]:
        return [k for k, c in self.checks.items() if c.isChecked() and c.isEnabled()]

    def position(self) -> str:
        return self.pos.currentData()

    def free_text(self) -> str:
        return self.text.text().strip()


class ExportFrameDialog(QDialog):
    def __init__(self, frame: int, parent=None, adjusted: bool = False, has_date: bool = True,
                 size: tuple[int, int] | None = None):
        super().__init__(parent)
        self.setWindowTitle(f"Exportar fotograma {frame}")
        lay = QVBoxLayout(self)
        # el diálogo nunca se encoge por debajo de lo que ocupa su contenido (las casillas no se aplastan)
        lay.setSizeConstraint(QLayout.SetMinimumSize)
        form = QFormLayout()
        self.fmt = QComboBox()
        self.fmt.addItems(list(ops.IMAGE_FORMATS))
        form.addRow("Formato:", self.fmt)
        lay.addLayout(form)
        self.annotate = QCheckBox("Crear también una copia con los datos del fotograma impresos")
        self.annotate.setChecked(True)
        lay.addWidget(self.annotate)
        self.stamp_opts = StampOptions(self, getattr(parent, "settings", None), has_date,
                                      case_root=getattr(getattr(parent, "case", None), "root", None))
        self.annotate.toggled.connect(self.stamp_opts.setEnabled)
        self.annotate.toggled.connect(self.stamp_opts.setVisible)   # U10: plegar
        lay.addWidget(self.stamp_opts)
        # vídeo con píxeles no cuadrados o proporción elegida a mano (0.15.0)
        self.aspect = QCheckBox("Crear también una copia con la proporción corregida"
                                + (f" ({size[0]} × {size[1]})\n(en ella se imprimen los datos: el fotograma tal como "
                                   "está guardado sale deformado)" if size else ""))
        self.aspect.setChecked(bool(size))
        self.aspect.setVisible(bool(size))
        lay.addWidget(self.aspect)
        self.enhanced = QCheckBox("Crear también una copia «mejorada» con los ajustes de imagen actuales\n"
                                  "(derivado: los ajustes exactos quedan anotados en su ficha y en el registro)")
        self.enhanced.setChecked(adjusted)
        self.enhanced.setEnabled(adjusted)
        if not adjusted:
            self.enhanced.setToolTip("No hay ajustes de imagen activos (brillo, niveles, curva…)")
        lay.addWidget(self.enhanced)
        note = QLabel("La imagen principal es siempre el fotograma original, limpio y sin ajustes de imagen.")
        note.setObjectName("muted")
        lay.addWidget(note)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Exportar")
        bb.button(QDialogButtonBox.Ok).setObjectName("primary")
        bb.accepted.connect(lambda: (self.stamp_opts.save(), self.accept()))
        bb.rejected.connect(self.reject)
        lay.addWidget(SanitizeCheck())  # «Limpiar metadatos», común a todas las exportaciones
        lay.addWidget(bb)
        self.setMinimumWidth(420)
        lay.setAlignment(Qt.AlignTop)


class FramesExportDialog(QDialog):
    """Exportar fotogramas como imágenes: vídeo entero o tramo, formato y marca de tiempo impresa."""

    OUTPUTS = [("limpias", "Limpias: el fotograma tal cual, sin nada impreso"),
               ("datos", "Con los datos impresos"),
               ("ambas", "Ambas: limpias y, en una subcarpeta, con los datos impresos")]

    def __init__(self, total: int, rng: tuple[int, int] | None, parent=None, has_date: bool = True,
                 size: tuple[int, int] | None = None):
        super().__init__(parent)
        from PySide6.QtWidgets import QButtonGroup, QRadioButton
        self.setWindowTitle("Exportar fotogramas como imágenes")
        lay = QVBoxLayout(self)
        # el diálogo nunca se encoge por debajo de lo que ocupa su contenido (las casillas no se aplastan)
        lay.setSizeConstraint(QLayout.SetMinimumSize)
        self.r_all = QRadioButton(f"Vídeo entero ({total} fotogramas)")
        self.r_rng = QRadioButton(f"Tramo marcado: fotogramas {rng[0]}–{rng[1]} ({rng[1] - rng[0] + 1})" if rng
                                  else "Tramo marcado (marque antes la entrada I y la salida O)")
        self.r_rng.setEnabled(bool(rng))
        g = QButtonGroup(self)
        g.addButton(self.r_all)
        g.addButton(self.r_rng)
        (self.r_rng if rng else self.r_all).setChecked(True)
        lay.addWidget(self.r_all)
        lay.addWidget(self.r_rng)
        form = QFormLayout()
        self.fmt = QComboBox()
        self.fmt.addItems(list(ops.IMAGE_FORMATS))
        form.addRow("Formato:", self.fmt)
        lay.addLayout(form)
        self.output = QComboBox()
        for k, label in self.OUTPUTS:
            self.output.addItem(label, k)
        form.addRow("Imágenes:", self.output)
        self.stamp_opts = StampOptions(self, getattr(parent, "settings", None), has_date,
                                      case_root=getattr(getattr(parent, "case", None), "root", None))
        # con «Limpias» los ajustes de impresión no se aplican: se pliegan en lugar de quedar desactivados
        # (se veían casi igual que los activos: auditoría 0.10.1, U10)
        self.output.currentIndexChanged.connect(lambda _i: self._stamp_shown())
        self.stamp_opts.setVisible(False)
        lay.addWidget(self.stamp_opts)
        # vídeo con píxeles no cuadrados o proporción elegida a mano (0.15.0)
        self.aspect = QCheckBox("Corregir la proporción" + (
            f" ({size[0]} × {size[1]}): las imágenes corregidas van en una subcarpeta\ny los datos se imprimen sobre "
            "ellas. Las limpias se guardan tal cual" if size else ""))
        self.aspect.setChecked(bool(size))
        self.aspect.setVisible(bool(size))
        lay.addWidget(self.aspect)
        note = QLabel("Cada imagen sale del fotograma original, sin ajustes, y lleva en el nombre su número y su "
                      "marca de tiempo (p. ej. «video_f000125_t00-00-05.000.png»). Se crea además un índice CSV "
                      "con el número, el tiempo, el PTS y la huella SHA-256 de cada imagen.")
        note.setObjectName("muted")
        note.setWordWrap(True)
        lay.addWidget(note)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Exportar")
        bb.button(QDialogButtonBox.Ok).setObjectName("primary")
        bb.accepted.connect(self.go)
        bb.rejected.connect(self.reject)
        lay.addWidget(SanitizeCheck())  # «Limpiar metadatos», común a todas las exportaciones
        lay.addWidget(bb)
        self.setMinimumWidth(480)

    def scope(self) -> str:
        return "tramo" if self.r_rng.isChecked() else "todo"

    def _stamp_shown(self):
        on = self.mode() != "limpias"
        self.stamp_opts.setVisible(on)
        self.stamp_opts.setEnabled(on)
        self.adjustSize()

    def mode(self) -> str:
        return self.output.currentData()

    def go(self):
        if self.mode() != "limpias":
            self.stamp_opts.save()
        self.accept()
