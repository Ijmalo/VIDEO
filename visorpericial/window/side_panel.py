"""Panel derecho: Archivo, Imagen, Tramo y Medir. Parte de la ventana principal (ver mainwindow.py)."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDockWidget, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QListWidget, QProgressBar, QPushButton, QScrollArea, QSlider, QSpinBox, QStyle,
                               QTabWidget, QVBoxLayout, QWidget)

from ..glossary import explain
from ..operations import CURVES
from ..services import aspect
from ..ui import theme, video_keys
from ..ui.decimal_spin import DecimalSpinBox
from .widgets import WrapLabel, _copy_btn, _section, _section_row, _tb


class SidePanelMixin:
    # ================================================================== panel y pestañas
    def _build_side_panel(self):
        dock = QDockWidget("", self)
        dock.setObjectName("panel_dock")
        dock.setTitleBarWidget(QWidget())
        dock.setFeatures(QDockWidget.NoDockWidgetFeatures)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self._side_pages = []
        for page, name in ((self._tab_image(), "Imagen"), (self._tab_file(), "Archivo"),
                           (self._tab_range(), "Tramo"), (self._tab_measure(), "Medir")):
            self._side_pages.append(page)
            # en pantallas bajas el contenido se desplaza en vez de quedar cortado; y si el panel se estrecha
            # por debajo de lo que necesita, aparece la barra horizontal en lugar de cortar el texto
            sc = QScrollArea()
            sc.setWidgetResizable(True)
            sc.setFrameShape(QFrame.NoFrame)
            sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
            sc.viewport().setAutoFillBackground(False)
            page.setAutoFillBackground(False)
            sc.setStyleSheet("QScrollArea{background:transparent}")
            sc.setWidget(page)
            self.tabs.addTab(sc, name)
        panel = QWidget()
        panel.setObjectName("panel")
        panel.setAttribute(Qt.WA_StyledBackground, True)
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(0, 4, 0, 0)
        pl.addWidget(self.tabs)
        dock.setWidget(panel)
        self.dock = dock
        self.addDockWidget(Qt.RightDockWidgetArea, dock)
        self._fit_side_panel()

    def _fit_side_panel(self):
        """Ancho mínimo del panel derecho = lo que necesita su contenido ya con el tema y la densidad
        aplicados (antes se medía al construirlo, sin estilo, y con un máximo de 400 px: los botones y los
        textos largos quedaban cortados). Sin máximo: el usuario puede ensancharlo arrastrando el borde."""
        for page in getattr(self, "_side_pages", []):
            # una lista desplegable con una opción larga ensanchaba todo el panel: ahora se recorta con «…»
            for cb in page.findChildren(QComboBox):
                cb.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
                cb.setMinimumContentsLength(8)
        need = max((p.minimumSizeHint().width() for p in getattr(self, "_side_pages", [])), default=0)
        need += self.style().pixelMetric(QStyle.PM_ScrollBarExtent) + 4
        # mínimo moderado (no obliga a la ventana a ser más ancha que la pantalla); si el panel queda más
        # estrecho que su contenido aparece la barra horizontal, nunca se corta
        self.dock.setMinimumWidth(min(max(280, need), 340))
        self.dock.setMaximumWidth(16777215)
        if self.dock.isVisible() and self.dock.width() < need:
            free = self.centralWidget().width() - self.centralWidget().minimumSizeHint().width()
            if free > 0:
                self.resizeDocks([self.dock], [min(need, self.dock.width() + free)], Qt.Horizontal)

    def _page(self) -> tuple[QWidget, QVBoxLayout]:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 12, 8, 12)
        lay.setSpacing(8)
        return w, lay

    def _adj_row(self, lay: QVBoxLayout, label: str, lo: int, hi: int, on_change, default: int = 0) -> QSlider:
        row = QHBoxLayout()
        row.setSpacing(8)
        lab = QLabel(label)
        lab.setFixedWidth(88)
        tip = explain({"Negro": "Niveles", "Blanco": "Niveles"}.get(label, label))
        s = QSlider(Qt.Horizontal)
        if tip:
            lab.setToolTip(tip)
            s.setToolTip(tip)
        s.setRange(lo, hi)
        s.setFocusPolicy(Qt.NoFocus)
        sp = QSpinBox()
        sp.setRange(lo, hi)
        sp.setFixedWidth(48)
        sp.setButtonSymbols(QSpinBox.NoButtons)
        sp.setAlignment(Qt.AlignRight)
        s.valueChanged.connect(sp.setValue)
        sp.valueChanged.connect(s.setValue)
        s.setValue(default)
        sp.setValue(default)
        s.valueChanged.connect(on_change)
        s.setProperty("default", default)
        s._spin = sp
        r = _tb(icon="undo-2", tip="Restablecer", slot=lambda: s.setValue(default), name="small")
        r.setIconSize(QSize(14, 14))
        for wdg in (lab, s, sp, r):
            row.addWidget(wdg)
        lay.addLayout(row)
        return s

    # ================================================================== contenido de cada pestaña
    def _tab_image(self) -> QWidget:
        w, lay = self._page()
        lay.addWidget(_section("Ajustes (solo en pantalla)"))
        arow = QHBoxLayout()
        arow.setSpacing(4)
        self.auto_frame_btn = QPushButton("Auto: fotograma")
        self.auto_frame_btn.setIcon(theme.icon("sparkles"))
        self.auto_frame_btn.setProperty("iconName", "sparkles")
        self.auto_frame_btn.setToolTip("Ajusta automáticamente negro, blanco y gamma a partir de la imagen que se "
                                       "ve ahora. Los controles muestran los valores elegidos para retocarlos. "
                                       "Solo cambia la vista: el original no se toca.")
        self.auto_frame_btn.clicked.connect(lambda: self.auto_adjust(False))
        self.auto_video_btn = QPushButton("Auto: vídeo")
        self.auto_video_btn.setToolTip("Calcula un único ajuste de negro, blanco y gamma que sirve para todo el "
                                       "vídeo, a partir de 40 fotogramas repartidos por él. Útil para reproducirlo "
                                       "entero o exportarlo con un ajuste constante.")
        self.auto_video_btn.clicked.connect(lambda: self.auto_adjust(True))
        for b in (self.auto_frame_btn, self.auto_video_btn):
            b.setFocusPolicy(Qt.TabFocus)
            arow.addWidget(b, 1)
        lay.addLayout(arow)
        self.sliders = {}
        for prop, label in (("brightness", "Brillo"), ("contrast", "Contraste"), ("gamma", "Gamma"),
                            ("saturation", "Saturación")):
            self.sliders[prop] = self._adj_row(lay, label, -100, 100, lambda v, p=prop: self._eq_changed(p, v))
        self.sharpen = self._adj_row(lay, "Nitidez", 0, 20, self._apply_filters)
        lay.addSpacing(4)
        lay.addWidget(_section("Histograma, niveles y curva"))
        hist_pos = lay.count()
        self.lv_black = self._adj_row(lay, "Negro", 0, 60, self._apply_filters, 0)
        self.lv_white = self._adj_row(lay, "Blanco", 40, 100, self._apply_filters, 100)
        # histograma visible y editable en el propio panel (los tiradores mueven Negro, Gamma y Blanco)
        from ..dialogs.f6_dialogs import HistogramPanel, LevelsHistogram
        self._hist_src = HistogramPanel(self)
        self._hist_src.hide()
        self.levels_hist = LevelsHistogram(self._hist_src._grab, self.lv_black, self.lv_white,
                                           self.sliders["gamma"], w, self._hist_src._request)
        lay.insertWidget(hist_pos, self.levels_hist)
        # Negro y Blanco no pueden cruzarse: siempre queda al menos un 5 % entre ellos
        self.lv_black.valueChanged.connect(lambda v: self.lv_white.value() < v + 5 and self.lv_white.setValue(v + 5))
        self.lv_white.valueChanged.connect(lambda v: self.lv_black.value() > v - 5 and self.lv_black.setValue(v - 5))
        crow = QHBoxLayout()
        clab = QLabel("Curva")
        clab.setFixedWidth(88)
        crow.addWidget(clab)
        self.curve = QComboBox()
        for label, spec in CURVES:
            self.curve.addItem(label, spec)
        self.curve.setFocusPolicy(Qt.TabFocus)  # con el tabulador sí; con el ratón no roba las flechas
        self.curve.setToolTip(explain("Curva"))
        clab.setToolTip(explain("Curva"))
        self.curve.currentIndexChanged.connect(self._apply_filters)
        crow.addWidget(self.curve, 1)
        lay.addLayout(crow)
        lay.addSpacing(4)
        self.histeq = QCheckBox("Ecualizar (zonas oscuras)")
        self.histeq.toggled.connect(self._apply_filters)
        self.deint = QCheckBox("Desentrelazar")
        self.deint.toggled.connect(self._set_deint)
        self.gray = QCheckBox("Escala de grises")
        self.gray.toggled.connect(self._apply_filters)
        self.histeq.setToolTip(explain("Ecualizar histograma"))
        self.deint.setToolTip(explain("Desentrelazar"))
        self.gray.setToolTip(explain("Saturación"))
        for cb in (self.histeq, self.deint, self.gray):
            cb.setFocusPolicy(Qt.TabFocus)  # con el tabulador sí; con el ratón no roba las flechas
            lay.addWidget(cb)
        row = QHBoxLayout()
        lab = QLabel("Girar")
        lab.setFixedWidth(88)
        row.addWidget(lab)
        self.rot = QComboBox()
        for d in (0, 90, 180, 270):
            self.rot.addItem(f"{d}°", d)
        self.rot.setFocusPolicy(Qt.TabFocus)  # con el tabulador sí; con el ratón no roba las flechas
        self.rot.currentIndexChanged.connect(lambda _: setattr(self.p, "video_rotate", self.rot.currentData()))
        row.addWidget(self.rot, 1)
        lay.addLayout(row)
        # proporción de la imagen (0.15.0): cámaras con píxeles no cuadrados o que no lo indican
        self.aspect_row = QWidget()
        arl = QHBoxLayout(self.aspect_row)
        arl.setContentsMargins(0, 0, 0, 0)
        lab = QLabel("Proporción")
        lab.setFixedWidth(88)
        arl.addWidget(lab)
        self.aspect_box = QComboBox()
        for key, text in aspect.CHOICES:
            self.aspect_box.addItem(text, key)
        self.aspect_box.addItem("Otra…", None)
        self.aspect_box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.aspect_box.setMinimumContentsLength(8)
        self.aspect_box.setFocusPolicy(Qt.TabFocus)  # con el tabulador sí; con el ratón no roba las flechas
        self.aspect_box.setToolTip(explain("Proporción"))
        lab.setToolTip(explain("Proporción"))
        self.aspect_box.activated.connect(lambda i: self.choose_aspect(self.aspect_box.itemData(i)))
        arl.addWidget(self.aspect_box, 1)
        lay.addWidget(self.aspect_row)
        self.aspect_lbl = QLabel("")
        self.aspect_lbl.setObjectName("muted")
        self.aspect_lbl.setWordWrap(True)
        self.aspect_lbl.hide()
        lay.addWidget(self.aspect_lbl)
        reset = QPushButton("Restablecer todo")
        reset.setIcon(theme.icon("undo-2"))
        reset.setProperty("iconName", "undo-2")
        reset.clicked.connect(self.reset_adjust)
        lay.addWidget(reset)
        self._build_adjust_extras(lay)
        lay.addSpacing(12)
        lay.addWidget(_section("Zoom"))
        zr = QHBoxLayout()
        zr.addWidget(_tb(icon="zoom-out", tip="Reducir (−)", slot=lambda: self.view.zoom_out()))
        self.zoom_val = QLabel("100 %")
        self.zoom_val.setAlignment(Qt.AlignCenter)
        self.zoom_val.setFont(theme.mono_font())
        zr.addWidget(self.zoom_val, 1)
        zr.addWidget(_tb(icon="zoom-in", tip="Ampliar (+)", slot=lambda: self.view.zoom_in()))
        zr.addWidget(_tb(icon="scan", tip="Ver la imagen completa (0)", slot=lambda: self.view.reset_view()))
        lay.addLayout(zr)
        mr = QHBoxLayout()
        self.mag_btn = _tb("Lupa", icon="search", tip="Lupa: muestra los píxeles reales del fotograma bajo el "
                                                      "puntero, con su posición y color (Z)", checkable=True)
        self.mag_btn.toggled.connect(lambda on: self.view.set_magnifier(on))
        mr.addWidget(self.mag_btn, 1)
        self.mag_power = QComboBox()
        for k in (2, 4, 8, 16, 32):
            self.mag_power.addItem(f"×{k}", k)
        self.mag_power.setCurrentIndex(2)
        self.mag_power.setToolTip("Aumento de la lupa (Alt + rueda)")
        self.mag_power.setFocusPolicy(Qt.TabFocus)  # con el tabulador sí; con el ratón no roba las flechas
        self.mag_power.currentIndexChanged.connect(lambda _: self.view.set_magnifier_power(self.mag_power.currentData()))
        mr.addWidget(self.mag_power)
        lay.addLayout(mr)
        tip = QLabel("Rueda: ampliar hacia el puntero · Arrastrar: mover · Mayús + arrastrar: ampliar una zona · "
                     "Doble clic: ver todo")
        tip.setObjectName("muted")
        tip.setWordWrap(True)
        lay.addWidget(tip)
        lay.addStretch(1)
        return w

    def _tab_file(self) -> QWidget:
        w, lay = self._page()
        lay.addLayout(_section_row("Archivo", _copy_btn("Copiar la ruta completa del archivo",
                                                        lambda: self.state.path or "")))
        self.file_name = WrapLabel("Ningún archivo abierto")
        self.file_name.setStyleSheet(f"font-size:{theme.FONT_L}px;font-weight:600")
        lay.addWidget(self.file_name)
        self.file_dir = WrapLabel("")
        self.file_dir.setObjectName("muted")
        lay.addWidget(self.file_dir)
        self.file_meta = QLabel("")
        self.file_meta.setWordWrap(True)
        lay.addWidget(self.file_meta)
        self.gps_lbl = QLabel("")
        self.gps_lbl.setWordWrap(True)
        self.gps_lbl.setTextFormat(Qt.RichText)
        self.gps_lbl.setOpenExternalLinks(True)
        self.gps_lbl.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.gps_lbl.setToolTip("Coordenadas donde se tomó, según los metadatos del archivo")
        self.gps_lbl.hide()
        lay.addWidget(self.gps_lbl)
        lay.addSpacing(8)
        self.hash_lbl = WrapLabel("—", group=8)
        self.hash_lbl.setFont(theme.mono_font(theme.FONT_S - 1))
        lay.addLayout(_section_row("Huella SHA-256", _copy_btn("Copiar la huella SHA-256",
                                                               lambda: self.state.sha256 or "")))
        lay.addWidget(self.hash_lbl)
        self.hash_bar = QProgressBar()
        self.hash_bar.hide()
        lay.addWidget(self.hash_bar)
        lay.addSpacing(8)
        self.ana_title = _section("Análisis de fotogramas")
        lay.addWidget(self.ana_title)
        self.verdict_lbl = QLabel("—")
        self.verdict_lbl.setWordWrap(True)
        lay.addWidget(self.verdict_lbl)
        self.ana_bar = QProgressBar()
        self.ana_bar.hide()
        lay.addWidget(self.ana_bar)
        lay.addSpacing(8)
        b2 = QPushButton("  Verificar integridad del original")
        b2.setIcon(theme.icon("shield-check"))
        b2.setProperty("iconName", "shield-check")
        b2.clicked.connect(self.verify_hash)
        lay.addWidget(b2)
        lay.addStretch(1)
        return w

    def _tab_range(self) -> QWidget:
        w, lay = self._page()
        lay.addWidget(_section("Tramo"))
        self.range_rows = {}
        for key, label, mark, tip in (("in", "Entrada", self.mark_in, "Marcar entrada aquí (I)"),
                                      ("out", "Salida", self.mark_out, "Marcar salida aquí (O)")):
            row = QHBoxLayout()
            lab = QLabel(label)
            row.setSpacing(4)
            lab.setFixedWidth(52)
            val = QLabel("—")
            val.setFont(theme.mono_font(theme.FONT_S - 1))
            val.setWordWrap(True)  # un número largo pasa a dos líneas: no ensancha el panel
            row.addWidget(lab)
            row.addWidget(val, 1)
            row.addWidget(_tb(icon="flag", tip=tip, slot=mark))
            row.addWidget(_tb(icon="crosshair", tip="Ir a este punto",
                              slot=lambda _=False, k=key: self._goto_mark(k)))
            lay.addLayout(row)
            self.range_rows[key] = val
        self.range_len = QLabel("Marque la entrada (I) y la salida (O), o arrastre las asas naranjas de la línea de "
                                "tiempo.")
        self.range_len.setObjectName("muted")
        self.range_len.setWordWrap(True)
        lay.addWidget(self.range_len)
        lay.addSpacing(8)
        lay.addWidget(_section("Con este tramo"))
        self._range_btns = []  # solo con un tramo marcado (0.15.0: parecían funcionar siempre)
        for text, ic, slot in (("Recortar sin pérdida", "scissors", self.cut),
                               ("Exportar como imágenes", "images", self.export_sequence),
                               ("Recodificar el tramo", "cpu", self.encode)):
            b = QPushButton("  " + text)
            b.setIcon(theme.icon(ic))
            b.setProperty("iconName", ic)
            b.clicked.connect(slot)
            b.setStyleSheet("text-align:left;padding-left:12px")
            lay.addWidget(b)
            self._range_btns.append(b)
        row = QHBoxLayout()
        loop = QPushButton("  Repetir")
        loop.setToolTip("Repetir el tramo en bucle")
        loop.setIcon(theme.icon("repeat"))
        loop.setProperty("iconName", "repeat")
        loop.setCheckable(True)
        loop.toggled.connect(self.loop_btn.setChecked)
        self.loop_btn.toggled.connect(loop.setChecked)
        self._loop_panel_btn = loop
        loop.setEnabled(False)
        clear = QPushButton("  Quitar tramo")
        clear.setIcon(theme.icon("x"))
        clear.setProperty("iconName", "x")
        clear.clicked.connect(self.clear_range)
        self._range_btns.append(clear)
        row.addWidget(loop)
        row.addWidget(clear)
        lay.addLayout(row)
        lay.addSpacing(8)
        lay.addWidget(_section("Varios segmentos"))
        self.seg_list = QListWidget()
        self.seg_list.setMaximumHeight(120)
        video_keys.install(self.seg_list)
        self.seg_list.itemDoubleClicked.connect(lambda it: self.goto_frame(self.segments[self.seg_list.row(it)][0]))
        self.seg_list.currentRowChanged.connect(
            lambda r: self.timeline.set_segments(self.timeline.segments, r if r >= 0 else None))
        lay.addWidget(self.seg_list)
        row = QHBoxLayout()
        row.setSpacing(4)
        add = QPushButton("Añadir tramo")
        add.clicked.connect(self.add_segment)
        self._range_btns.append(add)
        rem = QPushButton("Quitar")
        rem.clicked.connect(self.remove_segment)
        exp = QPushButton("Exportar…")
        exp.setObjectName("primary")
        exp.clicked.connect(self.export_segments)
        for b in (add, rem, exp):
            row.addWidget(b)
        self._seg_btns = [rem, exp]  # solo con algún segmento en la lista
        lay.addLayout(row)
        row2 = QGridLayout()
        row2.setSpacing(6)
        for n, (text, tip, slot) in enumerate((("Importar CSV…", "Cargar tramos de un CSV (inicio,fin,nombre en segundos; "
                                              "compatible con LosslessCut)", self.import_segments),
                                ("Guardar CSV…", "Guardar los tramos en CSV", self.save_segments),
                                ("Invertir", "Sustituir los tramos por las partes que quedan fuera", self.invert_segments),
                                ("Dividir…", "Crear tramos de duración fija a lo largo del vídeo", self.split_segments))):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(slot)
            row2.addWidget(b, n // 2, n % 2)
            if slot in (self.save_segments, self.invert_segments):
                self._seg_btns.append(b)
        lay.addLayout(row2)
        chap = QPushButton("  Copia con un capítulo por tramo")
        chap.setIcon(theme.icon("list-video"))
        chap.setProperty("iconName", "list-video")
        chap.setToolTip("Crea una copia sin recodificar con capítulos para saltar a cada tramo en cualquier reproductor")
        chap.clicked.connect(self.chapters_from_segments)
        lay.addWidget(chap)
        self._seg_btns.append(chap)
        self._range_buttons()
        lay.addStretch(1)
        return w

    def _tab_measure(self) -> QWidget:
        w, lay = self._page()
        lay.addWidget(_section("Medir entre dos fotogramas"))
        self.meas_rows = {}
        for key, label in (("a", "Punto A"), ("b", "Punto B")):
            row = QHBoxLayout()
            lab = QLabel(label)
            row.setSpacing(4)
            lab.setFixedWidth(52)
            val = QLabel("—")
            val.setFont(theme.mono_font(theme.FONT_S - 1))
            val.setWordWrap(True)  # un número largo pasa a dos líneas: no ensancha el panel
            row.addWidget(lab)
            row.addWidget(val, 1)
            row.addWidget(_tb(icon="flag", tip=f"Marcar {label} aquí ({key.upper()})",
                              slot=lambda _=False, k=key: self.mark_measure(k)))
            row.addWidget(_tb(icon="crosshair", tip="Ir a este punto",
                              slot=lambda _=False, k=key: self.meas[k] is not None and self.goto_frame(self.meas[k])))
            lay.addLayout(row)
            self.meas_rows[key] = val
        self._build_nudge_row(lay)  # debajo de los puntos que mueve (estaba en «Mediciones guardadas»)
        self.meas_out = QLabel("Marque el punto A y el punto B (teclas A y B) en los fotogramas que quiera medir.")
        self.meas_out.setWordWrap(True)
        self.meas_out.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.meas_out)
        lay.addSpacing(4)
        lay.addWidget(_section("Velocidad"))
        row = QHBoxLayout()
        row.addWidget(QLabel("Distancia"))
        self.dist = DecimalSpinBox()
        self.dist.setRange(0, 100000)
        self.dist.setDecimals(2)
        self.dist.setSuffix(" m")
        self.dist.setToolTip("Escriba los decimales con punto o con coma: 25.5 y 25,5 son lo mismo")
        self.dist.valueChanged.connect(self._update_measure)
        self.dist.lineEdit().returnPressed.connect(self._focus_video)
        row.addWidget(self.dist, 1)
        lay.addLayout(row)
        self.speed_out = QLabel("—")
        self.speed_out.setStyleSheet(f"font-size:{theme.FONT_L + 2}px;font-weight:600")
        self.speed_out.setWordWrap(True)  # en una sola línea ensanchaba el panel y cortaba la cifra (0.14.1)
        self.speed_out.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.speed_out)
        note = QLabel("El tiempo se calcula con las marcas de tiempo reales de cada fotograma, no con los fps "
                      "declarados, así que vale también para vídeos de frecuencia variable.")
        note.setObjectName("muted")
        note.setWordWrap(True)
        lay.addWidget(note)
        row = QHBoxLayout()
        cp = QPushButton("Copiar")
        cp.clicked.connect(lambda: QApplication.clipboard().setText(self._measure_text()))
        lg = QPushButton("  Al registro")
        lg.setToolTip("Anotar esta medición en el registro de custodia")
        lg.setIcon(theme.icon("clipboard-list"))
        lg.setProperty("iconName", "clipboard-list")
        lg.clicked.connect(self.log_measure)
        clr = QPushButton("Borrar")
        clr.clicked.connect(self.clear_measure)
        for b in (cp, lg, clr):
            row.addWidget(b)
        lay.addLayout(row)
        lay.addSpacing(4)
        lay.addWidget(_section("Mediciones guardadas"))
        self._build_measure_extras(lay)
        lay.addStretch(1)
        return w
