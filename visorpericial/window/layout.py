"""Tamaño y colocación: paneles que se ven, ajuste a la pantalla, tema y pantalla completa. Parte de la ventana
principal (ver mainwindow.py)."""
from __future__ import annotations

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QDockWidget, QToolButton

from ..paths import IS_MAC
from ..ui import theme
from ..ui.feedback import toast


class LayoutMixin:
    # ================================================================== paneles
    def set_files_visible(self, on: bool):
        """Panel izquierdo entero (Archivos y Marcadores). Se recuerda por separado en cada modo."""
        self.files_btn.setChecked(on)
        self._auto_hidden.discard("left")
        if on == self.files_dock.isVisible():
            return
        self.files_dock.setVisible(on)
        self.settings.setValue(self._left_key(), "true" if on else "false")
        if on:
            self._panel_pref = "left"
            QTimer.singleShot(0, lambda: self._fit_to_screen(prefer="left"))

    def toggle_panels(self):
        """Tecla H (0.15.0): oculta los dos paneles para ver la imagen grande y los vuelve a poner. Es pasajero: no
        cambia lo que se recuerda de cada modo."""
        if self.isFullScreen():  # ahí ya no hay paneles
            return
        shown = {k for k, d in (("left", self.files_dock), ("right", self.dock)) if d.isVisible()}
        if shown:
            self._panels_memo = (shown, set(self._auto_hidden))
            self._auto_hidden.clear()  # si no, volverían solos al haber sitio
            back = set()
            self.statusBar().showMessage("Paneles ocultos: pulse H para volver a verlos", 4000)
        else:
            self.statusBar().clearMessage()
            back, self._auto_hidden = getattr(self, "_panels_memo", None) or ({"left", "right"}, set())
            self._panels_memo = None
        if self.ui_mode == "ver":
            back = back - {"right"}
        self.files_dock.setVisible("left" in back)
        self.files_btn.setChecked("left" in back)
        self._set_right_shown("right" in back)
        QTimer.singleShot(0, self._fit_to_screen)
        self._focus_video()

    PANEL_WIDTHS = [264, 280]  # el derecho se queda en lo que necesite su contenido si es más (_fit_side_panel)

    def _narrow_panels(self):
        """Paneles más estrechos (0.15.0). Una sola vez, también si había una distribución guardada: los anchos de
        antes eran los que ponía la aplicación. Después se respeta lo que arrastre el usuario."""
        if self.settings.value("ui/panels_narrow") is None:
            self.settings.setValue("ui/panels_narrow", "1")
            self.resizeDocks([self.files_dock, self.dock], self.PANEL_WIDTHS, Qt.Horizontal)

    def reset_layout(self):
        """Vuelve a la distribución de paneles de fábrica en los dos modos."""
        for k in ("windowState", "ui/ver/left", "ui/editar/left", "ui/pericial/left", "files/visible"):
            self.settings.remove(k)
        if getattr(self, "histogram_dock", None) is not None:
            self.histogram_dock.hide()
        self.resizeDocks([self.files_dock, self.dock], self.PANEL_WIDTHS, Qt.Horizontal)
        self._apply_ui_mode()
        toast(self, "Distribución", "Paneles en su sitio de fábrica.")

    # ================================================================== la ventana siempre cabe (U01)
    def _avail(self):
        """Área útil de la pantalla de la ventana, descontando el marco del sistema."""
        scr = self.screen() or QGuiApplication.primaryScreen()
        av = scr.availableGeometry()
        fg = self.frameGeometry()
        fw, fh = max(0, fg.width() - self.width()), max(0, fg.height() - self.height())
        return av, av.width() - fw, av.height() - fh

    def _min_w(self) -> int:
        lay = self.layout()
        if lay is not None:
            lay.invalidate()  # sin activate(): no se recoloca nada aquí, solo se vuelve a medir
        return self.minimumSizeHint().width()

    def _set_right_shown(self, on: bool):
        """Panel derecho sin tocar la preferencia del usuario (lo usa el ajuste automático)."""
        self.dock.setVisible(on)
        for w in (self.panel_btn, self.panel_act):
            w.blockSignals(True)
            w.setChecked(on)
            w.blockSignals(False)

    def _fit_to_screen(self, prefer: str | None = None):
        """La ventana nunca es mayor que la pantalla (auditoría 0.10.1, U01). Si los dos paneles laterales no
        caben junto al visor, se oculta uno (el que no se acaba de abrir; primero el izquierdo) y se avisa; se
        vuelve a mostrar solo cuando hay sitio otra vez. Después se ajustan tamaño y posición al área útil."""
        if getattr(self, "_fitting", False) or self.isFullScreen() or not hasattr(self, "dock"):
            return
        self._fitting = True
        try:
            av, aw, ah = self._avail()
            panels = {"left": (self.files_dock, lambda on: (self.files_dock.setVisible(on),
                                                             self.files_btn.setChecked(on))),
                      "right": (self.dock, self._set_right_shown)}
            hidden_now = []
            # se oculta primero el que el usuario NO acaba de abrir
            keep = prefer or getattr(self, "_panel_pref", None)
            for k in (["right", "left"] if keep == "left" else ["left", "right"]):
                if self._min_w() <= aw:
                    break
                dock, setter = panels[k]
                if dock.isVisible() and k != prefer:
                    setter(False)
                    self._auto_hidden.add(k)
                    hidden_now.append(k)
            if self._min_w() > aw and prefer and panels[prefer][0].isVisible():
                panels[prefer][1](False)  # ni solo cabe: se queda cerrado
                self._auto_hidden.add(prefer)
                hidden_now.append(prefer)
            if prefer is None:  # ¿hay sitio para volver a mostrar lo que se ocultó automáticamente?
                for k in [k for k in ("right", "left") if k in self._auto_hidden]:
                    if k == "right" and self.ui_mode == "ver":
                        self._auto_hidden.discard(k)
                        continue
                    dock, setter = panels[k]
                    # se estima sin mostrarlo (mostrar y volver a ocultar movía la ventana en cada pasada)
                    extra = max(dock.minimumSizeHint().width(), dock.minimumWidth()) + 8
                    if self._min_w() + extra <= min(aw, self.width()):
                        setter(True)
                        self._auto_hidden.discard(k)
            if hidden_now and self.isVisible():
                names = {"left": "izquierdo (archivos)", "right": "derecho (herramientas)"}
                toast(self, "Paneles", "No caben los dos paneles en esta pantalla: se ha ocultado el panel "
                                       + " y el ".join(names[k] for k in hidden_now)
                                       + ". Vuelve a aparecer cuando haya sitio.", level="info")
            self._clamp_geometry()
        finally:
            self._fitting = False
        # Qt aplica el nuevo mínimo (tras ocultar un panel) un poco después: segunda pasada de tamaño
        QTimer.singleShot(60, self._clamp_geometry)

    def _clamp_geometry(self):
        """Tamaño y posición de la ventana dentro del área útil de su pantalla."""
        if self.isFullScreen() or self.isMaximized() or getattr(self, "_clamping", False):
            return
        self._clamping = True
        try:
            av, aw, ah = self._avail()
            w, h = min(self.width(), aw), min(self.height(), ah)
            if (w, h) != (self.width(), self.height()):
                self.resize(w, h)
            fg = self.frameGeometry()
            x = min(max(fg.x(), av.x()), av.x() + max(0, av.width() - fg.width()))
            y = min(max(fg.y(), av.y()), av.y() + max(0, av.height() - fg.height()))
            if (x, y) != (fg.x(), fg.y()):
                self.move(x, y)
        finally:
            self._clamping = False

    # ================================================================== tema y capas
    def set_theme(self, name: str):
        self.settings.setValue("theme", name)
        theme.apply_theme(QApplication.instance(), name)
        theme.refresh_icons(self)
        self._style_toolbar_ext()
        self.timeline.update()
        self._refresh_welcome()

    def _style_toolbar_ext(self):
        """El botón «más» de la barra (sale cuando algo no cabe) lleva nuestro icono: el de Qt no se veía."""
        for b in self.toolbar.findChildren(QToolButton, "qt_toolbar_ext_button"):
            b.setIcon(theme.icon("chevrons-right", size=12))
            b.setToolTip("Más botones de la barra")

    def _fit_toolbar(self):
        """Los botones con texto pasan a solo icono, de uno en uno, hasta que cabe toda la barra: antes los
        últimos (Exportar, En lote, Caso, paneles y ayuda) desaparecían en ventanas estrechas (0.13.4)."""
        tb = getattr(self, "toolbar", None)
        if tb is None or not hasattr(self, "_tb_shrink") or getattr(self, "_tb_fitting", False):
            return
        # visibles según el modo (no según isHidden: la propia barra oculta los que no le caben)
        on = {id(tb.widgetForAction(a)) for a in tb.actions() if a.isVisible()}
        shown = [b for b in self._tb_shrink if id(b) in on or b in self.mode_btns.values()]
        # anchos de cada botón con y sin texto (se miden una vez por densidad)
        cache = self.__dict__.setdefault("_tb_widths", {})
        self._tb_fitting = True
        try:
            for b in shown:
                k = (id(b), theme.DENSITY)
                if k not in cache:
                    st = b.toolButtonStyle()
                    b.setToolButtonStyle(Qt.ToolButtonIconOnly)
                    b.ensurePolished()
                    small = b.sizeHint().width()
                    b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
                    cache[k] = (small, b.sizeHint().width())
                    b.setToolButtonStyle(st)
            now = sum(cache[(id(b), theme.DENSITY)][b.toolButtonStyle() != Qt.ToolButtonIconOnly] for b in shown)
            full = sum(cache[(id(b), theme.DENSITY)][1] for b in shown)
            over = tb.sizeHint().width() - now + full - tb.width()
            for b in shown:
                small, big = cache[(id(b), theme.DENSITY)]
                want = Qt.ToolButtonIconOnly if over > 0 else Qt.ToolButtonTextBesideIcon
                if over > 0:
                    over -= big - small
                if b.toolButtonStyle() != want:
                    b.setToolButtonStyle(want)
        finally:
            self._tb_fitting = False

    def _toggle_hud(self, on: bool):
        self.settings.setValue("hud", on)
        self.hud.setVisible(bool(self.state.path) and (on or self._tel_shown()))

    def toast_anchor(self):
        """Esquina inferior derecha de la zona de vídeo, en coordenadas de la ventana."""
        r = self.video_area.geometry()
        tl = self.video_area.mapTo(self, r.topLeft() - r.topLeft())
        return tl.x() + r.width(), tl.y() + r.height()

    # ================================================================== pantalla completa
    def _aux_docks(self) -> list:
        """Paneles auxiliares: izquierdo (archivos y marcadores), derecho, histograma y cualquier otro."""
        return [d for d in self.findChildren(QDockWidget) if d.parent() is self]

    def toggle_fullscreen(self):
        """Pantalla completa inmersiva: se ocultan TODOS los paneles auxiliares y al salir vuelven exactamente
        los que estaban, con su pestaña, tamaños y la maximización (antes el izquierdo se quedaba a la vista y
        solo se recordaba el derecho: auditoría 0.10.1, U08)."""
        if self.isFullScreen():
            self.showNormal() if not self._fs_restore.get("max") else self.showMaximized()
            self._restore_after_fullscreen()
        else:
            docks = self._aux_docks()
            self._fs_restore = {"max": self.isMaximized(), "state": self.saveState(self.LAYOUT_VERSION),
                                "docks": [(d, d.isVisible()) for d in docks],
                                "left_tab": self.left_tabs.currentIndex(), "side_tab": self.tabs.currentIndex()}
            self.toolbar.hide()
            self.statusBar().hide()
            for d in docks:
                d.hide()
            if not IS_MAC:
                self.menuBar().hide()
            self.showFullScreen()
            self._fs_icons(True)
        from ..ui.feedback import _relayout
        QTimer.singleShot(150, lambda: _relayout(self))

    def _restore_after_fullscreen(self):
        """Vuelve a poner lo que había antes de la pantalla completa: barras, paneles, pestañas. La usan el
        botón de la aplicación y el del sistema (el verde de macOS; antes este mostraba el panel derecho aunque
        estuviera en modo Ver y dejaba oculto el izquierdo: auditoría 0.11.1, F-10)."""
        self.toolbar.show()
        self.statusBar().show()
        st = self._fs_restore.get("state")
        if st is not None:
            self.restoreState(st, self.LAYOUT_VERSION)
            self.toolbar.setVisible(True)  # la barra con los modos nunca queda oculta (0.13.0)
        for d, on in self._fs_restore.get("docks", []):
            try:
                d.setVisible(on)
            except RuntimeError:
                pass
        self.files_btn.setChecked(self.files_dock.isVisible())
        self._set_right_shown(self.dock.isVisible())
        if "left_tab" in self._fs_restore:
            self.left_tabs.setCurrentIndex(self._fs_restore["left_tab"])
        if "side_tab" in self._fs_restore:
            self.tabs.setCurrentIndex(self._fs_restore["side_tab"])
        if not IS_MAC:
            self.menuBar().show()
        self._fs_icons(False)

    def _fs_icons(self, full: bool):
        name = "minimize" if full else "maximize"
        for b in (self.fs_btn, getattr(self, "photo_fs_btn", None)):
            if b is not None:
                b.setProperty("iconName", name)
                b.setIcon(theme.icon(name))
