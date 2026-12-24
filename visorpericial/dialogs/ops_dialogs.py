"""Diálogos de recorte sin pérdida, cambio de contenedor, recodificación,
conversión de fotos y registro de custodia."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QTextOption
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFormLayout, QHBoxLayout, QHeaderView, QLabel, QListWidget, QListWidgetItem, QMessageBox,
                               QProgressDialog, QPushButton, QSlider, QSplitter, QTableWidget, QTableWidgetItem,
                               QTextBrowser, QVBoxLayout, QWidget)

from ..ui.decimal_spin import DecimalSpinBox
from .. import jobs, media, operations as ops, report
from ..services import log_view
from ..ui import theme
from .save import ask_dir, ask_file
from ..hashing import sha256
from ..media import human_time


def _hashing(fn):
    """Envuelve la operación para que la huella SHA-256 de los archivos creados se calcule también en
    segundo plano (con vídeos de varios GB, calcularla al terminar congelaba la ventana)."""
    sanitize = ops.SANITIZE  # la opción que estaba marcada al lanzar la operación

    def mark_clean(res, recs: dict):
        """Las salidas que se publicaron ya limpias no se vuelven a tocar después de publicadas."""
        outs = [o for o in res.outputs if Path(o).is_file() and Path(o).suffix.lower() not in ops._SANITIZE_SKIP]
        if outs and all(o in recs and recs[o].clean for o in outs) and not res.sanitized:
            res.sanitized = True
            note = "Metadatos eliminados de la copia antes de guardarla (EXIF, GPS, XMP, IPTC, fechas, cámara y comentarios)."
            res.notes = (res.notes + "\n" if res.notes else "") + note

    def attribute(res, recs: dict) -> list[str]:
        """Huellas de las salidas: las tomadas al publicar (no se vuelven a leer). Si una salida ya no es el archivo
        publicado (se sustituyó o reescribió después), queda sin huella, no cuenta como limpia y no se borra."""
        hashes, changed = {}, []
        for o in res.outputs:
            rec = recs.get(o)
            if rec is None:
                hashes[o] = sha256(o)  # salidas que no publica FFmpeg (imágenes propias, informes…)
            elif rec.sha256 and ops.file_ident(o) == rec.ident:
                hashes[o] = rec.sha256
            else:
                changed.append(o)
        res.hashes = hashes
        if changed:
            res.unverified = changed
            res.sanitized = False
            note = ("⚠ Copia modificada después de crearla (" + ", ".join(Path(o).name for o in changed)
                    + "): no se registra como verificada ni como limpia. No se ha borrado.")
            res.notes = (res.notes + "\n" if res.notes else "") + note
        return changed

    def finish(res, recs: dict):
        if sanitize:
            mark_clean(res, recs)
            if not res.sanitized:
                # salidas que no escribe FFmpeg (imágenes propias, carpetas): se limpian aquí, como antes
                ops.sanitize_result(res)
        attribute(res, recs)

    def wrapped(*a, **k):
        with ops.custody(sanitize) as job:
            res = fn(*a, **k)
        recs = job.records
        if isinstance(res, ops.Result):
            finish(res, recs)
        elif _is_batch(res):
            # lotes: cada copia ya se publicó limpia y con su huella (o no se publicó, y su error está en la
            # lista); aquí solo se comprueba que sigue siendo la publicada. Los fallos se distinguen
            items, errors = res
            kept = []
            for f, r in items:
                try:
                    if sanitize:
                        mark_clean(r, recs)
                        if not r.sanitized:
                            ops.sanitize_result(r)
                except Exception as e:  # noqa: BLE001
                    gone = _withdraw(r.outputs)
                    errors.append(f"{Path(f).name}: no se pudieron quitar los metadatos ({str(e).splitlines()[0]}); "
                                  + ("no se ha guardado la copia" if gone else
                                     "⚠ NO se pudo retirar la copia sin limpiar: bórrela antes de compartir"))
                    continue
                try:
                    changed = attribute(r, recs)
                except Exception as e:  # noqa: BLE001
                    errors.append(f"{Path(f).name}: copia guardada, pero no se pudo calcular su huella "
                                  f"({str(e).splitlines()[0]}); no se registra como verificada")
                    continue
                if changed:
                    errors.append(f"{Path(f).name}: la copia se modificó después de crearla; queda sin verificar "
                                  "(no se ha borrado)")
                kept.append((f, r))
            res = (kept, errors)
        return res
    return wrapped


def _withdraw(paths) -> bool:
    ok = True
    for o in paths:
        try:
            Path(o).unlink(missing_ok=True)
        except OSError:
            ok = False
    return ok


def _is_batch(res) -> bool:
    """Resultado de un lote: (hechos, errores) con hechos = [(original, Result), …]."""
    return (isinstance(res, tuple) and len(res) == 2 and isinstance(res[0], list) and isinstance(res[1], list)
            and all(isinstance(x, tuple) and len(x) == 2 and isinstance(x[1], ops.Result) for x in res[0]))


def run_with_progress(parent, title: str, fn, *args, on_done=None, on_fail=None, **kwargs):
    """Ejecuta en segundo plano mostrando el progreso en la barra de estado de la ventana principal.
    `on_fail(msg)` se llama además del aviso de error."""
    fn = _hashing(fn)
    win = parent.window() if parent else None
    tasks = getattr(win, "tasks", None)

    def fail_box(m):
        if on_fail is not None:
            on_fail(m)
        QMessageBox.critical(win or parent, title, m)
    if tasks is not None:
        return tasks.start(title, fn, *args, on_done=on_done, on_fail=fail_box, **kwargs)
    dlg = QProgressDialog(title, "Cancelar", 0, 1000, parent)
    dlg.setWindowTitle(title)
    dlg.setWindowModality(Qt.WindowModal)
    dlg.setMinimumDuration(0)
    dlg.setAutoClose(False)
    dlg.setAutoReset(False)

    def done(res):
        dlg.close()
        if on_done:
            on_done(res)

    def failed(msg):
        dlg.close()
        fail_box(msg)

    job = jobs.start(fn, *args, on_done=done, on_fail=failed,
                     on_progress=lambda v: dlg.setValue(int(v * 1000)), **kwargs)
    dlg.canceled.connect(job.cancel)
    dlg.show()
    return job


def sanitize_details(res, details: dict | None) -> dict | None:
    """Detalles del registro de custodia, con la constancia de que se limpiaron los metadatos y de las pistas que
    el formato elegido no admitía."""
    if getattr(res, "dropped", None):
        details = {**(details or {}), "pistas_no_copiadas": list(res.dropped)}
    if not getattr(res, "sanitized", False):
        return details
    return {**(details or {}), "metadatos": "eliminados de la copia (opción «Limpiar metadatos»)"}


class VideoQualityRows:
    """Opciones de compresión de vídeo comunes a «Recodificar», «Procesar» y los lotes: calidad (cuánto se
    comprime), peso objetivo del archivo y tasa de audio. El tamaño de imagen va aparte («Tamaño»)."""

    def __init__(self, form):
        self.quality = QComboBox()
        self.quality.addItems(list(ops.VIDEO_QUALITY))
        self.quality.setToolTip("Cuánto se comprime la imagen con los perfiles con pérdida (H.264, H.265, AV1, VP9, "
                                "MPEG-4). Más baja = archivo más pequeño. Los perfiles sin pérdida no cambian.")
        form.addRow("Calidad:", self.quality)
        self.target = DecimalSpinBox()
        self.target.setRange(0, 100000)
        self.target.setDecimals(1)
        self.target.setSuffix(" MB")
        self.target.setSpecialValueText("No (según la calidad)")
        self.target.setToolTip("Peso aproximado que debe tener cada archivo. Se calcula la tasa de bits a partir de "
                               "la duración. Si se indica, manda sobre «Calidad».")
        form.addRow("Peso objetivo:", self.target)
        self.audio = QComboBox()
        self.audio.addItems(list(ops.AUDIO_KBPS))
        self.audio.setToolTip("Tasa del audio comprimido (AAC, Opus, MP3). FLAC y PCM no cambian.")
        form.addRow("Tasa de audio:", self.audio)
        self._note = QLabel()
        self._note.setWordWrap(True)
        self._note.setStyleSheet(f"color:{theme.colors()['muted']}")
        self._note.hide()
        form.addRow("", self._note)
        # estimación inmediata con un peso objetivo: tasa de bits resultante y aviso si es demasiado baja
        # (auditoría 0.11.1, U-04)
        self._est = QLabel()
        self._est.setWordWrap(True)
        self._est.setStyleSheet(f"color:{theme.colors()['muted']}")
        self._est.hide()
        form.addRow("", self._est)
        self._dur = 0.0
        self._pixels = 0
        self._audio_on = True
        self.target.valueChanged.connect(self._estimate)
        self.audio.currentTextChanged.connect(self._estimate)

    def set_source(self, duration: float | None, width: int = 0, height: int = 0, audio: bool = True):
        """Duración (s) y tamaño de imagen del vídeo que saldrá (tras recorte, tamaño y velocidad), y si
        lleva audio, para estimar la tasa con un peso objetivo."""
        self._dur = float(duration or 0.0)
        self._pixels = int(width or 0) * int(height or 0)
        self._audio_on = bool(audio)
        self._estimate()

    def _estimate(self, *_):
        mb = float(self.target.value())
        if not mb or self._dur <= 0 or not self.target.isEnabled():
            self._est.hide()
            return
        akbps = (ops.AUDIO_KBPS[self.audio.currentText()] or 160) if self._audio_on else 0
        vk = max(50, int(mb * 8192 * 0.97 / self._dur - akbps))
        txt = (f"Para {self._dur:.0f} s: vídeo a unos {vk} kb/s y audio a {akbps} kb/s." if akbps else
               f"Para {self._dur:.0f} s: vídeo a unos {vk} kb/s (sin audio).")
        # menos de ~0,03 bits por píxel y fotograma (a 30 fps) se ve muy degradado
        if self._pixels and vk * 1000 / (self._pixels * 30) < 0.03:
            txt += " Es poco para este tamaño de imagen: se verá con bloques; reduzca también el tamaño."
        self._est.setText(txt)
        self._est.show()

    def bind(self, preset_combo: QComboBox):
        """Desactiva «Calidad» y «Peso objetivo» con un perfil sin pérdida, donde no se aplican (F-01)."""
        def upd(name):
            lossless = ops.is_lossless_preset(name)
            self.quality.setEnabled(not lossless)
            self.target.setEnabled(not lossless)
            self._note.setText("Perfil sin pérdida: la calidad y el peso no se aplican; para un archivo más "
                               "pequeño reduzca el tamaño o elija un perfil H.264/H.265.")
            self._note.setVisible(lossless)
        preset_combo.currentTextChanged.connect(upd)
        upd(preset_combo.currentText())

    def values(self) -> dict:
        return {"quality": self.quality.currentText(), "target_mb": float(self.target.value()),
                "audio_kbps": ops.AUDIO_KBPS[self.audio.currentText()]}


class SanitizeCheck(QCheckBox):
    """Casilla «Limpiar metadatos», la misma en todas las ventanas de exportación y en lote: marcarla aquí
    la marca en todas (es una sola preferencia, que se recuerda)."""
    _all: list = []

    def __init__(self, parent=None):
        # texto corto: el largo ensanchaba todas las ventanas de exportación (U03); el detalle va en la ayuda
        super().__init__("Limpiar metadatos (EXIF, GPS…) en todas las copias", parent)
        self.setToolTip("Quita de la copia EXIF, GPS, XMP, IPTC, fechas, cámara y comentarios.\n"
                        "El original no se toca. El registro de custodia anota que la copia se limpió y la huella "
                        "de la copia ya limpia. Se conservan el perfil de color y la orientación de las fotos.")
        self.setChecked(ops.SANITIZE)
        self.toggled.connect(set_sanitize)
        SanitizeCheck._all.append(self)


def set_sanitize(on: bool):
    """Cambia la preferencia «Limpiar metadatos» y la refleja en las casillas y el menú abiertos."""
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    on = bool(on)
    ops.SANITIZE = on
    for w in QApplication.topLevelWidgets():
        st = getattr(w, "settings", None)
        if isinstance(st, QSettings):
            st.setValue("export/sanitize", "true" if on else "false")
        act = getattr(w, "sanitize_act", None)
        if act is not None and act.isChecked() != on:
            act.setChecked(on)
    alive = []
    for c in SanitizeCheck._all:
        try:
            if c.isChecked() != on:
                c.blockSignals(True)
                c.setChecked(on)
                c.blockSignals(False)
            alive.append(c)
        except RuntimeError:  # casilla de una ventana ya cerrada
            pass
    SanitizeCheck._all = alive


def finish(parent, case, state, action: str, res: ops.Result, details: dict | None = None):
    from ..ui.feedback import folder_of, toast
    known = getattr(res, "hashes", None) or {}
    unverified = set(getattr(res, "unverified", None) or [])
    outs = [{"archivo": p, "sha256": None, "estado": "sin verificar: modificada después de crearla"}
            if p in unverified else {"archivo": p, "sha256": known[p]} if p in known else ops.outputs_with_hash([p])[0]
            for p in res.outputs]  # solo se calculan aquí los añadidos al final (textos pequeños)
    if hasattr(state, "source"):  # nunca debería llegar el estado vivo; por si acaso, se fija aquí
        state = state.source()
    sha = state.sha256
    if not sha:
        # la huella aún se estaba calculando al lanzar la operación: se busca la de ese mismo archivo
        win = parent.window() if parent else None
        sha = win.sha_of(state.path) if win is not None and hasattr(win, "sha_of") else None
    case.log(action, entrada=state.path, entrada_sha256=sha, salidas=outs, comando=res.command,
             detalles=sanitize_details(res, details), modo=getattr(res, "mode", "") or None)
    names = ", ".join(Path(o["archivo"]).name for o in outs[:3]) + (f" y {len(outs) - 3} más" if len(outs) > 3 else "")
    text = names + (f"\n{res.notes}" if res.notes else "")
    toast(parent, f"{action}: terminado", text, level="warn" if res.notes else "ok",
          folder=folder_of([o["archivo"] for o in outs]), timeout_ms=0 if res.notes else 9000)


class TrackPicker(QListWidget):
    """Lista de pistas del archivo con casillas para elegir cuáles se copian."""

    def __init__(self, info: dict | None, parent=None):
        super().__init__(parent)
        self.streams = [st for st in (info or {}).get("streams", []) if st.get("codec_type") != "attachment"]
        for st in self.streams:
            it = QListWidgetItem(ops.stream_label(st))
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked)
            it.setData(Qt.UserRole, st.get("index"))
            self.addItem(it)
        self.setMaximumHeight(min(140, 24 * max(1, len(self.streams)) + 8))

    def selected(self) -> list[int] | None:
        """None si están todas marcadas (se copia todo)."""
        idx = [self.item(i).data(Qt.UserRole) for i in range(self.count())
               if self.item(i).checkState() == Qt.Checked]
        if len(idx) == self.count():
            return None
        if not idx:
            raise ValueError("Marque al menos una pista")
        return idx


_CUT_TIP_SMART = ("El vídeo empieza y termina justo en los fotogramas marcados. Se recodifican solo los pocos "
                  "fotogramas desde el inicio hasta el siguiente fotograma clave; el resto se copia sin pérdida.")
_CUT_TIP_SNAP = ("Se copia todo tal cual, sin recodificar nada: calidad idéntica y muy rápido. El corte empieza en el "
                 "fotograma clave anterior, que puede estar hasta unos segundos antes del inicio marcado.")


class CutDialog(QDialog):
    """Recorte de un tramo sin pérdida (copia de flujos)."""

    def __init__(self, state, case, in_f: int, out_f: int, parent=None):
        super().__init__(parent)
        self.state, self.case = state, case
        self.setWindowTitle("Recortar tramo sin pérdida")
        idx = state.index
        self.in_f, self.out_f = in_f, out_f
        lay = QVBoxLayout(self)
        form = QFormLayout()
        t_in, t_out = idx.times[in_f], idx.times[out_f]
        form.addRow("Entrada:", QLabel(f"fotograma {in_f} · {human_time(t_in)}"))
        form.addRow("Salida:", QLabel(f"fotograma {out_f} · {human_time(t_out)}"))
        self.key = idx.prev_key(in_f)
        info = QLabel()
        info.setWordWrap(True)
        if idx.is_key(in_f):
            info.setText("✔ La entrada es un fotograma clave: el corte será exacto.")
        else:
            info.setText(f"⚠ Sin recodificar, un vídeo solo puede empezar en un fotograma clave. El clave anterior "
                         f"es el fotograma {self.key} ({human_time(idx.times[self.key])}), "
                         f"{in_f - self.key} fotogramas antes de la entrada.")
        form.addRow(info)
        self.mode = QComboBox()
        self.mode.addItem("Desde el fotograma clave anterior (copia exacta, empieza un poco antes)", "snap")
        self.mode.setItemData(0, _CUT_TIP_SNAP, Qt.ToolTipRole)
        vs = media.main_video_stream(state.info or {}) or {}
        self.codec = vs.get("codec_name")
        self.pix_fmt = vs.get("pix_fmt")
        if self.codec in ops.SMART_CODECS:
            self.next_key = next((i for i in range(in_f, len(idx)) if idx.is_key(i)), None)
            if self.next_key is not None and self.next_key > in_f:
                self.mode.addItem(f"Corte inteligente: exacto en la entrada (recodifica solo "
                                  f"{self.next_key - in_f} fotogramas)", "smart")
                self.mode.setItemData(self.mode.count() - 1, _CUT_TIP_SMART, Qt.ToolTipRole)
        self.mode.addItem("Desde la entrada exacta sin recodificar (el principio puede verse mal)", "exact")
        self.mode.setEnabled(not idx.is_key(in_f))
        from ..glossary import explain
        self.mode.setToolTip(explain("Fotograma clave") + "\n\n" + explain("Corte inteligente"))
        form.addRow("Inicio:", self.mode)
        self.container = QComboBox()
        self.container.addItem(f"Mismo formato ({Path(state.path).suffix})", Path(state.path).suffix)
        for k, v in ops.CONTAINERS.items():
            self.container.addItem(k, v)
        form.addRow("Formato de salida:", self.container)
        self.tracks = TrackPicker(state.info)
        form.addRow("Pistas:", self.tracks)
        lay.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Recortar")
        bb.accepted.connect(self.go)
        bb.rejected.connect(self.reject)
        lay.addWidget(SanitizeCheck())  # «Limpiar metadatos», común a todas las exportaciones
        lay.addWidget(bb)

    @staticmethod
    def smart_possible(state, in_f: int) -> bool:
        """¿Se puede hacer el corte inteligente desde el fotograma in_f? (Si es clave, el corte ya es exacto.)"""
        idx = state.index
        if not (0 <= in_f < len(idx)):
            return False
        if idx.is_key(in_f):
            return True
        vs = media.main_video_stream(state.info or {}) or {}
        if vs.get("codec_name") not in ops.SMART_CODECS:
            return False
        return any(idx.is_key(i) for i in range(in_f + 1, len(idx)))

    def run_preset(self, mode: str) -> bool:
        """Recorta sin mostrar la ventana, con la forma de empezar elegida en el menú de la línea de tiempo
        («smart» o «snap»). Si la entrada es un fotograma clave, las dos dan el mismo corte exacto."""
        if self.mode.isEnabled():
            i = self.mode.findData(mode)
            if i < 0:
                return False
            self.mode.setCurrentIndex(i)
        self.go()
        return True

    def go(self):
        idx = self.state.index
        mode = self.mode.currentData() if self.mode.isEnabled() else "exact"
        if mode == "smart":
            return self.go_smart()
        start_f = self.key if mode == "snap" else self.in_f
        start = idx.times[start_f]
        end = idx.times[self.out_f] + idx.duration_of(self.out_f)
        ext = self.container.currentData()
        out = ask_file(self, self.case.sub("cortes") /
                       f"{Path(self.state.path).stem}_tramo_f{start_f:06d}-f{self.out_f:06d}{ext}",
                       "Guardar recorte", [self.state.path])
        if out is None:
            return
        try:
            streams = self.tracks.selected()
        except ValueError as e:
            QMessageBox.warning(self, "Pistas", str(e))
            return
        details = {"fotograma_inicio": start_f, "fotograma_fin": self.out_f, "tiempo_inicio": start,
                   "tiempo_fin": end, "sin_recodificar": True, "pistas": streams or "todas"}
        self.accept()
        run_with_progress(self.parent(), "Recortar sin pérdida", ops.cut_lossless, self.state.path, out, start, end,
                          True, expected_frames=self.out_f - start_f + 1, streams=streams,
                          on_key=start_f == 0 or idx.is_key(start_f),
                          on_done=lambda r, _s=self.state.source(): finish(self.parent(), self.case, _s, "Recorte sin pérdida", r,
                                                   details))


    def go_smart(self):
        idx = self.state.index
        a, k, b = self.in_f, self.next_key, self.out_f
        ext = self.container.currentData()
        if ext in (".avi", ".webm"):
            ext = ".mkv"
        out = ask_file(self, self.case.sub("cortes") /
                       f"{Path(self.state.path).stem}_tramo_f{a:06d}-f{b:06d}_inteligente{ext}",
                       "Guardar corte inteligente", [self.state.path])
        if out is None:
            return
        t_end = idx.times[b] + idx.duration_of(b)
        # Final: si la salida no cae justo antes de un fotograma clave, copiar sin recodificar arrastraría
        # fotogramas de más (los B necesitan sus referencias). Se recodifica también ese último trozo.
        t_tail, n_tail = None, 0
        if k <= b and b + 1 < len(idx) and not idx.is_key(b + 1):
            k2 = idx.prev_key(b)
            if k2 >= k:
                t_tail, n_tail = idx.times[k2], b - k2 + 1
        details = {"fotograma_inicio": a, "fotograma_fin": b, "fotograma_clave_siguiente": k,
                   "recodificados_inicio": max(0, min(k, b + 1) - a), "recodificados_final": n_tail,
                   "corte_inteligente": True}
        try:
            streams = self.tracks.selected()
        except ValueError as e:
            QMessageBox.warning(self, "Pistas", str(e))
            return
        details["pistas"] = streams or "todas"
        vidx = (media.main_video_stream(self.state.info or {}) or {}).get("index")
        parent, case, state = self.parent(), self.case, self.state
        self.accept()
        run_with_progress(parent, "Corte inteligente", ops.smart_cut, state.path, out, idx.times[a], min(k, b + 1) - a,
                          idx.times[min(k, b)] if k <= b else t_end, t_end, self.codec, self.pix_fmt,
                          t_tail=t_tail, n_tail=n_tail, streams=streams, video_index=vidx,
                          n_copy=((b + 1 - n_tail) - k) if k <= b else None,
                          on_done=lambda r, _s=state.source(): finish(parent, case, _s, "Corte inteligente", r, details))


class RemuxDialog(QDialog):
    """Cambio de contenedor sin recodificar."""

    def __init__(self, state, case, parent=None):
        super().__init__(parent)
        self.state, self.case = state, case
        self.setWindowTitle("Cambiar formato sin recodificar")
        lay = QVBoxLayout(self)
        lbl = QLabel("Copia los flujos de vídeo y audio tal cual a otro contenedor. La imagen no cambia "
                     "ni un bit; solo cambia la «caja» del archivo.")
        lbl.setWordWrap(True)
        lay.addWidget(lbl)
        form = QFormLayout()
        self.container = QComboBox()
        for k, v in ops.CONTAINERS.items():
            self.container.addItem(k, v)
        form.addRow("Nuevo formato:", self.container)
        self.tracks = TrackPicker(state.info)
        form.addRow("Pistas:", self.tracks)
        self.fix_ts = QCheckBox("Reparar marcas de tiempo (vídeos de DVR que saltan, duran mal o no avanzan)")
        form.addRow(self.fix_ts)
        fmt = (state.info or {}).get("format", {}).get("format_name", "")
        self.raw = any(f in media.RAW_STREAM_FORMATS for f in fmt.split(","))
        self.fps = DecimalSpinBox()
        self.fps.setRange(0.5, 1000)
        self.fps.setDecimals(3)
        vs = media.main_video_stream(state.info or {}) or {}
        self.fps.setValue(media.parse_rate(vs.get("r_frame_rate")) or 25.0)
        if self.raw:
            note = QLabel("Este archivo es un flujo de vídeo sin contenedor (habitual en DVR): no tiene marcas de "
                          "tiempo. Indique la frecuencia real de grabación.")
            note.setWordWrap(True)
            form.addRow(note)
            form.addRow("Frecuencia (fps):", self.fps)
        lay.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Convertir")
        bb.accepted.connect(self.go)
        bb.rejected.connect(self.reject)
        lay.addWidget(SanitizeCheck())  # «Limpiar metadatos», común a todas las exportaciones
        lay.addWidget(bb)

    def go(self):
        ext = self.container.currentData()
        out = ask_file(self, self.case.sub("conversiones") / f"{Path(self.state.path).stem}_remux{ext}",
                       "Guardar copia en otro formato", [self.state.path])
        if out is None:
            return
        dur = media.fnum((self.state.info or {}).get("format", {}).get("duration"))
        fps = self.fps.value() if self.raw else None
        try:
            streams = self.tracks.selected()
        except ValueError as e:
            QMessageBox.warning(self, "Pistas", str(e))
            return
        fix = self.fix_ts.isChecked()
        self.accept()
        run_with_progress(self.parent(), "Cambiar formato", ops.remux, self.state.path, out,
                          True, fps, duration=dur, streams=streams, fix_timestamps=fix,
                          on_done=lambda r, _s=self.state.source(): finish(self.parent(), self.case, _s,
                                                   "Cambio de contenedor sin recodificar", r,
                                                   {"formato": ext, "fps_entrada": fps, "pistas": streams or "todas",
                                                    "reparar_marcas_de_tiempo": fix}))



class PhotoDialog(QDialog):
    """Conversión de fotografías (HEIC → JPG/PNG/TIFF) conservando EXIF."""

    def __init__(self, case, initial: list[str] | None = None, parent=None):
        super().__init__(parent)
        self.case = case
        self.setWindowTitle("Convertir fotografías")
        self.resize(680, 640)
        lay = QVBoxLayout(self)
        self.list = QListWidget()
        for f in initial or []:
            self.list.addItem(f)
        lay.addWidget(QLabel("Fotografías a convertir (HEIC, HEIF, AVIF, RAW, JPG, PNG, TIFF, WebP, JPEG XL…):"))
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        b1 = QPushButton("Añadir fotos…")
        b1.clicked.connect(self.add_files)
        b2 = QPushButton("Añadir carpeta…")
        b2.clicked.connect(self.add_folder)
        b3 = QPushButton("Quitar todo")
        b3.clicked.connect(self.list.clear)
        for b in (b1, b2, b3):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        form = QFormLayout()
        self.form = form
        from PySide6.QtWidgets import QSpinBox, QStackedWidget
        self.fmt = QComboBox()
        self.fmt.addItems(list(ops.photo_formats()))  # sin AVIF si este equipo no puede guardarlo (0.13.3)
        form.addRow("Convertir a:", self.fmt)
        self.preset = QComboBox()
        self.preset.addItems(list(ops.PHOTO_PRESETS) + ["Personalizado"])
        self.preset.setToolTip("Combinaciones listas de calidad y tamaño. Al tocar cualquier control pasa a "
                               "«Personalizado».")
        form.addRow("Preajuste:", self.preset)
        # calidad 1–100 (antes 70–100)
        self.quality = QSlider(Qt.Horizontal)
        self.quality.setRange(1, 100)
        self.quality.setValue(95)
        self.qspin = QSpinBox()
        self.qspin.setRange(1, 100)
        self.qspin.setValue(95)
        self.quality.valueChanged.connect(self.qspin.setValue)
        self.qspin.valueChanged.connect(self.quality.setValue)
        self.qlabel = self.qspin  # compatibilidad
        qrow = QHBoxLayout()
        qrow.setContentsMargins(0, 0, 0, 0)
        qrow.addWidget(self.quality, 1)
        qrow.addWidget(self.qspin)
        qw = QWidget()
        qw.setLayout(qrow)
        form.addRow("Calidad:", qw)
        self.q_row = qw
        # reducción de tamaño (nunca se amplía)
        self.resize_mode = QComboBox()
        for k, t in (("original", "Tamaño original"), ("percent", "Porcentaje"), ("long", "Lado largo máximo"),
                     ("box", "Ancho y alto máximos"), ("mp", "Megapíxeles máximos")):
            self.resize_mode.addItem(t, k)
        self.resize_stack = QStackedWidget()
        self.resize_stack.addWidget(QWidget())
        self.pct = QSpinBox()
        self.pct.setRange(1, 100)
        self.pct.setValue(50)
        self.pct.setSuffix(" %")
        self.long_side = QSpinBox()
        self.long_side.setRange(16, 100000)
        self.long_side.setValue(1920)
        self.long_side.setSuffix(" px")
        bw = QWidget()
        bl = QHBoxLayout(bw)
        bl.setContentsMargins(0, 0, 0, 0)
        self.box_w, self.box_h = QSpinBox(), QSpinBox()
        for sb, v in ((self.box_w, 1920), (self.box_h, 1080)):
            sb.setRange(16, 100000)
            sb.setValue(v)
            sb.setSuffix(" px")
        bl.addWidget(self.box_w)
        bl.addWidget(QLabel("×"))
        bl.addWidget(self.box_h)
        self.mp = DecimalSpinBox()
        self.mp.setRange(0.1, 500)
        self.mp.setValue(2.0)
        self.mp.setSuffix(" MP")
        for wdg in (self.pct, self.long_side, bw, self.mp):
            self.resize_stack.addWidget(wdg)
        self.resize_mode.currentIndexChanged.connect(self.resize_stack.setCurrentIndex)
        rrow = QHBoxLayout()
        rrow.setContentsMargins(0, 0, 0, 0)
        rrow.addWidget(self.resize_mode)
        rrow.addWidget(self.resize_stack, 1)
        rw = QWidget()
        rw.setLayout(rrow)
        form.addRow("Reducir tamaño:", rw)
        self.target = QSpinBox()
        self.target.setRange(0, 1000000)
        self.target.setSuffix(" KB")
        self.target.setSpecialValueText("No")
        self.target.setToolTip("Peso máximo de cada foto. Se busca la mejor calidad que cabe y, si no basta, "
                               "se reduce también el tamaño.")
        form.addRow("Peso máximo:", self.target)
        self.t_row = self.target
        # opciones propias de cada formato
        self.progressive = QCheckBox("JPG progresivo (se ve antes al cargar en internet)")
        self.subsampling = QComboBox()
        for k, t in (("auto", "Automático"), ("4:4:4", "4:4:4 (color completo)"), ("4:2:0", "4:2:0 (más pequeño)")):
            self.subsampling.addItem(t, k)
        form.addRow(self.progressive)
        form.addRow("Color JPG:", self.subsampling)
        self.png_level = QSpinBox()
        self.png_level.setRange(0, 9)
        self.png_level.setValue(6)
        self.png_level.setToolTip("0 = más rápido y más grande, 9 = más pequeño. Siempre sin pérdida.")
        form.addRow("Compresión PNG:", self.png_level)
        self.png_colors = QComboBox()
        for n in (0, 256, 128, 64, 32, 16, 8):
            self.png_colors.addItem("Todos (sin pérdida)" if not n else f"{n} colores (con pérdida)", n)
        form.addRow("Colores PNG:", self.png_colors)
        self.tiff = QComboBox()
        for t, v in ops.TIFF_COMPRESSION.items():
            self.tiff.addItem(t, v)
        form.addRow("Compresión TIFF:", self.tiff)
        self.estimate = QLabel("")
        self.estimate.setObjectName("muted")
        self.estimate.setWordWrap(True)
        form.addRow("Resultado:", self.estimate)
        # Antes: «Conservar metadatos EXIF». Ahora la misma casilla que en todas las exportaciones.
        self.sanitize = SanitizeCheck()
        form.addRow(self.sanitize)
        self.note = QLabel("")
        self.note.setStyleSheet("color:#999")
        self.note.setWordWrap(True)
        form.addRow(self.note)
        self._apply_preset()
        self.preset.currentIndexChanged.connect(self._apply_preset)
        for sig in (self.quality.valueChanged, self.resize_mode.currentIndexChanged, self.pct.valueChanged,
                    self.long_side.valueChanged, self.box_w.valueChanged, self.box_h.valueChanged,
                    self.mp.valueChanged, self.target.valueChanged):
            sig.connect(self._custom)
        for sig in (self.fmt.currentIndexChanged, self.progressive.toggled, self.subsampling.currentIndexChanged,
                    self.png_level.valueChanged, self.png_colors.currentIndexChanged, self.tiff.currentIndexChanged,
                    self.quality.valueChanged, self.resize_mode.currentIndexChanged, self.pct.valueChanged,
                    self.long_side.valueChanged, self.box_w.valueChanged, self.box_h.valueChanged,
                    self.mp.valueChanged, self.target.valueChanged):
            sig.connect(self._changed)
        self.list.model().rowsInserted.connect(self._changed)
        from PySide6.QtCore import QTimer
        self._est_timer = QTimer(self)
        self._est_timer.setSingleShot(True)
        self._est_timer.setInterval(350)
        self._est_timer.timeout.connect(self._estimate)
        self._est_gen = 0
        self._changed()
        lay.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Convertir")
        bb.accepted.connect(self.go)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    # ------------------------------------------------------------------ opciones
    def _apply_preset(self):
        name = self.preset.currentText()
        if name not in ops.PHOTO_PRESETS:
            return
        q, side = ops.PHOTO_PRESETS[name]
        self._setting = True
        try:
            self.quality.setValue(q)
            if side:
                self.resize_mode.setCurrentIndex(self.resize_mode.findData("long"))
                self.long_side.setValue(side)
            else:
                self.resize_mode.setCurrentIndex(self.resize_mode.findData("original"))
        finally:
            self._setting = False

    def _custom(self, *_):
        if not getattr(self, "_setting", False) and self.preset.currentText() != "Personalizado":
            self.preset.blockSignals(True)
            self.preset.setCurrentIndex(self.preset.count() - 1)
            self.preset.blockSignals(False)

    def options(self) -> ops.PhotoOptions:
        return ops.PhotoOptions(
            quality=self.quality.value(), resize=self.resize_mode.currentData(), percent=self.pct.value(),
            long_side=self.long_side.value(), box=(self.box_w.value(), self.box_h.value()),
            megapixels=float(self.mp.value()), target_kb=self.target.value(), png_level=self.png_level.value(),
            png_colors=int(self.png_colors.currentData() or 0), tiff_compression=self.tiff.currentData(),
            progressive=self.progressive.isChecked(), subsampling=self.subsampling.currentData())

    def _changed(self, *_):
        ext = ops.PHOTO_FORMATS[self.fmt.currentText()]
        lossy = ext in ops.PHOTO_LOSSY or (ext in (".tif", ".tiff") and self.tiff.currentData() == "jpeg")
        f = self.form
        for wdg, on in ((self.q_row, lossy), (self.t_row, ext in ops.PHOTO_LOSSY),
                        (self.progressive, ext in (".jpg", ".jpeg")), (self.subsampling, ext in (".jpg", ".jpeg")),
                        (self.png_level, ext == ".png"), (self.png_colors, ext == ".png"),
                        (self.tiff, ext in (".tif", ".tiff"))):
            f.setRowVisible(wdg, on)
        notes = {".jpg": "JPG vuelve a comprimir la imagen. Para no perder nada, use PNG o TIFF.",
                 ".webp": "Calidad 100 = sin pérdida.", ".jxl": "Calidad 100 = sin pérdida.",
                 ".avif": "AVIF: muy pequeño con buena calidad; algunos programas antiguos no lo abren.",
                 ".heic": "HEIC: el formato de las fotos de iPhone. En Windows puede necesitar una extensión.",
                 ".png": "PNG nunca pierde calidad salvo si se reducen los colores.",
                 ".bmp": "BMP no comprime: archivos muy grandes."}
        self.note.setText(notes.get(ext, ""))
        if hasattr(self, "_est_timer"):
            self._est_timer.start()

    def _estimate(self):
        """Tamaño y peso que tendrá la primera foto de la lista con estas opciones (en segundo plano)."""
        if self.list.count() == 0:
            self.estimate.setText("Añada fotos para ver el tamaño y el peso que tendrán.")
            return
        job = getattr(self, "_est_job", None)
        if job is not None and job.isRunning():
            # ya hay un cálculo en marcha: no se lanza otro en paralelo; al terminar se repite con lo último
            # (auditoría 0.11.1, R-06: se acumulaban trabajos al mover el control de calidad)
            self._est_again = True
            self._est_gen += 1
            return
        self._est_again = False
        src = self.list.item(0).text()
        ext = ops.PHOTO_FORMATS[self.fmt.currentText()]
        o = self.options()
        self._est_gen += 1
        gen = self._est_gen
        self.estimate.setText("Calculando…")

        def work(progress=None, cancelled=None):
            import os
            import shutil
            import tempfile
            d = tempfile.mkdtemp(prefix="vp_estimar_")
            try:
                img = ops.open_image(src)
                w0, h0 = img.size
                out = Path(d) / ("prueba" + ext)
                res = ops.convert_photo(src, out, o.quality, True, o)
                from PIL import Image
                try:
                    w, h = Image.open(out).size
                except Exception:  # noqa: BLE001 - formato que Pillow escribe pero no lee aquí
                    w, h = ops.photo_target_size(w0, h0, o)
                return (w0, h0, os.path.getsize(src), w, h, out.stat().st_size, res.notes)
            finally:
                shutil.rmtree(d, ignore_errors=True)

        def again():
            # al terminar del todo el hilo (no antes: seguiría «en marcha» y no se repetiría)
            if getattr(self, "_est_again", False):
                self._est_again = False
                self._estimate()

        def done(r):
            if gen != self._est_gen:
                return
            w0, h0, b0, w, h, b, notes = r

            def kb(n):
                return f"{n / 1024:.0f} KB" if n < 1024 * 1024 else f"{n / 1024 / 1024:.1f} MB"
            pct = 100 * b / max(1, b0)
            self.estimate.setText(f"{Path(src).name}: {w0}×{h0}, {kb(b0)} → {w}×{h}, {kb(b)} ({pct:.0f} %)"
                                  + (f". {notes.splitlines()[-1]}" if notes and "objetivo" in notes else ""))

        def fail(msg):
            if gen == self._est_gen:
                self.estimate.setText("No se pudo calcular: " + str(msg).splitlines()[0])
        self._est_job = jobs.start(work, on_done=done, on_fail=fail)
        self._est_job.finished.connect(again)

    def add_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Fotografías", "",
                                                "Imágenes (" + " ".join("*" + e for e in sorted(media.IMAGE_EXTS))
                                                + ");;Todos (*)")
        for f in files:
            self.list.addItem(f)

    def add_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Carpeta de fotografías")
        if d:
            for f in sorted(Path(d).iterdir()):
                if f.suffix.lower() in media.IMAGE_EXTS:
                    self.list.addItem(str(f))

    def go(self):
        files = [self.list.item(i).text() for i in range(self.list.count())]
        if not files:
            return
        ext = ops.PHOTO_FORMATS[self.fmt.currentText()]
        q, keep = self.quality.value(), not self.sanitize.isChecked()
        opts = self.options()
        out_dir = ask_dir(self, self.case.sub("fotos"), "¿Dónde guardar las fotos convertidas?")
        if out_dir is None:
            return
        self.accept()
        parent, case = self.parent(), self.case

        def work(progress=None, cancelled=None):
            import contextvars
            import os
            from concurrent.futures import ThreadPoolExecutor
            from ..hashing import sha256
            # varias a la vez (0.15.2): el nombre se decide antes, para que dos fotos con el mismo nombre no coincidan
            taken: set[Path] = set()
            targets = []
            for f in files:
                n, out = 1, out_dir / (Path(f).stem + ext)
                while out in taken or out.exists():
                    n += 1
                    out = out_dir / f"{Path(f).stem}_{n}{ext}"
                taken.add(out)
                targets.append(out)
            done, errors = [], []

            def one(f, out):
                if cancelled and cancelled():
                    return None
                res = ops.convert_photo(f, out, q, keep, opts)
                if not keep and not res.sanitized:
                    ops.sanitize_result(res)
                return f, sha256(f), res, ops.outputs_with_hash(res.outputs)
            with ThreadPoolExecutor(max(1, min(4, (os.cpu_count() or 2) - 1))) as ex:
                jobs_ = [ex.submit(contextvars.copy_context().run, one, f, out) for f, out in zip(files, targets)]
                for i, (f, j) in enumerate(zip(files, jobs_)):
                    try:
                        r = j.result()
                        if r is not None:
                            done.append(r)
                    except Exception as e:  # noqa: BLE001
                        errors.append(f"{Path(f).name}: {ops.short_error(e)}")
                    if progress:
                        progress((i + 1) / len(files))
            return done, errors

        def on_done(r):
            done, errors = r
            for f, h, res, outs in done:
                case.log("Conversión de fotografía", entrada=f, entrada_sha256=h,
                         salidas=outs, comando=res.command,
                         detalles=sanitize_details(res, {"formato": ext, "calidad": q, "exif": keep,
                                                                **opts.describe()}))
            from ..ui.feedback import toast
            msg = f"{len(done)} foto(s) en {out_dir.name}"
            if len(done) + len(errors) < len(files):
                msg += f"\nCancelado: quedaron {len(files) - len(done) - len(errors)} sin convertir."
            for note in sorted({n for _f, _h, res, _o in done for n in (res.notes or "").splitlines() if n})[:3]:
                msg += "\n" + note
            if errors:
                msg += "\nErrores: " + "; ".join(errors[:5])
            toast(parent, "Fotos convertidas", msg, level="warn" if errors else "ok", folder=str(out_dir),
                  timeout_ms=0 if errors else 9000)

        run_with_progress(parent, "Convertir fotografías", work, on_done=on_done)


class LogDialog(QDialog):
    """Registro de custodia: arriba, una línea por operación (qué se hizo, con qué archivo y qué salió); abajo, todo
    lo que se guardó de la elegida (0.15.0)."""

    def __init__(self, case, parent=None):
        super().__init__(parent)
        self.case = case
        self.setWindowTitle(f"Registro de custodia · {case.root}")
        self.resize(1000, 640)
        lay = QVBoxLayout(self)
        self.warn = QLabel()
        self.warn.setWordWrap(True)
        self.warn.setStyleSheet("padding:8px;border-radius:6px;background:#d64545;color:white")
        self.warn.hide()
        lay.addWidget(self.warn)
        split = QSplitter(Qt.Vertical)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Nº", "Fecha", "Operación", "Archivo", "Resultado"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setTextElideMode(Qt.ElideMiddle)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.currentCellChanged.connect(lambda r, *_: self._show(r))
        split.addWidget(self.table)
        self.detail = QTextBrowser()
        self.detail.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        split.addWidget(self.detail)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        lay.addWidget(split, 1)
        row = QHBoxLayout()
        b_csv = QPushButton("Exportar CSV…")
        b_csv.setToolTip("Todos los datos de todas las operaciones, para abrirlos en una hoja de cálculo")
        b_csv.clicked.connect(self.export_csv)
        b_pdf = QPushButton("Exportar PDF…")
        b_pdf.setToolTip("Informe con un resumen de una línea por operación y un anexo con el detalle técnico")
        b_pdf.clicked.connect(self.export_pdf)
        b_close = QPushButton("Cerrar")
        b_close.clicked.connect(self.close)
        row.addWidget(b_csv)
        row.addWidget(b_pdf)
        row.addStretch(1)
        row.addWidget(b_close)
        lay.addLayout(row)
        self.load()

    def load(self):
        self.entries = self.case.entries()
        rows = log_view.summary(self.entries)
        note = self.case.integrity_note()
        self.warn.setText("⚠ " + note + ". Las líneas afectadas se muestran en rojo y se incluyen tal cual en "
                          "los informes." if note else "")
        self.warn.setVisible(bool(note))
        self.table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, key in enumerate(("n", "fecha", "accion", "archivo", "resultado")):
                it = QTableWidgetItem(str(row[key]))
                it.setToolTip(str(row[key]))
                if row["danada"] or row["resultado"].startswith("⚠"):
                    it.setBackground(QColor(214, 69, 69, 90))
                self.table.setItem(r, c, it)
        self.table.resizeColumnsToContents()
        for c, most in ((2, 300), (3, 260)):  # un nombre largo no puede echar fuera el resultado
            self.table.setColumnWidth(c, min(self.table.columnWidth(c), most))
        if rows:  # lo último que se ha hecho
            self.table.setCurrentCell(len(rows) - 1, 0)
            self.table.scrollToBottom()

    def _show(self, r: int):
        if 0 <= r < len(self.entries):
            e = self.entries[r]
            self.detail.setHtml(f"<h3>{r + 1}. {report._esc(e.get('accion'))}</h3>" + "".join(
                f"<p style='margin:3px 0'><b>{report._esc(k)}:</b> {report._cell(v)}</p>"
                for k, v in log_view.annex(e)))

    def export_csv(self):
        from .save import save_dialog
        dest = save_dialog(self, "Exportar", str(self.case.sub("informes") / "registro_custodia.csv"), "CSV (*.csv)")
        if dest:
            self.case.export_csv(dest)

    def export_pdf(self):
        from .save import save_dialog
        dest = save_dialog(self, "Exportar", str(self.case.sub("informes") / "registro_custodia.pdf"), "PDF (*.pdf)")
        if not dest:
            return
        entries = self.case.entries()
        report.write_pdf(log_view.pdf_body(entries, self.case.root, self.case.integrity_note()), dest,
                         "Registro de cadena de custodia")


class ModeBar(QWidget):
    """Aviso del modo de trabajo junto al perfil de codificación, con el botón para usar el otro modo
    solo en esta función. En modo pericial se elige un perfil por procesador (reproducible)."""

    def __init__(self, preset: QComboBox, parent=None):
        super().__init__(parent)
        self.preset = preset
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.lbl = QLabel()
        self.lbl.setWordWrap(True)
        self.lbl.setObjectName("muted")
        self.btn = QPushButton()
        self.btn.clicked.connect(self.toggle)
        lay.addWidget(self.lbl, 1)
        lay.addWidget(self.btn)
        self.mode = ops.MODE
        if self.mode == "pericial":
            self._pick_software()
        self.preset.currentTextChanged.connect(self._preset_changed)
        self._refresh()

    def _pick_software(self):
        names = [self.preset.itemText(i) for i in range(self.preset.count())]
        sw = ops.software_preset(names)
        if sw:
            self.preset.setCurrentText(sw)

    def _preset_changed(self, name: str):
        if ops.ENCODE_PRESETS.get(name, {}).get("hw") and self.mode == "pericial":
            self.mode = "rapido"  # un perfil por tarjeta gráfica es, por definición, modo rápido
        self._refresh()

    def toggle(self):
        self.mode = "pericial" if self.mode == "rapido" else "rapido"
        if self.mode == "pericial":
            self._pick_software()
        else:
            for i in range(self.preset.count()):
                if ops.ENCODE_PRESETS.get(self.preset.itemText(i), {}).get("hw"):
                    self.preset.setCurrentIndex(i)
                    break
        self._refresh()

    def _refresh(self):
        hw = bool(ops.ENCODE_PRESETS.get(self.preset.currentText(), {}).get("hw"))
        if self.mode == "rapido":
            self.lbl.setText("⚡ Modo rápido: decodifica la tarjeta gráfica" + (" y también codifica (mucho más "
                             "rápido)." if hw else ".") + " Para una copia destinada a prueba pericial, use el modo "
                             "pericial: el resultado es reproducible en cualquier equipo.")
            self.btn.setText("Usar modo pericial aquí")
        else:
            self.lbl.setText("⚖ Modo pericial: decodifica y codifica el procesador (más lento, resultado "
                             "reproducible en cualquier equipo).")
            self.btn.setText("Usar modo rápido aquí")
