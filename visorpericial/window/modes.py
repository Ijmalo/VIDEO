"""Modos Ver, Editar y Pericial: qué se ve en cada uno y cómo se procesa. Parte de la ventana principal (ver
mainwindow.py)."""
from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMessageBox

from .. import operations as ops
from ..ui.feedback import toast
from .common import MOD


class ModesMixin:
    # ================================================================== modo Ver | Pericial (0.11)
    LAYOUT_VERSION = 2  # distribución de paneles de la 0.11 (saveState/restoreState)
    MODE_HELP = (
        "<b>Ver</b>: para mirar fotos y vídeos sin distracciones. Solo se ven la lista de archivos, la imagen y "
        "la barra de reproducción o de la foto. Al abrir un archivo no se calcula nada en segundo plano y la "
        "tarjeta gráfica decodifica y codifica (más rápido).<br><br>"
        "<b>Editar</b>: para recortar, ajustar la imagen, exportar y convertir con agilidad. Se ven el panel "
        "derecho, el editor de anotaciones, las exportaciones y el trabajo en lote, sin marcadores ni caso a la vista. "
        "No se calcula nada al abrir cada archivo: la huella y el índice se calculan cuando se exporta (y quedan "
        "en el registro de custodia). La tarjeta gráfica decodifica y codifica.<br><br>"
        "<b>Pericial</b>: el trabajo de caso. Al abrir cada archivo se calculan la huella SHA-256, el índice "
        "exacto de fotogramas y la cadencia; se ven el panel derecho (Imagen, Archivo, Tramo, Medir), los "
        "marcadores, la ficha técnica, el editor de anotaciones, las exportaciones, el trabajo en lote y el caso. "
        "Las copias se decodifican y codifican por procesador, con resultado reproducible en cualquier "
        "equipo.<br><br>"
        "Siempre por procesador, en los tres modos: el análisis de fotogramas, la exportación de fotogramas, las "
        "huellas, el corte inteligente, los perfiles sin pérdida y los filtros que no existen para la gráfica."
        "<br><br>Cambiar de modo no recarga nada: se conservan archivo, posición, zoom, ajustes y tramos. Cada "
        "anotación del registro de custodia indica el modo en que se hizo.")
    # Menús y acciones que solo existen en modo Pericial (por su texto; los submenús por su título)
    _PERICIAL_MENUS = {"Caso", "Marcadores temporales", "Subtítulos"}
    _TOOL_MENUS = {"Analizar", "Comparar"}  # menús enteros que no están en Ver
    _PERICIAL_ACTIONS = {
        "Ficha técnica", "Verificar integridad del original", "Comparar cámaras sincronizadas…",
        "Línea de tiempo por fotograma (escala uniforme)", "Comparar original y ajustada…", "Histograma",
        "Congelación siguiente", "Congelación anterior", "Discontinuidad (salto de tiempo) siguiente",
        "Discontinuidad anterior", "Comparar con otro vídeo…", "Terminar comparación",
        "Detectar cambios de escena", "Cambio de escena siguiente", "Cambio de escena anterior",
        "Detectar imagen negra", "Detectar imagen congelada", "Lista de eventos detectados…",
        "Mostrar datos sobre el vídeo", "Avisar de fotogramas repetidos (en pausa)", "Mostrar panel lateral",
        "Guardar copia con el desfase de audio aplicado…", "Sustituir o añadir audio (copia)…",
        "Normalizar sonoridad (copia para escuchar)…", "Detectar silencios",
        "Desfase de audio…", "Desfase de subtítulos…", "Deshacer cambio de ajustes", "Rehacer cambio de ajustes",
    }
    # Lo que también se ve en modo Editar (lo de editar y ver la imagen; no lo del caso ni lo que necesita el
    # análisis completo)
    _EDIT_MENUS = {"Subtítulos"}
    _EDIT_ACTIONS = {
        "Ficha técnica", "Comparar original y ajustada…", "Histograma", "Detectar cambios de escena",
        "Cambio de escena siguiente", "Cambio de escena anterior", "Detectar imagen negra",
        "Detectar imagen congelada", "Detectar silencios", "Lista de eventos detectados…", "Mostrar panel lateral",
        "Guardar copia con el desfase de audio aplicado…", "Sustituir o añadir audio (copia)…",
        "Normalizar sonoridad (copia para escuchar)…", "Desfase de audio…", "Desfase de subtítulos…",
        "Deshacer cambio de ajustes", "Rehacer cambio de ajustes", "Comparar con otro vídeo…",
        "Terminar comparación",
    }

    def set_ui_mode(self, mode: str, quiet: bool = False, startup: bool = False):
        """Ver ⇄ Pericial sin recargar nada. El modo decide lo que se ve (_apply_ui_mode), lo que se calcula
        al abrir cada archivo (modalidad) y cómo se procesa (tarjeta gráfica o procesador)."""
        if mode not in ("ver", "editar", "pericial"):
            return
        changed = mode != getattr(self, "ui_mode", None) or startup
        self.ui_mode = mode
        self.settings.setValue("ui/mode", mode)
        per = mode == "pericial"
        for k, b in getattr(self, "mode_btns", {}).items():
            if b.isChecked() != (k == mode):
                b.setChecked(k == mode)
        for k, a in getattr(self, "ui_mode_acts", {}).items():
            a.setChecked(k == mode)
        self.set_work_mode("pericial" if per else "rapido")
        self.set_modality("analisis" if per else "vista")
        if mode != "ver" and getattr(self.state, "path", None) and getattr(self.state, "info", None) is not None:
            self._request_meta(delay_ms=0)
        if mode != "pericial":
            self._auto_hash()
        self._apply_ui_mode(startup=startup)
        if changed and not quiet:
            toast(self, {"pericial": "Modo Pericial", "editar": "Modo Editar", "ver": "Modo Ver"}[mode],
                  {"pericial": "Huella, índice exacto, procesamiento por procesador y todas las herramientas del "
                               "caso.",
                   "editar": "Recortar, ajustar, exportar y convertir con la tarjeta gráfica. Sin análisis "
                             "automáticos: la huella se calcula al exportar.",
                   "ver": f"Solo mirar: sin análisis en segundo plano ni herramientas del caso. {MOD}+2 "
                          f"para editar, {MOD}+3 para Pericial."}[mode])

    def tools_mode(self) -> bool:
        """Editar o Pericial: herramientas de edición y exportación a la vista (U-01)."""
        return getattr(self, "ui_mode", "pericial") in ("editar", "pericial")

    def _left_key(self) -> str:
        return f"ui/{self.ui_mode}/left"

    def _apply_ui_mode(self, startup: bool = False):
        """Lo que se ve en cada modo. Ver: barra superior mínima, solo la lista de archivos a la izquierda,
        sin panel derecho, sin marcadores ni caso. Pericial: todo."""
        if not hasattr(self, "files_dock"):
            return
        per = self.ui_mode == "pericial"
        tools = self.ui_mode != "ver"  # Editar: todo lo de editar y exportar, sin el caso (U-01)
        # barra superior (siempre visible, aunque una distribución guardada la tuviera oculta)
        if not self.isFullScreen():
            self.toolbar.setVisible(True)
        # Editar y Pericial: asas de inicio y final en los extremos de la línea de tiempo para recortar (0.13.0)
        self.timeline.set_edge_handles(tools)
        for a in self._pericial_tb:
            a.setVisible(tools)
        if hasattr(self, "_case_tb"):
            self._case_tb.setVisible(per)
        self._apply_mode()  # botones de vídeo o de foto según lo abierto (y el modo)
        # panel izquierdo: Archivos siempre; Marcadores solo en Pericial
        self.left_tabs.setTabVisible(1, per)
        if not per:
            self.left_tabs.setCurrentIndex(0)
        narrow = (self.screen().availableGeometry().width() if self.screen() else 1600) < 1280
        lv = str(self.settings.value(self._left_key(), "auto"))
        show_left = lv == "true" or (lv == "auto" and not (narrow and tools))
        self.files_dock.setVisible(show_left)
        self.files_btn.setChecked(show_left)
        # panel derecho: en Pericial y Editar siempre visible al entrar; en Ver nunca
        self.panel_act.setEnabled(tools)
        if tools:
            self.dock.show()
            self.panel_act.setChecked(True)
            QTimer.singleShot(0, self._fit_side_panel)
            QTimer.singleShot(0, self._narrow_panels)
        else:
            self.dock.hide()
            self.panel_act.setChecked(False)
            if getattr(self, "histogram_dock", None) is not None:
                self.histogram_dock.hide()
            if getattr(self, "_info_dlg", None) is not None:
                self._info_dlg.hide()
        # barras inferiores y de estado
        self.case_lbl.setVisible(per)
        for w in (self.idx_chip, self.hw_lbl):
            w.setVisible(tools)
        self._update_status_chips()
        if hasattr(self, "photo_bar"):
            self.photo_bar.relayout()
        if getattr(self, "snap_btn", None) is not None:
            self.snap_btn.setVisible(tools)
        if hasattr(self, "transport"):
            self.transport.relayout()  # lecturas opcionales según el modo y el ancho
        if not per and hasattr(self, "dup_chip"):
            self.dup_chip.hide()
        # menús: lo pericial se oculta (y sus atajos dejan de funcionar)
        mb = self.menuBar()
        for top in mb.actions():
            self._mode_menu_visibility(top, self.ui_mode)
        self._menu_state()
        self._auto_hidden.clear()
        self._panels_memo = None  # los paneles son los del modo nuevo, no los que ocultó la tecla H
        QTimer.singleShot(0, self._fit_to_screen)

    def _mode_menu_visibility(self, act: QAction, mode):
        if isinstance(mode, bool):  # compatibilidad: True = Pericial
            mode = "pericial" if mode else "ver"
        per = mode == "pericial"
        edit = mode == "editar"
        text = act.text().replace("&", "")
        menu = act.menu()
        if act in getattr(self, "_tool_menus", {}).values():
            return  # sus acciones son las de los botones de la barra: solo se ve o no el menú (_menu_state)
        if act is getattr(self, "analyze_act", None):
            act.setVisible(not per)  # en Pericial el análisis ya se hace al abrir
            return
        if menu is not None:
            hide = text in self._PERICIAL_MENUS and not per and not (edit and text in self._EDIT_MENUS)
            if text in self._TOOL_MENUS and not (per or edit):
                act.setVisible(False)
                for sub in menu.actions():
                    sub.setVisible(sub is self.analyze_act)  # su atajo vale también en Ver
                return
            act.setVisible(not hide)
            for sub in menu.actions():
                if hide:
                    sub.setVisible(False)
                    if sub.menu() is not None:
                        for x in sub.menu().actions():
                            x.setVisible(False)
                else:
                    self._mode_menu_visibility(sub, mode)
            return
        if text in self._PERICIAL_ACTIONS:
            act.setVisible(per or (edit and text in self._EDIT_ACTIONS))
        elif not act.isSeparator():
            act.setVisible(True)

    def show_mode_help(self):
        QMessageBox.information(self, "Modos Ver, Editar y Pericial", self.MODE_HELP)

    # ================================================================== modalidad, rendimiento y forma de procesar
    def set_modality(self, m: str):
        """Qué se calcula al abrir cada archivo: «vista» (nada en segundo plano) o «analisis» (huella,
        índice exacto y cadencia). Lo decide el modo (set_ui_mode). Al pasar a análisis se lanza lo que
        falte del archivo visible, sin recargar nada."""
        if m not in ("vista", "analisis"):
            return
        self.modality = m
        if m == "analisis":
            st = self.state
            if st.path:
                self.ensure_hash()
                if not st.is_image:
                    if len(st.index) or st.analysis:
                        self.request_analysis(quiet=True)
                    else:
                        self.ensure_index()
        self._update_status_chips()

    def set_perf_profile(self, key: str):
        from ..services import perf
        self.perf_key = key
        self.settings.setValue("perf/profile", key)
        self.strips.budget = perf.resolve(key).cache_bytes
        self.strips.trim(keep=self.state.path)
        self.sched._pump()
        while len(self._views) > self._max_players():  # menos pestañas con reproductor: se liberan las más viejas
            victims = sorted((x for x in self._views if x is not self.view), key=lambda x: x.last_used)
            if not victims:
                break
            self._drop_view(victims[0])
        toast(self, "Rendimiento", f"{perf.LABELS[key]}: {perf.resolve(key).description}")

    def set_work_mode(self, mode: str):
        """Cómo se procesa: «rapido» (tarjeta gráfica) o «pericial» (procesador). Va con el modo."""
        ops.MODE = mode
        self.settings.setValue("work_mode", mode)
