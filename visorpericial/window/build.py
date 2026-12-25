"""Construcción de la zona central (visor, barra del vídeo, línea de tiempo), la barra de las fotos y la barra
superior. Parte de la ventana principal (ver mainwindow.py)."""
from __future__ import annotations

from PySide6.QtCore import QSize, QTimer, QUrl, Qt
from PySide6.QtGui import QAction, QDesktopServices, QFont, QFontMetrics
from PySide6.QtWidgets import (QApplication, QButtonGroup, QComboBox, QGridLayout, QHBoxLayout, QLabel, QMenu,
                               QSizePolicy, QSlider, QSpinBox, QTabBar, QToolButton, QVBoxLayout, QWidget)

from .. import jobs, operations as ops, tools
from ..glossary import explain, frame_type_tip
from ..scrubstrip import StripCache
from ..timeline import Timeline
from ..ui import theme
from .common import MOD, SPEEDS
from .widgets import _PhotoBar, _Transport, _menu_tb, _tb


def _warm_up(progress=None, cancelled=None):
    """Con la ventana ya a la vista: lo que después se pide a menudo queda listo sin esperar entonces."""
    import platform

    import PIL.Image  # noqa: F401 — la primera foto, el histograma…
    # la letra de Windows no tiene estos símbolos (avisos, «hecho»…): la primera vez se cargan todas las instaladas
    QFontMetrics(QApplication.font()).horizontalAdvance("⚠✓")
    platform.release()      # lo pide el registro de custodia, igual que la versión de FFmpeg
    tools.ffmpeg_version()
    return ops.register_hw_presets()


class BuildMixin:
    def _start_warm_up(self):
        if getattr(self, "_closing", False):  # cerrada antes: nadie esperaría ya al hilo y el programa acabaría de golpe
            return
        jobs.start(_warm_up, on_done=lambda _r: self.case.note_opened())

    # ================================================================== zona central
    def _build_central(self):
        central = QWidget()
        v = QVBoxLayout(central)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        # zona de vídeo con capas: visor, pantalla de inicio y datos sobre el vídeo
        self.video_area = QWidget()
        # los avisos siguen a la esquina del visor también cuando cambia sin cambiar la ventana (al mostrar u
        # ocultar un panel; auditoría 0.11.1, U-02)
        from ..ui.feedback import ToastAnchorWatcher
        self.video_area.installEventFilter(ToastAnchorWatcher(self))
        self.video_area.setObjectName("videoArea")
        self.video_area.setAttribute(Qt.WA_StyledBackground, True)
        grid = QGridLayout(self.video_area)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.addWidget(self.view_stack, 0, 0)
        self.welcome = self._build_welcome()
        grid.addWidget(self.welcome, 0, 0)
        self.hud = QLabel(self.view)
        self.hud.setObjectName("hud")
        self.hud.setFont(theme.mono_font(theme.FONT_S))
        self.hud.move(12, 12)
        self.hud.setVisible(False)
        self.doc_tabs = QTabBar()
        self.doc_tabs.setObjectName("docTabs")
        self.doc_tabs.setDocumentMode(True)
        self.doc_tabs.setTabsClosable(False)  # botón propio con el icono de la aplicación
        self.doc_tabs.setMovable(True)
        self.doc_tabs.setExpanding(False)
        self.doc_tabs.setElideMode(Qt.ElideMiddle)
        self.doc_tabs.setFocusPolicy(Qt.NoFocus)
        self.doc_tabs.currentChanged.connect(self._switch_doc)
        self.doc_tabs.tabCloseRequested.connect(self.close_doc)
        self.doc_tabs.tabMoved.connect(self._doc_moved)
        # Barra de pestañas siempre visible, con «+» para abrir otro archivo en una pestaña nueva.
        self.tab_row = QWidget()
        self.tab_row.setObjectName("docTabsRow")
        self.tab_row.setAttribute(Qt.WA_StyledBackground, True)
        tr = QHBoxLayout(self.tab_row)
        tr.setContentsMargins(4, 0, 4, 0)
        tr.setSpacing(2)
        tr.addWidget(self.doc_tabs)
        self.new_tab_btn = _tb(icon="plus", tip=f"Abrir en una pestaña nueva ({MOD}+T)", name="small")
        self.new_tab_btn.setIconSize(QSize(16, 16))
        self.new_tab_btn.clicked.connect(self.choose_file_tabs)
        tr.addWidget(self.new_tab_btn)
        self.tabs_hint = QLabel("Sin archivos abiertos · pulse + o arrastre aquí fotos y vídeos")
        self.tabs_hint.setObjectName("muted")
        self.tabs_hint.setMinimumWidth(0)  # se recorta en una ventana estrecha (no la ensancha: U01)
        self.tabs_hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        tr.addWidget(self.tabs_hint, 1)
        tr.addStretch(1)
        self.docs: list[dict] = []  # una entrada por pestaña: ruta y estado guardado
        self._cur_doc = -1
        self._switching = False
        v.addWidget(self.tab_row)
        v.addWidget(self.video_area, 1)

        self.timeline = Timeline()
        self._seek_busy = False
        self._seek_pending = None
        self._want_t: float | None = None
        self._step_target: float | None = None  # fotograma al que llega el frame-step en curso
        self._steps_pending = 0
        self._step_retry = 0
        self._seek_inflight = None
        self._seek_guard = QTimer(self)
        self._seek_guard.setSingleShot(True)
        self._seek_guard.timeout.connect(self._seek_timeout)
        self._overlay_wait = False
        # Los codificadores por hardware se buscan al arrancar, en segundo plano, para que los
        # perfiles por hardware salgan los primeros (y por defecto) al exportar.
        # Esperan a que la ventana ya se vea (0.13.5): son varios FFmpeg que competían con el arranque. Si antes se
        # abre un diálogo que los necesita, él mismo los busca.
        QTimer.singleShot(1500, self, self._start_warm_up)
        from ..services import perf as _perf
        self.strips = StripCache(budget=_perf.resolve(self.perf_key).cache_bytes)
        self._scrub_idle = QTimer(self)
        self._scrub_idle.setSingleShot(True)
        self._scrub_idle.setInterval(120)
        self._scrub_idle.timeout.connect(self._scrub_rest)
        self._step_poll = QTimer(self)
        self._step_poll.setInterval(4)
        self._step_poll.timeout.connect(self._step_check)
        self.timeline.seekRequested.connect(self.seek_now)
        self.timeline.scrubRequested.connect(self._scrub)
        self.timeline.rangeEdited.connect(self._range_dragged)
        self.timeline.menuRequested.connect(self._timeline_menu)
        self.timeline.segmentClicked.connect(self._segment_clicked)
        self.timeline.segmentEdit.connect(self._segment_edit)
        self.timeline.segmentDelete.connect(self._segment_delete)
        v.addWidget(self.timeline)

        self.transport = _Transport()
        self.transport.setObjectName("transport")

        # fichas de información del fotograma
        info = QHBoxLayout(self.transport.info_w)
        info.setContentsMargins(0, 0, 0, 0)
        info.setSpacing(6)
        lab = QLabel("Fotograma")
        lab.setObjectName("muted")
        info.addWidget(lab)
        self.frame_spin = QSpinBox()
        self.frame_spin.setObjectName("frame")
        self.frame_spin.setFont(theme.mono_font())
        self.frame_spin.setButtonSymbols(QSpinBox.NoButtons)
        self.frame_spin.setKeyboardTracking(False)
        self.frame_spin.setToolTip("Escriba un número y pulse Intro para ir a ese fotograma")
        self._frame_edited = False
        self.frame_spin.lineEdit().textEdited.connect(lambda _t: setattr(self, "_frame_edited", True))
        self.frame_spin.valueChanged.connect(lambda _v: setattr(self, "_frame_edited", True))
        self.frame_spin.editingFinished.connect(self._frame_typed)
        self.frame_spin.lineEdit().returnPressed.connect(self._focus_video)
        info.addWidget(self.frame_spin)
        self.total_lbl = QLabel("/ —")
        self.total_lbl.setObjectName("muted")
        self.total_lbl.setFont(theme.mono_font(theme.FONT_S))
        info.addWidget(self.total_lbl)
        self.time_chip = self._chip("00:00:00.000", self.TIME_TIP + "\n\n" + explain("PTS"))
        self.time_chip.setCursor(Qt.PointingHandCursor)
        self.time_chip.setTextInteractionFlags(Qt.NoTextInteraction)
        self.time_chip.mousePressEvent = lambda e: e.button() == Qt.LeftButton and self.goto_time_dialog()
        self.delta_chip = self._chip("Δ —", explain("Δ"))
        self.type_chip = self._chip("—", frame_type_tip("", False))
        self.type_chip.setCursor(Qt.PointingHandCursor)
        self.type_chip.setTextInteractionFlags(Qt.NoTextInteraction)
        self.type_chip.mousePressEvent = lambda _e: self.show_frame_types()
        self.dup_chip = QLabel("")
        self.dup_chip.setObjectName("chipWarn")
        self.dup_chip.setAlignment(Qt.AlignCenter)
        self.dup_chip.hide()
        # Anchos fijos: los controles no se mueven aunque cambie el texto o aparezca el aviso.
        for chip, longest in ((self.time_chip, "00:00:00.000"), (self.delta_chip, "Δ 0000.00 ms"),
                              (self.type_chip, "B · clave"), (self.dup_chip, "Repetido")):
            f = QFont(chip.font())
            f.setBold(True)
            chip.setFixedWidth(QFontMetrics(f).horizontalAdvance(longest) + 36)
            chip.setAlignment(Qt.AlignCenter)
            sp = chip.sizePolicy()
            sp.setRetainSizeWhenHidden(True)
            chip.setSizePolicy(sp)
        for w in (self.time_chip, self.delta_chip, self.type_chip, self.dup_chip):
            info.addWidget(w)

        # botones de transporte
        tr = QHBoxLayout(self.transport.tr_w)
        tr.setContentsMargins(0, 0, 0, 0)
        tr.setSpacing(4)
        tr.addWidget(_tb(icon="chevron-first", tip="Primer fotograma (Inicio)", slot=lambda: self.goto_frame(0)))
        # el mismo salto que Mayús+flecha, según la preferencia (V03: el botón saltaba siempre 10)
        self.big_back_btn = _tb(icon="chevrons-left", tip="Salto grande atrás (Mayús+←)",
                                slot=lambda: self.big_jump(-1))
        tr.addWidget(self.big_back_btn)
        tr.addWidget(_tb(icon="step-back", tip="Fotograma anterior (←)", slot=lambda: self.step(-1)))
        self.play_btn = _tb(icon="play", tip="Reproducir / pausa (Espacio)", slot=self.toggle_play, name="play")
        tr.addWidget(self.play_btn)
        tr.addWidget(_tb(icon="step-forward", tip="Fotograma siguiente (→)", slot=lambda: self.step(1)))
        self.big_fwd_btn = _tb(icon="chevrons-right", tip="Salto grande adelante (Mayús+→)",
                               slot=lambda: self.big_jump(1))
        tr.addWidget(self.big_fwd_btn)
        self._jump_tips()
        tr.addWidget(_tb(icon="chevron-last", tip="Último fotograma (Fin)",
                         slot=lambda: self.goto_frame(len(self.state.index) - 1)))
        tr.addSpacing(8)
        self.snap_btn = _tb(icon="camera", tip=f"Exportar el fotograma actual ({MOD}+E)", slot=self.export_frame)
        tr.addWidget(self.snap_btn)
        self.again_btn = _tb(icon="camera-repeat", tip="Exportar fotograma como el anterior "
                             f"({MOD}+Alt+E): mismas opciones y misma carpeta que el último de este vídeo, sin "
                             "preguntar. El primero de cada vídeo pregunta las opciones.",
                             slot=lambda: self.export_frame_again())
        tr.addWidget(self.again_btn)

        # controles de la derecha
        rt = QHBoxLayout(self.transport.rt_w)
        rt.setContentsMargins(0, 0, 0, 0)
        rt.setSpacing(4)
        self.speed = QComboBox()
        for s in SPEEDS:
            self.speed.addItem(f"{s:g}×", s)
        self.speed.setCurrentIndex(SPEEDS.index(1.0))
        self.speed.setToolTip("Velocidad de reproducción")
        self.speed.setFocusPolicy(Qt.TabFocus)  # con el tabulador sí; con el ratón no roba las flechas
        self.speed.currentIndexChanged.connect(lambda _: setattr(self.p, "speed", self.speed.currentData()))
        rt.addWidget(self.speed)
        self.loop_btn = _tb(icon="repeat", tip=f"Repetir el tramo en bucle ({MOD}+L)", checkable=True)
        self.loop_btn.toggled.connect(self._apply_loop)
        self.loop_btn.setEnabled(False)  # hasta que haya un tramo
        rt.addWidget(self.loop_btn)
        self.mute_btn = _tb(icon="volume-2", tip="Silenciar (M)", checkable=True)
        self.mute_btn.toggled.connect(self._set_mute)
        rt.addWidget(self.mute_btn)
        self.vol = QSlider(Qt.Horizontal)
        self.vol.setRange(0, 130)
        self.vol.setFixedWidth(90)
        self.vol.setToolTip("Volumen")
        self.vol.setFocusPolicy(Qt.TabFocus)  # con el tabulador sí; con el ratón no roba las flechas
        self.vol.valueChanged.connect(self._set_volume)
        rt.addWidget(self.vol)
        self.wave_btn = _tb(icon="audio-waveform", tip="Mostrar u ocultar la forma de onda del sonido en la línea de tiempo "
                                        "(Ctrl+Alt+W)", checkable=True)
        self.wave_btn.toggled.connect(lambda on: hasattr(self, "wave_act") and self.wave_act.setChecked(on))
        rt.addWidget(self.wave_btn)
        self.fs_btn = _tb(icon="maximize", tip="Pantalla completa (F)", slot=self.toggle_fullscreen)
        rt.addWidget(self.fs_btn)
        self._build_jog(None)
        self.transport.set_jog(self.jog)
        per = lambda: getattr(self, "ui_mode", "pericial") != "ver"  # noqa: E731  (Editar y Pericial)
        for wdg in (self.delta_chip, self.type_chip):
            sp = wdg.sizePolicy()
            sp.setRetainSizeWhenHidden(False)
            wdg.setSizePolicy(sp)
            self.transport.optional.append((wdg, per))
        self.transport.arrange()
        v.addWidget(self.transport)
        self.photo_bar = self._build_photo_bar()
        self.photo_bar.hide()
        v.addWidget(self.photo_bar)
        self.setCentralWidget(central)

    def _build_photo_bar(self) -> QWidget:
        """Barra inferior en modo foto: posición en la lista, tamaño, zoom, giro y lupa. Las lecturas tienen
        ancho fijo (antes cambiaban de ancho con el zoom y movían todos los botones). Pasar de foto se hace
        con la barra superior o con ← →; exportar y marcar, también desde la barra superior."""
        bar = _PhotoBar()
        bar.setObjectName("transport")
        h = QHBoxLayout(bar)
        h.setContentsMargins(12, 8, 12, 8)
        h.setSpacing(8)
        self.photo_pos = self._readout("—", "Posición de esta foto en la lista (← / → para cambiar)",
                                       "Archivo 0000 de 0000")
        self.photo_size = self._readout("—", "Tamaño de la foto en píxeles y megapíxeles", "00000×00000 · 000.0 MP")
        for c in (self.photo_pos, self.photo_size):
            h.addWidget(c)
        h.addStretch(1)
        tr = QHBoxLayout()
        tr.setSpacing(4)
        tr.addWidget(_tb(icon="zoom-out", tip="Reducir (−)", slot=lambda: self.view.zoom_out()))
        tr.addWidget(_tb(icon="expand", tip="Ajustar a la ventana (doble clic)", slot=lambda: self.view.reset_view()))
        b11 = _tb("1:1", None, "Píxeles reales: un píxel de la foto = un píxel de la pantalla", self.photo_actual_size)
        tr.addWidget(b11)
        tr.addWidget(_tb(icon="zoom-in", tip="Ampliar (+)", slot=lambda: self.view.zoom_in()))
        tr.addSpacing(12)
        tr.addWidget(_tb(icon="rotate-ccw", tip="Girar la vista a la izquierda (no cambia el archivo)",
                         slot=lambda: self.photo_rotate(-90)))
        tr.addWidget(_tb(icon="rotate-cw", tip="Girar la vista a la derecha (no cambia el archivo)",
                         slot=lambda: self.photo_rotate(90)))
        tr.addWidget(_tb(icon="search", tip="Lupa: píxeles reales bajo el puntero (Z)",
                         slot=lambda: self.view.set_magnifier(not self.view.magnifier_on())))
        h.addLayout(tr)
        h.addStretch(1)
        self.photo_zoom = self._readout("—", "Escala actual: píxeles de pantalla por cada 100 píxeles del original",
                                        "Ajustada · 00000 % ·R")
        h.addWidget(self.photo_zoom)
        per = lambda: getattr(self, "ui_mode", "pericial") != "ver"  # noqa: E731  (Editar y Pericial)
        # la escala va primero (la más útil); si la ventana es muy estrecha también se pliega
        for w, ok in ((self.photo_zoom, lambda: True), (self.photo_size, per)):
            sp = w.sizePolicy()
            sp.setRetainSizeWhenHidden(False)
            w.setSizePolicy(sp)
            bar.optional.append((w, ok))
        self.photo_fs_btn = _tb(icon="maximize", tip="Pantalla completa (F)", slot=self.toggle_fullscreen)
        h.addWidget(self.photo_fs_btn)
        return bar

    def _readout(self, text: str, tip: str, longest: str) -> QLabel:
        """Lectura de ancho FIJO (el de su texto más largo posible), alineada a la derecha: al cambiar el
        valor no se mueve nada de lo que la rodea."""
        c = QLabel(text)
        c.setObjectName("readout")
        c.setFont(theme.mono_font(theme.FONT_S))
        c.setToolTip(tip)
        c.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        c.setTextInteractionFlags(Qt.TextSelectableByMouse)
        c.setFixedWidth(QFontMetrics(c.font()).horizontalAdvance(longest) + 20)
        sp = c.sizePolicy()
        sp.setRetainSizeWhenHidden(True)
        c.setSizePolicy(sp)
        return c

    def _chip(self, text: str, tip: str) -> QLabel:
        c = QLabel(text)
        c.setObjectName("chip")
        c.setFont(theme.mono_font(theme.FONT_S))
        c.setToolTip(tip)
        c.setTextInteractionFlags(Qt.TextSelectableByMouse)
        return c

    # ================================================================== barra superior
    def _build_toolbar(self):
        """Barra superior en el orden del trabajo, de izquierda a derecha: modo → abrir y moverse entre
        archivos → examinar → modificar y sacar copias → caso → paneles y atajos. Cada botón aparece una
        sola vez. En modo Ver solo quedan el modo, Abrir, archivo anterior y siguiente, el panel de
        archivos y los atajos (ver _apply_ui_mode)."""
        tb = self.addToolBar("Principal")
        tb.setObjectName("toolbar")
        tb.setMovable(False)
        tb.setIconSize(theme.icon_size())
        # la barra principal no se puede ocultar: sin su casilla en el menú del botón derecho de la ventana
        # (Lucas la quitó sin querer y desaparecieron los modos; 0.13.0)
        tb.toggleViewAction().setVisible(False)
        tb.toggleViewAction().setEnabled(False)
        self.toolbar = tb
        self._pericial_tb: list[QAction] = []  # acciones de la barra que solo se ven en modo Pericial

        # 1 · modo
        seg = QWidget()
        seg.setObjectName("modeSeg")
        sl = QHBoxLayout(seg)
        sl.setContentsMargins(1, 1, 1, 1)
        sl.setSpacing(0)
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.mode_btns: dict[str, QToolButton] = {}
        for key, text, icon, tip in (
                ("ver", "Ver", "eye", "Modo Ver: abrir, recorrer, ampliar y reproducir, sin nada más en pantalla. "
                                      f"No se calcula nada en segundo plano ({MOD}+1)"),
                ("editar", "Editar", "scissors", "Modo Editar: recortar, ajustar, exportar y convertir con la "
                                                 "tarjeta gráfica, sin análisis automáticos ni herramientas del "
                                                 f"caso ({MOD}+2)"),
                ("pericial", "Pericial", "scale", "Modo Pericial: huella, índice exacto, procesamiento exacto "
                                                  f"por procesador y todas las herramientas del caso ({MOD}+3)")):
            b = _tb(text, icon, tip, name="modeBtn", checkable=True)
            b.clicked.connect(lambda _=False, k=key: self.set_ui_mode(k))
            self.mode_group.addButton(b)
            self.mode_btns[key] = b
            sl.addWidget(b)
        self.mode_seg = seg
        tb.addWidget(seg)
        tb.addSeparator()

        # 2 · abrir y moverse entre archivos
        self.open_btn = _tb("Abrir", "folder-open", f"Abrir vídeo o fotografía ({MOD}+O)", self.choose_file)
        self.recent_menu = QMenu(self)
        self.recent_menu.aboutToShow.connect(self._fill_recent_menu)
        self.open_btn.setMenu(self.recent_menu)
        self.open_btn.setPopupMode(QToolButton.MenuButtonPopup)
        tb.addWidget(self.open_btn)
        self.prev_file_btn = _tb(icon="chevron-left", tip=f"Archivo anterior de la lista (Re Pág · {MOD}+Mayús+←)",
                                 slot=lambda: self.file_step(-1))
        self.next_file_btn = _tb(icon="chevron-right", tip=f"Archivo siguiente de la lista (Av Pág · {MOD}+Mayús+→)",
                                 slot=lambda: self.file_step(1))
        tb.addWidget(self.prev_file_btn)
        tb.addWidget(self.next_file_btn)
        self._pericial_tb.append(tb.addSeparator())

        # 3 · examinar
        self.info_btn = _tb("Ficha técnica", "info",
                            f"Formato, códec, frecuencia real, CFR/VFR, repetidos, EXIF y huella. "
                            f"Pulse otra vez para cerrarla ({MOD}+I)", checkable=True)
        # Conmutador: pulsar abre la ficha y volver a pulsar la cierra
        self.info_btn.clicked.connect(lambda on: self.show_info() if on else self.hide_info())
        self._pericial_tb.append(tb.addWidget(self.info_btn))
        self.mark_btn = _tb("Anotar", "pen-line", "Flechas, textos, ocultaciones y medidas sobre la foto o el "
                                                  f"fotograma actual ({MOD}+Mayús+E)", self.annotate)
        self._pericial_tb.append(tb.addWidget(self.mark_btn))
        self._pericial_tb.append(tb.addSeparator())

        # 4 · modificar y sacar copias
        # «Limpiar metadatos»: una sola preferencia, en todos los menús de exportación y en sus ventanas. Va al final
        # de cada menú: arriba del todo parecía una orden más, y es una casilla que afecta a todas las copias (0.15.0)
        from ..dialogs.ops_dialogs import set_sanitize
        self.sanitize_act = QAction("Limpiar metadatos en todas las copias (se queda activado)", self,
                                    checkable=True)
        self.sanitize_act.setChecked(ops.SANITIZE)
        self.sanitize_act.setToolTip("Todo lo que se exporte o se haga en lote sale sin metadatos (EXIF, GPS, XMP, "
                                     "fechas, cámara…) hasta que la desactive. El original no "
                                     "se toca y el registro de custodia lo anota.")
        self.sanitize_act.toggled.connect(set_sanitize)

        m_ed = QMenu(self)
        self.a_cut = m_ed.addAction(theme.icon("scissors"), "Recortar tramo sin pérdida…", self.cut)
        self.a_cut.setShortcut("Ctrl+K")
        self.a_remux = m_ed.addAction(theme.icon("repeat-2"), "Cambiar formato sin recodificar…", self.remux)
        self.a_enc = m_ed.addAction(theme.icon("cpu"), "Recodificar y procesar…", self.encode)
        self.a_enc.setToolTip("Cambiar de códec, recortar, estabilizar, reducir ruido, cámara lenta, "
                              "incrustar hora y nº de fotograma…")
        m_ed.addAction(theme.icon("rotate-cw"), "Girar sin recodificar…", self.rotate)
        m_ed.addSeparator()
        m_ed.addAction(self.sanitize_act)
        self.edit_btn = _menu_tb("Editar vídeo", "film", "Recortar, cambiar de contenedor o recodificar")
        self.edit_btn.setMenu(m_ed)
        self.edit_btn.setPopupMode(QToolButton.InstantPopup)
        edit_act = tb.addWidget(self.edit_btn)

        m_exp = QMenu(self)
        m_exp.setToolTipsVisible(True)
        self.a_frame = m_exp.addAction(theme.icon("image"), "Fotograma actual…", self.export_frame)
        self.a_frame.setShortcut("Ctrl+E")
        self.a_frame.setShortcutContext(Qt.WidgetShortcut)  # solo rótulo: lo atiende a_export_now
        a = m_exp.addAction(theme.icon("camera-repeat"), "Fotograma actual como el anterior",
                            lambda: self.export_frame_again())
        a.setShortcut("Ctrl+Alt+E")
        a.setShortcutContext(Qt.WidgetShortcut)  # solo rótulo: lo atiende a_export_again
        a.setToolTip(self.AGAIN_TIP)
        self.a_seq = m_exp.addAction(theme.icon("images"), "Todos los fotogramas como imágenes (vídeo o tramo)…",
                                     self.export_sequence)
        self.a_gif = m_exp.addAction(theme.icon("film"), "Tramo como GIF animado…", self.export_gif)
        m_exp.addAction(theme.icon("images"), "Hoja de contactos (vídeo, tramo o lista)…", self.contact_sheet)
        m_exp.addSeparator()
        m_exp.addAction(theme.icon("volume-2"), "Extraer audio…", self.extract_audio)
        m_exp.addAction(theme.icon("list-video"), "Extraer subtítulos", self.extract_subs)
        m_exp.addAction(theme.icon("list-video"), "Extraer todas las pistas por separado", self.extract_all)
        m_exp.addSeparator()
        self.a_info_exp = m_exp.addAction(theme.icon("clipboard-list"), "Ficha técnica (PDF / CSV)…", self.show_info)
        m_exp.addSeparator()
        m_exp.addAction(self.sanitize_act)
        self.exp_btn = _menu_tb("Exportar", "download", "Exportar fotogramas, audio, pistas o la ficha técnica")
        self.exp_btn.setMenu(m_exp)
        self.exp_btn.setPopupMode(QToolButton.InstantPopup)
        self._exp_act = tb.addWidget(self.exp_btn)
        self._video_tb = [edit_act, self._exp_act]
        # «Anotar» (barra) y Ctrl+Mayús+E abren el editor de marcas; la acción del atajo vive en la ventana
        self.a_annot = QAction("Anotar foto o fotograma…", self)
        self.a_annot.setShortcut("Ctrl+Shift+E")
        self.a_annot.triggered.connect(lambda: self.annotate())
        self.addAction(self.a_annot)
        # Ctrl+E: UNA acción de ventana que decide por el tipo abierto (foto: tal como se ve; vídeo: fotograma
        # actual). Los menús muestran el atajo pero no lo atienden ellos (auditoría 0.10.1, V01: en foto no
        # hacía nada porque el atajo vivía en un menú que no estaba a la vista)
        self.a_export_now = QAction("Exportar la foto tal como se ve o el fotograma actual", self)
        self.a_export_now.setShortcut("Ctrl+E")
        self.a_export_now.triggered.connect(lambda: self.export_frame())
        self.addAction(self.a_export_now)
        self.a_export_again = QAction("Exportar fotograma como el anterior", self)
        self.a_export_again.setShortcut("Ctrl+Alt+E")
        self.a_export_again.triggered.connect(lambda: self.export_frame_again())
        self.addAction(self.a_export_again)

        m_ph = QMenu(self)
        a = m_ph.addAction(theme.icon("image"), "Tal como se ve (ajustes y giro)…", self.export_photo_view)
        a.setShortcut("Ctrl+E")
        a.setShortcutContext(Qt.WidgetShortcut)
        m_ph.addAction(theme.icon("expand"), "Solo la zona ampliada (recorte)…",
                       lambda: self.export_photo_view(zone=True))
        m_ph.addAction(theme.icon("camera"), "Copia en otro formato (JPG, PNG, TIFF, WebP, JPEG XL…)…", self.photos)
        m_ph.addSeparator()
        m_ph.addAction(theme.icon("map-pin"), "Copia sin la ubicación GPS (imagen idéntica)…",
                       lambda: self.strip_photo_meta(True))
        m_ph.addAction(theme.icon("shield-check"), "Copia sin ningún metadato (imagen idéntica)…",
                       lambda: self.strip_photo_meta(False))
        m_ph.addSeparator()
        m_ph.addAction(theme.icon("clipboard-list"), "Ficha técnica (PDF / CSV)…", self.show_info)
        m_ph.addAction(theme.icon("map-pin"), "Ver dónde se tomó (mapa)", self.open_map)
        m_ph.addAction(theme.icon("film"), "Vídeo e imágenes que lleva dentro la foto…", self.photo_contents)
        m_ph.addSeparator()
        m_ph.addAction(self.sanitize_act)
        self.photo_btn = _menu_tb("Exportar", "download", "Exportar la foto: tal como se ve, recortada, en otro "
                             "formato o sin metadatos; ficha técnica y mapa")
        self.photo_btn.setMenu(m_ph)
        self.photo_btn.setPopupMode(QToolButton.InstantPopup)
        self._photo_tb = [tb.addWidget(self.photo_btn)]

        m_batch = QMenu(self)
        m_batch.addAction(theme.icon("camera"), "Convertir fotos en lote (JPG, PNG, TIFF, WebP, JPEG XL)…", self.photos)
        m_batch.addAction(theme.icon("repeat-2"), "Cambiar el contenedor de varios vídeos (sin recodificar)…",
                          self.batch_remux)
        m_batch.addAction(theme.icon("cpu"), "Recodificar varios vídeos…", self.batch_encode)
        m_batch.addSeparator()
        m_batch.addAction(theme.icon("film"), "Unir vídeos…", self.join_videos)
        m_batch.addAction(theme.icon("images"), "Crear vídeo a partir de imágenes…", self.images_to_video)
        m_batch.addSeparator()
        m_batch.addAction(self.sanitize_act)
        self.batch_btn = _menu_tb("En lote", "layers", "Convertir o recodificar muchas fotos o vídeos a la vez")
        self.batch_btn.setMenu(m_batch)
        self.batch_btn.setPopupMode(QToolButton.InstantPopup)
        self._pericial_tb.append(tb.addWidget(self.batch_btn))
        self._pericial_tb.append(tb.addSeparator())

        # 5 · caso
        m_case = QMenu(self)
        m_case.addAction(theme.icon("clipboard-list"), "Registro de custodia…", self.show_log)
        m_case.addAction(theme.icon("shield-check"), "Verificar integridad del original", self.verify_hash)
        m_case.addSeparator()
        m_case.addAction(theme.icon("folder"), "Mostrar carpeta del caso",
                         lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.case.root))))
        m_case.addAction("Nuevo caso…", self.new_case)
        m_case.addAction("Abrir carpeta de caso…", self.choose_case)
        self.case_btn = _menu_tb("Caso", "folder-cog", "Carpeta del caso y registro de cadena de custodia")
        self.case_btn.setMenu(m_case)
        self.case_btn.setPopupMode(QToolButton.InstantPopup)
        self._case_tb = tb.addWidget(self.case_btn)  # solo en Pericial (en Editar no hay caso a la vista)

        # orden en que los botones pasan a solo icono cuando no caben (0.13.4)
        self._tb_shrink = [self.batch_btn, self.info_btn, self.mark_btn, self.case_btn, self.edit_btn, self.exp_btn,
                           self.photo_btn, self.open_btn] + list(self.mode_btns.values())
        self._style_toolbar_ext()

        # paneles y atajos
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tb.addWidget(spacer)
        self.files_btn = _tb(icon="panel-left", tip=f"Mostrar u ocultar el panel izquierdo entero: archivos y "
                                                    f"marcadores ({MOD}+B)", checkable=True)
        tb.addWidget(self.files_btn)
        self.panel_btn = _tb(icon="panel-right", tip="Mostrar u ocultar el panel derecho: imagen, archivo, tramo y "
                                                     "medir (P)", checkable=True)
        self.panel_btn.setChecked(True)
        self._pericial_tb.append(tb.addWidget(self.panel_btn))
        tb.addWidget(_tb(icon="keyboard", tip="Atajos de teclado (?)", slot=self.show_keys))
        tb.addWidget(_tb(icon="circle-help", tip="Ayuda: qué es, para qué sirve cada modo y cómo hacer cada cosa, "
                                                 "con buscador (F1)", slot=self.show_help, name="helpBtn"))
