"""F7 · Multicámara, ergonomía y accesibilidad (parte de la ventana principal).

Jog/Shuttle e inversa sin recodificar, espacios de trabajo, ventana siempre dentro del escritorio,
densidades de interfaz, nombres accesibles, paleta de comandos, centro de tareas y comparación multicámara."""
from __future__ import annotations

from PySide6.QtCore import QRect
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QAbstractButton, QApplication, QMessageBox

from .ui.feedback import toast

WORKSPACES = [
    ("reproduccion", "Reproducción (solo el vídeo)"),
    ("analisis", "Análisis (archivos y ficha)"),
    ("imagen", "Imagen (ajustes e histograma)"),
    ("medicion", "Medición (Medir y marcadores)"),
    ("exportacion", "Exportación (tramo)"),
]
DENSITIES = [("compacta", "Compacta"), ("normal", "Normal"), ("ampliada", "Ampliada")]


class F7Mixin:
    # ================================================================== jog/shuttle e inversa
    def _build_jog(self, layout):
        from .ui.jog import JogShuttle
        self.jog = JogShuttle(self)
        self.jog.step.connect(lambda d: self.state.path and not self.state.is_image and self.step(d))
        self.jog.shuttle.connect(self._on_shuttle)
        self.jog.setVisible(str(self.settings.value("ui/jog", "false")).lower() == "true")
        layout.insertWidget(0, self.jog)
        self._reverse = False

    def set_jog_visible(self, on: bool):
        self.jog.setVisible(on)
        self.settings.setValue("ui/jog", "true" if on else "false")
        self.transport.arrange()

    def _direction(self, backward: bool) -> bool:
        try:
            self.p["play-direction"] = "backward" if backward else "forward"
            return True
        except Exception:
            return False

    def _reverse_off(self):
        if getattr(self, "_reverse", False):
            self._reverse = False
            self._direction(False)
            try:
                self.p.speed = self.speed.currentData()
            except Exception:
                pass

    def _on_shuttle(self, sp: float):
        if not self.state.path or self.state.is_image:
            return
        if sp == 0:
            self.p.pause = True
            self._reverse_off()
            self.p.speed = self.speed.currentData()
            return
        if sp < 0:
            if not self._start_reverse():
                return
        else:
            self._reverse_off()
        self.p.speed = abs(sp)
        self.p.pause = False

    def _start_reverse(self) -> bool:
        if not self._direction(True):
            toast(self, "Reproducción inversa", "Este reproductor no admite la reproducción hacia atrás.",
                  level="warn")
            return False
        if not self._reverse and not getattr(self, "_reverse_told", False):
            self._reverse_told = True
            toast(self, "Reproducción inversa", "Se decodifica por bloques desde los fotogramas clave, sin recodificar "
                                                "el original y con memoria limitada. En vídeos de alta resolución o con "
                                                "fotogramas clave muy separados puede ir más lenta que el tiempo real.")
        self._reverse = True
        return True

    def toggle_reverse(self):
        """Ctrl+R: reproducir hacia atrás (o volver a pausa si ya se estaba haciendo)."""
        if not self.state.path or self.state.is_image:
            return
        if self._reverse and not self.p.pause:
            self.p.pause = True
            self._reverse_off()
            return
        if self._start_reverse():
            self.p.pause = False

    def _reverse_tick(self, paused: bool):
        # en pausa se vuelve siempre al sentido normal: pasos, saltos y exportaciones van hacia delante
        if paused and getattr(self, "_reverse", False) and not getattr(self.jog, "_speed", 0):
            self._reverse_off()

    # ================================================================== espacios de trabajo
    def apply_workspace(self, key: str):
        docks = {"panel": self.dock, "files": self.files_dock, "markers": self.markers_dock,
                 "hist": self.histogram_dock}
        if key == "personalizado":
            st = self.settings.value("workspace/custom")
            if st is None:
                QMessageBox.information(self, "Espacios de trabajo", "Aún no hay un espacio personalizado. Coloque los "
                                                                     "paneles a su gusto y use «Guardar el actual como "
                                                                     "personalizado».")
                return
            self.restoreState(st)
            self.panel_act.setChecked(self.dock.isVisible())
            self.ensure_on_screen()
            return
        show = {"reproduccion": set(), "analisis": {"panel", "files"}, "imagen": {"panel", "hist"},
                "medicion": {"panel", "markers"}, "exportacion": {"panel", "files"}}[key]
        for k, d in docks.items():
            d.setVisible(k in show)
        self.panel_act.setChecked("panel" in show)
        tab = {"analisis": 1, "imagen": 0, "medicion": 3, "exportacion": 2}.get(key)
        if tab is not None and not self.state.is_image:
            self.tabs.setCurrentIndex(tab)
        if key == "medicion":
            self.markers_dock.raise_()
        self.settings.setValue("workspace/last", key)
        self.statusBar().showMessage(f"Espacio de trabajo: {dict(WORKSPACES)[key]}", 3000)

    def save_custom_workspace(self):
        self.settings.setValue("workspace/custom", self.saveState())
        toast(self, "Espacio de trabajo", "Guardada la distribución actual como «Personalizado».")

    def ensure_on_screen(self):
        """Si la ventana quedó fuera de todos los monitores (p. ej. se desconectó el segundo), se trae al
        principal y se ajusta a su tamaño."""
        screens = QGuiApplication.screens()
        if not screens:
            return
        fg = self.frameGeometry()
        visible = any(s.availableGeometry().intersected(fg).width() >= 120
                      and s.availableGeometry().intersected(fg).height() >= 80 for s in screens)
        if visible:
            return
        av: QRect = QGuiApplication.primaryScreen().availableGeometry()
        w, h = min(fg.width(), av.width()), min(fg.height(), av.height())
        self.setGeometry(av.x() + (av.width() - w) // 2, av.y() + (av.height() - h) // 2, w, h)

    # ================================================================== accesibilidad
    def set_density(self, key: str):
        self.settings.setValue("ui/density", key)
        QMessageBox.information(self, "Densidad de la interfaz", "La nueva densidad se aplicará al volver a abrir "
                                                                 "el programa.")

    def label_accessibility(self):
        """Nombre accesible para cada botón que solo tiene icono (el lector de pantalla lee su ayuda)."""
        n = 0
        for b in self.findChildren(QAbstractButton):
            if b.accessibleName():
                continue
            name = (b.text().replace("&", "").strip() or b.toolTip().split("\n")[0].split(" (")[0].strip()
                    or {"qt_toolbar_ext_button": "Más botones de la barra", "qt_menubar_ext_button": "Más menús",
                        "qt_tableview_cornerbutton": "Seleccionar toda la tabla"}.get(b.objectName())
                    or ("Borrar el texto" if type(b.parent()).__name__ == "QLineEdit" else ""))
            if name:
                b.setAccessibleName(name)
                n += 1
        return n

    # ================================================================== utilidades
    def command_palette(self):
        from .dialogs.f7_dialogs import CommandPalette
        CommandPalette(self).exec()

    def task_center(self):
        from .dialogs.f7_dialogs import TaskCenterDialog
        TaskCenterDialog(self).exec()

    def multicam(self):
        from .dialogs.f7_dialogs import MultiCamDialog
        if not self.state.path or self.state.is_image or not len(self.state.index):
            QMessageBox.information(self, "Multicámara", "Abra primero el vídeo de la cámara de referencia (A) y "
                                                         "espere a que se lea su índice de fotogramas.")
            return None
        dlg = MultiCamDialog(self)
        self._multicam_dlg = dlg
        dlg.show()
        return dlg

    def copy_time(self):
        if not self.state.path or self.state.is_image or not len(self.state.index):
            return
        from . import media
        i = self.current_frame()
        t = self.state.index.times[i]
        pts = t + media.start_time(self.state.info or {})
        txt = f"Fotograma {i} · {media.human_time(t)} ({t:.6f} s) · PTS {pts:.6f} s"
        QApplication.clipboard().setText(txt)
        self.statusBar().showMessage("Copiado: " + txt, 3000)
