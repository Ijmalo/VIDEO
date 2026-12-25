"""Menú principal y menús del botón derecho del visor y de la línea de tiempo. Parte de la ventana principal (ver
mainwindow.py)."""
from __future__ import annotations

from PySide6.QtCore import QTimer, QUrl, Qt
from PySide6.QtGui import QAction, QActionGroup, QDesktopServices, QKeySequence
from PySide6.QtWidgets import QMenu

from .. import APP_NAME
from ..f7_mixin import DENSITIES
from ..media import human_time
from ..paths import config_dir
from ..services import errlog
from ..ui import theme
from ..ui.feedback import toast


class MenusMixin:
    # ================================================================== menú principal
    def _build_menu(self):
        mb = self.menuBar()
        m = mb.addMenu("&Archivo")
        m.addAction("Abrir…", self.choose_file, QKeySequence.Open)
        m.addAction("Abrir carpeta…", lambda: self.files.choose_folder(), "Ctrl+Shift+O")
        m.addAction("Abrir varios como lista de reproducción…", self.open_playlist)
        m.addAction("Buscar archivo en la lista", self._focus_file_search, "Ctrl+F")
        m.addSeparator()
        m.addAction("Abrir en pestaña nueva…", self.choose_file_tabs, "Ctrl+T")
        m.addAction("Cerrar pestaña", lambda: self.close_doc(), QKeySequence.Close)
        m.addAction("Fijar pestaña (no sustituirla al pasar de archivo)", lambda: self._pin_tab(), "Ctrl+Alt+P")
        m.addAction("Pestaña siguiente", lambda: self._tab_step(1), "Ctrl+Tab")
        m.addAction("Pestaña anterior", lambda: self._tab_step(-1), "Ctrl+Shift+Tab")
        m.addSeparator()
        m.addAction("Archivo siguiente de la lista", lambda: self.file_step(1), "Ctrl+Shift+Right")
        m.addAction("Archivo anterior de la lista", lambda: self.file_step(-1), "Ctrl+Shift+Left")
        m.addAction("Primer archivo de la lista", lambda: self.file_edge(False), "Ctrl+Home")
        m.addAction("Último archivo de la lista", lambda: self.file_edge(True), "Ctrl+End")
        nav = m.addMenu("Al cambiar de archivo, empezar en")
        g5 = QActionGroup(self)
        cur_nav = str(self.settings.value("nav/start", "inicio"))
        for key, text in (("inicio", "El principio"), ("ultima", "La última posición vista de ese archivo"),
                          ("relativo", "El mismo tiempo que el archivo anterior"),
                          ("porcentaje", "El mismo porcentaje de la duración")):
            a = nav.addAction(text, lambda k=key: self.settings.setValue("nav/start", k))
            a.setCheckable(True)
            a.setChecked(cur_nav == key)
            g5.addAction(a)
        endm = m.addMenu("Al terminar un vídeo")
        g6 = QActionGroup(self)
        cur_end = str(self.settings.value("playback/at_end", "parar"))
        for key, text in (("parar", "Quedarse en el último fotograma"), ("siguiente", "Pasar al siguiente archivo"),
                          ("repetir", "Repetir el mismo"), ("repetir_lista", "Repetir la lista")):
            a = endm.addAction(text, lambda k=key: self.settings.setValue("playback/at_end", k))
            a.setCheckable(True)
            a.setChecked(cur_end == key)
            g6.addAction(a)
        endm.addSeparator()
        self.photo_secs_act = endm.addAction("Al pasar solo: mostrar las fotos unos segundos…", self._set_photo_secs)
        sib = m.addAction("Al abrir un archivo con «Abrir…», mostrar también los de su carpeta")
        sib.setCheckable(True)
        sib.setChecked(str(self.settings.value("files/siblings", "false")).lower() == "true")
        sib.toggled.connect(lambda on: self.settings.setValue("files/siblings", "true" if on else "false"))
        self.recent_menu2 = m.addMenu("Abrir reciente")
        self.recent_menu2.aboutToShow.connect(lambda: self._fill_recent_menu(self.recent_menu2))
        m.addAction("Ficha técnica", self.toggle_info, "Ctrl+I")
        m.addAction("Verificar integridad del original", self.verify_hash)
        m.addAction("Reparar vídeo o crear copia legible de una grabación…", self.ask_dvr)
        m.addSeparator()
        m.addAction("Salir", self.close, QKeySequence.Quit)
        ed = mb.addMenu("&Edición")
        self.undo_act = ed.addAction(theme.icon("undo-2"), "Deshacer", self.undo_any)
        self.undo_act.setShortcut(QKeySequence.Undo)
        self.redo_act = ed.addAction(theme.icon("redo-2"), "Rehacer", self.redo_any)
        self.redo_act.setShortcuts([QKeySequence("Ctrl+Shift+Z"), QKeySequence.Redo])
        self._undo_buttons()
        ed.addSeparator()
        ed.addAction("Deshacer cambio de ajustes", self.adjust_undo, "Ctrl+Alt+Z")
        ed.addAction("Rehacer cambio de ajustes", self.adjust_redo, "Ctrl+Alt+Shift+Z")

        # Un menú por tarea (0.15.0). «Ver» tenía 45 opciones mezcladas: mirar, reproducir, analizar y comparar.
        v = mb.addMenu("&Ver")
        v.addAction("Buscar comando…", self.command_palette, "Ctrl+Shift+P")
        v.addAction("Centro de tareas…", self.task_center, "Ctrl+Alt+T")
        v.addSeparator()
        # Un solo interruptor de modo (barra superior): sustituye a «Modalidad», «Procesamiento» y
        # «Espacio de trabajo», que eran tres ideas parecidas y ninguna cambiaba lo que se ve.
        um = v.addMenu("Modo")
        self.ui_mode_acts = {}
        g_ui = QActionGroup(self)
        for key, text, sc in (("ver", "Ver: solo mirar, sin análisis ni herramientas del caso", "Ctrl+1"),
                              ("editar", "Editar: recortar, ajustar y exportar con la tarjeta gráfica", "Ctrl+2"),
                              ("pericial", "Pericial: análisis, huella y todas las herramientas", "Ctrl+3")):
            a = um.addAction(text, lambda k=key: self.set_ui_mode(k), sc)
            a.setCheckable(True)
            g_ui.addAction(a)
            self.ui_mode_acts[key] = a
        um.addSeparator()
        um.addAction("¿Qué cambia entre los modos?", self.show_mode_help)
        um.addAction("Restablecer la distribución de los paneles", self.reset_layout)
        self.files_act = v.addAction("Panel de archivos", lambda: self.set_files_visible(not self.files_dock.isVisible()),
                                     "Ctrl+B")
        self.panel_act = QAction("Mostrar panel lateral", self, checkable=True)
        self.panel_act.setShortcut(QKeySequence("P"))
        self.panel_act.setChecked(True)
        self.panel_act.toggled.connect(self.dock.setVisible)
        # el ajuste va DESPUÉS de que el botón y la acción terminen de sincronizarse (si se hace dentro de la
        # misma señal, el botón vuelve a marcar la acción y se entra en un bucle)
        self.panel_act.toggled.connect(lambda on: (self._auto_hidden.discard("right"),
                                                   on and setattr(self, "_panel_pref", "right"),
                                                   on and QTimer.singleShot(
                                                       0, lambda: self._fit_to_screen(prefer="right"))))
        self.panel_act.toggled.connect(self.panel_btn.setChecked)
        self.panel_btn.toggled.connect(self.panel_act.setChecked)
        v.addAction(self.panel_act)
        v.addAction("Ocultar o mostrar los dos paneles", self.toggle_panels, "H")
        self.hist_act = self.histogram_dock.toggleViewAction()
        self.hist_act.setText("Histograma")
        self.hist_act.setShortcut("Ctrl+Alt+I")
        v.addAction(self.hist_act)
        v.addAction("Pantalla completa", self.toggle_fullscreen, "F")
        v.addSeparator()
        v.addAction("Ampliar", lambda: self.view.zoom_in(), "+")
        v.addAction("Reducir", lambda: self.view.zoom_out(), "-")
        v.addAction("Ver la imagen completa", lambda: self.view.reset_view(), "0")
        v.addAction("Tamaño real de la foto (1:1)", self.photo_actual_size)
        v.addAction("Ver la foto a resolución completa", self._full_res_menu)
        self.mag_act = QAction("Lupa de píxeles reales", self, checkable=True)
        self.mag_act.setShortcut("Z")
        self.mag_act.toggled.connect(lambda on: self.view.set_magnifier(on))
        v.addAction(self.mag_act)
        self.aspect_menu = v.addMenu("Proporción de la imagen")
        self.aspect_menu.aboutToShow.connect(self._fill_aspect_menu)
        self._fill_aspect_menu()
        v.addSeparator()
        self.hud_act = QAction("Mostrar datos sobre el vídeo", self, checkable=True)
        self.hud_act.setChecked(self.settings.value("hud", False, bool))
        self.hud_act.toggled.connect(self._toggle_hud)
        v.addAction(self.hud_act)
        self.sub_menu = v.addMenu("Subtítulos")
        self.sub_menu.aboutToShow.connect(self._fill_sub_menu)
        v.addSeparator()
        v.addAction("Línea de tiempo completa", self.timeline.reset_zoom)
        self.ord_act = v.addAction("Línea de tiempo por fotograma (escala uniforme)")
        self.ord_act.setCheckable(True)
        self.ord_act.setToolTip("Cada fotograma ocupa lo mismo en la línea de tiempo, aunque haya saltos de tiempo o "
                                "tiempos repetidos. Desactivado: escala proporcional al tiempo real.")
        self.ord_act.toggled.connect(lambda _on: self._apply_timeline_scale())
        self.jog_act = v.addAction("Jog/Shuttle en la barra de reproducción")
        self.jog_act.setCheckable(True)
        self.jog_act.setChecked(self.jog.isVisible())
        self.jog_act.toggled.connect(self.set_jog_visible)
        v.addSeparator()
        tm = v.addMenu("Tema")
        grp = QActionGroup(self)
        for name, label in theme.THEME_LABELS.items():
            a = QAction(label, self, checkable=True)
            a.setChecked(theme.current_theme() == name)
            a.triggered.connect(lambda _=False, n=name: self.set_theme(n))
            grp.addAction(a)
            tm.addAction(a)
        dm = v.addMenu("Densidad de la interfaz")
        g9 = QActionGroup(self)
        for key, text in DENSITIES:
            a = dm.addAction(text, lambda k=key: self.set_density(k))
            a.setCheckable(True)
            a.setChecked(theme.DENSITY == key)
            g9.addAction(a)
        pm = v.addMenu("Rendimiento")
        g4 = QActionGroup(self)
        from ..services import perf as _perf
        for key in _perf.ORDER:
            prof = _perf.resolve(key)
            text = _perf.LABELS[key] + (f" (ahora: {_perf.auto_profile().label})" if key == "auto" else "")
            a = pm.addAction(text, lambda k=key: self.set_perf_profile(k))
            a.setCheckable(True)
            a.setChecked(self.perf_key == key)
            a.setToolTip(prof.description)
            g4.addAction(a)
        pm.addSeparator()
        hw = QAction("Decodificación por hardware (al reiniciar)", self, checkable=True)
        hw.setChecked(self.settings.value("hwdec", True, bool))
        hw.toggled.connect(lambda val: self.settings.setValue("hwdec", val))
        pm.addAction(hw)
        self.cache_act = pm.addAction("Guardar índices y análisis para volver a abrir más rápido")
        self.cache_act.setCheckable(True)
        from ..services import cache as _cache
        self.cache_act.setChecked(_cache.ENABLED)
        self.cache_act.toggled.connect(self._toggle_cache_persist)
        pm.addAction("Tamaño de la caché y vaciarla…", self.manage_cache)

        pb = mb.addMenu("&Reproducir")
        pb.addAction("Reproducir / pausa (Espacio)", self.toggle_play)
        pb.addAction("Reproducir hacia atrás", self.toggle_reverse, "Ctrl+R")
        self.speed_menu = pb.addMenu("Velocidad de reproducción")
        self.speed_menu.aboutToShow.connect(self._fill_speed_menu)
        self._fill_speed_menu()
        pb.addAction("Cámara lenta mientras se mantiene pulsada S").setEnabled(False)
        pb.addSeparator()
        pb.addAction("Ir a fotograma…", self.focus_frame_box, "Ctrl+G")
        pb.addAction("Ir a un tiempo…", self.goto_time_dialog, "Ctrl+Shift+G")
        pb.addAction("Fotograma clave anterior", lambda: self.goto_key(-1), "Ctrl+Left")
        pb.addAction("Fotograma clave siguiente", lambda: self.goto_key(1), "Ctrl+Right")
        pb.addAction("Capítulo anterior", lambda: self._chapter(-1), "Shift+PgUp")
        pb.addAction("Capítulo siguiente", lambda: self._chapter(1), "Shift+PgDown")
        jm = pb.addMenu("Salto con Mayús + flecha")
        g8 = QActionGroup(self)
        for key, text in self.JUMPS:
            a = jm.addAction(text, lambda k=key: (self.settings.setValue("nav/jump", k), self._jump_tips()))
            a.setCheckable(True)
            a.setChecked(str(self.settings.value("nav/jump", "f10")) == key)
            g8.addAction(a)
        pb.addSeparator()
        pb.addAction("Repetir los últimos segundos (R)", self.instant_replay)
        rp = pb.addMenu("Segundos de la repetición")
        g7 = QActionGroup(self)
        for n in (2, 5, 10, 30):
            a = rp.addAction(f"{n} s", lambda n=n: self.settings.setValue("nav/replay", n))
            a.setCheckable(True)
            a.setChecked(int(float(self.settings.value("nav/replay", 5))) == n)
            g7.addAction(a)
        pb.addSeparator()
        mk = pb.addMenu("Marcadores temporales")
        self.add_marker_act = mk.addAction("Añadir marcador aquí", self.add_marker, "N")
        mk.addAction("Marcador siguiente", lambda: self.marker_step(1), ".")
        mk.addAction("Marcador anterior", lambda: self.marker_step(-1), ",")
        mk.addAction("Volver al punto anterior", self.marker_back, "Backspace")
        mk.addAction("Mostrar el panel de marcadores", self.show_markers)
        mk.addAction("Cronología del archivo actual…", self.show_chronology)

        an = mb.addMenu("A&nalizar")
        # «Analizar archivo» (Ctrl+Mayús+A): el análisis completo es del modo Pericial. El atajo vale en todos
        self.analyze_act = QAction("Analizar archivo (pasa a modo Pericial)", self)
        self.analyze_act.setShortcut("Ctrl+Shift+A")
        self.analyze_act.triggered.connect(lambda: self.set_ui_mode("pericial"))
        self.addAction(self.analyze_act)
        an.addAction(self.analyze_act)
        an.addAction("Medir velocidad o tiempo entre dos fotogramas", self.show_measure)
        an.addSeparator()
        an.addAction("Datos de la cámara: velocidad, GPS y hora…", self.show_telemetry)
        an.addAction("Aclarar matrícula o detalle…", self.clarify_plate)
        an.addSeparator()
        an.addAction("Detectar cambios de escena", self.detect_scenes)
        an.addAction("Cambio de escena siguiente", lambda: self.goto_scene(1), "Alt+PgDown")
        an.addAction("Cambio de escena anterior", lambda: self.goto_scene(-1), "Alt+PgUp")
        an.addSeparator()
        an.addAction("Buscar momentos con movimiento…", self.find_motion)
        an.addAction("Detectar imagen negra", lambda: self.detect_events("black"))
        an.addAction("Detectar imagen congelada", lambda: self.detect_events("freeze"))
        an.addAction("Detectar silencios", lambda: self.detect_events("silence"))
        an.addAction("Lista de eventos detectados…", self.show_events)
        an.addSeparator()
        an.addAction("Congelación siguiente", lambda: self.goto_event("freeze", 1))
        an.addAction("Congelación anterior", lambda: self.goto_event("freeze", -1))
        an.addAction("Discontinuidad (salto de tiempo) siguiente", lambda: self.goto_event("gap", 1))
        an.addAction("Discontinuidad anterior", lambda: self.goto_event("gap", -1))
        self.dup_act = QAction("Avisar de fotogramas repetidos (en pausa)", self, checkable=True)
        self.dup_act.setChecked(self.settings.value("dup_badge", False, bool))
        self.dup_act.setToolTip("Muestra «Repetido» o «Idéntico» junto al tipo de fotograma al avanzar fotograma a "
                                "fotograma. Las marcas rojas de la línea de tiempo se ven siempre.")
        self.dup_act.toggled.connect(self._dup_badge_toggled)
        self._dup_badge_toggled(self.dup_act.isChecked())
        an.addAction(self.dup_act)

        cp = mb.addMenu("&Comparar")
        cp.addAction("Comparar original y ajustada…", self.compare_original, "Ctrl+Alt+C")
        cp.addSeparator()
        cp.addAction("Comparar con otro vídeo…", self.compare_with)
        cp.addAction("Terminar comparación", self.end_compare)
        cp.addSeparator()
        cp.addAction("Comparar cámaras sincronizadas…", self.multicam, "Ctrl+Alt+2")

        # Las mismas opciones que los botones de la barra superior, también en la barra de menús (0.15.0). Son
        # menús aparte con las mismas acciones: en el Mac un menú no puede estar en los dos sitios.
        self._tool_menus = {}
        for key, title, btn in (("editar", "Editar ví&deo", self.edit_btn), ("exportar", "E&xportar", self.exp_btn),
                                ("exportar_foto", "E&xportar", self.photo_btn)):
            top = mb.addMenu(title)
            top.setToolTipsVisible(True)
            top.addActions(btn.menu().actions())
            self._tool_menus[key] = top.menuAction()
        a = audio_root = mb.addMenu("A&udio")
        a.addAction("Silenciar", lambda: self.mute_btn.toggle(), "M")
        a.addAction("Subir volumen", lambda: self.vol.setValue(self.vol.value() + 10), "Ctrl+Up")
        a.addAction("Bajar volumen", lambda: self.vol.setValue(self.vol.value() - 10), "Ctrl+Down")
        self.audio_menu = a.addMenu("Pista de audio")
        self.audio_menu.aboutToShow.connect(self._fill_audio_menu)
        a.addSeparator()
        self.wave_act = QAction(theme.icon("volume-2"), "Mostrar forma de onda en la línea de tiempo", self,
                                checkable=True)
        self.wave_act.setShortcut("Ctrl+Alt+W")
        # activada por defecto y recordada: la onda se calcula en segundo plano al abrir cada archivo con audio
        self.wave_act.setChecked(str(self.settings.value("audio/wave", "true")).lower() == "true")
        self.wave_act.toggled.connect(lambda on: self.settings.setValue("audio/wave", "true" if on else "false"))
        self.wave_act.toggled.connect(self.toggle_wave)
        if hasattr(self, "wave_btn"):
            self.wave_btn.setChecked(self.wave_act.isChecked())
            self.wave_act.toggled.connect(self.wave_btn.setChecked)
        a.addAction(self.wave_act)
        a.addAction("Mejorar la escucha: ruido, voz y ecualizador…", self.show_listen)
        a.addAction("Desfase de audio…", self.set_audio_delay)
        a.addAction("Desfase de subtítulos…", self.set_sub_delay)
        a.addAction("Guardar copia con el desfase de audio aplicado…", self.save_av_offset)
        a.addSeparator()
        a.addAction("Sustituir o añadir audio (copia)…", self.replace_audio)
        a.addAction("Normalizar sonoridad (copia para escuchar)…", self.normalize_audio)
        c = mb.addMenu("Ca&so")
        c.addAction("Gestor de casos…", self.case_manager, "Ctrl+Alt+K")
        c.addAction("Nuevo caso…", self.new_case)
        c.addAction("Abrir carpeta de caso…", self.choose_case)
        c.addAction("Mostrar carpeta del caso", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.case.root))))
        c.addAction("Registro de custodia…", self.show_log)
        c.addAction("Informe del caso…", self.case_report)
        c.addAction("Cronología del archivo actual…", self.show_chronology)
        self.privacy_act = c.addAction("Modo privacidad (sin historial ni recientes)")
        self.privacy_act.setCheckable(True)
        self.privacy_act.setChecked(self.privacy_mode())
        self.privacy_act.toggled.connect(self.set_privacy_mode)
        c.addAction("Continuar la sesión guardada del caso", lambda: self.offer_session_restore() or toast(
            self, "Sesión", "No hay ninguna sesión guardada con archivos disponibles que no estén ya abiertos."))
        c.addSeparator()
        c.addAction("Plantilla de datos impresos…", self.stamp_template)
        c.addAction("Crear manifiesto de derivados…", self.build_manifest)
        c.addAction("Verificar manifiesto de derivados…", self.verify_manifest)
        c.addSeparator()
        self.watch_act = c.addAction("Carpeta vigilada (procesar automáticamente)…", self.watch_folder)
        self._audio_root = audio_root
        # Acciones que necesitan un archivo abierto, y las que solo tienen sentido con vídeo
        need_file = {"Cerrar pestaña", "Ficha técnica", "Verificar integridad del original", "Ampliar", "Reducir",
                     "Ver la imagen completa", "Lupa de píxeles reales", "Comparar original y ajustada…",
                     "Archivo siguiente de la lista", "Archivo anterior de la lista"}  # también con fotos (0.13.4)
        video_only = {"Línea de tiempo completa", "Proporción de la imagen", "Subtítulos",
                      "Reproducir / pausa (Espacio)", "Reproducir hacia atrás", "Velocidad de reproducción",
                      "Ir a fotograma…", "Ir a un tiempo…", "Fotograma clave anterior", "Fotograma clave siguiente",
                      "Capítulo siguiente", "Capítulo anterior", "Repetir los últimos segundos (R)",
                      "Medir velocidad o tiempo entre dos fotogramas", "Datos de la cámara: velocidad, GPS y hora…",
                      "Aclarar matrícula o detalle…",
                      "Detectar cambios de escena", "Cambio de escena siguiente", "Cambio de escena anterior",
                      "Detectar imagen negra", "Detectar imagen congelada", "Detectar silencios",
                      "Buscar momentos con movimiento…",
                      "Lista de eventos detectados…", "Congelación siguiente", "Congelación anterior",
                      "Discontinuidad (salto de tiempo) siguiente", "Discontinuidad anterior",
                      "Comparar con otro vídeo…", "Terminar comparación", "Comparar cámaras sincronizadas…",
                      "Reparar vídeo o crear copia legible de una grabación…"}
        self._file_acts, self._video_acts = [], []
        for menu in (m, v, pb, an, cp):
            for act in menu.actions():
                t = act.text().replace("&", "")
                if t in need_file:
                    self._file_acts.append(act)
                elif t in video_only:
                    self._video_acts.append(act)
        h = mb.addMenu("A&yuda")
        h.addAction(theme.icon("circle-help"), "Ayuda de Visor Pericial (con buscador)", self.show_help, "F1")
        h.addAction("Atajos de teclado", self.show_keys, "?")
        h.addAction("¿Qué es cada cosa? (glosario)", self.show_glossary, "Shift+F1")
        h.addAction("Tipos de fotograma (I, P, B): qué puedo hacer con cada uno…", self.show_frame_types)
        h.addAction("Aceleración por hardware…", self.show_hw)
        h.addSeparator()
        from ..services.diag import Diag
        self.diag = Diag(self, config_dir() / "diagnostico")
        da = h.addAction("Diagnóstico de rendimiento (anónimo)")
        da.setCheckable(True)
        da.setToolTip("Anota tiempos de apertura, fotogramas descartados, decodificador y memoria, sin rutas ni "
                      "imágenes, en la carpeta de configuración (diagnostico). Solo mientras esté marcado.")
        da.toggled.connect(self.diag.set_enabled)
        h.addAction("Abrir la carpeta del diagnóstico", lambda: (self.diag.folder.mkdir(parents=True, exist_ok=True),
                                                               QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.diag.folder)))))
        h.addAction("Registro de errores…", self.show_error_log)
        self.unexpected.connect(self._tell_unexpected, Qt.QueuedConnection)
        errlog.listen(self.unexpected.emit)
        h.addSeparator()
        h.addAction(f"Acerca de {APP_NAME}", self.about)
        self._toggle_hud(self.hud_act.isChecked())

    def _menu_state(self):
        """Menús y panel lateral activos solo cuando tienen sentido (con archivo; vídeo o foto)."""
        has = bool(self.state.path)
        bad = self.state.unreadable
        vid = has and not self.state.is_image and not bad
        for act in getattr(self, "_file_acts", []):
            act.setEnabled(has)
        for act in getattr(self, "_video_acts", []):
            act.setEnabled(vid or (bad and act.text().startswith("Crear copia legible")))
        if hasattr(self, "_audio_root"):
            self._audio_root.setEnabled(vid)
        if hasattr(self, "_tool_menus"):  # Editar vídeo y Exportar: el de vídeo o el de foto, y no en Ver
            tools, img = self.tools_mode(), has and self.state.is_image
            for key, act in self._tool_menus.items():
                act.setVisible(tools and (key == "exportar_foto") == img)
                act.setEnabled(vid if key != "exportar_foto" else img and not bad)
        # marcadores temporales y edición de vídeo: solo con un vídeo abierto (V02, V06)
        if hasattr(self, "add_marker_act"):
            self.add_marker_act.setEnabled(vid)
        if hasattr(self, "markers_panel"):
            self.markers_panel.add_btn.setEnabled(vid)
        if hasattr(self, "edit_btn"):
            self.edit_btn.setEnabled(vid)
        if hasattr(self, "tabs"):
            self.tabs.setEnabled(has)

    # ================================================================== menús del botón derecho
    def _view_menu(self, pos):
        """Menú contextual de la imagen: las acciones más usadas sobre lo que se está viendo."""
        if not self.state.path:
            return
        from PySide6.QtWidgets import QMenu
        m = QMenu(self)
        a = m.addAction(theme.icon("pen-line"), "Anotar…", self.annotate)
        a.setShortcut("Ctrl+Shift+E")
        a.setShortcutContext(Qt.WidgetShortcut)
        if self.state.is_image:
            m.addAction(theme.icon("image"), "Exportar foto tal como se ve…", self.export_photo_view)
        else:
            a = m.addAction(theme.icon("camera"), "Exportar fotograma actual…", self.export_frame)
            a.setShortcut("Ctrl+E")
            a.setShortcutContext(Qt.WidgetShortcut)
            a = m.addAction(theme.icon("camera-repeat"), "Exportar fotograma como el anterior",
                            lambda: self.export_frame_again())
            a.setShortcut("Ctrl+Alt+E")
            a.setShortcutContext(Qt.WidgetShortcut)
            m.addAction("Copiar fotograma, tiempo y PTS", self.copy_time)
            a = m.addAction("Añadir marcador temporal aquí", self.add_marker)
            a.setShortcut("N")
            a.setShortcutContext(Qt.WidgetShortcut)
            if self.ui_mode != "ver":  # en Ver no hay panel de medidas
                m.addAction("Marcar punto A aquí", lambda: self.mark_measure("a")).setShortcut("A")
                m.addAction("Marcar punto B aquí", lambda: self.mark_measure("b")).setShortcut("B")
                m.addAction("Aclarar matrícula o detalle…", self.clarify_plate)
            m.addAction(theme.icon("gauge"), "Analizar archivo", self.analyze_act.trigger)
        lupa = m.addAction("Lupa")
        lupa.setCheckable(True)
        lupa.setChecked(self.mag_btn.isChecked())
        lupa.toggled.connect(self.mag_btn.setChecked)
        m.addAction("Comparar original y ajustada…", self.compare_original)
        m.addAction("Restablecer ajustes y vista", self.reset_adjust)
        m.addSeparator()
        m.addAction("Fijar pestaña", self._pin_tab)
        m.addAction(theme.icon("clipboard-list"), "Ficha técnica…", self.show_info)
        m.exec(self.view.mapToGlobal(pos))

    def _timeline_menu(self, t: float, gpos):
        """Botón derecho sobre la línea de tiempo (0.13.0): marcar el inicio o el final del tramo en ese punto,
        recortar sin pérdida de dos maneras (cada una se explica al dejar el ratón encima), exportar el
        fotograma y añadir un marcador."""
        from ..dialogs.ops_dialogs import CutDialog
        st = self.state
        idx = st.index
        video = bool(st.path) and not st.is_image and len(idx) > 0
        m = QMenu(self)
        m.setToolTipsVisible(True)
        m.setObjectName("timelineMenu")

        def add(text, slot, tip="", enabled=True, icon=None):
            a = m.addAction(theme.icon(icon), text, slot) if icon else m.addAction(text, slot)
            a.setToolTip(tip)
            a.setEnabled(bool(enabled))
            return a

        f = idx.frame_at(t) if video else None
        here = f" ({human_time(idx.times[f])}, fotograma {f})" if video else ""
        add("Ir a este punto" + here, lambda: self.goto_frame(f), enabled=video, icon="crosshair")
        m.addSeparator()
        add("Marcar el inicio del tramo aquí", lambda: self._mark_at("in", f), enabled=video,
            icon="arrow-right-to-line", tip="Lo mismo que la tecla I, pero en el punto donde ha pulsado.")
        add("Marcar el final del tramo aquí", lambda: self._mark_at("out", f), enabled=video,
            icon="arrow-left-to-line", tip="Lo mismo que la tecla O, pero en el punto donde ha pulsado.")
        rng = self._range() if video else None
        add("Quitar el tramo", self.clear_range, enabled=rng, icon="x")
        m.addSeparator()
        smart_ok = bool(rng) and CutDialog.smart_possible(st, rng[0])
        add("Recortar sin pérdida: corte inteligente (exacto)", lambda: self.quick_cut("smart"),
            enabled=smart_ok, icon="scissors", tip=self.CUT_TIPS["smart"] if smart_ok or not rng else
            self.CUT_TIPS["smart"] + "\n\nNo disponible con este vídeo: su formato de compresión no lo permite.")
        add("Recortar sin pérdida: sin recodificar nada", lambda: self.quick_cut("snap"), enabled=rng,
            icon="scissors", tip=self.CUT_TIPS["snap"])
        add("Recortar con más opciones…", self.cut, enabled=rng,
            tip="Abre la ventana de recorte: formato de salida, pistas y forma de empezar el corte.")
        if not rng and video:
            add("(para recortar, arrastre las asas de los extremos o marque inicio y final)", lambda: None,
                enabled=False)
        m.addSeparator()
        add("Exportar este fotograma…", lambda: (self.goto_frame(f), self.export_frame()), enabled=video,
            icon="camera")
        prev = self._frame_export_prefs.get(st.path) if video else None
        add("Exportar este fotograma como el anterior", lambda: (self.goto_frame(f), self.export_frame_again()),
            enabled=video, icon="camera",
            tip=self.AGAIN_TIP if prev else self.AGAIN_TIP + "\n\nEs el primero de este vídeo: se preguntarán "
                                                             "las opciones.")
        add("Añadir un marcador aquí", lambda: (self.goto_frame(f), self.add_marker()), enabled=video, icon="flag")
        self._last_timeline_menu = m
        m.popup(gpos)

    CUT_TIPS = {
        "smart": "Corte inteligente: el vídeo empieza y termina justo en los fotogramas que ha marcado. Para "
                 "conseguirlo se recodifican solo los pocos fotogramas que hay desde el inicio hasta el siguiente "
                 "fotograma clave (y, si hace falta, los del final); todo lo demás se copia tal cual, sin pérdida.",
        "snap": "Sin recodificar nada: se copia todo tal cual, con la calidad idéntica al original y muy rápido. "
                "A cambio, el corte empieza en el fotograma clave anterior al inicio marcado, que puede estar "
                "hasta unos segundos antes.",
    }
    AGAIN_TIP = ("Exporta el fotograma actual con las mismas opciones y en la misma carpeta que el último fotograma "
                 "exportado de ESTE vídeo, sin preguntar nada. Si aún no ha exportado ninguno de este vídeo, se "
                 "preguntan las opciones.")

    def _mark_at(self, key: str, f: int | None):
        """Inicio o final del tramo en el fotograma f (menú de la línea de tiempo)."""
        if f is None:
            return
        self.goto_frame(f)
        (self.mark_in if key == "in" else self.mark_out)()
