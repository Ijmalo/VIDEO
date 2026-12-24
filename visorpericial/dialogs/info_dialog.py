"""Ficha técnica del archivo: características, análisis de fotogramas, EXIF y huellas."""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QTableView, QTableWidget,
                               QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from .. import geo, media, report
from ..ui import theme

def fmt_date(v) -> str:
    """«2024:05:03 17:21:09+02:00» o «2024-05-03T15:21:09.000000Z» → «03/05/2024 17:21:09 (UTC+02:00)»."""
    import re
    m = re.match(r"^(\d{4})[:-](\d{2})[:-](\d{2})[ T](\d{2}:\d{2}:\d{2})(\.\d+)?\s*(Z|[+-]\d{2}:?\d{2})?", str(v).strip())
    if not m:
        return str(v)
    y, mo, d, hms, frac, tz = m.groups()
    out = f"{d}/{mo}/{y} {hms}{frac[:4] if frac and frac.strip('.0') else ''}"
    if tz:
        out += " (UTC)" if tz == "Z" else f" (UTC{tz if ':' in tz else tz[:3] + ':' + tz[3:]})"
    return out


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


class _FramesModel(QAbstractTableModel):
    """Tabla de fotogramas como modelo: Qt solo pide las filas que se ven, así que es instantánea
    aunque el vídeo tenga cientos de miles de fotogramas (antes se cortaba en 20 000)."""
    HEADERS = ["Nº", "Tiempo (s)", "Intervalo (s)", "Tipo", "Clave", "Idéntico al anterior", "Sin cambios (≈)",
               "Suma de control"]

    def __init__(self):
        super().__init__()
        self.rows: list[tuple] = []

    def set_rows(self, rows: list[tuple]):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return self.HEADERS[section]
        return None

    def data(self, index, role=Qt.DisplayRole):
        row = self.rows[index.row()]
        if role == Qt.DisplayRole:
            v = row[index.column()] if index.column() < len(row) else None
            return "" if v is None else str(v)
        if role == Qt.BackgroundRole and len(row) > 6 and row[6]:
            return QColor(214, 69, 69, 70)
        return None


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
    shownChanged = Signal(bool)  # el botón «Ficha técnica» de la barra refleja si está abierta

    def showEvent(self, e):
        super().showEvent(e)
        self.shownChanged.emit(True)

    def hideEvent(self, e):
        super().hideEvent(e)
        self.shownChanged.emit(False)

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
        f.setPixelSize(theme.FONT_L)  # en píxeles (F-04: pointSize() vale -1)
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
        wl.addWidget(QLabel("Intervalo entre fotogramas (clic para ir a ese fotograma en el visor):"))
        from ..ui.interval_plot import IntervalPlot
        self.plot = IntervalPlot()
        self.plot.frameRequested.connect(self._goto_frame)
        wl.addWidget(self.plot, 1)
        wl.addWidget(QLabel("Tabla de fotogramas (orden de presentación) · doble clic para ir a ese fotograma:"))
        self.frames_model = _FramesModel()
        self.t_frames = QTableView()
        self.t_frames.setModel(self.frames_model)
        self.t_frames.verticalHeader().setVisible(False)
        self.t_frames.setSelectionBehavior(QTableView.SelectRows)
        self.t_frames.setAlternatingRowColors(True)
        self.t_frames.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.t_frames.horizontalHeader().setStretchLastSection(True)
        self.t_frames.horizontalHeader().setResizeContentsPrecision(60)  # con 1000 filas, la ventana se paraba 0,2 s
        self.t_frames.verticalHeader().setDefaultSectionSize(22)
        self.t_frames.setEditTriggers(QTableView.NoEditTriggers)
        self.t_frames.doubleClicked.connect(lambda ix: self._goto_frame(ix.row()))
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
        self.b_frames = b_fr
        self.b_map = QPushButton("Ver ubicación en el mapa")
        self.b_map.clicked.connect(self.open_map)
        b_copy = QPushButton("Copiar SHA-256")
        b_copy.clicked.connect(lambda: QApplication.clipboard().setText(self.state.sha256 or ""))
        b_close = QPushButton("Cerrar")
        b_close.clicked.connect(self.close)
        for b in (b_pdf, b_csv, b_fr, self.b_map, b_copy):
            btns.addWidget(b)
        btns.addStretch(1)
        btns.addWidget(b_close)
        lay.addLayout(btns)

        state.changed.connect(self.refresh)
        state.analysisProgress.connect(lambda v: self.progress.setValue(int(v * 100)))
        self.refresh()

    # ------------------------------------------------------------------ datos
    def _ex(self, *names):
        """Valor de una etiqueta EXIF/XMP/IPTC (exiftool) sin importar el grupo, en orden de preferencia.
        Un nombre puede llevar grupo («ExifIFD:DateTimeOriginal») para exigirlo."""
        ex = self.state.exif or {}
        basic = self.state.exif_basic or {}
        for n in names:
            grp, _, tag = n.rpartition(":")
            for k, v in ex.items():
                kg, _, kt = k.rpartition(":")
                if kt == tag and (not grp or kg == grp) and v not in (None, "", "Unknown") \
                        and not str(v).startswith("0000:00:00"):
                    return v
            if tag in basic and basic[tag] not in (None, ""):
                return basic[tag]
        return None

    def _fs_dates(self, sec: str) -> list[tuple]:
        import datetime as _dt
        import os
        rows = []
        try:
            stt = os.stat(self.state.path)
            birth = getattr(stt, "st_birthtime", None) or (stt.st_ctime if os.name == "nt" else None)
            fmt_d = lambda t: _dt.datetime.fromtimestamp(t).astimezone().strftime("%d/%m/%Y %H:%M:%S %z")  # noqa: E731
            if birth:
                rows.append((sec, "Fecha de creación (sistema de archivos)", fmt_d(birth)))
            rows.append((sec, "Fecha de modificación (sistema de archivos)", fmt_d(stt.st_mtime)))
        except OSError:
            pass
        return rows

    def photo_rows(self) -> list[tuple]:
        """Ficha de una fotografía: lo esencial primero, luego cámara, captura, imagen y ubicación."""
        s = self.state
        x = self._ex
        sec = "Datos principales"
        size = Path(s.path).stat().st_size
        rows = [(sec, "Nombre del archivo", Path(s.path).name), (sec, "Ruta", str(Path(s.path).parent)),
                (sec, "Tamaño", f"{media.human_size(size)} ({int(size):,} bytes)".replace(",", ".")),
                (sec, "Tipo de archivo", "Fotografía / imagen fija")]
        ftype = x("File:FileType", "Formato")
        mime = x("File:MIMEType")
        ext = Path(s.path).suffix.lower().lstrip(".")
        fmt = f"{ftype or ext.upper()}" + (f" ({mime})" if mime else "")
        if ftype and ext and str(x("File:FileTypeExtension") or ext).lower() not in (ext, "jpeg" if ext == "jpg" else ext):
            fmt += f" · ¡la extensión .{ext} no coincide con el contenido!"
        rows.append((sec, "Formato", fmt))
        w, h = x("File:ImageWidth", "ImageWidth", "ExifImageWidth"), x("File:ImageHeight", "ImageHeight",
                                                                         "ExifImageHeight")
        if not (w and h):
            vs = media.main_video_stream(s.info or {}) or {}
            w, h = vs.get("width"), vs.get("height")
        if not (w and h) and x("Tamaño"):
            rows.append((sec, "Resolución", x("Tamaño")))
        elif w and h:
            try:
                rows.append((sec, "Resolución", f"{int(w)} × {int(h)} px · {int(w) * int(h) / 1e6:.1f} megapíxeles"))
            except (TypeError, ValueError):
                rows.append((sec, "Resolución", f"{w} × {h} px"))
        cap = x("Composite:SubSecDateTimeOriginal", "DateTimeOriginal")
        off = x("OffsetTimeOriginal")
        rows.append((sec, "Fecha de captura (EXIF)",
                     fmt_date(f"{cap}{str(off) if off and str(off) not in str(cap) else ''}") if cap
                     else "No consta en el archivo"))
        dig = x("CreateDate", "DateTimeDigitized", "XMP-xmp:CreateDate")
        if dig and str(dig)[:19] != str(cap)[:19]:
            rows.append((sec, "Fecha de digitalización", fmt_date(dig)))
        mod = x("IFD0:ModifyDate", "ModifyDate", "XMP-xmp:ModifyDate", "DateTime")
        if mod:
            rows.append((sec, "Fecha de modificación (metadatos)", fmt_date(mod)))
        rows += self._fs_dates(sec)
        g = s.gps
        rows.append((sec, "Ubicación", f"{geo.decimal(g)}  ({geo.dms_text(g)})" if g else "No consta en el archivo"))
        rows.append((sec, "SHA-256", s.hashes["sha256"] if s.hashes else "calculando…"))
        if s.hashes:
            rows.append(("Huella", "MD5", s.hashes["md5"]))

        sec = "Cámara"
        for label, names in (("Marca", ("Make",)), ("Modelo", ("Model",)),
                             ("Número de serie", ("SerialNumber", "InternalSerialNumber", "BodySerialNumber")),
                             ("Objetivo", ("LensModel", "LensID", "Lens", "LensInfo")),
                             ("Fabricante del objetivo", ("LensMake",)), ("Nº de serie del objetivo", ("LensSerialNumber",)),
                             ("Programa / software", ("Software", "CreatorTool", "ProcessingSoftware")),
                             ("Autor", ("Artist", "Creator", "By-line", "OwnerName")),
                             ("Derechos", ("Copyright", "Rights", "CopyrightNotice"))):
            v = x(*names)
            if v:
                rows.append((sec, label, v))

        sec = "Captura"
        for label, names in (("Exposición", ("ExposureTime", "ShutterSpeed")), ("Apertura", ("FNumber", "Aperture")),
                             ("ISO", ("ISO", "ISOSpeedRatings", "PhotographicSensitivity")),
                             ("Distancia focal", ("FocalLength",)),
                             ("Distancia focal equivalente (35 mm)", ("FocalLengthIn35mmFormat", "FocalLength35efl")),
                             ("Programa de exposición", ("ExposureProgram",)), ("Modo de exposición", ("ExposureMode",)),
                             ("Compensación de exposición", ("ExposureCompensation",)),
                             ("Medición", ("MeteringMode",)), ("Flash", ("Flash",)),
                             ("Balance de blancos", ("WhiteBalance",)), ("Zoom digital", ("DigitalZoomRatio",)),
                             ("Distancia al sujeto", ("SubjectDistance", "FocusDistance")),
                             ("Tipo de escena", ("SceneCaptureType",)), ("Orientación", ("Orientation",))):
            v = x(*names)
            if v:
                if label == "Apertura":
                    v = f"f/{v}"
                elif label == "Exposición" and "s" not in str(v):
                    v = f"{v} s"
                rows.append((sec, label, v))

        sec = "Imagen"
        for label, names in (("Espacio de color", ("ColorSpace", "ColorSpaceData")),
                             ("Perfil de color (ICC)", ("ProfileDescription",)),
                             ("Bits por muestra", ("BitsPerSample",)), ("Componentes de color", ("ColorComponents",)),
                             ("Modo de color", ("Modo de color",)),
                             ("Compresión", ("Compression", "EncodingProcess")),
                             ("Submuestreo de color", ("YCbCrSubSampling",)),
                             ("Resolución de impresión", ("XResolution",)),
                             ("Miniatura incrustada", ("ThumbnailLength", "ThumbnailImage")),
                             ("Fotos en el archivo", ("NumberOfImages",))):
            v = x(*names)
            if v:
                if label == "Resolución de impresión":
                    v = f"{v} ppp ({x('ResolutionUnit') or '—'})"
                elif label == "Miniatura incrustada":
                    v = "Sí (puede conservar la imagen anterior a una edición)"
                rows.append((sec, label, v))
        # Indicios para el perito (no son prueba de manipulación por sí solos)
        hints = []
        soft = str(x("Software", "CreatorTool") or "")
        if any(k in soft.lower() for k in ("photoshop", "lightroom", "gimp", "snapseed", "picsart", "affinity",
                                           "pixelmator", "capture one", "facetune")):
            hints.append(f"Pasó por un programa de edición ({soft})")
        if cap and mod and str(mod)[:19] != str(cap)[:19]:
            hints.append("La fecha de modificación de los metadatos es distinta de la de captura")
        if not s.exif or not any(k.startswith(("ExifIFD:", "IFD0:")) for k in (s.exif or {})):
            hints.append("No tiene EXIF de cámara (puede ser una captura de pantalla, una descarga o haberse "
                         "limpiado los metadatos)")
        if hints:
            for hnt in hints:
                rows.append(("A tener en cuenta", "Indicio", hnt))
        rows += geo.rows(s.gps)
        return rows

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
                             f"{near} ({st.get('near_duplicates_pct', 0):.2f} %), de ellos {exact} con la misma suma de control"))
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
        rows.append((sec, "Fecha de creación (metadatos)", fmt_date(created) if created else "No consta en el archivo"))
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
        if s.is_image:
            return self.photo_rows()
        rows = self.key_rows()
        if s.hashes:
            rows.append(("Huella", "MD5", s.hashes["md5"]))
        if s.info:
            rows += [r for r in media.summary(s.info)
                     if not (r[0] == "Archivo" and r[1] in ("Formato", "Tamaño", "Duración"))]
        if s.gps or s.exif:
            rows += geo.rows(s.gps)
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
            ("Fotogramas idénticos al anterior (misma suma de control)", st.get("exact_duplicates")),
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

    def _goto_frame(self, i: int):
        """Lleva el visor al fotograma i del análisis (por su tiempo, así coincide siempre)."""
        a, win = self.state.analysis, self.parent()
        if not a or win is None or not hasattr(win, "goto_frame") or not (0 <= i < len(a.times)):
            return
        idx = self.state.index
        f = idx.frame_at(a.times[i] + 1e-6) if len(idx) and hasattr(idx, "frame_at") else i
        win.goto_frame(f)
        self.t_frames.selectRow(i)
        self.t_frames.scrollTo(self.frames_model.index(i, 0))
        win.raise_()
        win.activateWindow()

    def frame_rows(self) -> list[tuple]:
        a = self.state.analysis
        if not a:
            return []
        keys = set(a.keyframes)  # búsqueda instantánea (con una lista era lentísimo en vídeos largos)
        rows = []
        for i, t in enumerate(a.times):
            d = a.times[i] - a.times[i - 1] if i else None
            rows.append((i, f"{t:.6f}", "" if d is None else f"{d:.6f}", a.types[i], "sí" if i in keys else "",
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
        self.tabs.setTabVisible(1, not s.is_image)
        self.tabs.setTabVisible(3, not s.is_image)
        self.tabs.setTabText(2, "EXIF / XMP / IPTC" if s.is_image else "EXIF / metadatos")
        self.b_frames.setVisible(not s.is_image)
        self.b_map.setVisible(bool(s.gps))
        if s.is_image:
            cam = " ".join(str(v) for v in (self._ex("Make"), self._ex("Model")) if v)
            cap = self._ex("DateTimeOriginal")
            parts = ["FOTOGRAFÍA", cam or "cámara no indicada en el archivo"]
            if cap:
                parts.append(f"tomada el {fmt_date(cap)}")
            parts.append("con ubicación GPS" if s.gps else "sin ubicación GPS")
            self.verdict.setText(" · ".join(parts))
            self.verdict.setStyleSheet("padding:8px;border-radius:6px;background:#2f6fde;color:white")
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
        key = (id(s.analysis), id(s.index), len(s.index))
        if key != getattr(self, "_frames_key", None):  # solo se rehace si cambió el análisis
            self._frames_key = key
            self.frames_model.set_rows(self.frame_rows())
            self.t_frames.resizeColumnsToContents()
            if self.frames_model.rows:  # solo se miden las primeras filas (0.16.1): los números más largos están al final
                fm, last = self.t_frames.fontMetrics(), self.frames_model.rows[-1]
                for c in range(3):
                    need = fm.horizontalAdvance(str(last[c])) + 16
                    if self.t_frames.columnWidth(c) < need:
                        self.t_frames.setColumnWidth(c, need)
            a = s.analysis
            self.plot.set_data(a.times if a else [], a.near_dup if a else None)
        self._meta = self.meta_rows()
        self._filter_meta(self.filter.text())
        self.raw.setPlainText(json.dumps(s.info or {}, indent=2, ensure_ascii=False))

    def open_map(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        if self.state.gps:
            QDesktopServices.openUrl(QUrl(geo.osm_url(self.state.gps)))

    def _filter_meta(self, text: str):
        text = text.lower().strip()
        rows = [r for r in getattr(self, "_meta", []) if not text or text in " ".join(map(str, r)).lower()]
        _fill(self.t_meta, rows)

    # ------------------------------------------------------------------ exportación
    def _dest(self, suffix: str, filt: str) -> str | None:
        base = self.case.sub("informes") / f"{Path(self.state.path).stem}_{suffix}"
        from .save import save_dialog
        dest = save_dialog(self, "Guardar", str(base), filt)
        return dest or None

    def export_pdf(self):
        dest = self._dest("ficha_tecnica.pdf", "PDF (*.pdf)")
        if not dest:
            return
        s = self.state
        body = []
        if s.analysis and not s.is_image:
            level, text = s.analysis.verdict()
            body.append(f"<table width='100%' cellpadding='8'><tr><td bgcolor='{LEVEL_COLORS[level]}' "
                        f"style='color:white;font-size:11pt'><b>{report._esc(text)}</b></td></tr></table>")
        elif s.is_image:
            body.append(f"<table width='100%' cellpadding='8'><tr><td bgcolor='#2f6fde' "
                        f"style='color:white;font-size:11pt'><b>{report._esc(self.verdict.text())}</b></td></tr></table>")
        body.append("<h2>Características de la fotografía</h2>" if s.is_image else "<h2>Características del archivo</h2>")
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
            body.append("<h2>Metadatos (EXIF/XMP/IPTC)</h2>" if s.is_image else "<h2>Metadatos (EXIF/XMP/QuickTime)</h2>")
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
