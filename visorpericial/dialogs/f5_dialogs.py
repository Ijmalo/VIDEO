"""F5: hoja de contactos y cronología."""
from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout,
                               QHeaderView, QLabel, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem,
                               QVBoxLayout)

from ..library.markers import chronology, fmt_signed
from ..media import human_time
from ..services import contact_sheet as CS
from .ops_dialogs import SanitizeCheck, finish, run_with_progress
from .save import ask_file


class ContactSheetDialog(QDialog):
    """Origen: vídeo actual, tramo marcado o los archivos de la lista (visibles con el filtro)."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Hoja de contactos")
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.src = QComboBox()
        st = win.state
        if st.path and not st.is_image and len(st.index):
            self.src.addItem("Vídeo actual completo", "video")
            if win._range():
                self.src.addItem("Tramo marcado del vídeo actual", "tramo")
        if win.files.visible():
            self.src.addItem(f"Archivos de la lista ({len(win.files.visible())} con el filtro actual)", "lista")
        form.addRow("Origen:", self.src)
        self.interval = QComboBox()
        for s in CS.INTERVALS:
            self.interval.addItem(f"cada {s} s", s)
        self.interval.setCurrentIndex(2)
        form.addRow("Muestras:", self.interval)
        self.cols = QSpinBox()
        self.cols.setRange(3, 6)
        self.cols.setValue(4)
        form.addRow("Columnas:", self.cols)
        self.fmt = QComboBox()
        self.fmt.addItems(["PNG", "JPEG", "PDF"])
        form.addRow("Formato:", self.fmt)
        lay.addLayout(form)
        self.est = QLabel()
        self.est.setObjectName("muted")
        self.est.setWordWrap(True)
        lay.addWidget(self.est)
        warn = QLabel("Las muestras cada N segundos pueden omitir sucesos breves. Es una vista de conjunto, no "
                      "sustituye a revisar el vídeo fotograma a fotograma.")
        warn.setWordWrap(True)
        lay.addWidget(warn)
        bb = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.ok = bb.addButton("Crear…", QDialogButtonBox.AcceptRole)
        bb.accepted.connect(self.go)
        bb.rejected.connect(self.reject)
        lay.addWidget(SanitizeCheck())  # «Limpiar metadatos», común a todas las exportaciones
        lay.addWidget(bb)
        self.src.currentIndexChanged.connect(self._estimate)
        self.interval.currentIndexChanged.connect(self._estimate)
        self._estimate()

    def _current_stream(self):
        from .. import media
        return (media.main_video_stream(self.win.state.info or {}) or {}).get("index")

    def samples(self, probe: bool = True, omitted: list | None = None) -> list[CS.Sample] | None:
        """Muestras de la hoja. En modo lista solo entran los archivos visibles con el filtro (no el documento
        activo si el filtro lo oculta); los que no se pueden usar se anotan en `omitted`. Con probe=False no se
        lee ningún archivo (estimación rápida en la interfaz): devuelve None si haría falta leerlos."""
        win, kind, step = self.win, self.src.currentData(), float(self.interval.currentData())
        if kind in ("video", "tramo"):
            idx = win.state.index
            if kind == "tramo":
                a, b = win._range()
                t0, t1 = idx.times[a], idx.times[b]
            else:
                t0, t1 = 0.0, idx.times[-1] if len(idx) else 0.0
            name = Path(win.state.path).name
            vs = self._current_stream()
            from ..services import aspect
            sar = aspect.sar(win.state.info, win.aspect)
            return [CS.Sample(win.state.path, t, name, vs, sar) for t in CS.sample_times(t0, t1, step)]
        return self.list_samples([(e.path, e.name, e.missing, dict(e.meta or {})) for e in win.files.visible()],
                                 step, probe, omitted)

    @staticmethod
    def list_samples(entries, step, probe=True, omitted=None):
        from .. import media
        out = []
        for path, name, missing, meta in entries:
            if missing or not Path(path).is_file():
                if omitted is not None:
                    omitted.append({"archivo": path, "motivo": "no disponible"})
                continue
            if media.is_video(path):
                dur = media.fnum(meta.get("duration")) or 0.0
                vs = None
                if probe:
                    try:
                        info = media.probe(path)
                        vs = (media.main_video_stream(info) or {}).get("index")
                        dur = dur or media.fnum(info.get("format", {}).get("duration")) or 0.0
                    except Exception as e:  # noqa: BLE001
                        if omitted is not None:
                            omitted.append({"archivo": path, "motivo": f"no se pudo leer ({e})"})
                        continue
                elif not dur:
                    return None
                if dur <= 0:
                    if omitted is not None:
                        omitted.append({"archivo": path, "motivo": "duración desconocida"})
                    continue
                for t in CS.sample_times(0.0, max(0.0, dur - 0.05), step):
                    out.append(CS.Sample(path, t, name, vs))
            else:
                out.append(CS.Sample(path, None, name))
        return out

    def _estimate(self):
        if self.src.count() == 0:
            self.est.setText("No hay vídeo ni lista de archivos.")
            self.ok.setEnabled(False)
            return
        smp = self.samples(probe=False)  # nunca lee archivos en la interfaz
        if smp is None:
            self.est.setText("Se calculará el número de muestras al crear la hoja.")
            self.ok.setEnabled(True)
            return
        n = len(smp)
        self.est.setText(f"{n} muestra(s)" + (" (aproximado)." if self.src.currentData() == "lista" else "."))
        self.ok.setEnabled(n > 0)

    def go(self):
        kind = self.src.currentData()
        est = self.samples(probe=False)
        if est is not None and not est:
            return
        if est is not None and len(est) > 1500:
            from PySide6.QtWidgets import QMessageBox
            if QMessageBox.question(self, "Hoja de contactos", f"Saldrán {len(est)} muestras. ¿Continuar?") \
                    != QMessageBox.Yes:
                return
        fmt = self.fmt.currentText()
        ext = {"PNG": ".png", "JPEG": ".jpg", "PDF": ".pdf"}[fmt]
        win = self.win
        stem = Path(win.state.path).stem if kind != "lista" and win.state.path else "lista"
        out = ask_file(self, win.case.sub("hojas") / f"{stem}_hoja_contactos{ext}", "Guardar hoja de contactos")
        if out is None:
            return
        step, cols = float(self.interval.currentData()), self.cols.value()
        note = "Muestras por tiempo: pueden omitir sucesos breves. Tiempos de muestreo (no ordinales verificados)."
        case = win.case
        origin = self.src.currentText()
        if kind == "lista":
            entries = [(e.path, e.name, e.missing, dict(e.meta or {})) for e in win.files.visible()]
            src_ref = None
            fixed = None
        else:
            src_ref, fixed, entries = win.state.source(), self.samples(), None
        info = {}
        # huellas ya conocidas (y la versión del archivo a la que corresponden), leídas aquí, en la interfaz
        from ..hashing import file_sig, sha256_stable
        paths = [e[0] for e in entries] if entries is not None else [win.state.path]
        known = {p: (win.sha_of(p), file_sig(p)) for p in paths if p}

        def read_hashes(srcs, cancelled):
            out = {}
            for p in srcs:
                try:
                    out[p] = sha256_stable(p, cancelled=cancelled)
                except RuntimeError as e:
                    if "cancelada" in str(e):
                        raise
                    out[p] = None
            return out

        def identify(srcs, sha0, sig0, cancelled):
            """Identidad de cada fuente LEÍDA para la hoja. La huella se calcula SIEMPRE del contenido, antes y
            después de muestrear, y solo se da por verificada si coinciden: tamaño y fecha iguales no bastan
            (revisión 0.11.0, R04: una foto sustituida conservando tamaño y fecha recibía la huella guardada de
            la anterior)."""
            try:
                sha1 = read_hashes(srcs, cancelled)
            except RuntimeError:
                # cancelada después de publicar la hoja: queda registrada, pero sin dar ninguna fuente por buena
                return {p: {"sha256": None, "verificada": False, "motivo": "comprobación de la huella cancelada"}
                        for p in srcs}
            ident = {}
            for p in srcs:
                a, b = sha0.get(p), sha1.get(p)
                if not a or not b or a != b or file_sig(p) != sig0.get(p):
                    ident[p] = {"sha256": None, "verificada": False,
                                "motivo": "el archivo cambió mientras se hacía la hoja" if a and b
                                else "no se pudo leer el archivo completo para su huella"}
                    continue
                ident[p] = {"sha256": a, "verificada": True}
                old, ksig = known.get(p, (None, None))
                if old and old != a and ksig == sig0.get(p):
                    ident[p]["motivo"] = ("la huella guardada antes no corresponde al contenido actual (sustituido "
                                          "conservando tamaño y fecha); se registra la del contenido leído")
            return ident

        def job(progress=None, cancelled=None):
            omitted = []
            smp = fixed if fixed is not None else ContactSheetDialog.list_samples(entries, step, True, omitted)
            if not smp:
                raise RuntimeError("No hay muestras para la hoja de contactos.")
            info["n"], info["omitidos"] = len(smp), omitted
            srcs = sorted({x.src for x in smp})
            sig0 = {p: file_sig(p) for p in srcs}  # versión de cada fuente ANTES de leerla
            sha0 = read_hashes(srcs, cancelled)
            title = f"Hoja de contactos · {stem} · muestras cada {step:g} s · {len(smp)} muestras"
            res = CS.build(smp, out, cols, fmt, title=title, note=note, progress=progress, cancelled=cancelled)
            info["ident"] = identify(srcs, sha0, sig0, cancelled)
            return res

        def done(res):
            det = {"muestras": info.get("n"), "intervalo_s": step, "columnas": cols, "formato": fmt,
                   "origen": origin}
            ident = info.get("ident") or {}
            ents = []
            for x in getattr(res, "sources", []):
                i = ident.get(x["archivo"]) or {"sha256": None, "verificada": False, "motivo": "sin identificar"}
                ents.append(dict(x, sha256=i["sha256"], identidad_verificada=i["verificada"],
                                 **({"motivo": i["motivo"]} if i.get("motivo") else {})))
            bad = [e for e in ents if not e["identidad_verificada"]]
            if bad:
                res.notes = ((res.notes + " ") if res.notes else "") + \
                    f"{len(bad)} fuente(s) SIN VERIFICAR (sin huella de la versión leída); ver el registro."
            if kind == "lista":
                # las fuentes reales de la hoja (no el documento activo) y las que se omitieron
                det["entradas"] = ents
                det["omitidos"] = info.get("omitidos") or []
                if det["omitidos"]:
                    res.notes = ((res.notes + " ") if res.notes else "") + \
                        f"{len(det['omitidos'])} archivo(s) omitido(s); ver el registro."
                ref = _ListSource()
            else:
                det["pista"] = (ents[0] if ents else {}).get("pista")
                det["identidad_verificada"] = bool(ents) and not bad
                ref = src_ref
            finish(win, case, ref, "Hoja de contactos", res, det)
        self.accept()
        run_with_progress(win, "Hoja de contactos", job, on_done=done)


class _ListSource:
    """Origen de una hoja hecha con la lista: varias entradas (en los detalles), ninguna principal."""
    path = None
    sha256 = None


class ChronologyDialog(QDialog):
    """Cronología de UN archivo (una cámara): eventos ordenados, instante cero elegido y tiempos relativos."""

    def __init__(self, win, store, path: str):
        super().__init__(win)
        self.win, self.store, self.path = win, store, path
        self.zero: str | None = None
        self.setWindowTitle(f"Cronología — {Path(path).name}")
        self.resize(900, 460)
        lay = QVBoxLayout(self)
        note = QLabel("Una cronología por archivo: sin una sincronización comprobada, los tiempos de cámaras "
                      "distintas no se mezclan. «Fotogramas» solo aparece si el índice es exacto.")
        note.setWordWrap(True)
        note.setObjectName("muted")
        lay.addWidget(note)
        self.table = QTableWidget(0, 9)
        self.table.setHorizontalHeaderLabels(["Cero", "Evento", "Categoría", "Tiempo", "PTS", "Relativo al cero",
                                              "Desde el anterior", "Fotogramas", "Estado"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        b = QPushButton("Fijar como instante cero")
        b.clicked.connect(self._set_zero)
        row.addWidget(b)
        row.addStretch(1)
        e1 = QPushButton("Exportar CSV…")
        e1.clicked.connect(lambda: self.export("csv"))
        row.addWidget(e1)
        e2 = QPushButton("Exportar HTML con miniaturas…")
        e2.clicked.connect(lambda: self.export("html"))
        row.addWidget(e2)
        close = QPushButton("Cerrar")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        lay.addLayout(row)
        self.refresh()

    def rows(self) -> list[dict]:
        return chronology(self.store.for_path(self.path), self.zero)

    def refresh(self):
        rows = self.rows()
        self.table.setRowCount(0)
        for r in rows:
            i = self.table.rowCount()
            self.table.insertRow(i)
            vals = ["●" if r["cero"] else "", r["nombre"], r["categoria"], human_time(r["t"]),
                    "" if r["pts"] is None else f"{r['pts']:.6f}", fmt_signed(r["rel"]), fmt_signed(r["intervalo"]),
                    "" if r["fotogramas_desde_anterior"] is None else str(r["fotogramas_desde_anterior"]), r["estado"]]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                it.setData(Qt.UserRole, r["id"])
                self.table.setItem(i, c, it)

    def _set_zero(self):
        r = self.table.currentRow()
        if r >= 0:
            self.zero = self.table.item(r, 0).data(Qt.UserRole)
            self.refresh()

    def export(self, kind: str):
        rows = self.rows()
        if not rows:
            return
        win = self.win
        stem = Path(self.path).stem
        out = ask_file(self, win.case.sub("cronologias") / f"{stem}_cronologia.{kind}", "Guardar cronología")
        if out is None:
            return
        header = ["evento", "categoria", "tiempo_s", "pts_s", "relativo_al_cero_s", "desde_anterior_s",
                  "fotogramas_desde_anterior", "fotograma", "estado", "comentario"]
        warn = ("Cronología de un solo archivo. Tiempos según el archivo (PTS); no se comparan con otras cámaras sin "
                "sincronización. Las filas provisionales aún no tienen índice exacto o huella.")
        if kind == "csv":
            with open(out, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f, delimiter=";")
                w.writerow([f"# Archivo: {Path(self.path).name}", f"SHA-256: {win.sha_of(self.path) or 'sin calcular'}"])
                w.writerow([f"# {warn}"])
                w.writerow(header)
                for r in rows:
                    w.writerow([r["nombre"], r["categoria"], f"{r['t']:.6f}",
                                "" if r["pts"] is None else f"{r['pts']:.6f}",
                                "" if r["rel"] is None else f"{r['rel']:.6f}",
                                "" if r["intervalo"] is None else f"{r['intervalo']:.6f}",
                                "" if r["fotogramas_desde_anterior"] is None else r["fotogramas_desde_anterior"],
                                "" if r["fotograma"] is None else r["fotograma"], r["estado"], r["comentario"]])
            res_outputs = [str(out)]
        else:
            import base64
            from ..services.contact_sheet import Sample, _thumb
            parts = [f"<html><head><meta charset='utf-8'><title>Cronología {stem}</title>"
                     "<style>body{font-family:sans-serif}td,th{border:1px solid #ccc;padding:4px}"
                     "table{border-collapse:collapse}</style></head><body>",
                     f"<h2>Cronología — {Path(self.path).name}</h2><p>{warn}</p>"
                     f"<p>SHA-256: {win.sha_of(self.path) or 'sin calcular'} · Generada: "
                     f"{datetime.now().astimezone().isoformat(timespec='seconds')}</p><table><tr><th>Imagen</th>"
                     + "".join(f"<th>{h}</th>" for h in header[:-1]) + "</tr>"]
            for r in rows:
                try:
                    im = _thumb(Sample(self.path, r["t"], ""), 240)
                except Exception:
                    im = None
                img = ""
                if im is not None:
                    import io
                    b = io.BytesIO()
                    im.save(b, "JPEG", quality=85)
                    img = f"<img src='data:image/jpeg;base64,{base64.b64encode(b.getvalue()).decode()}'>"
                cells = [r["nombre"], r["categoria"], f"{r['t']:.6f}", "" if r["pts"] is None else f"{r['pts']:.6f}",
                         fmt_signed(r["rel"]), fmt_signed(r["intervalo"]),
                         "" if r["fotogramas_desde_anterior"] is None else str(r["fotogramas_desde_anterior"]),
                         "" if r["fotograma"] is None else str(r["fotograma"]), r["estado"]]
                from html import escape
                parts.append("<tr><td>" + img + "</td>" + "".join(f"<td>{escape(c)}</td>" for c in cells) + "</tr>")
            parts.append("</table><p>Miniaturas de vista previa extraídas por tiempo.</p></body></html>")
            Path(out).write_text("\n".join(parts), encoding="utf-8")
            res_outputs = [str(out)]
        from .. import operations as ops
        from ..state import SourceRef
        finish(win, win.case, SourceRef(self.path, win.sha_of(self.path)), "Cronología",
               ops.Result(res_outputs, ["Visor Pericial", "cronología", kind]),
               {"eventos": len(rows), "cero": next((r["nombre"] for r in rows if r["cero"]), None)})
