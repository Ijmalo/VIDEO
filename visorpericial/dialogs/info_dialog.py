"""Ficha técnica del archivo: características, análisis de fotogramas, EXIF y huellas."""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QTableWidget,
                               QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from .. import media, report

LEVEL_COLORS = {"ok": "#1f9d55", "aviso": "#d98e04", "alerta": "#d64545"}


def _table(headers: list[str]) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().setVisible(False)
    t.setEditTriggers(QTableWidget.NoEditTriggers)
    t.setSelectionBehavior(QTableWidget.SelectRows)
    t.setAlternatingRowColors(True)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    t.horizontalHeader().setStretchLastSection(True)
    return t


def _fill(t: QTableWidget, rows: list[tuple], help_col: int | None = None):
    """Rellena la tabla. Si `help_col` indica la columna del nombre del campo, cada fila lleva su
    explicación como ayuda emergente y un «ⓘ» junto al nombre."""
    from ..glossary import field_tip
    t.setRowCount(0)
    t.setRowCount(len(rows))
    for r, row in enumerate(rows):
        tip = field_tip(str(row[help_col])) if help_col is not None and len(row) > help_col else ""
        for c, v in enumerate(row):
            text = "" if v is None else str(v)
            if tip and c == help_col:
                text += "  ⓘ"
            it = QTableWidgetItem(text)
            if tip:
                it.setToolTip(tip)
            t.setItem(r, c, it)


class InfoDialog(QDialog):
    def __init__(self, state, case, parent=None):
        super().__init__(parent)
        self.state = state
        self.case = case
        self.setWindowTitle("Ficha técnica")
        self.resize(980, 720)
        lay = QVBoxLayout(self)

        self.header = QLabel()
        self.header.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.header.setWordWrap(True)
        lay.addWidget(self.header)

        self.verdict = QLabel()
        self.verdict.setWordWrap(True)
        self.verdict.setMinimumHeight(44)
        f = self.verdict.font()
        f.setPointSize(f.pointSize() + 2)
        f.setBold(True)
        self.verdict.setFont(f)
        lay.addWidget(self.verdict)
        self.progress = QProgressBar()
        self.progress.setFormat("Analizando fotogramas… %p %")
        lay.addWidget(self.progress)

        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, 1)

        # Resumen
        self.t_summary = _table(["Sección", "Campo", "Valor"])
        self.tabs.addTab(self.t_summary, "Características")
        # Análisis
        w = QWidget()
        wl = QVBoxLayout(w)
        self.t_analysis = _table(["Medida", "Valor"])
        wl.addWidget(self.t_analysis, 2)
        wl.addWidget(QLabel("Tabla de fotogramas (orden de presentación):"))
        self.t_frames = _table(["Nº", "Tiempo (s)", "Intervalo (s)", "Tipo", "Clave", "Idéntico al anterior",
                                "Sin cambios (≈)", "Suma de control"])
        wl.addWidget(self.t_frames, 3)
        self.tabs.addTab(w, "Fotogramas (CFR/VFR, duplicados)")
        # Metadatos
        w2 = QWidget()
        wl2 = QVBoxLayout(w2)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filtrar etiquetas (p. ej. GPS, Date, Make)…")
        self.filter.textChanged.connect(self._filter_meta)
        wl2.addWidget(self.filter)
        self.t_meta = _table(["Grupo", "Etiqueta", "Valor"])
        wl2.addWidget(self.t_meta)
        self.tabs.addTab(w2, "EXIF / metadatos")
        # JSON
        self.raw = QPlainTextEdit()
        self.raw.setReadOnly(True)
        self.raw.setFont(QFont("Menlo, Consolas, monospace"))
        self.tabs.addTab(self.raw, "Datos completos (ffprobe)")

        btns = QHBoxLayout()
        b_pdf = QPushButton("Exportar ficha a PDF…")
        b_pdf.clicked.connect(self.export_pdf)
        b_csv = QPushButton("Exportar ficha a CSV…")
        b_csv.clicked.connect(self.export_csv)
        b_fr = QPushButton("Exportar tabla de fotogramas (CSV)…")
        b_fr.clicked.connect(self.export_frames_csv)
        b_copy = QPushButton("Copiar SHA-256")
        b_copy.clicked.connect(lambda: QApplication.clipboard().setText(self.state.sha256 or ""))
        b_close = QPushButton("Cerrar")
        b_close.clicked.connect(self.close)
        for b in (b_pdf, b_csv, b_fr, b_copy):
            btns.addWidget(b)
        btns.addStretch(1)
        btns.addWidget(b_close)
        lay.addLayout(btns)

        state.changed.connect(self.refresh)
        state.analysisProgress.connect(lambda v: self.progress.setValue(int(v * 100)))
        self.refresh()

    # ------------------------------------------------------------------ datos
    def key_rows(self) -> list[tuple]:
        """Lo más importante, siempre primero y en este orden."""
        import datetime as _dt
        import os
        s = self.state
        sec = "Datos principales"
        rows = [(sec, "Nombre del archivo", Path(s.path).name), (sec, "Ruta", str(Path(s.path).parent))]
        info = s.info or {}
        fmt = info.get("format", {})
        size = media.fnum(fmt.get("size")) or Path(s.path).stat().st_size
        rows.append((sec, "Tamaño", f"{media.human_size(size)} ({int(size):,} bytes)".replace(",", ".")))
        vs = media.main_video_stream(info) or {}
        codecs = []
        if vs:
            codecs.append(f"Vídeo {(vs.get('codec_name') or '').upper()}"
                          + (f" ({vs.get('profile')})" if vs.get("profile") else ""))
        for st in info.get("streams", []):
            if st.get("codec_type") == "audio":
                codecs.append(f"Audio {(st.get('codec_name') or '').upper()}")
                break
        rows.append((sec, "Codificación", " · ".join(codecs) or "—"))
        rows.append((sec, "Contenedor", media.real_container(fmt) if fmt else Path(s.path).suffix.upper()))
        a = s.analysis
        st = a.stats() if a else {}
        if not s.is_image:
            if st:
                rows.append((sec, "Fotogramas totales", str(st.get("frames"))))
                near, exact = st.get("near_duplicates") or 0, st.get("exact_duplicates") or 0
                rows.append((sec, "Fotogramas duplicados",
                             f"{near} ({st.get('near_duplicates_pct', 0):.2f} %), de ellos {exact} idénticos bit a bit"))
                if st.get("cfr") is None:
                    kind = "—"
                elif st.get("cfr"):
                    kind = f"Constante (CFR) · {st.get('fps_from_median') or 0:.3f} fps"
                else:
                    kind = f"VARIABLE (VFR) · {st.get('min_fps') or 0:.2f}–{st.get('max_fps') or 0:.2f} fps"
                rows.append((sec, "Frecuencia de fotogramas", kind))
            else:
                n = len(s.index) if s.index is not None else 0
                rows.append((sec, "Fotogramas totales", f"{n} (provisional, análisis en curso)" if n else "analizando…"))
                rows.append((sec, "Fotogramas duplicados", "analizando…"))
                rows.append((sec, "Frecuencia de fotogramas", "analizando…"))
        # fechas
        tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
        for st_ in info.get("streams", []):
            for k, v in (st_.get("tags") or {}).items():
                tags.setdefault(k.lower(), v)
        ex = s.exif or {}
        exif_date = next((v for k, v in ex.items() if k.split(":")[-1] in ("DateTimeOriginal", "CreateDate",
                                                                          "CreationDate", "MediaCreateDate")
                          and v and not str(v).startswith("0000")), None)
        created = tags.get("creation_time") or tags.get("com.apple.quicktime.creationdate") or exif_date
        rows.append((sec, "Fecha de creación (metadatos)", str(created) if created else "No consta en el archivo"))
        try:
            stt = os.stat(s.path)
            birth = getattr(stt, "st_birthtime", None) or (stt.st_ctime if os.name == "nt" else None)
            fmt_d = lambda t: _dt.datetime.fromtimestamp(t).astimezone().strftime("%d/%m/%Y %H:%M:%S %z")  # noqa: E731
            if birth:
                rows.append((sec, "Fecha de creación (sistema de archivos)", fmt_d(birth)))
            rows.append((sec, "Fecha de modificación", fmt_d(stt.st_mtime)))
        except OSError:
            pass
        if vs:
            rows.append((sec, "Resolución", f"{vs.get('width')} × {vs.get('height')} px"))
        if not s.is_image and fmt.get("duration"):
            rows.append((sec, "Duración", media.human_time(media.fnum(fmt.get("duration")))))
        rows.append((sec, "SHA-256", s.hashes["sha256"] if s.hashes else "calculando…"))
        return rows

    def summary_rows(self) -> list[tuple]:
        s = self.state
        rows = self.key_rows()
        if s.hashes:
            rows.append(("Huella", "MD5", s.hashes["md5"]))
        if s.info:
            rows += [r for r in media.summary(s.info)
                     if not (r[0] == "Archivo" and r[1] in ("Formato", "Tamaño", "Duración"))]
        return rows

    def analysis_rows(self) -> list[tuple]:
        a = self.state.analysis
        if not a:
            return []
        st = a.stats()
        f3 = lambda v: "—" if v is None else f"{v:.3f}"  # noqa: E731
        f6 = lambda v: "—" if v is None else f"{v:.6f}"  # noqa: E731
        rows = [
            ("Fotogramas decodificados", st.get("frames")),
            ("Frecuencia declarada (cabecera)", f3(st.get("nominal_fps")) + " fps"),
            ("Frecuencia media del contenedor", f3(st.get("avg_fps_container")) + " fps"),
            ("Frecuencia real (por intervalos)", f3(st.get("fps_from_median")) + " fps"),
            ("Frecuencia media real (fotogramas / duración)", f3(st.get("real_fps")) + " fps"),
            ("Tipo de frecuencia", "Constante (CFR)" if st.get("cfr") else "VARIABLE (VFR)"),
            ("Intervalo mediano entre fotogramas", f6(st.get("median_interval")) + " s"),
            ("Intervalo mínimo / máximo", f"{f6(st.get('min_interval'))} / {f6(st.get('max_interval'))} s"),
            ("Intervalos irregulares (±10 %)", f"{st.get('irregular_intervals')} ({st.get('irregular_pct', 0):.2f} %)"),
            ("Saltos de tiempo (> 1,5 × intervalo)", st.get("gaps")),
            ("Fotogramas idénticos al anterior (bit a bit)", st.get("exact_duplicates")),
            ("Fotogramas sin cambios apreciables (incluye idénticos)",
             f"{st.get('near_duplicates')} ({st.get('near_duplicates_pct', 0):.2f} %)"),
            ("Fotogramas distintos", st.get("unique_frames")),
            ("Fotogramas distintos por segundo", f3(st.get("effective_fps"))),
            ("Tipos de fotograma", ", ".join(f"{k}: {v}" for k, v in (st.get("frame_types") or {}).items())),
            ("Fotogramas clave", st.get("keyframes")),
            ("Distancia media / máxima entre claves (GOP)",
             f"{f3(st.get('gop_avg'))} / {st.get('gop_max', '—')} fotogramas"),
        ]
        if st.get("gap_frames"):
            rows.append(("Fotogramas tras un salto", ", ".join(str(i + 1) for i in st["gap_frames"][:50])))
        return rows

    def frame_rows(self) -> list[tuple]:
        a = self.state.analysis
        if not a:
            return []
        rows = []
        for i, t in enumerate(a.times):
            d = a.times[i] - a.times[i - 1] if i else None
            rows.append((i, f"{t:.6f}", "" if d is None else f"{d:.6f}", a.types[i], "sí" if i in a.keyframes else "",
                         "sí" if a.exact_dup[i] else "", "sí" if a.near_dup[i] else "", a.checksums[i]))
        return rows

    def meta_rows(self) -> list[tuple]:
        s = self.state
        rows = []
        if s.exif:
            for k, v in s.exif.items():
                if k == "SourceFile":
                    continue
                g, _, tag = k.partition(":")
                if not tag:
                    g, tag = "", g
                rows.append((g, tag, v if not isinstance(v, (dict, list)) else json.dumps(v, ensure_ascii=False)))
        elif s.exif_basic:
            rows = [("Pillow", k, v) for k, v in s.exif_basic.items()]
        elif s.info:
            for k, v in (s.info.get("format", {}).get("tags") or {}).items():
                rows.append(("Contenedor", k, v))
            for st in s.info.get("streams", []):
                for k, v in (st.get("tags") or {}).items():
                    rows.append((f"Pista {st.get('index')}", k, v))
        return rows

    # ------------------------------------------------------------------ vista
    def refresh(self):
        s = self.state
        if not s.path:
            return
        self.header.setText(f"<b>{Path(s.path).name}</b><br><span style='color:#888'>SHA-256: "
                            f"{s.sha256 or 'calculando…'}</span>")
        if s.is_image:
            self.verdict.setText("Imagen fija: consulte la pestaña EXIF / metadatos.")
            self.verdict.setStyleSheet("padding:8px;border-radius:6px;background:#3b4252;color:white")
            self.progress.hide()
        elif s.analysis:
            level, text = s.analysis.verdict()
            self.verdict.setText(text)
            self.verdict.setStyleSheet(f"padding:8px;border-radius:6px;background:{LEVEL_COLORS[level]};color:white")
            self.progress.hide()
        elif s.analysis_error:
            self.verdict.setText("No se pudo analizar: " + s.analysis_error)
            self.verdict.setStyleSheet("padding:8px;border-radius:6px;background:#d64545;color:white")
            self.progress.hide()
        else:
            self.verdict.setText("Analizando la cadencia de fotogramas (frecuencia real, duplicados, saltos)…")
            self.verdict.setStyleSheet("padding:8px;border-radius:6px;background:#3b4252;color:white")
            self.progress.show()
        _fill(self.t_summary, self.summary_rows(), 1)
        _fill(self.t_analysis, self.analysis_rows(), 0)
        fr = self.frame_rows()
        _fill(self.t_frames, fr[:20000])
        for r, row in enumerate(fr[:20000]):
            if row[6]:
                for c in range(self.t_frames.columnCount()):
                    self.t_frames.item(r, c).setBackground(QColor(214, 69, 69, 70))
        self._meta = self.meta_rows()
        self._filter_meta(self.filter.text())
        self.raw.setPlainText(json.dumps(s.info or {}, indent=2, ensure_ascii=False))

    def _filter_meta(self, text: str):
        text = text.lower().strip()
        rows = [r for r in getattr(self, "_meta", []) if not text or text in " ".join(map(str, r)).lower()]
        _fill(self.t_meta, rows)

    # ------------------------------------------------------------------ exportación
    def _dest(self, suffix: str, filt: str) -> str | None:
        base = self.case.sub("informes") / f"{Path(self.state.path).stem}_{suffix}"
        dest, _ = QFileDialog.getSaveFileName(self, "Guardar", str(base), filt)
        return dest or None

    def export_pdf(self):
        dest = self._dest("ficha_tecnica.pdf", "PDF (*.pdf)")
        if not dest:
            return
        s = self.state
        body = []
        if s.analysis:
            level, text = s.analysis.verdict()
            body.append(f"<table width='100%' cellpadding='8'><tr><td bgcolor='{LEVEL_COLORS[level]}' "
                        f"style='color:white;font-size:11pt'><b>{report._esc(text)}</b></td></tr></table>")
        body.append("<h2>Características del archivo</h2>")
        # Una tabla de dos columnas por sección, más fácil de leer que repetir la sección en cada fila.
        sections: dict[str, list] = {}
        for sec, field, value in self.summary_rows():
            sections.setdefault(sec, []).append((field, value))
        for sec, rows in sections.items():
            body.append(f"<h3 style='font-size:11pt;margin-top:10px;margin-bottom:4px'>{report._esc(sec)}</h3>")
            body.append(report.html_table(rows, ["Campo", "Valor"]))
        if s.analysis:
            body.append("<h2>Análisis de fotogramas</h2>")
            body.append(report.html_table(self.analysis_rows(), ["Medida", "Valor"]))
        meta = self.meta_rows()
        if meta:
            body.append("<h2>Metadatos (EXIF/XMP/QuickTime)</h2>")
            body.append(report.html_table(meta, ["Grupo", "Etiqueta", "Valor"]))
        report.write_pdf("\n".join(body), dest, f"Ficha técnica: {Path(s.path).name}")
        self._logged("Ficha técnica exportada (PDF)", dest)

    def export_csv(self):
        dest = self._dest("ficha_tecnica.csv", "CSV (*.csv)")
        if not dest:
            return
        rows = [(a, b, c) for a, b, c in self.summary_rows()]
        rows += [("Análisis de fotogramas", a, b) for a, b in self.analysis_rows()]
        rows += [(f"Metadatos {g}", t, v) for g, t, v in self.meta_rows()]
        report.write_csv(rows, ["Sección", "Campo", "Valor"], dest)
        self._logged("Ficha técnica exportada (CSV)", dest)

    def export_frames_csv(self):
        if not self.state.analysis:
            QMessageBox.information(self, "Fotogramas", "El análisis de fotogramas todavía no ha terminado.")
            return
        dest = self._dest("fotogramas.csv", "CSV (*.csv)")
        if not dest:
            return
        report.write_csv(self.frame_rows(), ["n", "tiempo_s", "intervalo_s", "tipo", "clave", "identico_anterior",
                                             "sin_cambios", "checksum_adler32"], dest)
        self._logged("Tabla de fotogramas exportada (CSV)", dest)

    def _logged(self, action: str, dest: str):
        from ..operations import outputs_with_hash
        self.case.log(action, entrada=self.state.path, entrada_sha256=self.state.sha256,
                      salidas=outputs_with_hash([dest]))
        QMessageBox.information(self, "Exportado", f"Guardado en:\n{dest}")
