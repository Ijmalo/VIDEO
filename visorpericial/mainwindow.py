"""Ventana principal."""
from __future__ import annotations

import os
import re
import shutil
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QSettings, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QActionGroup, QDesktopServices, QFont, QFontMetrics, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (QAbstractSpinBox, QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDockWidget,
                               QFileDialog, QFrame, QListWidget,
                               QGridLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMainWindow, QMenu,
                               QMessageBox, QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSlider, QSpinBox, QStyle, QTableWidget,
                               QTableWidgetItem, QTabBar, QTabWidget, QToolButton, QVBoxLayout, QWidget)

from . import APP_AUTHOR, APP_NAME, APP_SIGNATURE, APP_VERSION, geo, jobs, media, operations as ops, privacy, tools
from .custody import CaseFolder
from .f6_mixin import F6Mixin
from .f7_mixin import DENSITIES, F7Mixin
from .f16_mixin import F16Mixin
from .dialogs.save import ask_dir, ask_file
from .dialogs.info_dialog import InfoDialog
from .dialogs.ops_dialogs import (CutDialog, LogDialog, PhotoDialog, RemuxDialog, finish,
                                  run_with_progress, sanitize_details)
from .dialogs.tools_dialogs import BatchEncodeDialog, BatchRemuxDialog, ExportFrameDialog, JoinDialog, RotateDialog
from .glossary import GLOSSARY, explain, frame_type_tip, frame_types_html
from .hashing import file_hashes, file_sig
from .media import human_size, human_time
from .ui import video_keys
from .ui.decimal_spin import DecimalSpinBox
from .operations import CURVES, levels_filter
from .services import aspect, errlog
from .paths import IS_MAC, config_dir, default_cases_dir
from .player import MpvWidget
from .scrubstrip import StripCache, Strip
from .state import MediaState
from .timeline import Timeline
from .ui import theme
from .ui.feedback import TaskBar, toast
from .ui.menu_button import MenuButton

def _patterns(exts) -> str:
    return " ".join("*" + e for e in sorted(exts))


VIDEO_FILTER = (f"Vídeos e imágenes ({_patterns(media.VIDEO_EXTS | media.IMAGE_EXTS)});;"
                f"Vídeos ({_patterns(media.VIDEO_EXTS)});;"
                f"Fotos e imágenes ({_patterns(media.IMAGE_EXTS)});;"
                "Todos los archivos (*)")

SPEEDS = [0.05, 0.1, 0.25, 0.5, 1.0, 1.5, 2.0, 4.0]
MAX_RECENT = 10
MOD = "Cmd" if IS_MAC else "Ctrl"

SHORTCUTS = [
    ("Reproducción", [("Espacio", "Reproducir / pausa"), ("← / →", "Fotograma anterior / siguiente"),
                      ("Mayús + ← / →", "Salto grande atrás / adelante (10 fotogramas; se cambia en Reproducir)"),
                      (f"{MOD} + ← / →", "Fotograma clave anterior / siguiente"),
                      ("↑ / ↓", "1 segundo adelante / atrás"), ("Inicio / Fin", "Primer / último fotograma"),
                      ("Alt + Re Pág / Av Pág", "Cambio de escena anterior / siguiente"),
                      (f"{MOD}+G", "Ir a un fotograma"), (f"{MOD}+Mayús+G", "Ir a un tiempo (o clic en el tiempo)"),
                      ("M", "Silenciar"),
                      ("J / K / L", "Atrás / pausa / adelante (cada pulsación dobla la velocidad; con K pulsada, "
                                    "fotograma a fotograma)"),
                      (f"{MOD}+L", "Repetir el tramo en bucle"),
                      ("R", "Repetir los últimos segundos y volver al punto"),
                      ("Mantener S", "Cámara lenta mientras se mantiene pulsada"),
                      (f"{MOD}+R", "Reproducir hacia atrás / parar")]),
    ("Marcadores y medición", [("N", "Añadir marcador temporal"), (". / ,", "Marcador siguiente / anterior"),
                               ("Retroceso", "Volver al punto anterior a un salto"),
                               ("A / B", "Marcar puntos de medición"),
                               (f"{MOD}+Alt+C", "Comparar original y ajustada"),
                               (f"{MOD}+Alt+I", "Histograma"),
                               (f"{MOD}+Alt+Z / {MOD}+Alt+Mayús+Z", "Deshacer / rehacer ajustes de imagen"),
                               (f"{MOD}+Alt+2", "Comparar cámaras sincronizadas")]),
    ("Vista", [("F", "Pantalla completa"), ("Esc", "Salir de pantalla completa"),
               ("Rueda", "Ampliar hacia el puntero"), ("Arrastrar", "Mover la imagen ampliada"),
               ("Mayús + arrastrar", "Ampliar una zona"), ("Doble clic", "Ver la imagen completa"),
               ("+ / − / 0", "Ampliar / reducir / ver todo"),
               ("P", "Mostrar / ocultar el panel lateral"),
               ("H", "Ocultar / mostrar los dos paneles, para ver la imagen más grande"),
               ("Z", "Lupa de píxeles reales"), ("Alt + rueda", "Aumento de la lupa"),
               (f"{MOD} + rueda en la línea de tiempo", "Ampliar la línea de tiempo")]),
    ("Trackpad del portátil", [("Pellizcar", "Ampliar / reducir hacia los dedos (imagen y línea de tiempo)"),
                               ("Dos dedos arriba / abajo", "Ampliar / reducir (como la rueda)"),
                               ("Dos dedos a izquierda / derecha", "Fotograma siguiente / anterior (o foto)"),
                               ("Dos dedos en la línea de tiempo", "Desplazar la línea de tiempo ampliada"),
                               ("Doble toque con dos dedos (Mac)", "Ampliar ahí / ver todo"),
                               ("Alt + dos dedos con la lupa", "Aumento de la lupa")]),
    ("Tramo y archivo", [("I / O", "Marcar entrada / salida"), (f"{MOD}+O", "Abrir"),
                         (f"{MOD}+I", "Ficha técnica"), (f"{MOD}+E", "Exportar fotograma"),
                         (f"{MOD}+Alt+E", "Exportar fotograma como el anterior (mismas opciones y carpeta)"),
                         ("Botón derecho en la línea de tiempo", "Marcar inicio o final, recortar, exportar"),
                         (f"{MOD}+K", "Recortar sin pérdida"), (f"{MOD}+Mayús+E", "Anotar la imagen (flechas, textos, ocultaciones)"),
                         (f"Re Pág / Av Pág o {MOD}+Mayús+← / →", "Archivo anterior / siguiente de la lista"),
                         (f"{MOD}+Mayús+P", "Buscar cualquier comando"), (f"{MOD}+Alt+T", "Centro de tareas"),
                         (f"{MOD}+Alt+K", "Gestor de casos"), ("?", "Esta lista de atajos"),
                         ("F1", "Ayuda de la aplicación (con buscador)")]),
    ("Pestañas", [(f"{MOD}+T", "Abrir en una pestaña nueva"), (f"{MOD}+W", "Cerrar la pestaña"),
                  (f"{MOD}+Alt+P", "Fijar la pestaña"),
                  ("Ctrl+Tab / Ctrl+Mayús+Tab", "Pestaña siguiente / anterior")]),
    ("Audio y capítulos", [(f"{MOD} + ↑ / ↓", "Subir / bajar volumen"),
                           ("Mayús + Re Pág / Av Pág", "Capítulo anterior / siguiente")]),
]


def _warm_up(progress=None, cancelled=None):
    """Con la ventana ya a la vista: lo que después se pide a menudo queda listo sin esperar entonces."""
    import platform

    import PIL.Image  # noqa: F401 — la primera foto, el histograma…
    # la letra de Windows no tiene estos símbolos (avisos, «hecho»…): la primera vez se cargan todas las instaladas
    QFontMetrics(QApplication.font()).horizontalAdvance("⚠✓")
    platform.release()      # lo pide el registro de custodia, igual que la versión de FFmpeg
    tools.ffmpeg_version()
    return ops.register_hw_presets()


class SpaceKeyFilter(QObject):
    """La barra espaciadora reproduce o pausa siempre que la ventana principal esté delante: también con el foco
    en la lista de archivos, en un botón o en una pestaña, que antes se quedaban la tecla (0.13.0). No actúa
    mientras se escribe en un campo de texto, con un menú abierto ni con otra ventana delante."""

    TEXT = ("QLineEdit", "QTextEdit", "QPlainTextEdit", "QAbstractSpinBox", "QKeySequenceEdit")

    def __init__(self, win):
        super().__init__(win)
        self.win = win

    def eventFilter(self, obj, e):
        t = e.type()
        if t not in (QEvent.ShortcutOverride, QEvent.KeyPress) or not hasattr(e, "key"):
            return False
        if e.key() != Qt.Key_Space or e.modifiers() & ~Qt.KeypadModifier:
            return False
        w = self.win
        if getattr(w, "_closing", False) or QApplication.activeWindow() is not w \
                or QApplication.activeModalWidget() is not None or QApplication.activePopupWidget() is not None:
            return False
        fw = QApplication.focusWidget()
        if fw is not None and (any(fw.inherits(c) for c in self.TEXT)
                               or (fw.inherits("QComboBox") and fw.isEditable())):
            return False
        if obj is not fw and fw is not None and t == QEvent.KeyPress:
            return False  # el mismo evento llega primero al widget con el foco: se atiende solo una vez
        if t == QEvent.ShortcutOverride:
            e.accept()  # que ningún atajo ni widget se la quede: llegará como pulsación
            return False
        if not e.isAutoRepeat():
            w.space_pressed()
        return True


def _tb(text: str = "", icon: str | None = None, tip: str = "", slot=None, name: str | None = None,
        checkable: bool = False, kind=QToolButton) -> QToolButton:
    b = kind()
    if text:
        b.setText(" " + text)
        b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
    else:
        b.setToolButtonStyle(Qt.ToolButtonIconOnly)
    if icon:
        b.setProperty("iconName", icon)
        b.setIcon(theme.icon(icon, "#ffffff" if name in ("play", "primary") else None))
        b.setIconSize(theme.icon_size())
    if tip:
        b.setToolTip(tip)
        b.setAccessibleName((text or tip.split(" (")[0]).strip())
    if name:
        b.setObjectName(name)
    elif not text:
        b.setObjectName("icon")
    if checkable:
        b.setCheckable(True)
    if slot:
        b.clicked.connect(slot)
    # con el tabulador sí (accesible, con foco visible); con el ratón no, para que después del clic las flechas
    # sigan moviendo el vídeo (auditoría 0.10.1, V07: con NoFocus no se llegaba a ningún botón con Tab)
    b.setFocusPolicy(Qt.TabFocus)
    return b


def _menu_tb(text: str, icon: str, tip: str) -> MenuButton:
    return _tb(text, icon, tip, kind=MenuButton)


class _Transport(QWidget):
    """Barra inferior del vídeo. Nunca obliga a la ventana a ser más ancha que la pantalla (auditoría 0.10.1,
    U01): según el ancho disponible va en una fila, en dos (información arriba; botones y controles abajo) o en
    tres. Las lecturas opcionales (posición del puntero, Δ, tipo de fotograma) se ocultan antes que los
    botones, y la lanzadera (Jog/Shuttle) va siempre en su propia fila plegable."""

    def __init__(self):
        super().__init__()
        self.info_w, self.tr_w, self.rt_w = QWidget(), QWidget(), QWidget()
        self.jog_w: QWidget | None = None
        self.optional: list[tuple[QWidget, object]] = []  # (widget, «¿permitido ahora?»), por prioridad
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(12, 8, 12, 8)
        self.grid.setHorizontalSpacing(8)
        self.grid.setVerticalSpacing(6)
        self._rows = None
        # Preferred (no Ignored): el mínimo de la barra (tres filas, sin lecturas opcionales) cuenta para el
        # mínimo de la ventana, y el ajuste a la pantalla oculta un panel antes que cortar botones (revisión
        # 0.11.0, R07: con los dos paneles al 150 % la barra quedaba en 240 px y se cortaban los controles)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)

    def _w(self, w: QWidget) -> int:
        return w.minimumSizeHint().width()

    def _core(self, w: QWidget) -> int:
        """Ancho mínimo de una parte sin sus lecturas opcionales visibles."""
        n = self._w(w)
        lay = w.layout()
        for o, _ok in self.optional:
            if o.isVisibleTo(self) and o.parentWidget() is w:
                n -= o.width() + (lay.spacing() if lay else 0)
        return n

    def _need(self, rows: int, core: bool = False) -> int:
        f = self._core if core else self._w
        m = self.grid.contentsMargins()
        sp = self.grid.horizontalSpacing()
        i, t, r = f(self.info_w), f(self.tr_w), f(self.rt_w)
        n = {1: i + t + r + 2 * sp, 2: max(i, t + r + sp), 3: max(i, t, r)}[rows]
        return n + m.left() + m.right()

    def minimumSizeHint(self):  # noqa: N802 (API de Qt)
        s = super().minimumSizeHint()
        return QSize(self._need(3, core=True), s.height())

    def set_jog(self, jog: QWidget):
        self.jog_w = jog
        self._rows = None
        self.arrange()

    def arrange(self, rows: int = 1):
        if rows != self._rows:
            self._rows = rows
            for w in (self.info_w, self.tr_w, self.rt_w) + ((self.jog_w,) if self.jog_w else ()):
                self.grid.removeWidget(w)
            for c in range(5):
                self.grid.setColumnStretch(c, 0)
            if rows == 1:
                self.grid.addWidget(self.info_w, 0, 0)
                self.grid.setColumnStretch(1, 1)
                self.grid.addWidget(self.tr_w, 0, 2)
                self.grid.setColumnStretch(3, 1)
                self.grid.addWidget(self.rt_w, 0, 4)
                last = 1
            elif rows == 2:
                self.grid.addWidget(self.info_w, 0, 0, 1, 3, Qt.AlignLeft)
                self.grid.addWidget(self.tr_w, 1, 0, Qt.AlignLeft)
                self.grid.setColumnStretch(1, 1)
                self.grid.addWidget(self.rt_w, 1, 2, Qt.AlignRight)
                last = 2
            else:
                self.grid.addWidget(self.info_w, 0, 0, Qt.AlignLeft)
                self.grid.addWidget(self.tr_w, 1, 0, Qt.AlignLeft)
                self.grid.addWidget(self.rt_w, 2, 0, Qt.AlignLeft)
                self.grid.setColumnStretch(0, 1)
                last = 3
            if self.jog_w is not None:
                # la lanzadera ocupa solo las columnas en uso: con 5 columnas en 2 o 3 filas, Qt sumaba el
                # espaciado de columnas vacías y la fila de botones quedaba más estrecha que su mínimo y los
                # botones se montaban (0.11.1, con la letra en píxeles)
                self.grid.addWidget(self.jog_w, last, 0, 1, {1: 5, 2: 3, 3: 1}[rows], Qt.AlignCenter)
            self.updateGeometry()

    def _plan(self, width: int) -> tuple[int, list[bool]]:
        """Filas y lecturas opcionales visibles para un ancho, calculado SIN tocar los widgets (cambiar la
        visibilidad para medir provocaba un bucle de recolocaciones con escalas de pantalla altas)."""
        m = self.grid.contentsMargins()
        sp = self.grid.horizontalSpacing()
        core = {id(p): self._core(p) for p in (self.info_w, self.tr_w, self.rt_w)}
        extra = {id(p): 0 for p in (self.info_w, self.tr_w, self.rt_w)}

        def need(rows):
            i, t, r = (core[id(p)] + extra[id(p)] for p in (self.info_w, self.tr_w, self.rt_w))
            return {1: i + t + r + 2 * sp, 2: max(i, t + r + sp), 3: max(i, t, r)}[rows] + m.left() + m.right()
        rows = 1 if width >= need(1) else 2 if width >= need(2) else 3
        vis = []
        for o, ok in self.optional:
            parent = o.parentWidget()
            add = o.width() + ((parent.layout().spacing() if parent and parent.layout() else 0))
            if ok() and parent is not None and id(parent) in extra:
                extra[id(parent)] += add
                if need(rows) <= width:
                    vis.append(True)
                    continue
                extra[id(parent)] -= add
            vis.append(False)
        return rows, vis

    def relayout(self, width: int | None = None):
        width = self.width() if width is None else width
        rows, vis = self._plan(width)
        for (o, _ok), v in zip(self.optional, vis):
            if o.isVisibleTo(self) != v:
                o.setVisible(v)
        self.arrange(rows)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.relayout(e.size().width())


class WrapLabel(QLabel):
    """Etiqueta para textos sin espacios (nombres de archivo, rutas, huellas): se parten en varias líneas en
    lugar de salirse del panel y quedar cortados. QLabel solo parte por los espacios, así que se intercalan
    puntos de corte invisibles para mostrarlo; `raw()` devuelve siempre el texto original, que es lo que se
    copia con el botón «Copiar» (al seleccionar a mano se copiarían también los puntos de corte)."""
    ZWSP = "\u200b"

    def __init__(self, text: str = "", group: int = 0, parent=None):
        super().__init__(parent)
        self._group = group  # >0: huella en bloques de `group` caracteres separados por espacios
        self._raw = ""
        self.setWordWrap(True)
        self.setTextFormat(Qt.PlainText)
        self.setMinimumWidth(1)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setText(text)

    def setText(self, text: str):  # noqa: N802 (API de Qt)
        self._raw = text or ""
        t = self._raw
        if self._group and t and all(c in "0123456789abcdefABCDEF" for c in t):
            t = " ".join(t[i:i + self._group] for i in range(0, len(t), self._group))
        elif t:
            out, run = [], 0
            for ch in t:
                out.append(ch)
                run = 0 if ch.isspace() else run + 1
                if ch in "/\\_-.@ ·" or run >= 12:
                    out.append(self.ZWSP)
                    run = 0
            t = "".join(out)
        super().setText(t)

    def raw(self) -> str:
        return self._raw

    def text(self) -> str:  # noqa: D401 (como QLabel.text, sin los puntos de corte ni los bloques)
        return self._raw


def _copy_btn(tip: str, getter) -> QToolButton:
    b = _tb(icon="copy", tip=tip, name="small")
    b.setIconSize(QSize(14, 14))
    b.clicked.connect(lambda: (QApplication.clipboard().setText(getter() or ""), toast(
        b.window(), "Copiado", (getter() or "")[:80])))
    return b


def _section_row(text: str, *widgets) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.addWidget(_section(text))
    row.addStretch(1)
    for w in widgets:
        row.addWidget(w)
    return row


class _PhotoBar(QWidget):
    """Barra inferior de las fotos. Las lecturas opcionales (tamaño, posición del puntero) se muestran solo
    si caben: en una ventana estrecha se ocultan en lugar de obligar a la ventana a ser más ancha."""

    def __init__(self):
        super().__init__()
        self.optional: list[tuple[QWidget, object]] = []  # (lectura, función «¿permitida ahora?»)

    def relayout(self):
        lay = self.layout()
        if lay is None:
            return
        used = lay.minimumSize().width()
        for w, _ok in self.optional:
            if w.isVisibleTo(self):
                used -= w.width() + lay.spacing()
        for w, ok in self.optional:
            v = bool(ok()) and used + w.width() + lay.spacing() <= self.width()
            if v:
                used += w.width() + lay.spacing()
            if w.isVisibleTo(self) != v:  # solo lo que cambia (evita bucles de recolocación)
                w.setVisible(v)

    def minimumSizeHint(self):  # noqa: N802 (API de Qt)
        """El mínimo NO cuenta las lecturas opcionales: si no caben se ocultan (antes las contaba y la barra
        impedía estrechar la ventana: auditoría 0.10.1, U01)."""
        s = super().minimumSizeHint()
        lay = self.layout()
        w = s.width()
        for o, _ok in self.optional:
            if o.isVisibleTo(self):
                w -= o.width() + (lay.spacing() if lay else 0)
        return QSize(max(0, w), s.height())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.relayout()


def _section(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("section")
    return lab


class MainWindow(QMainWindow, F6Mixin, F7Mixin, F16Mixin):
    _recentChecked = Signal(object)  # recientes que ya no están (se comprueban en otro hilo)
    unexpected = Signal()  # ha ocurrido un error que nadie esperaba (puede venir de otro hilo)
    _told_unexpected = -1e9

    def __init__(self, initial: str | list[str] | None = None):
        super().__init__()
        self._recentChecked.connect(self._recent_checked, Qt.QueuedConnection)
        self.setWindowTitle(APP_NAME)
        self.setAcceptDrops(True)
        self._init_undo()
        self.settings = QSettings(str(config_dir() / "settings.ini"), QSettings.IniFormat)
        theme.set_density(str(self.settings.value("ui/density", "normal")))
        theme.apply_theme(QApplication.instance(), self.settings.value("theme", "oscuro"))
        ops.MODE = "pericial" if self.settings.value("work_mode", "rapido") == "pericial" else "rapido"
        ops.SANITIZE = str(self.settings.value("export/sanitize", "false")).lower() in ("true", "1")
        # Modo de la interfaz (0.11): «ver» o «pericial». Decide lo que se ve, lo que se calcula al abrir
        # (modalidad) y cómo se procesa (ops.MODE). Se empieza en el último usado; la primera vez, en Ver.
        # (Antes «workspace/last» lo escribían a la vez la modalidad y los espacios de trabajo, y el programa
        # podía arrancar en un modo que no se había elegido.)
        from .services import cache as idx_cache, perf, scheduler as sched_mod
        _m = str(self.settings.value("ui/mode", "ver"))
        self.ui_mode = _m if _m in ("ver", "editar", "pericial") else "ver"
        self.modality = "analisis" if self.ui_mode == "pericial" else "vista"
        ops.MODE = "pericial" if self.ui_mode == "pericial" else "rapido"
        self.perf_key = str(self.settings.value("perf/profile", "auto") or "auto")
        idx_cache.ENABLED = str(self.settings.value("cache/persist", "true")).lower() not in ("false", "0")
        self.sched = sched_mod.Scheduler(limit=lambda: perf.resolve(self.perf_key).secondary_jobs, parent=self)
        self._gen = 0  # generación del documento visible: los resultados de una anterior se descartan
        self.state = MediaState()
        # «Exportar fotograma como el anterior»: opciones y carpeta del último fotograma exportado DE CADA vídeo
        # (ruta → opciones), mientras la aplicación esté abierta (0.13.0)
        self._frame_export_prefs: dict[str, dict] = {}
        self.tmp = Path(tempfile.mkdtemp(prefix="visorpericial_"))
        self.in_f: int | None = None
        self.out_f: int | None = None
        self._jobs: list = []
        self._info_dlg = None
        self._fs_restore: dict = {}
        self._auto_hidden: set[str] = set()  # paneles ocultados porque no cabían (no es preferencia del usuario)
        self.segments: list[tuple[int, int]] = []
        self.scenes: list[float] = []
        self.events: list[tuple[float, float, str]] = []
        self.meas: dict[str, int | None] = {"a": None, "b": None}
        self.compare_file: str | None = None
        self.aspect = ""  # proporción elegida para el vídeo visible (services/aspect.py); «» = la que indica
        self.case = self._load_case()
        self.case.on_error = self._case_error
        if self.case.error:
            QTimer.singleShot(1200, lambda: self._case_error(self.case.error))
        self.tasks = TaskBar()
        self.marks_editor = None  # editor «Anotar» abierto (uno a la vez)
        self._marks_sha: dict[str, str | None] = {}

        # Un reproductor por pestaña (0.11): al volver a una pestaña su archivo ya está cargado, en el mismo
        # fotograma, zoom y ajustes, y el cambio es inmediato. `self.view` y `self.p` son siempre los de la
        # pestaña visible. Por memoria se mantienen como mucho MAX_PLAYERS; el menos usado recientemente se
        # libera y su pestaña vuelve a cargar el archivo al visitarla.
        from PySide6.QtWidgets import QStackedWidget
        self.view_stack = QStackedWidget()
        self._views: list[MpvWidget] = []
        self._bases: dict[str, float] = {}   # ver _time_base
        self._start_fix: tuple[str, float] | None = None
        self.view = self._new_view()
        self.p = self.view.player
        self.view_stack.addWidget(self.view)

        self._build_central()
        self._build_toolbar()
        self._build_side_panel()
        self._build_files_panel()
        self._build_markers_panel()
        QTimer.singleShot(0, self._apply_mode)
        self._build_menu()
        self._build_status()

        vol = int(self.settings.value("volume", 100))
        self.vol.setValue(vol)
        self.p.volume = vol

        geo = self.settings.value("geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        else:
            self.resize(1440, 900)
        st = self.settings.value("windowState")
        if st is not None:
            # versión 2 = paneles de la 0.11; las distribuciones guardadas por versiones anteriores
            # (paneles sueltos, apilados o movidos) se descartan
            self.restoreState(st, self.LAYOUT_VERSION)
            self.toolbar.setVisible(True)  # la barra con los modos nunca queda oculta (0.13.0)
        self.ensure_on_screen()
        QTimer.singleShot(0, self.label_accessibility)
        # originales conocidos (pestañas, lista y el visible): ninguna salida puede escribir encima
        import weakref
        from .services import guard
        me = weakref.ref(self)

        def _originals():
            w = me()
            if w is None:
                return []
            return ([d.get("path") for d in getattr(w, "docs", [])] + [w.state.path]
                    + [e.path for e in w.files.model.entries])
        self._guard_provider = _originals
        guard.add_provider(_originals)
        # Paneles según el modo (ver _apply_ui_mode). En Pericial el panel derecho se abre siempre visible
        # (0.8.9.1: se leía dock.isVisible() con la ventana sin mostrar y al segundo arranque salía oculto).
        self.set_ui_mode(self.ui_mode, quiet=True, startup=True)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(50)
        self._set_enabled(False)
        self._refresh_welcome()
        if initial:
            self._open_initial([initial] if isinstance(initial, str) else list(initial), time.monotonic() + 1.0)
        self._install_filters()

    def _open_initial(self, files: list[str], until: float):
        """Archivos con los que se arranca: en cuanto el visor puede dibujar, sin una espera fija (0.16.1)."""
        if self.view._ctx is None and time.monotonic() < until and not getattr(self, "_closing", False):
            QTimer.singleShot(10, self, lambda: self._open_initial(files, until))
        elif not getattr(self, "_closing", False):
            self._open_many(files)

    def _install_filters(self):
        """Filtros de eventos de toda la aplicación. Van al final, con la ventana ya construida: montarla genera
        unos 18.000 eventos y cada uno pasaba por ellos en Python (un tercio del arranque; 0.13.5)."""
        from .ui import fit, undo_keys
        fit.install()  # ningún diálogo mayor que la pantalla (U03)
        # Espacio = reproducir/pausa en toda la ventana, tenga el foco quien lo tenga (la lista de archivos o un
        # botón se lo quedaban), salvo mientras se escribe en un campo de texto (0.13.0)
        self._space_filter = undo_keys.add_key_filter(SpaceKeyFilter(self))
        self._undo_keys = undo_keys.install(self, self.undo_any, self.redo_any)

    # ================================================================== reproductores (uno por pestaña)
    MAX_PLAYERS = 8

    def _max_players(self) -> int:
        """Tope de reproductores según el perfil de rendimiento (auditoría de rendimiento 0.11.0: 8 reproductores
        con 200 MiB de caché hacia atrás cada uno suman hasta 1,6 GiB de límites)."""
        from .services import perf
        return max(1, min(self.MAX_PLAYERS, perf.resolve(getattr(self, "perf_key", "auto")).players))

    def _set_back_cache(self, v, active: bool):
        """La pestaña visible conserva 200 MiB de caché hacia atrás (retroceder sin releer); las demás, poca."""
        from .services import perf
        try:
            v.player["demuxer-max-back-bytes"] = (200 * perf.MiB if active else
                                                   perf.resolve(getattr(self, "perf_key", "auto")).back_cache_inactive)
        except Exception:
            pass

    def _new_view(self) -> MpvWidget:
        """Crea un reproductor. Sus señales solo cuentan mientras es el visible."""
        v = MpvWidget(self, hwdec="auto-safe" if self.settings.value("hwdec", True, bool) else "no")
        v.loaded_path = None  # lo último que se le mandó cargar (para saber si al volver ya está listo)
        v.last_used = time.monotonic()
        v.setContextMenuPolicy(Qt.CustomContextMenu)

        def only_visible(slot):
            return lambda *a: slot(*a) if self.view is v else None
        v.customContextMenuRequested.connect(only_visible(self._view_menu))
        v.fileDropped.connect(only_visible(self._drop_one))
        v.swipeStep.connect(only_visible(self._swipe_step))
        v.zoomChanged.connect(only_visible(self._zoom_changed))
        v.seekSettled.connect(only_visible(self._seek_settled), Qt.QueuedConnection)
        v.pauseChanged.connect(only_visible(self._tick), Qt.QueuedConnection)  # el refresco en pausa es lento
        v.magnifierChanged.connect(only_visible(lambda on: self._mag_changed(on)))
        self._views.append(v)
        return v

    def _use_view(self, v: MpvWidget):
        """Pasa a mostrar el reproductor `v` (el de la pestaña elegida). El anterior se pausa y conserva su
        archivo, posición y zoom; los ajustes globales (volumen, silencio, velocidad) pasan al nuevo."""
        if v is self.view:
            return
        old = self.view
        try:
            old.player.pause = True
            if getattr(self, "compare_file", None):
                old.player["lavfi-complex"] = ""  # la comparación es de la pestaña que se deja
                # sin la composición, ese reproductor se queda sin imagen: al volver se carga de nuevo el
                # archivo en su punto (0.13.4: la pestaña quedaba en negro)
                old.loaded_path = None
        except Exception:
            pass
        old.set_magnifier(False)
        if self.view_stack.indexOf(v) < 0:
            self.view_stack.addWidget(v)
        self.view = v
        self.p = v.player
        v.last_used = time.monotonic()
        self._set_back_cache(old, False)
        self._set_back_cache(v, True)
        self.view_stack.setCurrentWidget(v)
        self.hud.setParent(v)
        self.hud.move(12, 12)
        try:
            self.p.volume = self.vol.value()
            self.p.mute = self.mute_btn.isChecked()
            self.p.speed = self.speed.currentData() or 1.0
        except Exception:
            pass
        if self.mag_btn.isChecked():
            v.set_magnifier(True)

    def _drop_view(self, v: MpvWidget | None):
        """Libera un reproductor (pestaña cerrada o expulsado por el límite de memoria)."""
        if v is None or v is self.view or v not in self._views:
            return
        self._views.remove(v)
        for d in self.docs:
            if d.get("view") is v:
                d["view"] = None
        self.view_stack.removeWidget(v)
        v.shutdown()
        v.deleteLater()

    def _view_for_doc(self, i: int) -> MpvWidget:
        """Reproductor de la pestaña `i`: el suyo si lo tiene; si no, uno nuevo (o el visible si la pestaña
        actual se queda sin él). Respeta MAX_PLAYERS liberando el menos usado."""
        d = self.docs[i]
        v = d.get("view")
        if v is not None and v in self._views:
            return v
        used = {id(x.get("view")) for x in self.docs if x.get("view") is not None}
        free = [x for x in self._views if id(x) not in used]
        if free:
            v = free[0]
        else:
            if len(self._views) >= self._max_players():
                victims = sorted((x for x in self._views if x is not self.view), key=lambda x: x.last_used)
                if victims:
                    self._drop_view(victims[0])
            v = self._new_view()
            self.view_stack.addWidget(v)
        v.loaded_path = None
        d["view"] = v
        return v

    def _loadfile(self, path: str, **kw):
        """loadfile en el reproductor visible, anotando qué tiene cargado."""
        self.view.loaded_path = path
        self.view.set_blank(False)
        if getattr(self, "diag", None) is not None:
            self.diag.on_load(path, self.view)
        try:  # «start» va en los tiempos del índice (ver _time_base)
            if self._bases.get(path):
                kw["start"] = f"{max(0.0, float(kw['start']) + self._bases[path]):.6f}"
        except (KeyError, ValueError):  # sin inicio, o en porcentaje
            pass
        try:  # la primera vez aún no se sabe: se corrige en cuanto se sepa (ver _tick)
            self._start_fix = (path, float(kw["start"])) if path not in self._bases else None
        except (KeyError, ValueError):
            self._start_fix = None
        self.p.loadfile(path, **kw)

    # ================================================================== construcción
    def _build_central(self):
        central = QWidget()
        v = QVBoxLayout(central)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        # zona de vídeo con capas: visor, pantalla de inicio y datos sobre el vídeo
        self.video_area = QWidget()
        # los avisos siguen a la esquina del visor también cuando cambia sin cambiar la ventana (al mostrar u
        # ocultar un panel; auditoría 0.11.1, U-02)
        from .ui.feedback import ToastAnchorWatcher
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
        QTimer.singleShot(1500, self, lambda: jobs.start(
            _warm_up, on_done=lambda _r: self.case.note_opened()))
        from .services import perf as _perf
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

    def _build_welcome(self) -> QWidget:
        w = QWidget()
        w.setObjectName("welcome")
        w.setAttribute(Qt.WA_StyledBackground, True)
        outer = QVBoxLayout(w)
        outer.addStretch(1)
        card = QFrame()
        card.setObjectName("card")
        card.setMaximumWidth(520)  # se estrecha en pantallas pequeñas (U01)
        card.setMinimumWidth(300)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(24, 24, 24, 24)
        cl.setSpacing(12)
        title = QLabel(f"<span style='font-size:{theme.FONT_L + 5}px;font-weight:600'>{APP_NAME}</span>")
        cl.addWidget(title)
        sub = QLabel("Arrastre aquí un vídeo o una fotografía, o ábralo desde el botón.")
        sub.setObjectName("muted")
        sub.setWordWrap(True)
        cl.addWidget(sub)
        b = QPushButton("  Abrir archivo…")
        b.setObjectName("primary")
        b.setIcon(theme.icon("folder-open", "#ffffff"))
        b.setProperty("iconName", "folder-open")
        b.clicked.connect(lambda: self.choose_file())
        cl.addWidget(b)
        cl.addSpacing(8)
        cl.addWidget(_section("Recientes"))
        self.recent_box = QVBoxLayout()
        self.recent_box.setSpacing(2)
        cl.addLayout(self.recent_box)
        cl.addSpacing(8)
        cl.addWidget(_section("Caso activo"))
        row = QHBoxLayout()
        self.welcome_case = QLabel()
        self.welcome_case.setObjectName("muted")
        self.welcome_case.setWordWrap(True)
        row.addWidget(self.welcome_case, 1)
        ch = QPushButton("Cambiar…")
        ch.clicked.connect(self.choose_case)
        row.addWidget(ch)
        cl.addLayout(row)
        hl = QHBoxLayout()
        hl.addStretch(1)
        hl.addWidget(card)
        hl.addStretch(1)
        outer.addLayout(hl)
        outer.addStretch(2)
        # con desplazamiento: en pantallas bajas (1366×768 al 125-150 %) la bienvenida obligaba a la ventana
        # a ser más alta que la pantalla (U01)
        sa = QScrollArea()
        sa.setObjectName("welcomeScroll")
        sa.setFrameShape(QFrame.NoFrame)
        sa.setWidgetResizable(True)
        sa.setWidget(w)
        return sa

    def _check_recent(self, paths: list[str]):
        if not paths or getattr(self, "_recent_checking", False):
            return
        self._recent_checking = True
        sig = self._recentChecked

        def look():
            gone = {p for p in paths if not os.path.isfile(p)}
            try:
                sig.emit(gone)
            except RuntimeError:  # la ventana ya se cerró
                pass
        # hilo «daemon» y no jobs.start: si la unidad de red no contesta, no retrasa el cierre del programa
        threading.Thread(target=look, name="recientes", daemon=True).start()

    def _open_recent(self, path: str):
        if Path(path).is_file():
            self.open_file(path)
        else:
            self.statusBar().showMessage(f"No se encuentra el archivo: {Path(path).name}", 5000)
            self._check_recent(self._recent())

    def _recent_checked(self, gone: set):
        self._recent_checking = False
        if not getattr(self, "_closing", False) and gone != self._recent_gone:
            self._recent_gone = gone
            self._refresh_welcome()

    def _refresh_welcome(self):
        while self.recent_box.count():
            it = self.recent_box.takeAt(0)
            old = it.widget()
            if old is not None:
                old.hide()  # fuera de la vista ya (deleteLater espera al bucle de eventos)
                old.setParent(None)
                old.deleteLater()
        priv = self.privacy_mode()
        # si los archivos siguen ahí se mira en segundo plano: un reciente en una unidad de red desconectada
        # podía parar el arranque varios segundos (0.13.4). Los que falten se quitan en cuanto se sabe.
        gone = self.__dict__.setdefault("_recent_gone", set())
        allr = [] if priv else self._recent()
        recent = [r for r in allr if r not in gone][:6]
        self._check_recent(allr)
        if priv:
            lab = QLabel("Modo privacidad: los archivos recientes no se muestran.")
            lab.setObjectName("muted")
            self.recent_box.addWidget(lab)
        elif not recent:
            lab = QLabel("Todavía no hay archivos recientes.")
            lab.setObjectName("muted")
            self.recent_box.addWidget(lab)
        for r in recent:
            b = QToolButton()
            b.setText(f"{Path(r).name}   ·   {Path(r).parent}")
            b.setIcon(theme.icon("file-image" if media.is_image(r) else "file-video", size=16))
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            b.setToolTip(r)
            b.setStyleSheet("text-align:left")
            b.clicked.connect(lambda _=False, path=r: self._open_recent(path))
            self.recent_box.addWidget(b)
        # en modo privacidad, sin rutas a la vista (al compartir pantalla): solo el nombre del caso (U09)
        self.welcome_case.setText(Path(str(self.case.root)).name if priv else str(self.case.root))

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
        from .dialogs.ops_dialogs import set_sanitize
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

    def _build_files_panel(self):
        """Panel izquierdo ÚNICO con pestañas «Archivos» y «Marcadores». Un solo botón (y Ctrl+B) lo oculta
        entero; antes eran dos paneles sueltos y el botón solo ocultaba el de archivos. No se puede soltar
        ni mover: así no quedan distribuciones a medias guardadas de una versión a otra."""
        from .library.markers_panel import MarkersPanel
        from .library.panel import FilesPanel
        dock = QDockWidget("", self)
        dock.setObjectName("left_dock")
        dock.setTitleBarWidget(QWidget())
        dock.setFeatures(QDockWidget.NoDockWidgetFeatures)
        # se pide cada vez (theme.icon la guarda): así cambia con el tema
        self.files = FilesPanel(self.sched, self.settings, self, icon_fn=lambda e: theme.icon(
            "file-image" if e.kind == "foto" else "file-video", size=16))
        self.files.openRequested.connect(self.open_entry)
        self.markers_panel = MarkersPanel(self)
        self.markers_panel.addRequested.connect(self.add_marker)
        self.markers_panel.openRequested.connect(self.go_marker)
        self.markers_panel.backRequested.connect(self.marker_back)
        self.markers_panel.chronologyRequested.connect(self.show_chronology)
        self.markers_panel.changed.connect(self._markers_changed)
        self.left_tabs = QTabWidget()
        self.left_tabs.setDocumentMode(True)
        self.left_tabs.addTab(self.files, "Archivos")
        self.left_tabs.addTab(self.markers_panel, "Marcadores")
        panel = QWidget()
        panel.setObjectName("panel")
        panel.setAttribute(Qt.WA_StyledBackground, True)
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(0, 4, 0, 0)
        pl.addWidget(self.left_tabs)
        panel.setMinimumWidth(220)  # mínimo explícito: el contenido no obliga a ensanchar la ventana
        dock.setWidget(panel)
        dock.setMinimumWidth(220)
        self.files_dock = dock
        self.markers_dock = dock  # el mismo panel (pestaña «Marcadores»)
        self.addDockWidget(Qt.LeftDockWidgetArea, dock)
        dock.visibilityChanged.connect(lambda _on: self.files_btn.setChecked(dock.isVisible()))
        self.files_btn.clicked.connect(lambda on: self.set_files_visible(on))

    def show_markers(self):
        """Muestra el panel izquierdo en la pestaña «Marcadores» (solo en modo Pericial)."""
        if self.ui_mode != "pericial":
            self.set_ui_mode("pericial")
        self.set_files_visible(True)
        self.left_tabs.setCurrentWidget(self.markers_panel)

    def _build_markers_panel(self):
        """Marcadores (F5): el almacén y el estado del caso. Su lista va en la pestaña «Marcadores» del
        panel izquierdo (ver _build_files_panel)."""
        from .library.markers import MarkerStore
        self.marker_store = MarkerStore(self.case.root)
        self._mk_prev = self._markers_snapshot()
        self.markers_panel.set_store(self.marker_store)
        self._marker_back: list[tuple[str, float]] = []
        from .library.case_state import CaseState
        self.case_state = CaseState(self.case.root)
        self.files.model.classify_hook = lambda e: self.case_state.apply(e)
        self.files.model.classified.connect(self._store_classification)
        self._case_state_problems()
        self.timeline.thumb_fn = self._timeline_thumb
        self._reload_measures()
        self._reload_work()
        self._build_histogram_dock()
        self._remember_case(str(self.case.root))
        self._session_timer = QTimer(self)
        self._session_timer.setInterval(60_000)
        self._session_timer.timeout.connect(self.keep_work)
        self._session_timer.timeout.connect(self.save_session)
        self._session_timer.start()

    def _timeline_thumb(self, t: float):
        s = self.strips.get(self.state.path) if self.state.path else None
        if s is None:
            return None, ""
        img = s.image_near(t)
        return img, "Vista previa aproximada (tira de miniaturas), no el fotograma exacto"

    def _reload_markers(self):
        from .library.markers import MarkerStore
        if not hasattr(self, "markers_panel"):
            return
        self.marker_store = MarkerStore(self.case.root)
        self._mk_prev = self._markers_snapshot()
        self.markers_panel.set_store(self.marker_store)
        from .library.case_state import CaseState
        self.case_state = CaseState(self.case.root)
        for e in self.files.model.entries:  # la clasificación es de cada caso (apply parte de cero, nota incluida)
            self.case_state.apply(e)
            self.files.model.touch(e)
        self._case_state_problems()
        self._reload_measures()
        self._reload_work()
        self._markers_changed()

    def _store_classification(self, e):
        if not self.case_state.store(e) and self.case_state.last_error:
            toast(self, "Clasificación", self.case_state.last_error, level="warn", timeout_ms=0)

    def _case_state_problems(self):
        for p in self.case_state.problems:
            QTimer.singleShot(0, lambda m=p: toast(self, "Datos del caso", m, level="warn", timeout_ms=0))

    def _markers_changed(self):
        if not hasattr(self, "marker_store"):
            return
        self._markers_undo_note()
        ms = self.marker_store.for_path(self.state.path) if self.state.path and not self.state.is_image else []
        self.timeline.set_user_markers([(m.t, "#FF3B30" if m.mismatch else m.colour,
                                         ("⚠ " + m.name + " (identidad incompatible)") if m.mismatch else m.name)
                                        for m in ms])
        paths = {}
        for m in self.marker_store.items:
            k = os.path.abspath(m.path)
            paths[k] = paths.get(k, 0) + 1
        model = self.files.model
        for e in model.entries:
            n = paths.get(os.path.abspath(e.path), 0)
            if (e.markers or 0) != n:
                e.markers = n
                model.touch(e)
        self.markers_panel.set_current_path(self.state.path)
        self._refresh_meas_list()

    def add_marker(self):
        """Marcador temporal en el instante actual (N). Se puede renombrar, clasificar y comentar en el panel."""
        from .library.markers import TemporalMarker
        if not self.state.path or self.state.is_image:
            self.statusBar().showMessage("Los marcadores temporales se ponen en un vídeo", 3000)
            return
        idx = self.state.index
        i = self.current_frame()
        t = self._target_time()
        if t is None:
            return
        if 0 <= i < len(idx):
            t = idx.times[i]
        info = self.state.info or {}
        m = TemporalMarker(path=self.state.path, t=float(t), ordinal=i if 0 <= i < len(idx) else None,
                           pts=round(t + media.start_time(info), 6), sha256=self.sha_of(self.state.path),
                           sig=self.state.file_sig, exact_index=bool(getattr(idx, "exact", False)))
        self.marker_store.add(m)
        self.markers_panel.refresh()
        self._markers_changed()
        self.statusBar().showMessage(f"Marcador «{m.name}» en {human_time(m.t)}"
                                     + (" (provisional)" if m.provisional else ""), 4000)

    def go_marker(self, m):
        """Abre el archivo del marcador en su instante; «Volver» regresa al punto anterior."""
        if self.state.path:
            self._marker_back.append((self.state.path, self._target_time() or 0.0))
            self.markers_panel.back_btn.setEnabled(True)
        self._goto_file_time(m.path, m.t)

    def _goto_file_time(self, path: str, t: float):
        if not Path(path).is_file():
            QMessageBox.information(self, "Marcadores", f"El archivo ya no está disponible:\n{path}")
            return
        if self.state.path and os.path.abspath(self.state.path) == os.path.abspath(path):
            self._pause_for_step()
            self.seek_abs(t)
            return
        e = self.files.model.by_path(path)
        if e is not None:
            self.open_entry(e, start_t=t)
        else:
            self.open_file(path, new_tab=False, start_t=t)

    def marker_back(self):
        if not self._marker_back:
            return
        path, t = self._marker_back.pop()
        self.markers_panel.back_btn.setEnabled(bool(self._marker_back))
        self._goto_file_time(path, t)

    def marker_step(self, d: int):
        if not self.state.path or self.state.is_image:
            return
        t = self._target_time() or 0.0
        ms = self.marker_store.for_path(self.state.path)
        cand = [m for m in ms if (m.t > t + 1e-4 if d > 0 else m.t < t - 1e-4)]
        if not cand:
            self.statusBar().showMessage("No hay más marcadores en esa dirección", 2500)
            return
        m = cand[0] if d > 0 else cand[-1]
        self._pause_for_step()
        self.seek_abs(m.t)
        self.statusBar().showMessage(f"Marcador «{m.name}» · {human_time(m.t)}", 3000)

    def _apply_timeline_scale(self):
        on = getattr(self, "ord_act", None) is not None and self.ord_act.isChecked()
        idx = self.state.index
        self.timeline.set_ordinal_scale(list(idx.times) if on and self.state.path and not self.state.is_image
                                        and len(idx) > 1 else None)

    def _verify_markers(self):
        self._apply_timeline_scale()
        if not hasattr(self, "marker_store") or not self.state.path or self.state.is_image:
            return
        idx = self.state.index
        self.marker_store.verify(self.state.path, self.sha_of(self.state.path), self.state.file_sig,
                                 bool(getattr(idx, "exact", False)), list(idx.times) if len(idx) else None)
        self.markers_panel.refresh()
        self._markers_changed()

    def show_chronology(self):
        from .dialogs.f5_dialogs import ChronologyDialog
        if not self.state.path or self.state.is_image:
            QMessageBox.information(self, "Cronología", "Abra el vídeo cuya cronología quiere ver.")
            return
        if not self.marker_store.for_path(self.state.path):
            QMessageBox.information(self, "Cronología", "Este archivo no tiene marcadores. Añádalos con N.")
            return
        ChronologyDialog(self, self.marker_store, self.state.path).exec()

    def privacy_mode(self) -> bool:
        on = str(self.settings.value("privacy/on", "false")).lower() == "true"
        privacy.ON = on  # el resto de la interfaz (lista, marcadores, ayudas) pregunta a `privacy`
        return on

    def set_privacy_mode(self, on: bool):
        """Modo privacidad: no guarda historial ni recientes y oculta rutas en la barra de título."""
        self.settings.setValue("privacy/on", "true" if on else "false")
        privacy.ON = bool(on)
        if on and getattr(self, "case_state", None) is not None and not self.case_state.clear_history():
            toast(self, "Modo privacidad", "El historial del caso no se borró: "
                  + (self.case_state.hist_problem or self.case_state.last_error or "error desconocido"), level="warn")
        self.statusBar().showMessage("Modo privacidad " + ("activado: no se guarda historial ni recientes"
                                                           if on else "desactivado"), 4000)
        # lo que ya estaba a la vista se rehace al momento (U09): bienvenida, caso, carpeta del archivo
        self._refresh_welcome()
        self._update_case_lbl()
        if self.state.path:
            self.file_dir.setText("(carpeta oculta: modo privacidad)" if on else str(Path(self.state.path).parent))
        # ayudas de pestañas, lista y marcadores (R08): se rehacen las que ya existían
        for i in range(min(len(self.docs), self.doc_tabs.count())):
            self._set_tab_look(i)
        self.files.privacy_changed()
        self.markers_panel.refresh()

    def contact_sheet(self):
        from .dialogs.f5_dialogs import ContactSheetDialog
        ContactSheetDialog(self).exec()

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

    # ------------------------------------------------------------------ la ventana siempre cabe (U01)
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
        from .dialogs.f6_dialogs import HistogramPanel, LevelsHistogram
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
        from .services import perf as _perf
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
        from .services import cache as _cache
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
        from .services.diag import Diag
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

    def _build_status(self):
        from .ui.status_bar import StatusBar
        sb = StatusBar(APP_SIGNATURE, f"{APP_NAME} {APP_VERSION}\nAutor: {APP_AUTHOR}", self)
        self.setStatusBar(sb)
        sb.setSizeGripEnabled(False)
        self.case_lbl = QLabel()
        sb.addWidget(self.case_lbl, 1)
        self.hw_lbl = QLabel("")
        self.hw_lbl.setCursor(Qt.PointingHandCursor)
        self.hw_lbl.mousePressEvent = lambda _e: self.show_hw()
        # estado del archivo visible: verificación del índice (vídeo) y aviso si la vista tiene ajustes.
        # El modo ya no va aquí (está en la barra superior) ni la posición del puntero o el zoom, que
        # cambiaban de ancho con cada movimiento y hacían temblar toda la barra (ahora en la barra inferior,
        # con ancho fijo).
        self.idx_chip = QLabel("")
        self.idx_chip.setObjectName("chip")
        self.adj_chip = QLabel("")
        self.adj_chip.setObjectName("chip")
        sb.addPermanentWidget(self.idx_chip)
        sb.addPermanentWidget(self.adj_chip)
        self.watch_lbl = QLabel("")
        self.watch_lbl.setCursor(Qt.PointingHandCursor)
        self.watch_lbl.mousePressEvent = lambda _e: self.watch_folder()
        self.watch_lbl.hide()
        sb.addPermanentWidget(self.watch_lbl)
        sb.addPermanentWidget(self.tasks)
        # historial de avisos: los avisos son discretos y se retiran solos, pero ninguno se pierde
        self.avisos_btn = QToolButton()
        self.avisos_btn.setObjectName("small")
        self.avisos_btn.setIcon(theme.icon("bell", size=14))
        self.avisos_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.avisos_btn.setToolTip("Avisos de esta sesión")
        self.avisos_btn.clicked.connect(self.show_avisos)
        sb.messageChanged.connect(self._status_to_avisos)  # los mensajes de la barra también quedan anotados
        sb.addPermanentWidget(self.avisos_btn)
        self.hw_lbl.setContentsMargins(0, 0, 8, 0)  # que el texto no quede pegado al borde de la ventana
        sb.addPermanentWidget(self.hw_lbl)
        self._update_case_lbl()
        self._update_status_chips()

    # ================================================================== deshacer (Ctrl+Z en toda la ventana)
    # Cada cambio que se hace en la ventana (tramo A–B, segmentos, marcadores, ajustes de imagen, lista de
    # archivos) deja una entrada; Ctrl+Z la deshace y Ctrl+Mayús+Z la rehace. Los campos de texto conservan su
    # propio deshacer, y el editor de marcas el suyo.
    _UNDOABLE = {"mark_in": "Punto A", "mark_out": "Punto B", "clear_range": "Quitar tramo A–B",
                 "_range_dragged": "Mover tramo A–B", "add_segment": "Añadir segmento",
                 "remove_segment": "Quitar segmento", "invert_segments": "Invertir tramos",
                 "split_segments": "Dividir en tramos", "import_segments": "Importar tramos",
                 "_set_segments_from_times": "Tramos", "_segment_edit": "Editar segmento",
                 "_segment_delete": "Quitar segmento"}

    def _init_undo(self):
        self._undo_stack: list[dict] = []
        self._redo_stack: list[dict] = []
        self._undo_busy = False
        self._undo_depth = 0
        self._mk_prev = None
        for name, label in self._UNDOABLE.items():
            fn = getattr(self, name, None)
            if fn is not None:
                setattr(self, name, self._undoable(fn, label))

    def _range_snapshot(self):
        return (self.state.path if hasattr(self, "state") else None, getattr(self, "in_f", None),
                getattr(self, "out_f", None), tuple(getattr(self, "segments", []) or []))

    def _range_restore(self, snap):
        path, a, b, segs = snap
        if path != self.state.path:
            self.statusBar().showMessage("Ese cambio era de otro archivo: ábralo para deshacerlo", 4000)
            return False
        self.in_f, self.out_f, self.segments = a, b, list(segs)
        self._update_range(show=a is not None or b is not None)
        self._refresh_segments()
        return True

    def _undoable(self, fn, label: str):
        import functools

        @functools.wraps(fn)
        def wrapped(*a, **k):
            if self._undo_busy or self._undo_depth:
                return fn(*a, **k)
            before = self._range_snapshot()
            self._undo_depth += 1
            try:
                return fn(*a, **k)
            finally:
                self._undo_depth -= 1
                after = self._range_snapshot()
                if after != before:
                    self.push_undo(label, lambda b=before: self._range_restore(b),
                                   lambda a2=after: self._range_restore(a2), coalesce=fn.__name__)
        return wrapped

    def push_undo(self, label: str, undo, redo, coalesce: str | None = None):
        """Anota un cambio deshacible. `coalesce`: los cambios seguidos del mismo tipo en menos de 1 s (arrastrar)
        se juntan en uno."""
        import time
        if self._undo_busy:
            return
        now = time.monotonic()
        last = self._undo_stack[-1] if self._undo_stack else None
        if coalesce and last is not None and last.get("coalesce") == coalesce and now - last["t"] < 1.0:
            last["redo"], last["t"] = redo, now
        else:
            self._undo_stack.append({"label": label, "undo": undo, "redo": redo, "t": now, "coalesce": coalesce})
            del self._undo_stack[:-200]
        self._redo_stack.clear()
        self._undo_buttons()

    def _undo_buttons(self):
        for act, st, verb in ((getattr(self, "undo_act", None), self._undo_stack, "Deshacer"),
                              (getattr(self, "redo_act", None), self._redo_stack, "Rehacer")):
            if act is not None:
                act.setEnabled(bool(st))
                act.setText(f"{verb} «{st[-1]['label']}»" if st else verb)

    def _text_focus(self) -> bool:
        from PySide6.QtWidgets import QAbstractSpinBox, QLineEdit, QPlainTextEdit, QTextEdit
        f = QApplication.focusWidget()
        return isinstance(f, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox))

    def undo_any(self):
        """Ctrl+Z. Con otra ventana de la aplicación delante (p. ej. el editor de marcas), es suya: en el Mac la
        barra de menús lo mandaba aquí. Con el foco en un campo de texto, deshace el texto solo si hay algo
        que deshacer en él; si no, deshace el último cambio de la ventana (0.13.0)."""
        if self._forward_undo("undo"):
            return
        from .ui.undo_keys import text_can
        if self._text_focus() and text_can(QApplication.focusWidget(), "undo"):
            QApplication.focusWidget().undo() if hasattr(QApplication.focusWidget(), "undo") else None
            return
        self._step_undo(self._undo_stack, self._redo_stack, "undo", "Deshecho")

    def redo_any(self):
        if self._forward_undo("redo"):
            return
        from .ui.undo_keys import text_can
        if self._text_focus() and text_can(QApplication.focusWidget(), "redo"):
            QApplication.focusWidget().redo() if hasattr(QApplication.focusWidget(), "redo") else None
            return
        self._step_undo(self._redo_stack, self._undo_stack, "redo", "Rehecho")

    def _forward_undo(self, kind: str) -> bool:
        aw = QApplication.activeWindow()
        if aw is None or aw is self:
            return False
        st = getattr(aw, "undo", None)
        from PySide6.QtGui import QUndoStack
        if isinstance(st, QUndoStack):
            (st.undo if kind == "undo" else st.redo)()
            return True
        return False

    def _step_undo(self, src: list, dst: list, key: str, word: str):
        from .ui.feedback import toast
        if not src:
            self.statusBar().showMessage("Nada que " + ("deshacer" if key == "undo" else "rehacer"), 2500)
            return
        e = src.pop()
        self._undo_busy = True
        try:
            ok = e[key]()
        finally:
            self._undo_busy = False
        if ok is False:  # no se pudo (otro archivo): la entrada se conserva
            src.append(e)
        else:
            dst.append(e)
            toast(self, f"{word}: {e['label']}", "Ctrl+Z deshace · Ctrl+Mayús+Z rehace", timeout_ms=2500)
        self._undo_buttons()

    def _markers_snapshot(self):
        import copy
        return [copy.deepcopy(m) for m in self.marker_store.items]

    def _markers_restore(self, items):
        import copy
        self.marker_store.items = [copy.deepcopy(m) for m in items]
        self.marker_store.save()
        self.markers_panel.refresh()
        self._markers_changed()

    def _markers_undo_note(self):
        """Los cambios de marcadores (añadir, borrar, renombrar, clasificar) se detectan aquí, vengan de donde
        vengan, comparando con el estado anterior."""
        now = self._markers_snapshot()
        prev = self._mk_prev
        self._mk_prev = now

        def by_hand(ms):  # sin lo que MarkerStore.verify completa solo al conocerse la huella o el índice exacto:
            # eso creaba un paso «Editar marcador» que nadie había hecho y pedía un Ctrl+Z de más (0.13.5)
            return [(m.id, m.path, m.t, m.name, m.category, m.color, m.comment) for m in ms]
        if prev is None or self._undo_busy or by_hand(prev) == by_hand(now):
            return
        label = ("Añadir marcador" if len(now) > len(prev) else "Borrar marcador" if len(now) < len(prev)
                 else "Editar marcador")
        self.push_undo(label, lambda p=prev: self._markers_restore(p), lambda n=now: self._markers_restore(n))

    def _status_to_avisos(self, msg: str):
        if not msg:
            return
        from datetime import datetime
        from .ui import feedback
        h = feedback._HISTORY
        if h and h[-1]["titulo"] == msg:
            return
        h.append({"hora": datetime.now().strftime("%H:%M:%S"), "nivel": "ok", "titulo": msg, "texto": "",
                  "carpeta": None})
        del h[:-300]
        self.avisos_changed()

    def avisos_changed(self):
        from .ui.feedback import history
        btn = getattr(self, "avisos_btn", None)
        if btn is not None:
            n = len(history())
            btn.setText(str(n) if n else "")

    def show_avisos(self):
        """Los avisos de la sesión con su texto completo, el más reciente arriba (0.15.0: era un menú de una línea
        por aviso, que los cortaba)."""
        from .dialogs.notices_dialog import NoticesDialog
        NoticesDialog(self).exec()

    def show_error_log(self):
        """Lo que ha fallado, para leerlo, copiarlo o guardarlo (0.16.3)."""
        from .dialogs.errlog_dialog import ErrorLogDialog
        ErrorLogDialog(self).exec()

    def _tell_unexpected(self):
        now = time.monotonic()
        if getattr(self, "_closing", False) or now - self._told_unexpected < 60:
            return
        self._told_unexpected = now
        toast(self, "Ha fallado algo dentro de la aplicación",
              "Puede seguir trabajando; si algo no responde, cierre y vuelva a abrir. El detalle está en Ayuda → Registro de "
              "errores.", level="warn")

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

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit_toolbar()
        from .ui.feedback import _relayout
        _relayout(self)
        too_big = False
        if not getattr(self, "_fitting", False) and not getattr(self, "_clamping", False) and self.isVisible():
            _av, aw, ah = self._avail()
            too_big = e.size().width() > aw or e.size().height() > ah
        if (self._auto_hidden or too_big) and not getattr(self, "_fitting", False):
            if not hasattr(self, "_refit_timer"):
                self._refit_timer = QTimer(self, singleShot=True, interval=300, timeout=self._fit_to_screen)
            self._refit_timer.start()

    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(0, self._fit_to_screen)

    # ================================================================== caso
    def _load_case(self) -> CaseFolder:
        d = self.settings.value("case_dir", "")
        if not d:
            d = str(default_cases_dir() / datetime.now().strftime("Caso_%Y-%m-%d"))
            self.settings.setValue("case_dir", d)
        return CaseFolder(d, later=True)  # se anota al terminar el primer trabajo de fondo (o antes, si hace falta)

    def _update_case_lbl(self):
        self.case_lbl.setText(self._case_lbl_text())
        where = Path(str(self.case.root)).name if self.privacy_mode() else str(self.case.root)
        self.case_lbl.setToolTip(f"Caso activo: {where}\nCaso › Gestor de casos… para cambiar o continuar otro.")

    def new_case(self):
        name, ok = QInputDialog.getText(self, "Nuevo caso", "Nombre o número del caso:")
        if not ok or not name.strip():
            return
        base = QFileDialog.getExistingDirectory(self, "¿Dónde crear la carpeta del caso?", str(default_cases_dir()))
        if not base:
            return
        safe = "".join(ch for ch in name.strip() if ch not in '<>:"/\\|?*')
        self._set_case(str(Path(base) / safe))

    def choose_case(self):
        d = QFileDialog.getExistingDirectory(self, "Carpeta del caso", str(self.case.root))
        if d:
            self._set_case(d)

    def _case_error(self, msg: str):
        """La carpeta del caso no admite escritura: avisar una vez y ofrecer otra."""
        if getattr(self, "_case_error_shown", None) == str(self.case.root):
            return
        self._case_error_shown = str(self.case.root)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Carpeta del caso")
        box.setText(f"No se puede escribir en la carpeta del caso:\n{self.case.root}\n\nMotivo: {msg}")
        box.setInformativeText("El registro de custodia se guarda en memoria hasta que elija una carpeta en la que "
                               "se pueda escribir; entonces se copia allí sin perder nada. En macOS, también puede "
                               "permitir el acceso en Ajustes del Sistema > Privacidad y seguridad > Archivos y carpetas.")
        choose = box.addButton("Elegir otra carpeta…", QMessageBox.AcceptRole)
        box.addButton("Más tarde", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is choose:
            self.choose_case()

    def _busy_for_case(self) -> bool:
        """True (y avisa) si hay tareas en marcha: su registro debe quedar en el caso en que empezaron."""
        busy = bool(getattr(self, "tasks", None) and self.tasks.tasks)
        w = getattr(self, "_watch", None)
        busy = busy or bool(w is not None and getattr(w, "busy", False))
        if busy:
            QMessageBox.information(self, "Caso", "Hay tareas en marcha. Espere a que terminen (o cancélelas) antes "
                                                  "de cambiar de caso: cada operación debe quedar registrada en el "
                                                  "caso en que empezó.")
        return busy

    def _set_case(self, d: str):
        if getattr(self, "case", None) is not None and self._busy_for_case():
            return
        old = getattr(self, "case", None)
        if old is not None:
            self.keep_work()
            self.save_session()  # la sesión del caso que se deja queda en SU carpeta
        pending = list(old.pending) if old is not None else []
        self.case = CaseFolder(d)
        self.case.on_error = self._case_error
        try:  # publicaciones interrumpidas en una sesión anterior: el archivo previo vuelve a su sitio (A05)
            from .services.export_bundle import recover
            back = recover(self.case.root)
            if back:
                QTimer.singleShot(0, lambda n=len(back): toast(
                    self, "Caso", f"Se han restaurado {n} archivo(s) que una exportación interrumpida dejó "
                                  "apartados.", level="warn"))
        except Exception:
            pass
        self._reload_markers()
        if pending:
            # Solo con permiso: anotaciones de OTRO caso no deben mezclarse sin que el perito lo decida.
            # Si no, siguen guardadas fuera del caso y se recuperan al abrir de nuevo el caso anterior.
            if QMessageBox.question(
                    self, "Caso", f"Hay {len(pending)} anotación(es) del caso anterior ({old.root}) que no se pudieron "
                                  "guardar en su carpeta.\n\n¿Guardarlas en este caso, marcadas como recuperadas?\n\n"
                                  "Si responde No, se conservan y se guardarán en el caso anterior la próxima vez que "
                                  "lo abra.") == QMessageBox.Yes:
                self.case.adopt(pending)
                try:
                    old.queue_path.unlink(missing_ok=True)
                except Exception:
                    pass
        if self.case.recovered:
            QTimer.singleShot(0, lambda n=self.case.recovered, bad=self.case.recovered_damaged: toast(
                self, "Registro recuperado", f"Se han guardado {n} anotación(es) que quedaron pendientes en una "
                                             "sesión anterior." + (f" {bad} de ellas estaban dañadas: se han guardado "
                                                                    "tal cual, marcadas como «LÍNEA DAÑADA "
                                                                    "RECUPERADA», para revisarlas." if bad else ""),
                level="warn" if bad else "ok"))
        if self.case.error:
            QTimer.singleShot(0, lambda: self._case_error(self.case.error))
        self.settings.setValue("case_dir", d)
        self._remember_case(d)
        if getattr(self, "_watch", None) is not None:
            self._watch.case = self.case  # la carpeta vigilada registra en el caso activo
        if getattr(self, "_info_dlg", None) is not None:
            self._info_dlg.case = self.case
        self._update_case_lbl()
        self._refresh_welcome()
        toast(self, "Caso activo", d)

    # ================================================================== recientes y arrastrar
    def _recent(self) -> list[str]:
        r = self.settings.value("recent", [])
        if isinstance(r, str):
            r = [r]
        return list(r or [])

    def _add_recent(self, path: str):
        if self.privacy_mode():
            return  # modo privacidad: no se guardan recientes
        r = [p for p in self._recent() if p != path]
        r.insert(0, path)
        self.settings.setValue("recent", r[:MAX_RECENT])

    def _fill_recent_menu(self, menu: QMenu | None = None):
        menu = menu or self.recent_menu
        menu.clear()
        if self.privacy_mode():
            menu.addAction("Modo privacidad: recientes ocultos").setEnabled(False)
            return
        gone = self.__dict__.setdefault("_recent_gone", set())  # comprobado en segundo plano
        rec = [r for r in self._recent() if r not in gone]
        self._check_recent(self._recent())
        if not rec:
            menu.addAction("Sin archivos recientes").setEnabled(False)
        for r in rec:
            menu.addAction(Path(r).name, lambda path=r: self._open_many([path])).setToolTip(r)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    MAX_OPEN = 20  # archivos a la vez (cada uno en su pestaña)

    def dropEvent(self, e):
        # arrastrar abre exactamente lo que se suelta: nunca se añade el resto de la carpeta
        self._open_many([u.toLocalFile() for u in e.mimeData().urls()], siblings=False)

    def _drop_one(self, path: str):
        # el visor avisa de cada archivo soltado: se agrupan y se abren juntos
        self._drop_buf = getattr(self, "_drop_buf", [])
        self._drop_buf.append(path)
        if len(self._drop_buf) == 1:
            QTimer.singleShot(0, self._drop_flush)

    def _drop_flush(self):
        paths, self._drop_buf = self._drop_buf, []  # se vacía antes: un fallo al abrir no lo deja atascado
        self._open_many(paths, siblings=False)

    def open_from_system(self, paths: list[str]):
        """Archivos que pide abrir el sistema: «Abrir con» o doble clic en el Finder del Mac (0.13.4). Los que
        llegan casi a la vez se abren juntos; con un diálogo abierto se espera a que se cierre."""
        self._sys_buf = getattr(self, "_sys_buf", []) + [p for p in paths if p]
        if not hasattr(self, "_sys_timer"):
            self._sys_timer = QTimer(self, singleShot=True, interval=150, timeout=self._sys_flush)
        self._sys_timer.start()

    def _sys_flush(self):
        if QApplication.activeModalWidget() is not None:
            self._sys_timer.start()
            return
        paths, self._sys_buf = self._sys_buf, []
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()
        self._open_many(paths, siblings=False)

    def _open_many(self, paths: list[str], siblings: bool | None = None):
        """Abrir desde el diálogo, arrastrando o desde recientes (F2):
        - un archivo: se abre él solo y se añade a la lista. Solo desde «Abrir…» y con la opción «Mostrar los
          demás archivos de su carpeta» activada (desactivada por defecto) se listan también sus vecinos;
          arrastrando, nunca;
        - una carpeta: la lista muestra su contenido;
        - varios: lista explícita en el orden elegido (sin añadir vecinos) y se abre el primero.
        Nunca se abre una pestaña por archivo: se recorre la lista en la pestaña de exploración."""
        paths = [p for p in paths if p]
        if not paths:
            return
        if len(paths) == 1:
            p = paths[0]
            if Path(p).is_dir():
                self.files.open_folder(p, self.files.sub_chk.isChecked())
                self.set_files_visible(True)
                return
            if not Path(p).is_file():
                self.statusBar().showMessage(f"No se encuentra el archivo: {Path(p).name}", 5000)
                return
            sib = (str(self.settings.value("files/siblings", "false")).lower() == "true") if siblings is None \
                else siblings
            if sib and not self.files.contains(p):
                self.files.open_folder(str(Path(p).parent), False, select=p)
            else:
                self.files.add_paths([p], manual=bool(self.files.model.manual_order), quiet=True)
            e = self.files.model.by_path(p)
            if e is not None:
                self.open_entry(e)
            else:
                self.open_file(p)
            return
        self.files.thumbs.clear()
        self.files.model.clear()
        entries = self.files.add_paths(paths, manual=True)
        if entries:
            self.open_entry(entries[0])
        if any(Path(p).is_dir() for p in paths):
            self.set_files_visible(True)

    # ================================================================== abrir
    def choose_file(self, tabs: bool = False):
        last = self.settings.value("last_dir", str(Path.home()))
        title = ("Abrir en pestañas nuevas (puede elegir varios: cada uno en su pestaña)" if tabs else
                 "Abrir (puede elegir varios: se recorren con la lista de archivos)")
        files, _ = QFileDialog.getOpenFileNames(self, title, last, VIDEO_FILTER)
        if files:
            self.settings.setValue("last_dir", str(Path(files[0]).parent))
            if tabs:
                self._open_in_tabs(files)
            else:
                self._open_many(files)

    def choose_file_tabs(self):
        """Botón + y «Abrir en pestaña nueva»: cada archivo elegido en su propia pestaña fija (como antes),
        y además se añaden a la lista de archivos."""
        self.choose_file(tabs=True)

    def _open_in_tabs(self, paths: list[str]):
        paths = [p for p in paths if p and Path(p).is_file()]
        if not paths:
            return
        self.files.add_paths(paths, manual=bool(self.files.model.manual_order), quiet=True)
        for p in paths:
            self.open_file(p, new_tab=True)
            self._set_tab_look(self._cur_doc)
        e = self.files.model.by_path(paths[-1])
        if e is not None:
            self.files.set_current(e.id)

    # ================================================================== pestañas
    def open_file(self, path: str, new_tab: bool = True, start_t=None):
        """Abre un archivo en una pestaña nueva (o en la actual con new_tab=False, p. ej. al pasar
        de una foto a la siguiente). Si ya está abierto, va a su pestaña. `start_t`: segundos o «NN%»."""
        if not path or not Path(path).is_file():
            return
        p = str(Path(path).resolve())
        for i, d in enumerate(self.docs):
            if d["path"] == p:
                if i != self._cur_doc:
                    self.doc_tabs.setCurrentIndex(i)
                return
        if new_tab or self._cur_doc < 0:
            if self._cur_doc >= 0:
                self._save_doc()
            self.docs.append({"path": p, "start_t": start_t})
            self._switching = True
            i = self.doc_tabs.addTab(theme.icon("file-image" if media.is_image(p) else "file-video", size=16),
                                     Path(p).name)
            self.doc_tabs.setTabToolTip(i, privacy.shown(p))
            close = _tb(icon="x", tip=f"Cerrar pestaña ({MOD}+W)", name="small")
            close.setIconSize(QSize(14, 14))
            close.clicked.connect(lambda _=False, b=close: self.close_doc(self._tab_of_button(b)))
            self.doc_tabs.setTabButton(i, QTabBar.RightSide, close)
            self.doc_tabs.setCurrentIndex(i)
            self._switching = False
            self._cur_doc = i
            self._use_view(self._view_for_doc(i))  # la pestaña nueva tiene su propio reproductor
        else:
            i = self._cur_doc
            self._remember_pos()
            self.docs[i] = {"path": p, "explore": self.docs[i].get("explore", False), "start_t": start_t,
                            "view": self.docs[i].get("view")}
            self.doc_tabs.setTabText(i, Path(p).name)
            self.doc_tabs.setTabToolTip(i, privacy.shown(p))
            self.doc_tabs.setTabIcon(i, theme.icon("file-image" if media.is_image(p) else "file-video", size=16))
        self.tabs_hint.setVisible(not self.docs)
        self._load(p, {"start_t": start_t} if start_t is not None else None)
        self._set_tab_look(self._cur_doc)

    _STATE_KEYS = ("path", "view_path", "is_image", "info", "index", "analysis", "analysis_error", "hashes", "exif",
                   "exif_basic", "opened_at", "gps", "view_full", "file_sig")

    def _tab_of_button(self, b) -> int:
        for i in range(self.doc_tabs.count()):
            if self.doc_tabs.tabButton(i, QTabBar.RightSide) is b:
                return i
        return -1

    def _tab_step(self, d: int):
        n = self.doc_tabs.count()
        if n > 1:
            self.doc_tabs.setCurrentIndex((self.doc_tabs.currentIndex() + d) % n)

    def _save_doc(self):
        """Guarda lo hecho en la pestaña actual para recuperarlo al volver a ella."""
        i = self._cur_doc
        if not (0 <= i < len(self.docs)) or not self.state.path:
            return
        st = self.state
        self.docs[i] = {
            "path": st.path, "explore": self.docs[i].get("explore", False), "view": self.docs[i].get("view"),
            "state": {k: getattr(st, k) for k in self._STATE_KEYS},
            "ui": {"in_f": self.in_f, "out_f": self.out_f, "segments": list(self.segments),
                   "scenes": list(self.scenes), "events": list(self.events), "meas": dict(self.meas),
                   "src": self.meas_src.text(),
                   "t": self._target_time() or 0.0, "zoom": self.view._zoom, "pan": list(self.view._pan),
                   "aspect": self.aspect, "rot": self.rot.currentIndex(), "adj": self._get_adjust()},
        }

    def _switch_doc(self, i: int):
        if self._switching or i == self._cur_doc or not (0 <= i < len(self.docs)):
            return
        self._remember_pos()
        self._save_doc()
        self._cur_doc = i
        self._use_view(self._view_for_doc(i))
        self._load(self.docs[i]["path"], self.docs[i])

    def _doc_moved(self, a: int, b: int):
        self.docs.insert(b, self.docs.pop(a))
        self._cur_doc = self.doc_tabs.currentIndex()

    def close_doc(self, i: int | None = None):
        i = self._cur_doc if i is None or i is False else i
        if not (0 <= i < len(self.docs)):
            return
        if i != self._cur_doc:
            self._save_doc()
        gone = self.docs.pop(i)
        # la copia temporal de la vista (HEIC, RAW…) y las miniaturas de esa pestaña ya no hacen falta
        vp = self.state.view_path if i == self._cur_doc else (gone.get("state") or {}).get("view_path")
        if vp and Path(vp).parent == Path(self.tmp) and Path(vp) != Path(gone.get("path", "")):
            try:
                Path(vp).unlink(missing_ok=True)
            except OSError:
                pass
        self.strips.drop(gone.get("path", ""))
        self._switching = True
        self.doc_tabs.removeTab(i)
        self._switching = False
        self.tabs_hint.setVisible(not self.docs)
        if not self.docs:
            self._cur_doc = -1
            for v in list(self._views):
                self._drop_view(v)  # todos menos el visible, que se queda vacío
            self._unload()
            return
        if i == self._cur_doc:
            self._cur_doc = -1
            j = self.doc_tabs.currentIndex()
            self._cur_doc = j
            self._use_view(self._view_for_doc(j))
            self._drop_view(gone.get("view"))
            self._load(self.docs[j]["path"], self.docs[j])
        else:
            self._drop_view(gone.get("view"))
            self._cur_doc = self.doc_tabs.currentIndex()

    def _blank_counters(self):
        """Fotograma, tiempo, Δ y tipo a cero: hasta que se sepan los del archivo nuevo no se enseñan los del
        anterior (0.14.1)."""
        self.frame_spin.blockSignals(True)
        self.frame_spin.setValue(0)
        self.frame_spin.blockSignals(False)
        self.total_lbl.setText("/ –")
        self.time_chip.setText("00:00:00.000")
        self.time_chip.setToolTip(self.TIME_TIP + "\n\n" + explain("PTS"))
        self.delta_chip.setText("Δ —")
        self.type_chip.setText("—")
        self.dup_chip.hide()
        self.hud.setText("")
        self._tick_sig = None

    def _show_unreadable(self):
        """El archivo abierto no se puede ver: ni imagen ni datos del anterior, y nada que exportar (0.14.1)."""
        self.state.unreadable = True
        try:
            self.p.command("stop")
        except Exception:
            pass
        self.view.loaded_path = None
        self.view.set_blank(True)
        self._blank_counters()
        self._set_enabled(True)
        self._update_status_chips()

    def _unload(self):
        self.keep_work()
        self._work_path = None
        for j in self._jobs:
            j.cancel()
        self._jobs = []
        try:
            self.p.command("stop")
        except Exception:
            pass
        self.state.reset()
        self._seek_reset()
        if self._info_dlg is not None:
            self._info_dlg.hide()
        self.view.set_scrub_image(None)
        self.welcome.show()
        self.hud.hide()
        self._set_enabled(False)
        self.setWindowTitle(APP_NAME)
        self.file_name.setText("Ningún archivo abierto")
        self.file_dir.setText("")
        self.file_meta.setText("")
        self.gps_lbl.hide()
        self.hash_lbl.setText("—")
        self.verdict_lbl.setText("—")
        self._refresh_welcome()
        self._apply_mode()
        self.state.changed.emit()

    def _load(self, path: str, restore: dict | None = None):
        if not path or not Path(path).is_file():
            return
        self.keep_work()  # lo marcado en el archivo que se deja
        self._work_path = None
        for j in self._jobs:
            j.cancel()
        self._jobs = []
        # Vuelta a una pestaña cuyo reproductor ya tiene cargado su archivo: no se vuelve a abrir, se
        # conservan fotograma, zoom y encuadre tal como estaban (cambio inmediato).
        saved0 = (restore or {}).get("state") or {}
        warm = bool(saved0.get("view_path")) and self.view.loaded_path == saved0.get("view_path")
        self._reverse_off()
        self.state.reset()
        self.state.path = str(Path(path).resolve())
        self._new_generation()
        self.state.is_image = media.is_image(path)
        self.state.opened_at = datetime.now().astimezone().isoformat(timespec="seconds")
        self.state.file_sig = file_sig(self.state.path)
        self._add_recent(self.state.path)
        self.in_f = self.out_f = None
        self.segments = []
        self.seg_list.clear()
        self.timeline.set_segments([])
        self.scenes = []
        self.timeline.set_scenes([])
        self.events = []
        self._seek_reset()
        self.timeline.set_events([])
        self.timeline.set_wave([], 0.0)
        self._schedule_wave()
        self.clear_measure()
        self.meas_src.clear()
        self._blank_counters()
        if self.compare_file:
            self.compare_file = None
            try:
                self.p["lavfi-complex"] = ""
            except Exception:
                pass
        self.loop_btn.setChecked(False)
        if hasattr(self, "jog"):
            self.jog.reset()  # la lanzadera no arrastra la velocidad al documento nuevo (V05)
        self.timeline.set_range(None, None)
        self.timeline.set_keyframes([])
        self.timeline.set_marks([])
        self._update_range()
        if not warm:
            self.view.reset_view()
        view_path = self.state.path
        saved = (restore or {}).get("state")
        if saved and saved.get("view_path") and Path(saved["view_path"]).is_file():
            view_path = saved["view_path"]
        elif self.state.is_image and ops.image_view_needs_work(self.state.path, *self._view_limits()):
            # HEIC, RAW, fotos giradas o enormes: la copia para el visor se prepara en segundo plano
            # para que la ventana no se congele (una RAW de 100 MP tarda varios segundos).
            view_path = None
            src = self.state.path
            self.tasks.start("Preparando la vista de la foto",
                             lambda progress=None, cancelled=None, src=src: ops.image_view(src, self.tmp,
                                                                                           *self._view_limits()),
                             on_done=lambda res, src=src: self._view_ready(src, res),
                             on_fail=lambda m, src=src: self._view_failed(src, m))
        self.rot.setCurrentIndex(0)
        self.set_aspect("")
        # Los ajustes de imagen son de cada archivo: al abrir uno nuevo se empieza sin ajustes y al
        # volver a una pestaña se recuperan los suyos.
        self._set_adjust(((restore or {}).get("ui") or {}).get("adj"))
        self.gps_lbl.hide()
        self._apply_mode()
        self.state.view_path = view_path
        self.p.pause = True
        ui = (restore or {}).get("ui") or {}
        if warm:
            pass  # ya cargado en su reproductor, en el mismo punto
        elif view_path is None:
            try:
                self.p.command("stop")
            except Exception:
                pass
        elif ui.get("t"):
            self._loadfile(view_path, start=f"{ui['t']:.6f}")
        elif (restore or {}).get("start_t") is not None and not self.state.is_image:
            st0 = restore["start_t"]
            self._pending_start = st0
            self._loadfile(view_path, start=st0 if isinstance(st0, str) else f"{float(st0):.6f}")
        else:
            self._loadfile(view_path)
        self._playing_intent = False
        if getattr(self, "_autoplay", False) and not self.state.is_image and view_path:
            self._autoplay = False
            self.p.pause = False
        if hasattr(self, "files"):
            self.files.set_current_path(self.state.path)
        if hasattr(self, "marker_store"):
            self._markers_changed()
        self._apply_timeline_scale()
        self.welcome.hide()
        self.hud.setVisible(self.hud_act.isChecked() or self._tel_shown())
        self.setWindowTitle(f"{Path(path).name} — {APP_NAME}")
        self.file_name.setText(Path(path).name)
        self.file_dir.setText("(carpeta oculta: modo privacidad)" if self.privacy_mode() else str(Path(path).parent))
        self.file_meta.setText(human_size(Path(path).stat().st_size))
        self.hash_lbl.setText("calculando…")
        self.verdict_lbl.setText("—")
        self._set_enabled(True)
        self.state.changed.emit()

        self._update_status_chips()
        if saved:
            self._restore_doc(saved, ui, warm)
            if warm:
                self._zoom_changed(self.view.zoom_factor())
            return
        # Solo lo imprescindible para ver y navegar: la ficha básica (ffprobe). La huella, el índice de
        # paquetes, los metadatos ampliados, la tira de miniaturas y el análisis esperan a que el usuario
        # se quede en el archivo (y se cancelan si pasa al siguiente). Ver _after_probe. En Ver y Editar la
        # huella no se calcula sola: se pide al exportar o al pasar a Pericial (N-01, revisión 0.12.0).
        self._auto_hash()
        # Pasando archivos deprisa (otra carga hace menos de 150 ms), la ficha espera 120 ms: si llega el
        # siguiente, se cancela antes de lanzar ffprobe y solo se lee la del archivo donde uno se detiene. Un clic
        # aislado la pide al instante (auditoría de rendimiento 0.11.0: 100 pasos lanzaban 100 ffprobe).
        import time as _t
        now = _t.monotonic()
        rapid = now - getattr(self, "_last_load_t", 0.0) < 0.15
        self._last_load_t = now
        self._submit_doc(self._probe_job, self.state.path, priority=self._S.VIEW, name="ficha básica",
                         on_done=self._probe_done, on_fail=lambda m: QMessageBox.warning(self, "Abrir", m),
                         delay_ms=120 if rapid else 0)

    def _view_limits(self) -> tuple[int, int]:
        """Tamaño máximo de la vista de fotos. Sin tarjeta gráfica (máquina virtual, escritorio remoto)
        las fotos enormes se reducen más para que la ventana siga fluida."""
        if getattr(self.view, "software_gl", False):
            return 8192, 40_000_000
        return ops.VIEW_MAX_SIDE, ops.VIEW_MAX_PIXELS

    def _view_ready(self, src: str, res):
        view_path, full = res
        if self.state.path != src:
            if view_path != src:
                Path(view_path).unlink(missing_ok=True)
            return
        self.state.view_path = view_path
        self.state.view_full = full
        if view_path != src:
            self._trim_view_copies(view_path)
        self._loadfile(view_path)
        QTimer.singleShot(200, self._photo_bar_update)
        if full:
            toast(self, f"Foto de {full[0] * full[1] / 1e6:.0f} MP: vista reducida para ir fluido",
                  "Exportaciones, ficha técnica y huella usan siempre el original.", level="accent")
        note = ops.view_note(src)
        if note:
            toast(self, "Sobre lo que se ve", note, level="warn")

    VIEW_COPIES_MAX = 1_500_000_000  # bytes de copias para el visor que se guardan en la sesión

    def _trim_view_copies(self, newest: str):
        """Borra las copias para el visor más antiguas si entre todas ocupan demasiado (pasando muchas fotos giradas
        o HEIC). Nunca las de las pestañas abiertas; si se vuelve a una foto, su copia se prepara otra vez."""
        copies = self._view_copies = [p for p in getattr(self, "_view_copies", []) if p != newest] + [newest]
        used = {newest} | {(d.get("state") or {}).get("view_path") for d in self.docs}

        def size(p):
            try:
                return os.path.getsize(p)
            except OSError:
                return 0
        total = sum(size(p) for p in copies)
        for p in list(copies):
            if total <= self.VIEW_COPIES_MAX:
                break
            if p in used:
                continue
            total -= size(p)
            try:
                os.unlink(p)
            except OSError:  # en uso (Windows): se intenta la próxima vez
                continue
            copies.remove(p)

    def _view_failed(self, src: str, msg: str):
        if self.state.path == src:
            QMessageBox.warning(self, "Abrir", f"No se pudo decodificar la imagen: {msg}")

    def sha_of(self, path: str | None) -> str | None:
        """Huella SHA-256 ya calculada de un archivo abierto (en esta pestaña o en otra)."""
        if not path:
            return None
        # Solo si el archivo en disco sigue siendo el mismo que se midió: si se sustituyó por otro con
        # la misma ruta, la huella guardada ya no le corresponde y hay que calcularla de nuevo.
        now = file_sig(path)
        if self.state.path == path and self.state.sha256:
            return self.state.sha256 if self.state.hashes.get("sig") == now else None
        for d in self.docs:
            h = ((d.get("state") or {}).get("hashes") or {})
            if d.get("path") == path and h.get("sha256"):
                return h["sha256"] if h.get("sig") == now else None
        return None

    def _source_ok(self, what: str) -> bool:
        """El archivo abierto sigue siendo el mismo que se analizó. Si se ha modificado o sustituido en el
        disco, el índice de fotogramas, la huella y la vista ya no le corresponden: no se exporta nada."""
        path = self.state.path
        if path and self.state.file_sig and file_sig(path) != self.state.file_sig:
            QMessageBox.warning(self, what, "El archivo ha cambiado en el disco desde que se abrió (otro tamaño o "
                                            "fecha de modificación). La huella, el índice de fotogramas y la vista "
                                            "ya no le corresponden.\n\nCierre esta pestaña y vuelva a abrir el "
                                            "archivo para trabajar con la versión actual. No se ha exportado nada.")
            return False
        return True

    def _restore_doc(self, saved: dict, ui: dict, warm: bool = False):
        """Vuelve a una pestaña: recupera huella, análisis, tramos y vista sin recalcular nada
        (lo que no hubiera terminado se calcula ahora)."""
        st = self.state
        for k in self._STATE_KEYS:
            if k != "view_path":
                setattr(st, k, saved.get(k))
        if st.index is None:
            st.index = media.FrameIndex()
        self._apply_mode()
        if st.hashes:
            self.hash_lbl.setText(st.hashes["sha256"])
        else:
            self._auto_hash()
        if st.info is None and not st.exif_basic and not st.exif:
            self._submit_doc(self._probe_job, st.path, priority=self._S.VIEW, name="ficha básica",
                             on_done=self._probe_done, on_fail=lambda m: QMessageBox.warning(self, "Abrir", m))
        else:
            self._update_file_meta()
            self._show_gps()
            idx = st.index
            self.timeline.set_keyframes([idx.times[k] for k in idx.keyframes if k < len(idx.times)])
            if st.analysis:
                self._show_analysis(st.analysis)
            self._after_probe(restoring=True)
        self.in_f, self.out_f = ui.get("in_f"), ui.get("out_f")
        self.segments = list(ui.get("segments") or [])
        self._refresh_segments()
        self._update_range()
        self.scenes = list(ui.get("scenes") or [])
        self.timeline.set_scenes(self.scenes)
        self.events = list(ui.get("events") or [])
        self.timeline.set_events([(a, b, self.EVENT_KINDS[k][1]) for a, b, k in self.events])
        self.meas = dict(ui.get("meas") or {"a": None, "b": None})
        self.meas_src.setText(ui.get("src") or "")
        if len(st.index):
            self._work_path = st.path  # la pestaña ya trae lo suyo: no se vuelve a leer del caso
        self._update_measure()
        self.set_aspect(ui.get("aspect") or "")
        self.rot.setCurrentIndex(ui.get("rot") or 0)
        if ui.get("zoom") and not warm:
            def view():
                self.view._zoom, self.view._pan = ui["zoom"], list(ui.get("pan") or [0.0, 0.0])
                self.view._apply_view()
            QTimer.singleShot(150, view)
        self.state.changed.emit()
        if st.is_image:
            QTimer.singleShot(200, self._photo_bar_update)

    # ================================================================== trabajos del documento (F1)
    @property
    def _S(self):
        from .services import scheduler
        return scheduler

    def _doc_tag(self):
        return ("doc", self.state.path, self._gen)

    def _new_generation(self):
        """Nuevo documento visible: se cancelan los trabajos pendientes o en marcha de los anteriores
        (sondeos, índices, huellas, análisis, miniaturas) y se detienen sus procesos."""
        self._gen += 1
        keep = self._doc_tag()
        self.sched.cancel(lambda t: isinstance(t.tag, tuple) and t.tag and t.tag[0] == "doc" and t.tag != keep)
        self._hash_ticket = self._ana_ticket = None
        self.ana_bar.hide()
        self.hash_bar.hide()

    def _submit_doc(self, fn, *args, priority, name, on_done=None, on_fail=None, on_progress=None,
                    delay_ms: int = 0):
        """Trabajo ligado al documento visible: si al terminar ya se ve otro, o la ventana se
        ha cerrado (y con ella el reproductor), el resultado se descarta."""
        tag = self._doc_tag()

        def ok(res, tag=tag):
            if tag == self._doc_tag() and on_done and not getattr(self, "_closing", False):
                on_done(res)

        def ko(msg, tag=tag):
            if tag == self._doc_tag() and on_fail and not getattr(self, "_closing", False):
                on_fail(msg)
        return self.sched.submit(fn, *args, priority=priority, tag=tag, name=name, on_done=ok, on_fail=ko,
                                 on_progress=(lambda v, tag=tag: tag == self._doc_tag() and on_progress(v))
                                 if on_progress else None, delay_ms=delay_ms)

    def _dwell_ms(self, kind: str) -> int:
        """Cuánto esperar sobre un archivo antes de lanzar cada trabajo secundario (navegar deprisa no
        lanza nada). En la modalidad Análisis se lanza casi enseguida."""
        if self.modality == "analisis":
            return {"hash": 350, "index": 0, "meta": 350, "strip": 350, "analysis": 350}[kind]
        return {"hash": 2000, "index": 350, "meta": 600, "strip": 1000, "analysis": 0}[kind]

    def _schedule_hash(self, now: bool = False):
        st = self.state
        if not st.path or st.hashes:
            return
        t = getattr(self, "_hash_ticket", None)
        if t is not None and not t.cancelled and not t.finished:
            if not now or t.running:
                return
            t.cancel()  # estaba esperando: se lanza ya, con prioridad de petición expresa
        self.hash_lbl.setText("calculando…" if now or self.modality == "analisis" else
                              "pendiente: se calcula al quedarse en el archivo")
        path, case = st.path, self.case

        def started_progress(v):
            self.hash_bar.show()
            self.hash_bar.setValue(int(v * 100))
        self._hash_ticket = self._submit_doc(
            file_hashes, path, priority=self._S.EXPLICIT if now else self._S.BACKGROUND, name="huella",
            delay_ms=0 if now else self._dwell_ms("hash"),
            on_done=lambda h, p=path, c=case: self._hash_done(h, p, c),
            on_progress=started_progress, on_fail=lambda m: self.hash_lbl.setText("Error: " + m))

    def _auto_hash(self):
        """Al abrir un archivo: en Pericial la huella se calcula sola; en Ver y Editar no se lee el archivo
        entero en segundo plano (se calcula al exportar, al verificar o al pasar a Pericial)."""
        if self.modality == "analisis":
            self._schedule_hash()
        elif self.state.path and not self.state.hashes:
            t = getattr(self, "_hash_ticket", None)
            if t is None or t.cancelled or t.finished:
                self.hash_lbl.setText("se calcula al exportar o en modo Pericial")

    def _request_meta(self, delay_ms: int | None = None):
        """Metadatos ampliados (ExifTool) del archivo visible, si faltan y no están ya pedidos."""
        st = self.state
        if not st.path or st.exif is not None or st.gps is not None:
            return
        if any(t.name == "metadatos" for t in self.sched.pending(self._doc_tag())):
            return
        self._submit_doc(self._meta_job, st.path, st.info, st.is_image, priority=self._S.OPPORTUNISTIC,
                         name="metadatos", delay_ms=self._dwell_ms("meta") if delay_ms is None else delay_ms,
                         on_done=self._meta_done)

    def ensure_hash(self):
        """Una operación va a necesitar la huella: si aún no está, se calcula ya."""
        self._schedule_hash(now=True)

    @staticmethod
    def _probe_job(path, progress=None, cancelled=None):
        """Ficha básica: ffprobe y, en fotos, la orientación y datos EXIF que lee Pillow (rápido)."""
        try:
            info = media.probe(path)
        except Exception as e:  # noqa: BLE001
            info = {"error": str(e)}
        image = media.is_image(path) or media.probe_says_image(info)
        if not image:
            from .services import dvr
            try:
                found = dvr.inspect(path, info)
            except Exception:  # noqa: BLE001  (la detección nunca debe impedir abrir un archivo)
                found = None
            if found is not None:
                info = {**(info or {}), "_dvr": found}
        basic = ops.pillow_exif(path) if image else None
        if image and basic is not None:
            from .services import embedded
            if embedded.find_live(path):
                basic["Vídeo asociado"] = "Live Photo: archivo .MOV con el mismo nombre"
            elif Path(path).suffix.lower() in embedded.MOTION_EXTS and embedded.find_video(path):
                basic["Vídeo asociado"] = "Foto en movimiento: lleva un vídeo dentro"
        return path, info, basic

    @staticmethod
    def _meta_job(path, info, image, progress=None, cancelled=None):
        """Metadatos ampliados (exiftool) y ubicación: no hacen falta para ver el archivo."""
        exif = tools.exiftool_json(path)
        try:
            gps = geo.locate(path, info, image)
        except Exception:
            gps = None
        return path, exif, gps

    @staticmethod
    def _index_job(path, info, progress=None, cancelled=None):
        """Índice de paquetes (rápido, provisional) y, si ya se analizó antes este mismo archivo, el
        análisis guardado en la caché (se reconoce por tamaño, fecha y muestras del contenido)."""
        from .services import cache
        fp = cache.sample_fingerprint(path)
        an = cache.load("analisis", path, fp)
        if an:
            a = cache.analysis_from_dict(an)
            return path, a.to_index(), a
        d = cache.load("paquetes", path, fp)
        if d:
            return path, cache.index_from_dict(d), None
        idx = media.packet_index(path, info)
        if fp and cache.sample_fingerprint(path) == fp and len(idx):
            cache.save("paquetes", path, fp, cache.index_to_dict(idx))
        return path, idx, None

    @staticmethod
    def _analysis_job(path, info, progress=None, cancelled=None):
        from .services import cache
        fp = cache.sample_fingerprint(path)
        a = media.analyze_frames(path, info, progress=progress, cancelled=cancelled)
        if not a.cancelled and fp and cache.sample_fingerprint(path) == fp:
            cache.save("analisis", path, fp, cache.analysis_to_dict(a))
        return a

    def _probe_done(self, res):
        path, info, basic = res
        found = info.pop("_dvr", None) if info else None
        if path != self.state.path:
            return
        if found is not None:
            # sin ficha: lo que FFmpeg cree leer aquí no es de fiar, y al volver a la pestaña se examina otra vez
            self.state.info = None
            self._update_file_meta()
            self._show_unreadable()
            self.state.changed.emit()
            self.offer_dvr(path, found)
            return
        self._bases.pop(path, None)  # se vuelve a leer: el archivo puede haber cambiado
        self.state.info = info if info and "error" not in info else None
        self._apply_aspect()  # ya se sabe el tamaño y la forma del píxel
        self.state.exif_basic = basic
        if not self.state.is_image and media.probe_says_image(self.state.info):
            # Sin extensión conocida, pero FFmpeg dice que es una imagen: pasar a modo foto.
            self.state.is_image = True
            self.state.index = media.FrameIndex()
            self._apply_mode()
        if self.state.is_image:
            QTimer.singleShot(200, self._photo_bar_update)
        self._update_file_meta()
        self.state.changed.emit()
        ps = getattr(self, "_pending_start", None)
        self._pending_start = None
        dur = media.fnum((self.state.info or {}).get("format", {}).get("duration"))
        if isinstance(ps, (int, float)) and dur and ps > dur:
            toast(self, "Archivo más corto", f"Este archivo dura {human_time(dur)}: se muestra su final en lugar de "
                                             f"{human_time(ps)}.", level="accent")
        if info and "error" in info and not self.state.is_image:
            self._show_unreadable()
            QMessageBox.warning(self, "Abrir", "FFmpeg no reconoce este archivo:\n" + info["error"])
            return
        self._after_probe()

    def offer_dvr(self, path: str, found, again: bool = False):
        """Grabación que no se abre directamente: explica qué es y ofrece la copia legible (services/dvr.py). Se
        pregunta una vez por archivo y sesión, salvo que se pida desde el menú (`again`)."""
        from .dialogs.dvr_dialog import DvrDialog
        asked = self.__dict__.setdefault("_dvr_asked", set())
        self.verdict_lbl.setText("Este archivo no se puede ver directamente"
                                 + (f" ({found.brand})" if found.brand else ""))
        if not self.isVisible():  # el examen puede terminar cuando la ventana ya se ha cerrado
            return
        if path in asked and not again:
            toast(self, "Este archivo no se puede ver directamente", found.advice or
                  "Para crear la copia: Archivo › Reparar vídeo o crear copia legible de una grabación.", level="warn")
            return
        asked.add(path)  # antes de preguntar: el mismo archivo puede examinarse dos veces a la vez
        d = DvrDialog(path, found, self)
        ok = d.exec() == QDialog.Accepted
        if ok and found.readable:
            if found.kind == "mp4":
                self.make_repair(path, found, d.reference, d.fps.value() if d.fps and not d.reference else None)
            else:
                self.make_dvr_copy(path, found, d.fps.value() if d.fps else None)

    def ask_dvr(self):
        """Archivo › Crear copia legible: vuelve a ofrecerla para el archivo abierto."""
        path = self.state.path
        if not path or self.state.is_image:
            QMessageBox.information(self, "Copia legible", "Abra primero la grabación.")
            return

        def done(res):
            found = (res[1] or {}).get("_dvr")
            if found is None:
                QMessageBox.information(self, "Copia legible", "Este archivo ya se puede ver directamente: no hace falta "
                                                               "ninguna copia.")
                return
            self.offer_dvr(path, found, again=True)
        self.tasks.start("Examinando el archivo", self._probe_job, path, on_done=done)

    def make_dvr_copy(self, path: str, found, fps: float | None = None):
        from .services import dvr
        from .state import SourceRef
        case = self.case
        sig = file_sig(path)
        sha0 = self.sha_of(path)
        out = ops.unique_path(case.sub("conversiones") / f"{Path(path).stem}_legible.mkv")

        def job(progress=None, cancelled=None):
            from .hashing import sha256
            ops.check_source(path, sig)
            # sin «Limpiar metadatos»: la copia lleva anotado de dónde sale y que sus tiempos son reconstruidos
            with ops.custody(False) as pub:
                res = dvr.convert(path, out, found, fps, progress, cancelled)
            res.hashes = {o: r.sha256 for o, r in pub.records.items()}
            res.src_sha = sha0 or sha256(path)
            ops.check_source(path, sig)
            return res

        def done(res):
            details = {"formato": found.brand, "codec": found.codec, "sin_recodificar": True, "notas": res.notes}
            if found.start:
                details["hora_segun_grabador"] = found.start.isoformat(sep=" ")
            finish(self, case, SourceRef(path, res.src_sha), "Copia legible de grabación de videovigilancia", res, details)
            if self.state.path == path:
                self.open_file(res.outputs[0])

        self.tasks.start("Creando la copia legible", job, on_done=done,
                         on_fail=lambda m: QMessageBox.warning(self, "Copia legible", m))

    def make_repair(self, path: str, found, reference: str | None = None, fps: float | None = None):
        """Copia reparada de un MP4 o MOV sin índice (services/repair.py)."""
        from .services import repair
        from .state import SourceRef
        case = self.case
        sig = file_sig(path)
        sha0 = self.sha_of(path)
        ext = ".mov" if Path(path).suffix.lower() in (".mov", ".qt") else ".mp4"
        out = ops.unique_path(case.sub("conversiones") / f"{Path(path).stem}_reparado{ext}")

        def job(progress=None, cancelled=None):
            from .hashing import sha256
            ops.check_source(path, sig)
            # sin «Limpiar metadatos»: la copia lleva anotado que está reparada y que sus tiempos son reconstruidos
            with ops.custody(False) as pub:
                res, plan = repair.repair(path, out, found.details["dano"], reference, fps, progress, cancelled)
            res.hashes = {o: r.sha256 for o, r in pub.records.items()}
            res.src_sha = sha0 or sha256(path)
            res.plan = plan
            res.ref_sha = sha256(reference) if reference else None
            ops.check_source(path, sig)
            return res

        def done(res):
            details = {"sin_recodificar": True, "tiempos": "originales" if res.plan.exact_times else "reconstruidos",
                       "fotogramas_recuperados": res.plan.frames or None, "con_sonido": res.plan.audio or None,
                       "bytes_sin_interpretar": res.plan.lost or None, "notas": res.notes}
            if reference:
                details["video_de_referencia"] = {"archivo": reference, "sha256": res.ref_sha}
            finish(self, case, SourceRef(path, res.src_sha), "Reparación de vídeo incompleto", res,
                   {k: v for k, v in details.items() if v is not None})
            if self.state.path == path:
                self.open_file(res.outputs[0])

        self.tasks.start("Reparando el vídeo", job, on_done=done,
                         on_fail=lambda m: QMessageBox.warning(self, "Reparar vídeo", m))

    def _after_probe(self, restoring: bool = False):
        """Trabajos secundarios del documento, cada uno tras su espera (ver _dwell_ms)."""
        st = self.state
        if not st.path:
            return
        video = not st.is_image and st.info and media.main_video_stream(st.info)
        # En Ver no se lanza ExifTool al abrir: la ficha y el panel Archivo están ocultos. Se pide al pasar a
        # Editar o Pericial, o al abrir la ficha técnica (N-01).
        if getattr(self, "ui_mode", "pericial") != "ver":
            self._request_meta()
        if not video:
            self._update_status_chips()
            return
        if not len(st.index) and not st.analysis:
            self._submit_doc(self._index_job, st.path, st.info, priority=self._S.BACKGROUND, name="índice",
                             delay_ms=self._dwell_ms("index"), on_done=self._index_done)
        elif self.modality == "analisis" and st.analysis is None and not st.analysis_error:
            self._start_analysis(st.path)
        self._start_strip(delay_ms=self._dwell_ms("strip"))
        self._update_status_chips()

    def _meta_done(self, res):
        path, exif, gps = res
        if path != self.state.path:
            return
        self.state.exif = exif
        self.state.gps = gps
        self._show_gps()
        self.state.changed.emit()

    def _index_done(self, res):
        path, idx, an = res
        if path != self.state.path:
            return
        if an is not None and self.state.analysis is None:
            # análisis ya hecho antes con este mismo contenido: se recupera de la caché
            self.state.index = media.FrameIndex()
            self._analysis_done(an, path, self.case, from_cache=True)
        elif not self.state.analysis:
            self.state.index = idx
            self.timeline.set_keyframes([idx.times[k] for k in idx.keyframes if k < len(idx.times)])
            if self.modality == "analisis" and not self.state.analysis_error:
                self._start_analysis(path)
        self._update_status_chips()
        self._work_apply()
        self._verify_markers()
        self.state.changed.emit()

    def request_analysis(self, quiet: bool = False):
        """«Analizar archivo»: lanza (si falta) el análisis completo del archivo visible, con prioridad
        de petición expresa. No cambia nada de lo que se está viendo."""
        st = self.state
        if not st.path or st.is_image or not st.info or not media.main_video_stream(st.info):
            return
        self.ensure_hash()
        if st.analysis is None and not st.analysis_error:
            self._start_analysis(st.path, explicit=True)
        elif not quiet and st.analysis is not None:
            toast(self, "Análisis", "Este archivo ya está analizado.")

    def _start_analysis(self, path: str, explicit: bool = False):
        if not path:
            return
        t = getattr(self, "_ana_ticket", None)
        if t is not None and not t.cancelled and not t.finished:
            if not explicit or t.running:
                return
            t.cancel()
        self.ana_bar.setValue(0)
        self.ana_bar.show()
        self.verdict_lbl.setText("Analizando la cadencia de fotogramas…")
        self.state.analysis_running = True
        self._ana_ticket = self._submit_doc(
            self._analysis_job, path, self.state.info,
            priority=self._S.EXPLICIT if explicit else self._S.BACKGROUND, name="análisis",
            delay_ms=0 if explicit else self._dwell_ms("analysis"),
            on_done=lambda a, p=path, c=self.case: self._analysis_done(a, p, c),
            on_fail=lambda m, p=path: self._analysis_failed(m, p),
            on_progress=self._analysis_progress)
        self._update_status_chips()

    def _show_analysis(self, a):
        if a.count and not a.partial:
            # el índice provisional (paquetes) se sustituye por el exacto: las marcas se trasladan por su
            # TIEMPO, no por su número, para que sigan señalando la misma imagen
            new = a.to_index()
            if len(self.state.index):
                self._remap_marks(self.state.index, new)
            self.state.index = new
        self.timeline.set_marks([t for t, d in zip(a.times, a.near_dup) if d])
        level, text = a.verdict()
        color = theme.colors()[{"ok": "ok", "aviso": "warn", "alerta": "alert"}[level]]
        self.verdict_lbl.setText(f"<span style='color:{color};font-size:16pt'>●</span> {text}")
        return level, text

    def _remap_marks(self, old, new):
        def m(f):
            if f is None or not len(new):
                return None
            if 0 <= f < len(old):
                return new.frame_at(old.times[f])
            return max(0, min(f, len(new) - 1))
        self.in_f, self.out_f = m(self.in_f), m(self.out_f)
        if getattr(self, "meas", None):
            self.meas = {k: m(v) for k, v in self.meas.items()}
        self.segments = [(m(x), m(y)) for x, y in (self.segments or []) if m(x) is not None and m(y) is not None]
        if self.segments or self.timeline.segments:
            self._refresh_segments()

    def _update_file_meta(self):
        info = self.state.info or {}
        parts = [human_size(media.fnum(info.get("format", {}).get("size")))]
        vs = media.main_video_stream(info)
        if vs:
            parts.append(f"{vs.get('width')}×{vs.get('height')}")
            parts.append((vs.get("codec_name") or "").upper())
            fps = media.parse_rate(vs.get("avg_frame_rate")) or media.parse_rate(vs.get("r_frame_rate"))
            if fps and not self.state.is_image:
                parts.append(f"{fps:.3f} fps")
        dur = media.fnum(info.get("format", {}).get("duration"))
        if dur and not self.state.is_image:
            parts.append(human_time(dur))
        if self.state.is_image and "Vídeo asociado" in (self.state.exif_basic or {}):
            parts.append("con vídeo")
        self.file_meta.setText(" · ".join(p for p in parts if p))

    def _analysis_progress(self, v):
        self.ana_bar.setValue(int(v * 100))
        self.state.analysisProgress.emit(v)

    def _analysis_done(self, a, path: str | None = None, case=None, from_cache: bool = False):
        if path is not None and path != self.state.path:
            return  # era de otra pestaña: se repetirá al volver a ella
        self.ana_bar.hide()
        self.state.analysis_running = False
        if a.cancelled or not self.state.path:
            return
        self.state.analysis = a
        level, text = self._show_analysis(a)
        self._work_apply()
        self._verify_markers()
        self._update_range()
        self._refresh_segments()
        if hasattr(self, "meas_rows"):
            self._update_measure()
        self.state.changed.emit()
        self._update_status_chips()
        st = a.stats()
        det = {k: st.get(k) for k in ("frames", "nominal_fps", "real_fps", "fps_from_median", "cfr",
                                      "exact_duplicates", "near_duplicates", "gaps")}
        if from_cache and self.modality != "analisis":
            return  # revisitar un archivo ya analizado no añade asientos al registro
        if from_cache:
            det["origen"] = ("resultado guardado de un análisis anterior de este mismo archivo (mismo tamaño, "
                             "fecha y muestras del contenido)")
        # el registro va al caso que estaba activo al lanzar el análisis (no al que haya ahora)
        (case or self.case).log("Análisis de fotogramas", entrada=self.state.path, entrada_sha256=self.state.sha256,
                                detalles=det, modo="pericial")  # el análisis lo hace siempre el procesador
        if level != "ok":
            toast(self, "Atención a la cadencia de fotogramas", text, level="warn" if level == "aviso" else "alert",
                  timeout_ms=12000)

    def _analysis_failed(self, msg, path: str | None = None):
        if path is not None and path != self.state.path:
            return
        self.ana_bar.hide()
        self.state.analysis_running = False
        self.state.analysis_error = msg
        self.verdict_lbl.setText("No se pudo analizar: " + msg)
        self.state.changed.emit()

    def _hash_done(self, h, path: str | None = None, case=None):
        if path is not None and path != self.state.path:
            return  # la huella era de otra pestaña: nunca se mezcla con el archivo que se ve
        self.hash_bar.hide()
        if not h:
            return
        self.state.hashes = h
        self.hash_lbl.setText(h["sha256"])
        self._verify_markers()
        if getattr(self, "_verify_first", None) == self.state.path:
            self._verify_first = None
            toast(self, "Huella calculada", "No había una huella anterior de este archivo con la que comparar. "
                                            "Queda anotada: desde ahora «Verificar integridad» dirá si ha cambiado.",
                  level="info")
        (case or self.case).log("Archivo abierto (solo lectura)", entrada=self.state.path, entrada_sha256=h["sha256"],
                      detalles={"md5": h["md5"], "tamaño_bytes": Path(self.state.path).stat().st_size})
        self.state.changed.emit()

    def verify_hash(self):
        if not self.state.path:
            return
        path, before = self.state.path, self.state.sha256
        if not before:
            # sin huella anterior no hay nada con lo que comparar: se calcula, se anota y se explica (0.13.4)
            self._verify_first = path
            self.statusBar().showMessage("Calculando la huella del original…", 4000)
            self.ensure_hash()
            return

        def done(h):
            ok = bool(h and h["sha256"] == before)
            self.case.log("Verificación de integridad", entrada=path, entrada_sha256=h["sha256"] if h else None,
                          detalles={"sha256_al_abrir": before, "coincide": ok})
            if ok:
                toast(self, "Integridad verificada", "La huella coincide: el original no ha cambiado.")
            else:
                QMessageBox.critical(self, "Integridad", "¡La huella NO coincide con la calculada al abrir!")

        run_with_progress(self, "Recalculando huella", file_hashes, path, on_done=done)

    # ================================================================== reproducción
    def _set_enabled(self, on: bool):
        for wdg in (self.info_btn, self.exp_btn, self.edit_btn, self.transport, self.timeline, self.photo_btn):
            wdg.setEnabled(on and (wdg is self.info_btn or not self.state.unreadable))
        self._menu_state()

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

    def _time(self) -> float | None:
        try:
            t = self.p.time_pos
        except Exception:
            return None
        return None if t is None else t - self._time_base()

    def _time_base(self) -> float:
        """Lo que hay que sumar a los tiempos del índice (contados desde el inicio del archivo, como FFmpeg) para
        tener los de mpv. Casi siempre es 0; en muchos MKV el sonido empieza un poco antes que la imagen, mpv y FFmpeg
        no cuentan desde el mismo punto y se veía el fotograma SIGUIENTE al indicado (0.15.2)."""
        path = self.view.loaded_path
        if self.state.is_image or not path:
            return 0.0
        if path not in self._bases:
            info = self.state.info
            if not info or not media.main_video_stream(info):
                return 0.0
            try:
                if self.p.path != path:
                    return 0.0
                start = self.p.demuxer_start_time
            except Exception:
                return 0.0
            if not isinstance(start, (int, float)):
                return 0.0
            base = media.start_time(info) - start
            self._bases[path] = base if 1e-4 < abs(base) < 3600 else 0.0
        return self._bases[path]

    def current_frame(self) -> int:
        t = self._target_time()
        if t is None:
            return -1
        return self.state.index.frame_at(t)

    def _tick_rate(self, paused: bool):
        """Ritmo del refresco: 50 por segundo reproduciendo (cabezal fluido, antes 20) y 8 en pausa o con la
        ventana minimizada (casi sin gasto en reposo; auditoría 0.11.1, R-02). Un salto o un cambio de pausa
        refresca al momento."""
        ms = 125 if (paused or self.isMinimized()) else 20
        if self.timer.interval() != ms:
            self.timer.setInterval(ms)

    def _tick(self):
        if getattr(self, "_closing", False):
            return
        if not self.state.path:
            self._tick_rate(True)
            return
        self._hw_n = getattr(self, "_hw_n", 0) + 1
        if self._hw_n % 20 == 1:
            self._hw_update()
        try:
            dur = self.p.duration or 0.0
            paused = self.p.pause
        except Exception:
            return
        self._tick_rate(bool(paused))
        self._reverse_tick(paused)
        if self._start_fix is not None:
            path, t0 = self._start_fix
            base = self._time_base()
            if path != self.view.loaded_path or path in self._bases:
                self._start_fix = None
                if base and paused and self._want_t is None and abs((self._time() or 0.0) - t0) < 0.3:
                    self.seek_abs(t0)
        if getattr(self, "_replay_until", None) is not None:
            self._check_replay(self._time())
        want = "play" if paused else "pause"
        if self.play_btn.property("iconName") != want:
            self.play_btn.setProperty("iconName", want)
            self.play_btn.setIcon(theme.icon(want, "#ffffff"))
        if self.timeline.duration != dur:
            self.timeline.set_duration(dur)
        if not paused:
            self._playing_intent = True
        elif getattr(self, "_playing_intent", False):
            self._playing_intent = False
            try:
                eof = bool(self.p.eof_reached)
            except Exception:
                eof = False
            if eof and not self.state.is_image:
                QTimer.singleShot(0, self._at_end)
        t = self._target_time()
        if t is None:
            return
        # En reposo (pausa, misma posición, nada nuevo) no se repinta nada: menos CPU con el vídeo parado
        sig = (t, paused, self.state.path, len(self.state.index), id(self.state.analysis), self.dup_act.isChecked(),
               self.frame_spin.hasFocus(), self.state.is_image, self.view._zoom, tuple(self.view._pan))
        if sig == getattr(self, "_tick_sig", None):
            return
        self._tick_sig = sig
        self.timeline.set_position(t)
        idx = self.state.index
        if self.state.is_image:
            self.time_chip.setText("Imagen fija")
            for wdg in (self.delta_chip, self.type_chip, self.dup_chip):
                wdg.hide()
            self._chips_on = False
            if self.frame_spin.value() != 0 or self.total_lbl.text() != "/ 0":
                self.frame_spin.blockSignals(True)
                self.frame_spin.setValue(0)
                self.frame_spin.blockSignals(False)
                self.total_lbl.setText("/ 0")
            self.hud.setText(Path(self.state.path).name)
            self.hud.adjustSize()
            self._photo_bar_update()
            return
        if not getattr(self, "_chips_on", False):
            self._chips_on = True
            self.transport.relayout()  # Δ y tipo vuelven si caben (y si el modo los muestra)
        st = media.start_time(self.state.info) if self.state.info else 0.0
        self.time_chip.setText(human_time(t))
        self.time_chip.setToolTip(f"t = {t:.6f} s · PTS {t + st:.6f}\n{self.TIME_TIP}")
        if len(idx):
            i = idx.frame_at(t)
            if self.frame_spin.maximum() != len(idx) - 1:
                self.frame_spin.setMaximum(len(idx) - 1)
            if not self.frame_spin.hasFocus():
                self.frame_spin.blockSignals(True)
                self.frame_spin.setValue(i)
                self.frame_spin.blockSignals(False)
            self.total_lbl.setText(f"/ {len(idx) - 1}" + ("" if idx.exact else " *"))
            self.total_lbl.setToolTip("" if idx.exact else "Índice provisional: el análisis completo aún no ha terminado")
            ftype = idx.types[i] if idx.types and i < len(idx.types) else ("I" if idx.is_key(i) else "")
            self.type_chip.setText(f"{ftype}{' · clave' if idx.is_key(i) else ''}" or "—")
            self.type_chip.setToolTip(frame_type_tip(ftype, idx.is_key(i)))
            d = idx.duration_of(i)
            self.delta_chip.setText(f"Δ {d * 1000:.2f} ms")
            a = self.state.analysis
            dup = a and i < len(a.near_dup) and a.near_dup[i]
            exact = bool(dup and a.exact_dup[i])
            self.dup_chip.setText("Idéntico" if exact else "Repetido")
            self.dup_chip.setToolTip(explain("Idéntico" if exact else "Repetido"))
            # Solo en pausa y si el usuario lo activa: durante la reproducción parpadearía sin parar.
            show = bool(dup) and self.dup_act.isChecked() and bool(self.p.pause)
            self.dup_chip.setVisible(show)
            self.hud.setText(self._hud_text(f"F {i}/{len(idx) - 1}  {human_time(t)}  {ftype}" + ("  ⚠" if show else ""), t))
        else:
            self.hud.setText(self._hud_text(human_time(t), t))
        self.hud.adjustSize()

    def toggle_play(self):
        if self.state.path:
            self.p.pause = not self.p.pause

    # Saltos sin bloqueo: como mucho un salto en curso en mpv y, como mucho, otro esperando
    # (el último pedido). Así arrastrar la línea de tiempo o mantener pulsada una flecha nunca
    # acumula trabajo atrasado: la imagen siempre persigue la posición más reciente.
    def _set_deint(self, on: bool):
        self.p.deinterlace = "yes" if on else "no"
        # Descartar fotogramas al buscar acelera los saltos exactos, pero el desentrelazado
        # crea fotogramas nuevos y podría hacer que se salte el fotograma pedido.
        self.p["hr-seek-framedrop"] = "no" if on else "yes"

    def seek_now(self, t: float):
        """Salto final (clic, soltar el ratón): se manda ya; mpv abandona el salto que estuviera a medias.
        Si hay miniatura se enseña al instante y se cambia por el fotograma exacto en cuanto llega."""
        self._scrub_idle.stop()
        img = self._strip_image(t)
        if img is not None:
            self.view.set_scrub_image(img)
        if self.view.scrub_image() is not None:
            self._overlay_wait = True
        self.seek_abs(t, urgent=True)

    def seek_abs(self, t: float, precise: bool = True, urgent: bool = False):
        if not self.state.path:
            return
        self._want_t = max(0.0, t)
        mode = "absolute+exact" if precise else "absolute+keyframes"
        if self._seek_busy and self._step_target is None and self._seek_inflight == (self._want_t, mode):
            self._seek_pending = None  # ya se está yendo justo ahí (p. ej. al soltar tras arrastrar)
            return
        self._seek_pending = (self._want_t, mode)
        if urgent and self._step_target is None:
            self._seek_flush()
        elif not self._seek_busy:
            self._seek_flush()

    def _seek_flush(self):
        if self._seek_pending is None:
            self._seek_busy = False
            return
        t, mode = self._seek_pending
        self._seek_pending = None
        self._seek_busy = True
        self._seek_inflight = (t, mode)
        self._seek_guard.start(600)  # por si mpv no avisa (p. ej. salto al mismo punto)
        try:
            self.p.command_async("seek", max(0.0, t + self._time_base()), mode)
        except Exception:
            self._seek_busy = False

    def _seek_timeout(self):
        if self._step_target is not None and self._seek_pending is None:
            # El paso no llegó: reintentarlo una vez y, si tampoco, ir con un salto exacto.
            if self._step_retry < 1 and self.p.pause:
                self._frame_step(self._step_target, self._step_retry + 1)
                return
            want = self._want_t
            self._seek_reset()
            if want is not None:
                self.seek_abs(want)
            return
        self._seek_settled()

    def _seek_settled(self):
        QTimer.singleShot(0, self._tick)  # posición nueva al momento aunque el refresco en pausa sea lento
        self._seek_guard.stop()
        self._step_poll.stop()
        self._step_target = None
        self._steps_pending = 0
        self._seek_busy = False
        if self._seek_pending is not None:
            self._seek_flush()
        elif self.view.scrub_image() is not None and not self._overlay_wait:
            pass  # se sigue arrastrando con miniaturas: la posición pedida es la del ratón
        else:
            self._want_t = None
            self._overlay_wait = False
            self.view.set_scrub_image(None)

    def _seek_reset(self):
        self._seek_guard.stop()
        self._step_poll.stop()
        self._step_target = None
        self._steps_pending = 0
        self._seek_busy = False
        self._seek_pending = None
        self._want_t = None
        self._overlay_wait = False
        if hasattr(self, "_scrub_idle"):
            self._scrub_idle.stop()
        self.view.set_scrub_image(None)

    def _scrub(self, t: float):
        """Arrastre: se enseña la miniatura más cercana (instantánea, sin saltos) y, cuando el ratón se
        queda quieto un momento o se suelta, mpv pone el fotograma exacto. Sin miniaturas (aún no están
        o hay ajustes de imagen activos) se va directamente al fotograma exacto."""
        img = self._strip_image(t)
        if img is None:
            if self.view.scrub_image() is not None:
                self._overlay_wait = True
            self.seek_abs(t)
            return
        self._want_t = max(0.0, t)
        self._overlay_wait = False
        self.view.set_scrub_image(img)
        self._scrub_idle.start()

    def _scrub_rest(self):
        if self._want_t is not None and self.view.scrub_image() is not None:
            self._overlay_wait = True
            self.seek_abs(self._want_t)

    def _strip_usable(self) -> bool:
        if self.state.is_image or not self.state.path:
            return False
        adjusted = (any(self.view_eq()) or self.sharpen.value() or self.lv_black.value()
                    or self.lv_white.value() != 100 or self.curve.currentIndex() or self.histeq.isChecked()
                    or self.gray.isChecked() or self.deint.isChecked())
        return not adjusted and not self.view.magnifier_on()

    def _strip_image(self, t: float):
        if not self._strip_usable():
            return None
        strip = self.strips.get(self.state.path)
        if strip is None:
            return None
        return strip.image_near(t)

    def _start_strip(self, delay_ms: int = 0):
        st = self.state
        if st.is_image or not st.path or not st.info or not media.main_video_stream(st.info):
            return
        strip = self.strips.get(st.path)
        if strip is None:
            v = media.main_video_stream(st.info)
            dur = media.fnum(st.info.get("format", {}).get("duration"), 0.0) or 0.0
            fps = media.parse_rate(v.get("avg_frame_rate")) or media.parse_rate(v.get("r_frame_rate")) or 25.0
            if dur <= 0:
                return
            strip = Strip(st.path, dur, fps)
            self.strips.put(strip)
        if strip.done or strip.failed:
            return
        self._submit_doc(strip.build, priority=self._S.OPPORTUNISTIC, name="miniaturas", delay_ms=delay_ms)

    def _target_time(self) -> float | None:
        """Posición pedida más reciente (aunque mpv aún no haya llegado) o la actual."""
        return self._want_t if self._want_t is not None else self._time()

    def goto_frame(self, i: int):
        idx = self.state.index
        if not len(idx):
            return
        i = max(0, min(i, len(idx) - 1))
        self._pause_for_step()
        self.seek_abs(idx.times[i])

    def _pause_for_step(self):
        # Durante un frame-step mpv se despausa un instante: volver a pausar ahí cancelaría el paso.
        if self._step_target is None and not self.p.pause:
            self.p.pause = True

    def goto_key(self, direction: int):
        idx = self.state.index
        if not len(idx):
            return
        i = self.current_frame()
        k = idx.prev_key(i - 1) if direction < 0 else idx.next_key(i + 1)
        if k is not None:
            self.goto_frame(k)

    def _focus_video(self):
        """Devuelve el teclado al vídeo: tras escribir en una casilla e Intro o Escape, I, O y las flechas vuelven a
        actuar sobre él (0.14.1)."""
        QTimer.singleShot(0, self.view.setFocus)  # después de que la casilla termine de atender la tecla

    def _frame_typed(self):
        if self._frame_edited:  # salir de la casilla sin haber escrito no mueve ni pausa el vídeo
            self._frame_edited = False
            self.goto_frame(self.frame_spin.value())

    TIME_TIP = "Tiempo desde el inicio del vídeo. Pulse para escribir a qué tiempo ir"

    def goto_time_dialog(self):
        """«Ir a un tiempo…» (Ctrl+Mayús+G o clic en el tiempo; 0.15.0)."""
        if not self.state.path or self.state.is_image or self.state.unreadable:
            return
        from .dialogs.goto_dialog import GotoTimeDialog
        dlg = GotoTimeDialog(self.state, self._target_time() or 0.0, self)
        if dlg.exec() and dlg.value is not None:
            self.goto_time(dlg.value)
        self._focus_video()

    def goto_time(self, t: float):
        """Al fotograma que se ve en el segundo `t`; si aún no hay índice, al tiempo escrito."""
        if len(self.state.index):
            self.goto_frame(self.state.index.frame_at(t))
        else:
            self._pause_for_step()
            self.seek_abs(t)

    def show_measure(self):
        """Pestaña «Medir» del panel derecho, desde el menú o buscando «velocidad»."""
        self.panel_act.setChecked(True)
        self.tabs.setCurrentIndex(3)
        self.statusBar().showMessage("Pulse A en el primer fotograma y B en el segundo; para la velocidad, escriba "
                                     "además la distancia", 6000)

    def _fill_speed_menu(self):
        self.speed_menu.clear()
        g = QActionGroup(self.speed_menu)
        for i in range(self.speed.count()):
            a = self.speed_menu.addAction(self.speed.itemText(i), lambda i=i: self.speed.setCurrentIndex(i))
            a.setCheckable(True)
            a.setChecked(i == self.speed.currentIndex())
            g.addAction(a)

    def focus_frame_box(self):
        self.frame_spin.setFocus()
        self.frame_spin.selectAll()

    def _swipe_step(self, n: int):
        """Trackpad: deslizar dos dedos en horizontal pasa fotogramas en un vídeo y fotos en modo foto."""
        if self.state.is_image:
            self.photo_step(n)
        else:
            self.step(n)

    JUMPS = [("f5", "5 fotogramas"), ("f10", "10 fotogramas"), ("f25", "25 fotogramas"), ("ms100", "100 ms"),
             ("ms500", "500 ms"), ("ms1000", "1 s"), ("ms5000", "5 s")]

    def _jump_tips(self):
        j = str(self.settings.value("nav/jump", "f10"))
        text = dict(self.JUMPS).get(j, "10 fotogramas")
        for b, word, key in ((getattr(self, "big_back_btn", None), "atrás", "←"),
                             (getattr(self, "big_fwd_btn", None), "adelante", "→")):
            if b is not None:
                b.setToolTip(f"{text} {word} (Mayús+{key}) · se cambia en Reproducir › Salto con Mayús + flecha")

    def big_jump(self, d: int):
        """Mayús + flecha y los botones ⏪ ⏩: salto configurable en fotogramas o en milisegundos
        (Reproducir › Salto con Mayús + flecha)."""
        self._jump_tips()
        j = str(self.settings.value("nav/jump", "f10"))
        if j.startswith("ms"):
            if not self.state.path or self.state.is_image:
                return
            self._pause_for_step()
            t = (self._target_time() or 0.0) + d * int(j[2:]) / 1000.0
            dur = self.p.duration or 0.0
            self.seek_abs(max(0.0, min(t, dur)) if dur else max(0.0, t))
        else:
            self.step(d * int(j[1:] or 10))

    def instant_replay(self):
        """R: vuelve N segundos atrás, reproduce a la velocidad actual y se detiene donde estaba."""
        if not self.state.path or self.state.is_image:
            return
        n = float(self.settings.value("nav/replay", 5))
        t0 = self._target_time() or 0.0
        if t0 <= 0:
            return
        self._replay_until = t0
        self.seek_abs(max(0.0, t0 - n))
        self.p.pause = False
        self.statusBar().showMessage(f"Repetición de los últimos {n:g} s; se detendrá en {human_time(t0)}", 3000)

    def _check_replay(self, t: float | None):
        ru = getattr(self, "_replay_until", None)
        if ru is None or t is None:
            return
        if t >= ru - 0.0005 or self.p.pause:
            self._replay_until = None
            if not self.p.pause:
                self.p.pause = True
                self.seek_abs(ru)

    def _slow_hold(self, on: bool):
        """Mantener S: cámara lenta (¼) mientras se pulsa; al soltar se recupera la velocidad y la pausa.
        No cambia la cadencia del archivo: solo la velocidad de reproducción."""
        if not self.state.path or self.state.is_image:
            return
        if on and getattr(self, "_slow_prev", None) is None:
            self._slow_prev = (float(self.p.speed or 1.0), bool(self.p.pause))
            self.p.speed = 0.25
            self.p.pause = False
        elif not on and getattr(self, "_slow_prev", None) is not None:
            sp, paused = self._slow_prev
            self._slow_prev = None
            self.p.speed = sp
            self.p.pause = paused

    def keyReleaseEvent(self, e):
        if e.key() == Qt.Key_S and not e.isAutoRepeat():
            self._slow_hold(False)
            return
        if e.key() == Qt.Key_K and not e.isAutoRepeat():
            self._k_down = False
            return
        super().keyReleaseEvent(e)

    def _jkl_key(self, k, repeat: bool):
        """Transporte J / K / L de los editores de vídeo (auditoría 0.11.1, U-03): L adelante y cada pulsación
        dobla la velocidad (1×, 2×, 4×, 8×); J igual hacia atrás; K pausa. Con K pulsada, J y L van fotograma a
        fotograma. El bucle del tramo pasa a {MOD}+L."""
        if not self.state.path or self.state.is_image:
            return
        if k == Qt.Key_K:
            if not repeat:
                self._k_down = True
                self._jkl = 0.0
                self._on_shuttle(0.0)
            return
        sign = 1 if k == Qt.Key_L else -1
        if getattr(self, "_k_down", False):
            self.step(sign)
            return
        if repeat:
            return
        cur = getattr(self, "_jkl", 0.0)
        try:
            playing = not self.p.pause
        except Exception:
            playing = False
        if not playing:
            cur = 0.0
        nxt = sign * 1.0 if cur * sign <= 0 else max(-8.0, min(8.0, cur * 2))
        self._jkl = nxt
        self._on_shuttle(nxt)
        toast(self, f"{'Adelante' if nxt > 0 else 'Atrás'} {abs(nxt):g}×", "J / L cambian la velocidad, K pausa.")

    def goto_event(self, kind: str, d: int):
        """Congelación (imagen repetida) o discontinuidad (salto de tiempo) siguiente / anterior."""
        a = self.state.analysis
        if not self.state.path or self.state.is_image:
            return
        if a is None:
            QMessageBox.information(self, "Analizar", "Hace falta el análisis de fotogramas (Analizar › Analizar archivo).")
            return
        i = self.current_frame()
        if kind == "freeze":
            starts = [k for k in range(len(a.near_dup)) if a.near_dup[k] and (k == 0 or not a.near_dup[k - 1])]
            starts = [max(0, k - 1) for k in starts]  # la primera imagen que se repite
        else:
            st = a.stats()
            starts = [k + 1 for k in st.get("gap_frames", [])]
        cand = [k for k in starts if (k > i if d > 0 else k < i)]
        if not cand:
            self.statusBar().showMessage("No hay más en esa dirección", 2500)
            return
        self.goto_frame(cand[0] if d > 0 else cand[-1])

    def step(self, n: int):
        if not self.state.path or self.state.is_image:
            return
        self._pause_for_step()
        if not len(self.state.index):
            try:
                self.p.command_async("frame-step" if n > 0 else "frame-back-step")
            except Exception:
                pass
            return
        idx = self.state.index
        i = self.current_frame()
        if n == 1 and i + 1 < len(idx):
            if not self._seek_busy and self._want_t is None:
                # Lo más rápido: decodificar solo el siguiente fotograma.
                self._want_t = idx.times[i + 1]
                self._seek_busy = True
                if self._frame_step(idx.times[i + 1]):
                    return
            elif self._step_target is not None and self._seek_pending is None:
                # Ya se está avanzando de uno en uno (tecla mantenida): encadenar otro paso.
                self._steps_pending += 1
                self._want_t = idx.times[i + 1]
                return
        self.goto_frame(i + n)

    def _frame_step(self, target: float, retry: int = 0) -> bool:
        self._step_target = target
        self._step_retry = retry
        self._seek_guard.start(400)  # red de seguridad si el paso no llega
        self._step_poll.start()
        try:
            self.p.command_async("frame-step")
            return True
        except Exception:
            self._seek_reset()
            return False

    def _step_check(self):
        if self._step_target is None:
            self._step_poll.stop()
            return
        t = self._time()
        if t is None or abs(t - self._step_target) >= 0.0005 or not self.p.pause:
            return  # mpv aún no ha terminado el paso (lo marca volviendo a pausa)
        idx = self.state.index
        if self._steps_pending > 0 and self._seek_pending is None:
            self._steps_pending -= 1
            j = idx.frame_at(self._step_target) + 1
            if j < len(idx):
                self._frame_step(idx.times[j])
                return
        self._seek_settled()

    def _set_mute(self, on: bool):
        self.p.mute = on
        self.mute_btn.setProperty("iconName", "volume-x" if on else "volume-2")
        self.mute_btn.setIcon(theme.icon("volume-x" if on else "volume-2"))

    def _set_volume(self, v: int):
        self.p.volume = v
        self.settings.setValue("volume", v)
        if v > 0 and self.mute_btn.isChecked():
            self.mute_btn.setChecked(False)

    def _fill_audio_menu(self):
        self.audio_menu.clear()
        tracks = [t for t in (self.p.track_list or []) if t.get("type") == "audio"]
        if not tracks:
            self.audio_menu.addAction("Sin pistas de audio").setEnabled(False)
        for t in tracks:
            label = f"{t.get('id')}: {t.get('lang') or ''} {t.get('title') or ''} ({t.get('codec')})"
            a = self.audio_menu.addAction(label, lambda tid=t.get("id"): setattr(self.p, "aid", tid))
            a.setCheckable(True)
            a.setChecked(bool(t.get("selected")))

    # ------------------------------------------------------------------ pantalla completa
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
        from .ui.feedback import _relayout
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

    # ------------------------------------------------------------------ tramo
    def mark_in(self):
        if len(self.state.index):
            self.in_f = self.current_frame()
            if self.out_f is not None and self.out_f < self.in_f:
                self.out_f = None
            self._update_range(show=True)

    def mark_out(self):
        if len(self.state.index):
            self.out_f = self.current_frame()
            if self.in_f is not None and self.in_f > self.out_f:
                self.in_f = None
            self._update_range(show=True)

    def clear_range(self):
        self.in_f = self.out_f = None
        self.loop_btn.setChecked(False)
        self._update_range()

    def _range_dragged(self, a, b):
        idx = self.state.index
        if not len(idx):
            return
        if a is not None:
            self.in_f = idx.frame_at(a)
        if b is not None:
            self.out_f = idx.frame_at(b)
        self._update_range(show=True)
        # Mostrar el fotograma exacto del asa soltada (la salida es el último fotograma incluido).
        f = self.in_f if self.timeline.last_handle == "in" else self.out_f
        if f is not None:
            self.timeline.position = idx.times[f]
            self.seek_now(idx.times[f])

    def _goto_mark(self, key: str):
        f = self.in_f if key == "in" else self.out_f
        if f is not None:
            self.goto_frame(f)

    def _range(self) -> tuple[int, int] | None:
        n = len(self.state.index)
        if not n or (self.in_f is None and self.out_f is None):
            return None
        return (self.in_f if self.in_f is not None else 0, self.out_f if self.out_f is not None else n - 1)

    def _range_buttons(self):
        """Los botones que trabajan con el tramo o con los segmentos, solo si los hay; si no, dicen qué falta."""
        for btns, on, why in ((self._range_btns, self.in_f is not None or self.out_f is not None,
                               "Marque antes un tramo: entrada (I) y salida (O)"),
                              (self._seg_btns, bool(self.segments), "Añada antes algún tramo a la lista")):
            for b in btns:
                if b.property("tip") is None:
                    b.setProperty("tip", b.toolTip())
                b.setEnabled(on)
                b.setToolTip(b.property("tip") if on else why)

    def _update_range(self, show: bool = False):
        self._range_buttons()
        r = self._range()
        idx = self.state.index
        for key, f in (("in", self.in_f), ("out", self.out_f)):
            self.range_rows[key].setText(f"{f} · {human_time(idx.times[f])}" if f is not None and len(idx) else "—")
        if not r:
            self.timeline.set_range(None, None)
            self.range_len.setText("Marque la entrada (I) y la salida (O), o arrastre las asas naranjas de la línea "
                                   "de tiempo.")
            self._apply_loop(self.loop_btn.isChecked())
            return
        a, b = r
        ta, tb = idx.times[a], idx.times[b] + idx.duration_of(b)
        self.timeline.set_range(idx.times[a], tb)
        self.range_len.setText(f"{b - a + 1} fotogramas · {tb - ta:.3f} s")
        if show:  # solo cuando el usuario marca el tramo, no al cambiar de pestaña o abrir
            self.tabs.setCurrentIndex(2)
        self._apply_loop(self.loop_btn.isChecked())

    def _apply_loop(self, on: bool):
        r = self._range()
        # sin tramo el bucle no se puede activar: el botón queda desactivado y sin marcar (V04: quedaba
        # marcado aunque mpv no repetía nada)
        self.loop_btn.setEnabled(bool(r))
        if hasattr(self, "_loop_panel_btn"):
            self._loop_panel_btn.setEnabled(bool(r))
        if on and not r:
            self.loop_btn.setChecked(False)  # vuelve a entrar con on=False
            self.statusBar().showMessage("Marque antes un tramo (I y O) para repetirlo en bucle", 4000)
            return
        try:
            if on and r:
                idx = self.state.index
                base = self._time_base()
                self.p["ab-loop-a"] = max(0.0, idx.times[r[0]] + base)
                self.p["ab-loop-b"] = idx.times[r[1]] + idx.duration_of(r[1]) * 0.5 + base
            else:
                self.p["ab-loop-a"] = "no"
                self.p["ab-loop-b"] = "no"
        except Exception:
            pass

    # ------------------------------------------------------------------ teclado
    def space_pressed(self):
        """Barra espaciadora: reproducir/pausa (en foto, la siguiente)."""
        if not self.state.path:
            return
        if self.state.is_image:
            self.photo_step(1)
        else:
            self.toggle_play()

    def keyPressEvent(self, e):
        k, mod = e.key(), e.modifiers()
        fw = QApplication.focusWidget()
        if k == Qt.Key_Escape and isinstance(fw, (QAbstractSpinBox, QLineEdit)):
            if fw is self.frame_spin:  # se descarta lo escrito
                fw.blockSignals(True)
                fw.setValue(max(0, self.current_frame()) if len(self.state.index) else 0)
                fw.blockSignals(False)
                self._frame_edited = False
            self._focus_video()
            e.accept()
            return
        if isinstance(fw, (QAbstractSpinBox, QLineEdit)):
            # una tecla que el campo de texto no usa (p. ej. «I» en la casilla de fotograma) no debe
            # marcar el tramo ni mover el vídeo
            e.accept()
            return
        big = bool(mod & Qt.ShiftModifier)
        ctrl = bool(mod & (Qt.ControlModifier | Qt.MetaModifier))
        if self.ui_mode == "ver" and not ctrl and k in (Qt.Key_I, Qt.Key_O, Qt.Key_A, Qt.Key_B):
            # en Ver no hay panel donde ver el tramo ni las medidas, y A y B lanzaban el análisis completo
            if self.state.path and not self.state.is_image:
                self.statusBar().showMessage("El tramo (I, O) y la medición (A, B) se marcan en los modos Editar y "
                                             "Pericial", 4000)
            return
        if k in (Qt.Key_PageDown, Qt.Key_PageUp) and not big:
            self.file_step(1 if k == Qt.Key_PageDown else -1)
            return
        if k == Qt.Key_Space:
            self.space_pressed()
            return
        if self.state.is_image and k in (Qt.Key_Right, Qt.Key_Left, Qt.Key_Home, Qt.Key_End, Qt.Key_Space):
            if k in (Qt.Key_Right, Qt.Key_Space):
                self.photo_step(1)
            elif k == Qt.Key_Left:
                self.photo_step(-1)
            else:
                self.photo_go(0 if k == Qt.Key_Home else -1)
            return
        if k == Qt.Key_Space:
            self.toggle_play()
        elif k == Qt.Key_Right:
            self.goto_key(1) if ctrl else (self.big_jump(1) if big else self.step(1))
        elif k == Qt.Key_Left:
            self.goto_key(-1) if ctrl else (self.big_jump(-1) if big else self.step(-1))
        elif k == Qt.Key_R and not ctrl and not big:
            self.instant_replay()
        elif k == Qt.Key_S and not ctrl and not big:
            if not e.isAutoRepeat():
                self._slow_hold(True)
        elif k == Qt.Key_Up:
            self.seek_abs((self._target_time() or 0) + 1.0)
        elif k == Qt.Key_Down:
            self.seek_abs(max(0.0, (self._target_time() or 0) - 1.0))
        elif k == Qt.Key_Home:
            self.goto_frame(0)
        elif k == Qt.Key_End:
            self.goto_frame(len(self.state.index) - 1)
        elif k == Qt.Key_I and not ctrl:
            self.mark_in()
        elif k == Qt.Key_O and not ctrl:
            self.mark_out()
        elif k == Qt.Key_L and ctrl:
            if self._range():
                self.loop_btn.toggle()
            else:
                self._apply_loop(True)  # explica que falta el tramo; no marca nada
        elif k in (Qt.Key_J, Qt.Key_K, Qt.Key_L) and not big:
            self._jkl_key(k, e.isAutoRepeat())
        elif k == Qt.Key_A and not ctrl:
            self.mark_measure("a")
        elif k == Qt.Key_B and not ctrl:
            self.mark_measure("b")
        elif k == Qt.Key_Escape and self.isFullScreen():
            self.toggle_fullscreen()
        else:
            super().keyPressEvent(e)

    # ================================================================== imagen
    def _eq_changed(self, prop: str, value: int):
        if getattr(self.view, "software_gl", False):
            try:
                self.p.command_async("set", prop, str(value))  # sin esperar: la ventana no se para
            except Exception:
                pass
            self.view.refresh_magnifier()
        else:
            self._apply_filters()

    def _apply_filters(self, *_):
        """Los cambios de los controles se agrupan: aunque el deslizador mande muchos valores
        seguidos, se aplica solo el último en cada vuelta de la interfaz (nunca se acumula retraso)."""
        if not hasattr(self, "_adj_timer"):
            self._adj_timer = QTimer(self)
            self._adj_timer.setSingleShot(True)
            self._adj_timer.setInterval(0)
            self._adj_timer.timeout.connect(self._apply_filters_now)
        self._adj_timer.start()

    def _apply_filters_now(self):
        if getattr(self, "_closing", False):
            return
        self._update_status_chips()
        self._adj_note()
        self._apply_filters_now2()

    def _apply_filters_now2(self):
        """Todos los ajustes (brillo, contraste, gamma, saturación, nitidez, niveles, curva, grises y
        ecualizar histograma) van en un sombreador de la tarjeta gráfica cuyo código no cambia al
        mover un control (los valores van en una textura): mpv reutiliza el programa compilado. Las
        órdenes a mpv son asíncronas para que la ventana nunca espere."""
        from . import gpu_adjust
        if getattr(self.view, "software_gl", False):
            return self._apply_filters_vf()
        params = gpu_adjust.live_params(*self.view_eq(), self.lv_black.value(), self.lv_white.value(),
                                        self.gray.isChecked(), self.sharpen.value())
        curve, heq = self.curve.currentData() or "", self.histeq.isChecked()
        src = None if gpu_adjust.is_neutral(params, curve, heq) else gpu_adjust.live_shader(curve, heq, params)
        try:
            # lo aplicado se recuerda en CADA reproductor: con un solo valor para toda la ventana, una pestaña con
            # un reproductor nuevo y el mismo ajuste se quedaba sin aplicarlo (0.13.4)
            v = self.view
            if src != getattr(v, "shader_src", None):
                v.shader_src = src
                v.shader_files = getattr(v, "shader_files", [])
                self.p.command_async("change-list", "glsl-shaders", "clr", "")
                if src:
                    self._shader_n = getattr(self, "_shader_n", 0) + 1
                    f = Path(self.tmp) / f"ajustes_{self._shader_n}.glsl"
                    f.parent.mkdir(parents=True, exist_ok=True)
                    f.write_text(src, encoding="utf-8")
                    self.p.command_async("change-list", "glsl-shaders", "append", str(f))
                    v.shader_files.append(f)
                while len(v.shader_files) > 3:  # los anteriores ya no los usa este reproductor
                    v.shader_files.pop(0).unlink(missing_ok=True)
            if not getattr(v, "eq_reset", False):
                for prop in ("brightness", "contrast", "gamma", "saturation"):
                    self.p.command_async("set", prop, "0")  # el ajuste lo hace el sombreador
                v.eq_reset = True
            if getattr(self, "_vf_now", "") != "":
                self._vf_now = ""
                self.p.command_async("set", "vf", "")
        except Exception as e:  # noqa: BLE001
            self.statusBar().showMessage(f"Ajuste no disponible: {e}", 5000)
        self.view.refresh_magnifier()

    def _apply_filters_vf(self):
        """Sin tarjeta gráfica (renderizado por software) mpv no admite sombreadores: se usan filtros."""
        filters = []
        if self.histeq.isChecked():
            filters.append("lavfi=[histeq=strength=0.25]")
        if self.sharpen.value():
            filters.append(f"lavfi=[unsharp=5:5:{self.sharpen.value() / 10.0:.2f}:5:5:0]")
        if self.gray.isChecked():
            filters.append("lavfi=[hue=s=0]")
        lv = levels_filter(self.lv_black.value(), self.lv_white.value())
        if lv:
            filters.append(f"lavfi=[{lv}]")
        spec = self.curve.currentData()
        if spec:
            filters.append(f"lavfi=[{spec}]")
        try:
            self.p.vf = ",".join(filters)
        except Exception as e:  # noqa: BLE001
            self.statusBar().showMessage(f"Filtro no disponible: {e}", 5000)
        self.view.refresh_magnifier()

    def auto_adjust(self, whole_video: bool):
        """Ajuste automático de niveles: según el fotograma visible o según todo el vídeo."""
        from . import gpu_adjust
        if not self.state.path:
            return

        def apply(vals: dict, what: str):
            self.sliders["brightness"].setValue(0)
            self.sliders["contrast"].setValue(0)
            self.sliders["gamma"].setValue(vals["gamma"])
            self.lv_white.setValue(100)  # orden: así Negro y Blanco no se empujan entre sí
            self.lv_black.setValue(vals["black"])
            self.lv_white.setValue(vals["white"])
            toast(self, "Ajuste automático", f"{what}: negro {vals['black']} %, blanco {vals['white']} %, "
                                              f"gamma {vals['gamma']:+d}. Solo en pantalla.")

        if not whole_video or self.state.is_image:
            img = self.view.grab_current_frame()
            if img is None or img.isNull():
                QMessageBox.information(self, "Ajuste automático", "No se pudo leer la imagen visible. "
                                                                   "Inténtelo de nuevo en un momento.")
                return
            from PySide6.QtGui import QImage
            g = img.scaled(480, 480, Qt.KeepAspectRatio, Qt.SmoothTransformation).convertToFormat(QImage.Format_Grayscale8)
            data = b"".join(bytes(g.constScanLine(y))[:g.width()] for y in range(g.height()))
            apply(gpu_adjust.auto_levels(gpu_adjust.luma_histogram(data)), "Según esta imagen")
            return
        src = self.state.path
        dur = media.fnum((self.state.info or {}).get("format", {}).get("duration")) or 0.0
        if dur <= 0 and len(self.state.index):
            dur = self.state.index.times[-1]

        def job(progress=None, cancelled=None):
            data = ops.sample_luma(src, dur, 40, progress, cancelled)
            if not data:
                raise RuntimeError("No se pudo leer ningún fotograma del vídeo")
            return gpu_adjust.auto_levels(gpu_adjust.luma_histogram(data))

        def done(vals):
            # si mientras tanto se cambió de pestaña o de archivo, el ajuste no es de lo que se ve: se descarta
            if self.state.path != src:
                toast(self, "Ajuste automático", "Se descartó el ajuste de todo el vídeo porque ahora se está "
                                                 "viendo otro archivo. Vuelva a pedirlo en su pestaña.", level="warn")
                return
            apply(vals, "Según todo el vídeo")

        run_with_progress(self, "Ajuste automático (todo el vídeo)", job, on_done=done)

    def reset_adjust(self):
        cur = self._get_adjust()
        self._set_adjust({k: cur[k] for k in ("speed", "audio_delay", "sub_delay", "dist", "listen") if k in cur})
        self.rot.setCurrentIndex(0)
        self.set_aspect("")
        self.view.reset_view()

    # ------------------------------------------------------------------ proporción de la imagen (0.15.0)
    def choose_aspect(self, choice: str | None):
        """Elegida en el panel o en Ver › Proporción de la imagen. None = «Otra…»: se pregunta."""
        if not self.state.path or self.state.is_image or self.state.unreadable:
            self._aspect_shown()
            return
        if choice is None:
            text = self.aspect if ":" in self.aspect else ""
            while True:
                text, ok = QInputDialog.getText(self, "Proporción de la imagen",
                                                "Ancho y alto, o el resultado de dividirlos (4:3, 640:480, 1,85):",
                                                text=text)
                if not ok:
                    self._aspect_shown()
                    return
                choice = aspect.parse(text)
                if choice:
                    break
                QMessageBox.information(self, "Proporción de la imagen", f"«{text}» no es una proporción válida. "
                                                                         "Escriba, por ejemplo, 4:3 o 1,85.")
        self.set_aspect(choice)
        self.keep_work()

    def set_aspect(self, choice: str):
        """Proporción con la que se ve este vídeo. El original no cambia; se guarda con el tramo y las mediciones."""
        self.aspect = choice or ""
        self._apply_aspect()

    def _apply_aspect(self):
        """La pasa a mpv y la refleja en el panel. También al conocer la ficha del vídeo o al comparar: con dos
        imágenes a la vez, cada una va con la suya."""
        value = "-1" if self.compare_file or self.state.is_image else aspect.mpv_value(self.state.info, self.aspect)
        try:
            self.p["video-aspect-override"] = value
        except Exception:
            pass
        self._aspect_shown()

    def _aspect_shown(self):
        i = self.aspect_box.findData(self.aspect)
        if i < 0:  # una escrita a mano: se añade a la lista
            i = self.aspect_box.count() - 1
            self.aspect_box.insertItem(i, self.aspect, self.aspect)
        self.aspect_box.setCurrentIndex(i)
        text = "" if self.state.is_image else aspect.explain(self.state.info, self.aspect)
        self.aspect_lbl.setText(text)
        self.aspect_lbl.setVisible(bool(text))

    def _fill_aspect_menu(self):
        self.aspect_menu.clear()
        g = QActionGroup(self.aspect_menu)
        for i in range(self.aspect_box.count()):
            key = self.aspect_box.itemData(i)
            a = self.aspect_menu.addAction(self.aspect_box.itemText(i), lambda k=key: self.choose_aspect(k))
            if key is not None:
                a.setCheckable(True)
                a.setChecked(key == self.aspect)
                g.addAction(a)

    def _get_adjust(self) -> dict:
        d = {k: sl.value() for k, sl in self.sliders.items()}
        try:
            d.update(audio_delay=float(self.p.audio_delay or 0.0), sub_delay=float(self.p.sub_delay or 0.0))
        except Exception:
            pass
        d.update(speed=self.speed.currentIndex(), dist=self.dist.value())
        d.update(sharpen=self.sharpen.value(), black=self.lv_black.value(), white=self.lv_white.value(),
                 curve=self.curve.currentIndex(), histeq=self.histeq.isChecked(), gray=self.gray.isChecked(),
                 deint=self.deint.isChecked(), listen=dict(self.listen_settings()))
        return d

    def _set_adjust(self, d: dict | None):
        """Pone los controles de imagen (sin ajustes si d es None) y aplica todo de una vez."""
        d = d or {}
        ws = list(self.sliders.values()) + [self.sharpen, self.lv_black, self.lv_white, self.curve, self.histeq,
                                            self.gray, self.deint]
        for w in ws:
            w.blockSignals(True)
        try:
            for k, sl in self.sliders.items():
                sl.setValue(int(d.get(k, 0)))
            self.sharpen.setValue(int(d.get("sharpen", 0)))
            self.lv_black.setValue(int(d.get("black", 0)))
            self.lv_white.setValue(int(d.get("white", 100)))
            self.curve.setCurrentIndex(int(d.get("curve", 0)))
            self.histeq.setChecked(bool(d.get("histeq")))
            self.gray.setChecked(bool(d.get("gray")))
            self.deint.setChecked(bool(d.get("deint")))
        finally:
            for w in ws:
                w.blockSignals(False)
        # las casillas numéricas van enlazadas a los deslizadores por señales: se sincronizan aquí
        for sl in list(self.sliders.values()) + [self.sharpen, self.lv_black, self.lv_white]:
            sl._spin.blockSignals(True)
            sl._spin.setValue(sl.value())
            sl._spin.blockSignals(False)
        if getattr(self.view, "software_gl", False):
            for k, sl in self.sliders.items():
                try:
                    self.p.command_async("set", k, str(sl.value()))
                except Exception:
                    pass
        self._set_deint(self.deint.isChecked())
        # velocidad, desfases y distancia de Medir también son de cada archivo
        self.speed.setCurrentIndex(int(d.get("speed", SPEEDS.index(1.0))))
        try:
            self.p.speed = self.speed.currentData()
            self.p.audio_delay = float(d.get("audio_delay", 0.0))
            self.p.sub_delay = float(d.get("sub_delay", 0.0))
        except Exception:
            pass
        self.dist.blockSignals(True)
        self.dist.setValue(float(d.get("dist", 0.0)))
        self.dist.blockSignals(False)
        self.set_listen(d.get("listen") or {}, measure=False)
        self._apply_filters()

    def view_eq(self) -> tuple[int, int, int, int]:
        return tuple(self.sliders[k].value() for k in ("brightness", "contrast", "gamma", "saturation"))

    def _zoom_changed(self, z: float):
        self.zoom_val.setText(f"{z * 100:.0f} %")
        if self.state.is_image:
            self.photo_zoom.setText(self._photo_scale_text())

    # ================================================================== operaciones
    def _need_video(self) -> bool:
        if not self.state.path:
            return False
        if self.state.is_image:
            QMessageBox.information(self, APP_NAME, "Esta función es para vídeo. Para fotos use «Fotos».")
            return False
        if self.state.unreadable:
            QMessageBox.information(self, APP_NAME, "Este archivo no se puede ver, así que no hay fotogramas que "
                                                    "exportar, medir ni recortar.")
            return False
        if not len(self.state.index):
            self.ensure_index()
            QMessageBox.information(self, APP_NAME, "Se está leyendo el índice de fotogramas del archivo. "
                                                    "Vuelva a intentarlo en un momento.")
            return False
        self.ensure_hash()  # la operación lo registrará con la huella del original
        return True

    def ensure_index(self):
        """Pide ya el índice de fotogramas (sin esperar a que el usuario se quede en el archivo)."""
        st = self.state
        if st.is_image or not st.info or len(st.index) or st.analysis:
            return
        if any(t.name == "índice" for t in self.sched.pending(self._doc_tag()) if t.running):
            return
        self.sched.cancel(lambda t: t.tag == self._doc_tag() and t.name == "índice")
        self._submit_doc(self._index_job, st.path, st.info, priority=self._S.EXPLICIT, name="índice",
                         on_done=self._index_done)

    def _need_range(self, what: str) -> tuple[int, int] | None:
        r = self._range()
        if not r:
            self.tabs.setCurrentIndex(2)
            QMessageBox.information(self, what, "Marque antes la entrada (I) y la salida (O) del tramo, o arrastre las "
                                                "asas naranjas de la línea de tiempo.")
        return r

    def show_info(self):
        if not self.state.path:
            return
        if self._info_dlg is None:
            self._info_dlg = InfoDialog(self.state, self.case, self)
            self._info_dlg.shownChanged.connect(self._info_shown)
        self._info_dlg.case = self.case
        # la ficha ampliada necesita los metadatos y, en vídeo, el análisis: se piden ahora
        self.ensure_hash()
        if self.state.exif is None and self.state.gps is None:
            self.sched.cancel(lambda t: t.tag == self._doc_tag() and t.name == "metadatos" and not t.running)
            self._submit_doc(self._meta_job, self.state.path, self.state.info, self.state.is_image,
                             priority=self._S.EXPLICIT, name="metadatos",
                             on_done=lambda r: (self._meta_done(r), self._info_dlg and self._info_dlg.refresh()))
        self.request_analysis(quiet=True)
        self._info_dlg.refresh()
        self._info_dlg.show()
        self._info_dlg.raise_()

    def hide_info(self):
        if self._info_dlg is not None:
            self._info_dlg.hide()

    def toggle_info(self):
        if self._info_dlg is not None and self._info_dlg.isVisible():
            self.hide_info()
        else:
            self.show_info()

    def _info_shown(self, on: bool):
        if self.info_btn.isChecked() != on:
            self.info_btn.setChecked(on)

    def _mag_changed(self, on: bool):
        for w in (self.mag_btn, self.mag_act):
            if w.isChecked() != on:
                w.blockSignals(True)
                w.setChecked(on)
                w.blockSignals(False)
        if on:
            self.statusBar().showMessage("Lupa activa: mueva el puntero sobre la imagen · Alt + rueda cambia el "
                                         "aumento · Z para quitarla", 6000)

    def annotate(self):
        """«Anotar»: congela la selección (foto o fotograma en pausa, confirmado por mpv), prepara la
        base sin pérdida con las correcciones del visor en segundo plano y abre el editor. No pregunta dónde
        guardar: el destino se elige al exportar."""
        if not self.state.path:
            return
        if not self._release_marks_editor():
            return
        # Petición con su contexto (caso, documento, generación): si cambia mientras se espera a que el vídeo
        # se detenga o mientras se prepara la imagen, la petición caduca y no se abre nada.
        self._annot_seq = getattr(self, "_annot_seq", 0) + 1
        self._annot_req = self._annot_token()
        if self.state.is_image:
            self._annotate_now()
            return
        if not self._need_video():
            return
        self._pause_for_step()
        self._annot_wait = 0
        self._annotate_when_settled()

    def _annot_token(self) -> tuple:
        return (getattr(self, "_annot_seq", 0), str(self.case.root), self.state.path, self._gen)

    def _annot_valid(self) -> bool:
        return getattr(self, "_annot_req", None) == self._annot_token()

    def _release_marks_editor(self) -> bool:
        """Hay un editor abierto: si es la MISMA imagen (archivo, pista y fotograma) se trae al frente; si es
        otra, se cierra solo cuando no tiene cambios o el perito decide qué hacer con ellos."""
        ed = getattr(self, "marks_editor", None)
        if ed is None:
            return True
        try:
            sel = ed.sel
        except RuntimeError:
            self.marks_editor = None
            return True
        root = getattr(sel, "case_root", None)
        same_case = root is None or str(root) == str(self.case.root)
        # misma imagen = mismo caso, mismo archivo Y la misma versión del archivo (firma), y en vídeo la
        # misma pista y fotograma (auditoría 0.10.1, A02: el editor del caso A se reactivaba desde el caso B)
        same = same_case and sel.src == self.state.path and (
            not getattr(sel, "sig", None) or not self.state.file_sig or sel.sig == self.state.file_sig)
        if same and sel.kind == "video":
            vs = (media.main_video_stream(self.state.info or {}) or {}).get("index")
            same = sel.ordinal == self.current_frame() and sel.stream_index == vs
        if same:
            ed.raise_()
            ed.activateWindow()
            return False
        if ed.has_changes():
            where = (f"{Path(sel.src).name}" + (f", fotograma {sel.ordinal}" if sel.kind == "video" else ""))
            if not same_case:
                where += f", del caso «{Path(root).name}»"
            box = QMessageBox(QMessageBox.Question, "Anotar",
                              f"El editor de marcas abierto tiene cambios en otra imagen ({where}). "
                              + ("Esos cambios pertenecen a OTRO caso y no se pasarán a este. " if not same_case
                                 else "") + "¿Qué desea hacer?", parent=self)
            b_save = box.addButton("Guardar borrador y marcar esta" if same_case
                                   else "Guardar borrador en su caso y marcar esta", QMessageBox.AcceptRole)
            b_back = box.addButton("Volver al editor", QMessageBox.RejectRole)
            box.addButton(QMessageBox.Cancel)
            box.exec()
            if box.clickedButton() is b_back:
                ed.raise_()
                ed.activateWindow()
                return False
            if box.clickedButton() is not b_save or not ed.save_draft():
                return False
        ed.close()
        self.marks_editor = None
        return True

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

    def _settled(self) -> bool:
        """mpv ha llegado al fotograma pedido y lo ha pintado (no queda ningún salto ni paso en curso)."""
        return (self._want_t is None and self._step_target is None and not getattr(self, "_seek_busy", False)
                and bool(self.p.pause))

    def _annotate_when_settled(self):
        if not self._annot_valid():
            self.statusBar().showMessage("«Anotar» cancelado: cambió el archivo o el caso.", 4000)
            return
        if self._settled():
            self._annotate_now()
            return
        self._annot_wait = getattr(self, "_annot_wait", 0) + 1
        if self._annot_wait > 75:  # unos 3 s
            QMessageBox.information(self, "Anotar", "El vídeo aún no ha llegado al fotograma pedido. "
                                    "Espere un momento y vuelva a pulsar «Anotar».")
            return
        self.statusBar().showMessage("Esperando a que el vídeo se detenga en el fotograma…", 1500)
        QTimer.singleShot(40, self._annotate_when_settled)

    def _annotate_selection(self):
        from .services.capture import Selection
        src = self.state.path
        rot = int(self.rot.currentData() or 0) % 360
        common = dict(src=src, sig=self.state.file_sig, sha=self.sha_of(src), case_root=str(self.case.root),
                      rotation=rot, visible=self.view.visible_fraction())
        if self.state.is_image:
            chain = self.view_filter_chain()
            return Selection("photo", filters=tuple(chain), adj_desc=self._adjust_description() if chain else "",
                             view_path=self.state.view_path or src, reduced=bool(self.state.view_full), **common)
        idx = self.state.index
        i = self.current_frame()
        if not (0 <= i < len(idx)):
            return None
        info = self.state.info or {}
        vs = media.main_video_stream(info) or {}
        chain = self.view_filter_chain(full=True, rotate=False)
        t = idx.times[i]
        return Selection("video", stream_index=vs.get("index"), ordinal=i, t=t, pts=round(t + media.start_time(info), 6),
                         gap=idx.seek_gap(i), tie_skip=idx.tie_skip(i), index_exact=bool(getattr(idx, "exact", False)),
                         linear=media.is_raw_stream(info), total=len(idx), filters=tuple(chain),
                         size=aspect.target(info, self.aspect), size_desc=aspect.describe(info, self.aspect),
                         adj_desc=self._adjust_description(full=True) if chain else "", **common)

    def _annotate_now(self):
        if not self._source_ok("Anotar"):
            return
        sel = self._annotate_selection()
        if sel is None:
            QMessageBox.information(self, "Anotar", "Aún no se conoce la posición exacta del vídeo. Espere un "
                                                           "momento y vuelva a intentarlo.")
            return
        from .services.capture import capture
        work = Path(self.tmp) / f"marcas_{sel.session}"
        st_ctx = self._stamp_context(sel.sha) if sel.kind == "video" else None

        def rows(o):
            if sel.kind == "video":
                ctx = dict(st_ctx, sha=self._marks_sha.get(sel.session) or sel.sha)
                keys = ["fotograma", "tiempo", "pts", "archivo", "sha", "resolucion", "exportado", "caso"]
                return self._stamp_rows(ctx, keys, sel.ordinal)  # «Contenido» lo pone el editor según la salida
            return [("Archivo", Path(sel.src).name), ("SHA-256", self._marks_sha.get(sel.session) or sel.sha or "—"),
                    ("Exportado", datetime.now().astimezone().strftime("%d/%m/%Y %H:%M:%S %z")),
                    ("Caso", Path(sel.case_root).name)]  # «Contenido» lo pone el editor según la salida

        req = self._annot_token()
        self._annot_req = req

        def done(cap):
            import shutil
            from .dialogs.annotate_dialog import MarksEditor
            if req != self._annot_token() or getattr(self, "marks_editor", None) is not None:
                shutil.rmtree(work, ignore_errors=True)  # petición caducada: no se abre un editor de otro contexto
                self.statusBar().showMessage("«Anotar» descartado: cambió el archivo o el caso.", 4000)
                return
            self._marks_sha[sel.session] = cap.sha
            ed = MarksEditor(self, sel, cap, work, stamp_rows=rows)
            self.marks_editor = ed
            ed.show()

        def failed(msg):
            import shutil
            shutil.rmtree(work, ignore_errors=True)
            QMessageBox.critical(self, "Anotar", msg)

        what = f"Preparando el fotograma {sel.ordinal}" if sel.kind == "video" else "Preparando la foto"
        self.tasks.start(what, ops.in_mode(lambda progress=None, cancelled=None: capture(sel, work, progress, cancelled),
                                           "pericial"), on_done=done, on_fail=failed)

    def _stamp_context(self, sha: str | None, idx=None) -> dict:
        """Instantánea ÚNICA de todo lo que identifica la extracción (archivo, firma, pista, índice, tipos,
        repetidos, tiempos): se toma ANTES de mostrar el diálogo y de ella salen los píxeles, el nombre, la
        ficha, los datos impresos, el CSV y el registro. Si el análisis termina mientras tanto, esta copia
        no cambia (y la exportación se detiene para que se vuelva a elegir con el índice nuevo)."""
        idx = idx if idx is not None else self.state.index
        info, an = self.state.info or {}, self.state.analysis
        vs = media.main_video_stream(info) or {}
        same = bool(an) and len(an.times) == len(idx)  # el análisis corresponde a este índice
        return {"src": self.state.path, "sha": sha, "n": len(idx), "st": media.start_time(info),
                "idx": idx, "times": list(idx.times), "exact_idx": bool(getattr(idx, "exact", False)),
                "types": list(idx.types or (an.types if same else [])),
                "keys": set(idx.keyframes), "near": list(an.near_dup) if same else None,
                "exact": list(an.exact_dup) if same else None, "rec": media.recording_start(info),
                "rec_field": media.recording_field(info),
                "res": f"{vs.get('width')}×{vs.get('height')}" if vs.get("width") else "—",
                "case": Path(str(self.case.root)).name, "vs_index": vs.get("index"),
                "linear": media.is_raw_stream(info), "sig": self.state.file_sig}

    @staticmethod
    def _stamp_rows(ctx: dict, keys: list[str], i: int, free_text: str = "") -> list[tuple[str, str]]:
        from datetime import timedelta
        t = ctx["times"][i]
        rows = []
        for k in ops.order_stamp_keys(list(keys)):
            if k == "fotograma":
                rows.append(("Fotograma", f"{i}  (de 0 a {ctx['n'] - 1})"))
            elif k == "tiempo":
                rows.append(("Tiempo", f"{human_time(t)}  ({t:.6f} s)"))
            elif k == "pts":
                rows.append(("PTS", f"{t + ctx['st']:.6f} s"))
            elif k == "tipo":
                ft = ctx["types"][i] if i < len(ctx["types"]) else ""
                rows.append(("Tipo", (ft or "—") + (" · clave" if i in ctx["keys"] else "")))
            elif k == "repetido":
                near, exact = ctx["near"], ctx["exact"]
                if near is None or i >= len(near):
                    v = "sin analizar"
                elif exact[i]:
                    v = "IDÉNTICO al anterior (misma suma de control)"
                elif near[i]:
                    v = "REPETIDO (sin cambios apreciables)"
                else:
                    v = "no: imagen nueva"
                rows.append(("Repetido", v))
            elif k == "delta":
                tt = ctx["times"]
                j = i + 1
                while j < len(tt) and tt[j] <= t:
                    j += 1
                if j < len(tt):
                    v = f"{(tt[j] - t) * 1000:.3f} ms" + (" (hasta el siguiente tiempo distinto)" if j > i + 1 else "")
                else:  # último fotograma: el archivo no dice cuánto dura; no se inventa
                    v = "desconocida (último fotograma)"
                rows.append(("Duración Δ", v))
            elif k == "fecha" and ctx["rec"] is not None:
                d = ctx["rec"] + timedelta(seconds=t)
                zone = d.strftime("%z") if d.tzinfo else "zona horaria desconocida"
                rows.append(("Fecha metad.", d.strftime("%d/%m/%Y %H:%M:%S.") + f"{d.microsecond // 1000:03d}"
                             + f" {zone} ({ctx.get('rec_field') or 'metadatos'}, sin verificar)"))
            elif k == "camara":
                from .services import telemetry
                try:
                    v = telemetry.load(ctx["src"]).text_at(t) or "sin datos de la cámara en este instante"
                except Exception as e:  # noqa: BLE001  (un dato opcional no impide exportar el fotograma)
                    v = f"no se han podido leer ({e})"
                rows.append(("Cámara", v))
            elif k == "archivo":
                rows.append(("Archivo", Path(ctx["src"]).name))
            elif k == "sha":
                rows.append(("SHA-256", ctx["sha"] or "—"))
            elif k == "resolucion":
                rows.append(("Resolución", ctx["res"]))
            elif k == "exportado":
                rows.append(("Exportado", datetime.now().astimezone().strftime("%d/%m/%Y %H:%M:%S %z")))
            elif k == "caso":
                rows.append(("Caso", ctx["case"]))
        if free_text:
            rows.append(("Nota", free_text))
        return rows

    def export_frame(self):
        if not self.state.path:
            return
        if self.state.is_image:
            self.export_photo_view()
            return
        self._export_frame_dialog()

    def export_frame_again(self):
        """Exporta el fotograma actual como el último de ESTE vídeo (mismas opciones y carpeta), sin preguntar.
        Si aún no se ha exportado ninguno de este vídeo, o su carpeta ya no existe, pregunta como siempre."""
        if not self.state.path:
            return
        if self.state.is_image:
            self.export_photo_view()
            return
        self._export_frame_dialog(repeat=True)

    def _export_frame_dialog(self, repeat: bool = False):
        if not self._need_video():
            return
        # Se fija UNA sola vez qué fotograma se exporta (en pausa), antes de mostrar el diálogo: el
        # número del título, el del archivo y los píxeles corresponden siempre al mismo instante.
        self._pause_for_step()
        idx = self.state.index
        i = self.current_frame()
        if not (0 <= i < len(idx)):
            QMessageBox.information(self, "Exportar fotograma", "Aún no se conoce la posición exacta del vídeo. "
                                                                "Espere un momento y vuelva a intentarlo.")
            return
        if not self._source_ok("Exportar fotograma"):
            return
        t, gap, exact_idx = idx.times[i], idx.seek_gap(i), bool(getattr(idx, "exact", False))
        skip = idx.tie_skip(i)
        st_ctx = self._stamp_context(None, idx)  # instantánea única, antes del diálogo
        chain = self.view_filter_chain(full=True)
        info, choice = self.state.info or {}, self.aspect
        size = aspect.target(info, choice)  # tamaño con la proporción corregida; None = no hace falta
        prev = self._frame_export_prefs.get(self.state.path) if repeat else None
        if prev is not None and not Path(prev["folder"]).is_dir():
            prev = None  # la carpeta de la vez anterior ya no existe: se pregunta
        if prev is None:
            dlg = ExportFrameDialog(i, self, adjusted=bool(chain), size=size,
                                    has_date=media.recording_start(self.state.info or {}) is not None)
            if not dlg.exec():
                return
            if self.state.index is not idx:
                QMessageBox.information(self, "Exportar fotograma",
                                        "Mientras estaba abierto el diálogo terminó el análisis y el índice de "
                                        "fotogramas ha cambiado. Para que la imagen, su número y sus datos "
                                        "coincidan, vuelva a pulsar Exportar fotograma. No se ha exportado nada.")
                return
            opts = {"fmt": dlg.fmt.currentText(), "annotate": dlg.annotate.isChecked(),
                    "st_keys": dlg.stamp_opts.fields(), "st_pos": dlg.stamp_opts.position(),
                    "st_text": dlg.stamp_opts.free_text(), "enhanced": dlg.enhanced.isChecked(),
                    "aspect": dlg.aspect.isChecked()}
        else:
            opts = prev
        if not opts.get("aspect", True):
            size = None
        asp_desc = aspect.describe(info, choice) if size else ""
        fmt, annotate = opts["fmt"], opts["annotate"]
        st_keys, st_pos, st_text = opts["st_keys"], opts["st_pos"], opts["st_text"]
        chain = self.view_filter_chain(full=True, size=size) if opts["enhanced"] and chain else []
        adj_desc = self._adjust_description(full=True) if chain else ""
        if chain and asp_desc:
            adj_desc += f", {asp_desc}"
        ext = ops.IMAGE_FORMATS[fmt]
        case = self.case  # el caso se fija al lanzar: el registro va siempre al caso de origen
        name = f"{Path(self.state.path).stem}_f{i:06d}{ext}"
        if prev is not None:
            out = ops.unique_path(Path(prev["folder"]) / name)  # nunca escribe encima de uno anterior
        else:
            out = ask_file(self, case.sub("fotogramas") / name, "Guardar fotograma", [self.state.path])
        if out is None:
            return
        self._frame_export_prefs[self.state.path] = {**opts, "folder": str(out.parent)}
        vs = media.main_video_stream(self.state.info or {}) or {}
        src, sha0 = self.state.path, self.sha_of(self.state.path)

        def done(res):
            from .hashing import sha256
            from .state import SourceRef
            sha = res.src_sha
            hashes = getattr(res, "hashes", None) or {}
            stamp = datetime.now().astimezone().isoformat(timespec='seconds')
            sidecar = ops.unique_path(out.with_suffix(out.suffix + ".txt"))
            sidecar.write_text(
                f"Origen: {src}\nSHA-256 origen: {sha}\nFotograma: {i}\n"
                f"Tiempo: {human_time(t)} ({t:.6f} s)\nPTS (como ffprobe): {t + st_ctx['st']:.6f} s\n"
                f"Imagen: {out.name}\nSHA-256 imagen: {hashes.get(str(out))}\n"
                f"Exportado: {stamp}\n"
                f"Numeración: {'índice exacto' if exact_idx else 'índice provisional (análisis sin terminar)'}\n"
                f"Fotograma original decodificado, sin ajustes de imagen\n"
                + (f"Color: {res.notes}\n" if res.notes else ""), encoding="utf-8")
            res.outputs.append(str(sidecar))
            st_ctx["sha"] = sha
            to_stamp = []  # (imagen, copia, datos, título)
            square = getattr(res, "square", None)  # copia con la proporción corregida
            if annotate:
                # los datos se imprimen en la imagen que se ve bien; el fotograma tal cual queda siempre limpio
                to_stamp.append((square or str(out), ops.unique_path(out.with_name(out.stem + "_con_datos.png")),
                                 self._stamp_rows(st_ctx, st_keys, i, st_text)
                                 + ([("Proporción", f"corregida a {size[0]}×{size[1]}")] if square else []),
                                 f"{APP_NAME} · fotograma {i}"))
            details = {"fotograma": i, "tiempo": t, "pts": round(t + st_ctx["st"], 6), "pista": vs.get("index"),
                       "indice": "exacto (todos los fotogramas decodificados)" if exact_idx
                       else "provisional (tiempos de paquete; el análisis aún no había terminado)"}
            if skip:
                details["mismo_pts_que_anteriores"] = skip
            if linear:
                details["extraccion"] = "por número de orden desde el principio (flujo sin contenedor)"
            if res.notes:
                details["color"] = res.notes
            if annotate:
                details.update(datos_impresos=st_keys, posicion_datos=st_pos, nota_impresa=st_text or None)
            if square:
                side3 = ops.unique_path(Path(square + ".txt"))
                side3.write_text(
                    f"COPIA CON LA PROPORCIÓN CORREGIDA (derivada) - no son los píxeles originales\n"
                    f"Original: {out.name}\nOrigen: {src}\nSHA-256 origen: {sha}\nFotograma: {i}\n"
                    f"Tiempo: {human_time(t)} ({t:.6f} s)\nImagen: {Path(square).name}\n"
                    f"SHA-256 imagen: {hashes.get(square)}\nExportado: {stamp}\n"
                    f"Cambio: {asp_desc}\nFiltros FFmpeg: {','.join(aspect.filters(size))}\n", encoding="utf-8")
                res.outputs.append(str(side3))
                details.update(copia_proporcion=square, proporcion=asp_desc)
            enh = getattr(res, "enhanced", None)
            if enh:
                side2 = ops.unique_path(Path(enh + ".txt"))
                side2.write_text(
                    f"COPIA DERIVADA (MEJORADA) - no es el fotograma original\n"
                    f"Original: {out.name}\nOrigen: {src}\nSHA-256 origen: {sha}\nFotograma: {i}\n"
                    f"Tiempo: {human_time(t)} ({t:.6f} s)\nImagen: {Path(enh).name}\n"
                    f"SHA-256 imagen: {hashes.get(enh)}\n"
                    f"Exportado: {stamp}\n"
                    f"Ajustes de imagen: {adj_desc}\nFiltros FFmpeg (en este orden): {','.join(chain)}\n"
                    f"Calculada con FFmpeg a partir del fotograma original; puede diferir ligeramente de lo que "
                    f"muestra la pantalla, que usa la tarjeta gráfica.\n", encoding="utf-8")
                res.outputs.append(str(side2))
                details.update(copia_mejorada=enh, ajustes=adj_desc, filtros=chain)
                if annotate:
                    to_stamp.append((enh, ops.unique_path(Path(enh).with_name(Path(enh).stem + "_con_datos.png")),
                                     self._stamp_rows(st_ctx, st_keys, i, st_text) + [("Ajustes", adj_desc)],
                                     f"{APP_NAME} · COPIA MEJORADA (derivado) · fotograma {i}"))

            def end(_r=None):
                finish(self, case, SourceRef(src, sha), "Exportación de fotograma", res, details)
            if not to_stamp:
                return end()

            # imprimir los datos en un fotograma 4K tarda de 0,4 a 1 s: fuera del hilo de la interfaz, que se
            # quedaba parada (0.13.4)
            def stamp_all(progress=None, cancelled=None):
                for img, dst, rows, title in to_stamp:
                    ops.stamp_image(img, dst, rows, st_pos, title)
                    res.outputs.append(str(dst))
                    res.hashes = {**hashes, **(getattr(res, "hashes", None) or {}), str(dst): sha256(str(dst))}

            def failed(msg):
                # el fotograma ya está exportado: se registra igualmente y se avisa
                res.notes = (res.notes + "\n" if res.notes else "") + f"⚠ No se pudieron imprimir los datos: {msg}"
                end()
            self.tasks.start("Imprimiendo los datos en la copia", stamp_all, on_done=end, on_fail=failed)

        sig, linear = st_ctx["sig"], st_ctx["linear"]

        def job(progress=None, cancelled=None):
            from .hashing import sha256
            ops.check_source(src, sig)
            made = []
            try:
                res = ops.export_frame(src, out, t, gap, vs.get("index"), skip=skip, ordinal=i, linear=linear)
                made += res.outputs
                if size:
                    sq = ops.unique_path(out.with_name(out.stem + "_proporcion" + out.suffix))
                    r3 = ops.export_frame(src, sq, t, gap, vs.get("index"), aspect.filters(size), skip=skip, ordinal=i,
                                          linear=linear)
                    made.append(str(sq))
                    res.outputs.append(str(sq))
                    res.command = list(res.command) + [";"] + list(r3.command)
                    res.square = str(sq)
                if chain:
                    enh = ops.unique_path(out.with_name(out.stem + "_mejorado" + out.suffix))
                    r2 = ops.export_frame(src, enh, t, gap, vs.get("index"), chain, skip=skip, ordinal=i,
                                          linear=linear)
                    made.append(str(enh))
                    res.outputs.append(str(enh))
                    res.command = list(res.command) + [";"] + list(r2.command)
                    res.enhanced = str(enh)
                # si la huella del original aún se estaba calculando, se calcula aquí (en segundo plano):
                # la ficha y el registro nunca quedan con «SHA-256 origen: None»
                res.src_sha = sha0 or sha256(src)
                ops.check_source(src, sig)  # el original no ha cambiado mientras se extraía
            except BaseException:
                for f in made:
                    Path(f).unlink(missing_ok=True)
                raise
            return res

        # siempre por procesador (píxeles exactos): se registra como pericial
        run_with_progress(self, f"Exportando fotograma {i}", ops.in_mode(job, "pericial"), on_done=done)

    def photo_contents(self):
        """Vídeo de una Live Photo o de una foto en movimiento, ráfagas, pares 3D, páginas y mapas de profundidad."""
        path = self.state.path
        if not path or not self.state.is_image:
            return
        from .services import embedded
        from .state import SourceRef
        case, sig = self.case, file_sig(path)

        def ask(c):
            if self.state.path != path:
                return
            if not c:
                QMessageBox.information(self, "Contenido de la foto", "\n".join(
                    ["Esta foto no lleva dentro ningún vídeo ni otras imágenes, y no hay un .MOV de Live Photo con su "
                     "mismo nombre en la carpeta."] + c.notes))
                return
            found = []
            if c.live:
                found.append(f"• Live Photo de iPhone: su vídeo es «{Path(c.live).name}», en la misma carpeta.")
            if c.video:
                found.append(f"• Foto en movimiento: un vídeo de {human_size(c.video[1])} dentro de la foto.")
            if c.images > 1:
                found.append(f"• {c.images} imágenes en el mismo archivo.")
            if c.depth:
                found.append("• Mapa de profundidad (modo retrato).")
            box = QMessageBox(QMessageBox.Information, "Contenido de la foto", "\n".join(found), QMessageBox.NoButton, self)
            live = box.addButton("Abrir el vídeo de la Live Photo", QMessageBox.ActionRole) if c.live else None
            ext = None
            if c.video or c.images > 1 or c.depth:
                box.setInformativeText("Al extraer, el vídeo se copia idéntico y las imágenes salen en PNG, en la carpeta "
                                       "del caso. El original no se toca.")
                ext = box.addButton("Extraer", QMessageBox.AcceptRole)
            box.addButton("Cerrar", QMessageBox.RejectRole)
            box.exec()
            if live is not None and box.clickedButton() is live:
                self.open_file(c.live)
            elif ext is not None and box.clickedButton() is ext:
                run_with_progress(self, "Extrayendo el contenido de la foto", job, c, on_done=done)

        def job(c, progress=None, cancelled=None):
            ops.check_source(path, sig)
            return embedded.extract(path, case.sub("fotos"), c, progress, cancelled)

        def done(res):
            finish(self, case, SourceRef(path, self.sha_of(path)), "Extracción del contenido de una foto", res, {})
            videos = [o for o in res.outputs if o.endswith(".mp4")]
            if videos and self.state.path == path:
                self.open_file(videos[0])
        self.tasks.start("Examinando la foto", lambda progress=None, cancelled=None: embedded.inspect(path), on_done=ask)

    def export_photo_view(self, zone: bool = False):
        """Exporta la foto con los ajustes, el giro y (opcional) solo la zona ampliada."""
        if not self.state.path or not self.state.is_image:
            return
        frac = self.view.visible_fraction()
        filters = self.view_filter_chain()
        rot = int(self.rot.currentData() or 0)
        d = QDialog(self)
        d.setWindowTitle("Exportar foto")
        lay = QVBoxLayout(d)
        fmt = QComboBox()
        fmt.addItems(list(ops.IMAGE_FORMATS))
        fmt.setCurrentIndex(int(self.settings.value("photo_exp_fmt", 0)))
        g = QGridLayout()
        g.addWidget(QLabel("Formato:"), 0, 0)
        g.addWidget(fmt, 0, 1)
        lay.addLayout(g)
        c_adj = QCheckBox("Aplicar los ajustes de imagen" + ("" if filters else " (no hay ninguno)"))
        c_adj.setChecked(bool(filters))
        c_adj.setEnabled(bool(filters))
        c_rot = QCheckBox(f"Aplicar el giro de la vista ({rot}°)" if rot else "Giro: ninguno")
        c_rot.setChecked(bool(rot))
        c_rot.setEnabled(bool(rot))
        c_zone = QCheckBox("Solo la zona ampliada que se ve en pantalla" if frac else
                           "Solo la zona ampliada (amplíe primero con la rueda o el recuadro)")
        c_zone.setEnabled(bool(frac))
        c_zone.setChecked(bool(frac) and zone)
        for c in (c_adj, c_rot, c_zone):
            lay.addWidget(c)
        note = QLabel("Se crea una copia nueva; el original no se modifica. Junto a la copia se guarda un "
                      ".txt con la huella del original y lo que se ha aplicado.")
        note.setObjectName("muted")
        note.setWordWrap(True)
        lay.addWidget(note)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        lay.addWidget(bb)
        ok = d.exec()
        d.deleteLater()
        if not ok:
            return
        self.settings.setValue("photo_exp_fmt", fmt.currentIndex())
        ext = ops.IMAGE_FORMATS[fmt.currentText()]
        use_f = filters if c_adj.isChecked() else []
        use_r = rot if c_rot.isChecked() else 0
        use_c = frac if c_zone.isChecked() else None
        tag = "_vista" + ("_zona" if use_c else "")
        src = self.state.path
        out = ask_file(self, self.case.sub("fotos") / f"{Path(src).stem}{tag}{ext}", "Guardar foto", [src])
        if out is None:
            return
        view = self.state.view_path or src
        sha = self.state.sha256
        applied = (["ajustes: " + ", ".join(use_f)] if use_f else []) + ([f"giro {use_r}°"] if use_r else []) + \
                  ([f"zona {use_c[0]:.3f},{use_c[1]:.3f} – {use_c[2]:.3f},{use_c[3]:.3f} (fracciones)"] if use_c else [])

        case = self.case

        def done(res):
            from .state import SourceRef
            sha_ = res.src_sha
            side = ops.unique_path(out.with_suffix(out.suffix + ".txt"))
            side.write_text(f"Origen: {src}\nSHA-256 origen: {sha_}\nImagen: {out.name}\n"
                            f"SHA-256 imagen: {(getattr(res, 'hashes', None) or {}).get(str(out))}\n"
                            f"Exportado: {datetime.now().astimezone().isoformat(timespec='seconds')}\n"
                            f"Aplicado: {'; '.join(applied) or 'nada (imagen original decodificada)'}\n",
                            encoding="utf-8")
            res.outputs.append(str(side))
            finish(self, case, SourceRef(src, sha_), "Exportación de foto tal como se ve", res,
                   {"aplicado": applied})

        reduced, tmp = bool(self.state.view_full), self.tmp

        def job(progress=None, cancelled=None):
            # con fotos enormes la vista es una copia reducida: se exporta desde la resolución completa
            from .hashing import sha256
            base = ops.full_res_view(src, tmp) if reduced else view
            res = ops.export_image_view(base, out, use_f, use_r, use_c, progress, cancelled)
            res.src_sha = sha or sha256(src)  # nunca «SHA-256 origen: None»
            return res
        run_with_progress(self, "Exportando foto", job, on_done=done)

    def strip_photo_meta(self, only_gps: bool):
        if not self.state.path or not self.state.is_image:
            return
        src = self.state.path
        tag = "_sin_gps" if only_gps else "_sin_metadatos"
        out = ask_file(self, self.case.sub("fotos") / f"{Path(src).stem}{tag}{Path(src).suffix}",
                       "Guardar copia sin " + ("ubicación" if only_gps else "metadatos"), [src])
        if out is None:
            return
        run_with_progress(self, "Quitando metadatos",
                          lambda progress=None, cancelled=None: ops.strip_metadata(src, out, only_gps),
                          on_done=lambda res, _s=self.state.source(): finish(self, self.case, _s,
                                                     "Copia sin ubicación" if only_gps else "Copia sin metadatos",
                                                     res, {"pixeles": "idénticos al original"}))

    def export_sequence(self):
        """Exportar fotogramas como imágenes: el vídeo entero o el tramo marcado, cada imagen con su nº
        de fotograma y su marca de tiempo en el nombre, más un índice CSV con tiempos y huellas.
        Todo se escribe en una carpeta oculta «.<nombre>.en_curso» que solo se renombra a su nombre final
        si la exportación termina bien: si se cancela o falla, se borra entera y no queda nada a medias."""
        if not self._need_video():
            return
        from .dialogs.tools_dialogs import FramesExportDialog
        if not self._source_ok("Exportar fotogramas"):
            return
        idx = self.state.index
        r = self._range()
        st_ctx = self._stamp_context(None, idx)  # instantánea única, antes del diálogo
        info, choice = self.state.info or {}, self.aspect
        size = aspect.target(info, choice)  # tamaño con la proporción corregida; None = no hace falta
        dlg = FramesExportDialog(len(idx), r, self, has_date=media.recording_start(info) is not None, size=size)
        if not dlg.exec():
            return
        if self.state.index is not idx:
            QMessageBox.information(self, "Exportar fotogramas",
                                    "Mientras estaba abierto el diálogo terminó el análisis y el índice de "
                                    "fotogramas ha cambiado. Para que las imágenes, sus números y sus datos "
                                    "coincidan, vuelva a pulsar Exportar fotogramas. No se ha exportado nada.")
            return
        a, b = (r if (dlg.scope() == "tramo" and r) else (0, len(idx) - 1))
        n = b - a + 1
        out_mode = dlg.mode()  # limpias / datos / ambas
        size = size if dlg.aspect.isChecked() else None
        if n > 3000 and QMessageBox.question(
                self, "Exportar fotogramas", f"Se van a crear {n} imágenes"
                + (" (y otras tantas con los datos impresos)" if out_mode == "ambas" else "")
                + ". Puede tardar y ocupar mucho espacio. ¿Continuar?") != QMessageBox.Yes:
            return
        ext = ops.IMAGE_FORMATS[dlg.fmt.currentText()]
        st_keys, st_pos, st_text = dlg.stamp_opts.fields(), dlg.stamp_opts.position(), dlg.stamp_opts.free_text()
        stem = Path(self.state.path).stem
        case = self.case
        base = ask_dir(self, case.sub("fotogramas"), f"¿Dónde guardar los {n} fotogramas? (se creará una subcarpeta)")
        if base is None:
            return
        whole = (a, b) == (0, len(idx) - 1)
        out_name = f"{stem}_todos_f{a:06d}-f{b:06d}" if whole else f"{stem}_f{a:06d}-f{b:06d}"
        src, sha0 = self.state.path, self.sha_of(self.state.path)
        snap_times = st_ctx["times"][a:b + 1]
        exact_idx = st_ctx["exact_idx"]
        t_a, t_b, gap, skip = idx.times[a], idx.times[b], idx.seek_gap(a), idx.tie_skip(a)
        vs_index, sig, linear = st_ctx["vs_index"], st_ctx["sig"], st_ctx["linear"]
        st_ext = ext if ext in (".png", ".jpg", ".tiff") else ".png"  # formatos que se pueden escribir con texto
        sanitize = ops.SANITIZE

        def job(progress=None, cancelled=None):
            import shutil as _sh
            import uuid as _uuid
            from .hashing import sha256
            ops.check_source(src, sig)
            st_ctx["sha"] = sha0 or sha256(src)
            work = Path(base) / f".{out_name}.en_curso_{_uuid.uuid4().hex[:8]}"
            work.mkdir(parents=True)
            try:
                # «solo con datos»: los fotogramas limpios se sacan a una subcarpeta de trabajo y se quitan
                clean_dir = work / "limpias_trabajo" if out_mode == "datos" else work
                clean_dir.mkdir(exist_ok=True)
                both = bool(size) and out_mode != "datos"  # dos pasadas: las imágenes tal cual y las corregidas
                part = (0.6 if out_mode != "limpias" else 0.9) / (2 if both else 1)
                sub = (lambda v: progress(part * v)) if progress else None
                # «solo con datos» no entrega las imágenes tal cual: se sacan ya corregidas
                res = ops.export_sequence(src, clean_dir, stem, ext, t_a, t_b, a, gap, sub, cancelled, count=n,
                                          times=snap_times, stream_index=vs_index, skip=skip, linear=linear,
                                          filters=aspect.filters(size) if out_mode == "datos" else None)
                squared = []
                if both:
                    sq_dir = work / "proporcion_corregida"
                    sq_dir.mkdir()
                    sub2 = (lambda v: progress(part * (1 + v))) if progress else None
                    r2 = ops.export_sequence(src, sq_dir, stem, ext, t_a, t_b, a, gap, sub2, cancelled, count=n,
                                             times=snap_times, stream_index=vs_index, skip=skip, linear=linear,
                                             filters=aspect.filters(size))
                    squared = r2.outputs
                    res.command = list(res.command) + [";"] + list(r2.command)
                stamped = []
                if out_mode != "limpias":
                    sd = work if out_mode == "datos" else work / "con_datos"
                    sd.mkdir(exist_ok=True)
                    extra = [("Proporción", f"corregida a {size[0]}×{size[1]}")] if size else []
                    for k, f in enumerate(squared or res.outputs):
                        if cancelled and cancelled():
                            raise RuntimeError("Operación cancelada")
                        o = sd / (Path(f).stem + ("" if out_mode == "datos" else "_datos") + st_ext)
                        ops.stamp_image(f, o, self._stamp_rows(st_ctx, st_keys, a + k, st_text) + extra,
                                        st_pos, f"{APP_NAME} · fotograma {a + k}")
                        stamped.append(str(o))
                        if progress and k % 20 == 0:
                            progress(0.6 + 0.3 * k / max(1, len(res.outputs)))
                ops.check_source(src, sig)  # el origen no ha cambiado mientras se extraía
                if sanitize:
                    # antes del índice CSV: las huellas que recoge son las de las imágenes ya limpias
                    clean = ops.sanitize_result(ops.Result(list(res.outputs) + squared + stamped, ""))
                    res.sanitized, res.notes = True, ((res.notes + "\n") if res.notes else "") + clean.notes
                csv_path = work / f"{stem}_indice_fotogramas.csv"
                if out_mode == "datos":
                    ops.write_frame_index(csv_path, list(range(a, b + 1)), snap_times, stamped, None, None,
                                          st_ctx["st"])
                    _sh.rmtree(clean_dir, ignore_errors=True)
                    outs = stamped + [str(csv_path)]
                else:
                    ops.write_frame_index(csv_path, list(range(a, b + 1)), snap_times, res.outputs, None, stamped,
                                          st_ctx["st"])
                    outs = res.outputs + squared + stamped + [str(csv_path)]
                # publicar: la carpeta de trabajo pasa a tener su nombre definitivo de una vez
                final = ops.unique_path(Path(base) / out_name)
                os.replace(work, final)
            except BaseException:
                _sh.rmtree(work, ignore_errors=True)
                raise
            res.outputs = [str(final / Path(o).relative_to(work)) for o in outs]
            res.src_sha = st_ctx["sha"]
            return res

        def done(res):
            from .state import SourceRef
            details = {"desde": a, "hasta": b, "fotogramas": n, "alcance": "vídeo entero" if whole else "tramo",
                       "pista": vs_index, "pts_primero": round(t_a + st_ctx["st"], 6),
                       "imagenes": {"limpias": "limpias", "datos": "con los datos impresos",
                                    "ambas": "limpias y con los datos impresos"}[out_mode],
                       "datos_impresos": st_keys if out_mode != "limpias" else [],
                       "posicion_datos": st_pos if out_mode != "limpias" else "",
                       "indice": "exacto" if exact_idx else "provisional (análisis sin terminar)"}
            if size:
                details["proporcion"] = aspect.describe(info, choice)
            if out_mode != "limpias":
                details["nota_impresa"] = st_text or None
            if skip:
                details["mismo_pts_que_anteriores"] = skip
            if linear:
                details["extraccion"] = "por número de orden desde el principio (flujo sin contenedor)"
            finish(self, case, SourceRef(src, res.src_sha), "Exportación de fotogramas", res, details)

        # siempre por procesador (píxeles exactos): se registra como pericial
        run_with_progress(self, f"Exportando {n} fotogramas", ops.in_mode(job, "pericial"), on_done=done)

    def cut(self):
        if not self._need_video():
            return
        r = self._need_range("Recortar")
        if r:
            CutDialog(self.state, self.case, r[0], r[1], self).exec()

    # ------------------------------------------------------------------ menú del botón derecho de la línea de tiempo
    def _timeline_menu(self, t: float, gpos):
        """Botón derecho sobre la línea de tiempo (0.13.0): marcar el inicio o el final del tramo en ese punto,
        recortar sin pérdida de dos maneras (cada una se explica al dejar el ratón encima), exportar el
        fotograma y añadir un marcador."""
        from .dialogs.ops_dialogs import CutDialog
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

    def quick_cut(self, mode: str):
        """Recorte sin pérdida directo, sin la ventana de opciones: «smart» (corte inteligente, exacto) o
        «snap» (copia tal cual desde el fotograma clave anterior). Solo pregunta dónde guardarlo."""
        if not self._need_video():
            return
        r = self._need_range("Recortar")
        if not r:
            return
        from .dialogs.ops_dialogs import CutDialog
        d = CutDialog(self.state, self.case, r[0], r[1], self)
        self._quick_cut_dlg = d  # sigue viva hasta que termine el trabajo (registra el resultado)
        if not d.run_preset(mode):
            QMessageBox.information(self, "Recortar", "El corte inteligente no es posible con este vídeo. Use "
                                                      "«sin recodificar nada» o «Recortar con más opciones».")

    def remux(self):
        if self._need_video():
            RemuxDialog(self.state, self.case, self).exec()

    def encode(self):
        if not self._need_video():
            return
        r = self._range()
        rng = None
        if r:
            idx = self.state.index
            rng = (idx.times[r[0]], idx.times[r[1]] + idx.duration_of(r[1]))
            rng = rng + (r[0],)
        from .dialogs.process_dialog import ProcessDialog
        ProcessDialog(self.state, self.case, rng, self.view_filter_chain(), self.view.visible_video_rect(),
                      self.tmp, self).exec()

    def _adjust_description(self, full: bool = False) -> str:
        """Los ajustes de imagen activos, en palabras (para fichas y registro)."""
        names = {"brightness": "brillo", "contrast": "contraste", "gamma": "gamma", "saturation": "saturación"}
        parts = [f"{names[k]} {sl.value():+d}" for k, sl in self.sliders.items() if sl.value()]
        if self.sharpen.value():
            parts.append(f"nitidez {self.sharpen.value()}")
        if self.lv_black.value() > 0 or self.lv_white.value() < 100:
            parts.append(f"niveles {self.lv_black.value()}-{self.lv_white.value()}")
        if self.curve.currentData():
            parts.append(f"curva «{self.curve.currentText()}»")
        if self.histeq.isChecked():
            parts.append("ecualizar histograma")
        if self.gray.isChecked():
            parts.append("escala de grises")
        if full and self.deint.isChecked():
            parts.append("desentrelazado")
        if full and int(self.rot.currentData() or 0) % 360:
            parts.append(f"giro {int(self.rot.currentData()) % 360}°")
        return ", ".join(parts) or "ninguno"

    def view_filter_chain(self, full: bool = False, rotate: bool = True, size: tuple | None = None) -> list[str]:
        """Ajustes de imagen del visor traducidos a filtros de FFmpeg, en el mismo orden. Con `full`
        incluye además el desentrelazado y el giro manual (lo que se ve en pantalla). `size`: tamaño con la
        proporción corregida (services/aspect.py), antes del giro."""
        out = []
        if full and self.deint.isChecked():
            out.append("bwdif=mode=send_frame")
        eq = ops.eq_filter(*self.view_eq())
        if eq:
            out.append(eq)
        if self.histeq.isChecked():
            out.append("histeq=strength=0.25")
        if self.sharpen.value():
            out.append(f"unsharp=5:5:{self.sharpen.value() / 10.0:.2f}:5:5:0")
        if self.gray.isChecked():
            out.append("hue=s=0")
        lv = levels_filter(self.lv_black.value(), self.lv_white.value())
        if lv:
            out.append(lv)
        if self.curve.currentData():
            out.append(self.curve.currentData())
        out += aspect.filters(size)
        if full and rotate:
            rot = int(self.rot.currentData() or 0) % 360
            out += {90: ["transpose=clock"], 180: ["transpose=clock", "transpose=clock"],
                    270: ["transpose=cclock"]}.get(rot, [])
        return out

    def export_gif(self):
        if not self._need_video():
            return
        r = self._need_range("GIF animado")
        if not r:
            return
        idx = self.state.index
        a, b = idx.times[r[0]], idx.times[r[1]] + idx.duration_of(r[1])
        if b - a > 60 and QMessageBox.question(self, "GIF animado", f"El tramo dura {b - a:.0f} s y el GIF será muy "
                                                                    "grande. ¿Continuar?") != QMessageBox.Yes:
            return
        from .dialogs.quick_form import ask_form
        v = ask_form(self, "GIF animado", [("fps", "Fotogramas por segundo:", "int", (10, 1, 30, 1, "")),
                                           ("width", "Ancho máximo:", "int", (640, 120, 1920, 40, " px"))],
                     f"Tramo de {b - a:.1f} s. Menos fotogramas por segundo o menos ancho = GIF más ligero.")
        if v is None:
            return
        fps, width = v["fps"], v["width"]
        out = ask_file(self, self.case.sub("fotogramas") / f"{Path(self.state.path).stem}_f{r[0]:06d}-f{r[1]:06d}.gif",
                       "Guardar GIF animado")
        if out is None:
            return
        vf = self.view_filter_chain(size=aspect.target(self.state.info, self.aspect))
        run_with_progress(self, "GIF animado", ops.make_gif, self.state.path, out, a, b, fps, width, vf,
                          on_done=lambda res, _s=self.state.source(): finish(self, self.case, _s, "GIF animado", res,
                                                     {"tramo": list(r), "fps": fps, "ancho": width, "ajustes": vf}))

    def images_to_video(self):
        from PySide6.QtWidgets import QFileDialog
        files, _ = QFileDialog.getOpenFileNames(self, "Imágenes para el vídeo", str(self.case.root),
                                                "Imágenes (*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp)")
        if not files:
            return
        files = sorted(files, key=lambda f: [int(t) if t.isdigit() else t.lower()
                                             for t in re.split(r"(\d+)", Path(f).name)])
        from .dialogs.quick_form import ask_form
        presets = ops.available_presets()
        v = ask_form(self, "Imágenes a vídeo", [("fps", "Fotogramas por segundo:", "float", (25.0, 0.1, 240.0, 3, "")),
                                               ("preset", "Perfil:", "choice", (presets, 0))],
                     f"{len(files)} imágenes, en orden natural de nombre.")
        if v is None:
            return
        fps, preset = v["fps"], v["preset"]
        out = ask_file(self, self.case.sub("recodificados") / (Path(files[0]).stem + "_secuencia"
                                                             + ops.ENCODE_PRESETS[preset]["ext"]), "Guardar vídeo")
        if out is None:
            return

        case = self.case

        def job(progress=None, cancelled=None):
            from .hashing import sha256
            res = ops.images_to_video(files, out, fps, preset, progress=progress, cancelled=cancelled)
            res.inputs_sha = [{"archivo": f, "sha256": sha256(f)} for f in files]  # en segundo plano
            return res

        def done(res):
            case.log("Vídeo a partir de imágenes", entrada=None, entrada_sha256=None,
                     salidas=[{"archivo": p, "sha256": (res.hashes or {}).get(p)} for p in res.outputs],
                     comando=res.command, detalles=sanitize_details(res, {"imagenes": res.inputs_sha, "fps": fps,
                                                                           "perfil": preset}))
            toast(self, "Vídeo creado", Path(out).name + (f"\n{res.notes}" if res.notes else ""),
                  level="warn" if res.notes else "ok", folder=str(out.parent), timeout_ms=0 if res.notes else 9000)

        run_with_progress(self, "Imágenes a vídeo", job, on_done=done)

    def photos(self):
        initial = [self.state.path] if self.state.is_image and self.state.path else []
        PhotoDialog(self.case, initial, self).exec()

    def show_log(self):
        LogDialog(self.case, self).exec()

    # ================================================================== versión 0.3
    def add_segment(self):
        r = self._range()
        if not r:
            self._need_range("Añadir segmento")
            return
        self.segments.append(r)
        self.segments.sort()
        self._refresh_segments()
        self.clear_range()

    def remove_segment(self):
        row = self.seg_list.currentRow()
        if 0 <= row < len(self.segments):
            self.segments.pop(row)
            self._refresh_segments()

    def _refresh_segments(self, selected: int | None = None):
        self._range_buttons()
        idx = self.state.index
        self.seg_list.clear()
        spans = []
        for n, (a, b) in enumerate(self.segments):
            try:
                ta, tb = idx.times[a], idx.times[b] + idx.duration_of(b)
            except (IndexError, TypeError):
                continue
            spans.append((ta, tb))
            self.seg_list.addItem(f"{n + 1}.  {a}–{b}   ({human_time(ta)} · {tb - ta:.2f} s)")
        self.timeline.set_segments(spans, selected)
        if selected is not None and 0 <= selected < self.seg_list.count():
            self.seg_list.setCurrentRow(selected)

    def _segment_clicked(self, n: int):
        """Clic en un segmento de la línea de tiempo: queda elegido también en la lista del panel."""
        if 0 <= n < self.seg_list.count():
            self.seg_list.setCurrentRow(n)

    def _segment_edit(self, n: int):
        """Doble clic en un segmento: pasa a ser el tramo (con sus asas) para ajustarlo y volver a añadirlo."""
        if not (0 <= n < len(self.segments)):
            return
        a, b = self.segments.pop(n)
        self._refresh_segments()
        self.in_f, self.out_f = a, b
        self._update_range()
        self.goto_frame(a)
        toast(self, f"Segmento {n + 1} en edición", "Ajuste las asas naranjas y pulse «Añadir tramo» para "
                                                   "volver a guardarlo. Ctrl+Z lo deshace.")
        # Deshacer/rehacer: lo anota _undoable con la foto completa (segmentos + asas A–B), N-02.

    def _segment_delete(self, n: int):
        if not (0 <= n < len(self.segments)):
            return
        self.segments.pop(n)
        self._refresh_segments()
        toast(self, f"Segmento {n + 1} quitado", "Ctrl+Z lo vuelve a poner.")

    def export_segments(self):
        if not self._need_video():
            return
        if not self.segments:
            QMessageBox.information(self, "Segmentos", "Marque un tramo y pulse «Añadir tramo» para cada segmento.")
            return
        mode, ok = QInputDialog.getItem(self, "Exportar segmentos", "¿Cómo?",
                                        ["Un archivo por segmento", "Todos unidos en un archivo"], 0, False)
        if not ok:
            return
        idx = self.state.index
        segs = []
        for a, b in self.segments:
            k = idx.prev_key(a)
            segs.append((idx.times[k], idx.times[b] + idx.duration_of(b), k, b))
        ext = Path(self.state.path).suffix
        out_dir = ask_dir(self, self.case.sub("cortes"), "¿Dónde guardar los segmentos?")
        if out_dir is None:
            return
        run_with_progress(self, f"Exportando {len(segs)} segmentos", ops.cut_segments, self.state.path, segs,
                          out_dir, Path(self.state.path).stem, ext, mode.startswith("Todos"),
                          on_done=lambda r, _s=self.state.source(): finish(self, self.case, _s, "Segmentos sin pérdida", r,
                                                   {"segmentos": [[s[2], s[3]] for s in segs],
                                                    "unidos": mode.startswith("Todos")}))

    def _dup_badge_toggled(self, on: bool):
        self.settings.setValue("dup_badge", on)
        # Si el aviso está desactivado no se reserva su hueco en la barra.
        sp = self.dup_chip.sizePolicy()
        sp.setRetainSizeWhenHidden(on)
        self.dup_chip.setSizePolicy(sp)
        if not on:
            self.dup_chip.hide()

    def show_help(self, query: str = ""):
        """Ayuda de la aplicación con buscador (0.13.0). Una sola ventana: si ya está abierta, se trae delante."""
        from .dialogs.help_dialog import HelpDialog
        d = getattr(self, "_help_dlg", None)
        if d is None:
            d = HelpDialog(self, query if isinstance(query, str) else "")
            d.setAttribute(Qt.WA_DeleteOnClose)
            d.destroyed.connect(lambda *_: setattr(self, "_help_dlg", None))
            self._help_dlg = d
        elif isinstance(query, str) and query:
            d.search.setText(query)
        d.show()
        d.raise_()
        d.activateWindow()

    def show_glossary(self):
        from PySide6.QtWidgets import QLineEdit, QTextBrowser, QVBoxLayout
        dlg = QDialog(self)
        dlg.setAttribute(Qt.WA_DeleteOnClose)
        dlg.setWindowTitle("Glosario: qué es cada cosa")
        dlg.resize(640, 640)
        lay = QVBoxLayout(dlg)
        search = QLineEdit()
        search.setPlaceholderText("Buscar (p. ej. fotograma B, VFR, huella…)")
        lay.addWidget(search)
        view = QTextBrowser()
        lay.addWidget(view, 1)

        def render(text: str = ""):
            q = text.lower().strip()
            items = [(k, v) for k, v in GLOSSARY.items() if not q or q in k.lower() or q in v.lower()]
            view.setHtml("".join(f"<p><b>{k}</b><br>{v}</p>" for k, v in items) or "<p>Sin resultados.</p>")

        search.textChanged.connect(render)
        render()
        dlg.show()

    # ================================================================== versión 0.7
    def _seg_times(self) -> list[tuple[float, float, str]]:
        idx = self.state.index
        return [(idx.times[a], idx.times[b] + idx.duration_of(b), f"Tramo {n + 1}")
                for n, (a, b) in enumerate(self.segments)]

    def _set_segments_from_times(self, items: list[tuple[float, float]]):
        idx = self.state.index
        segs = []
        for a, b in items:
            fa = idx.frame_at(a + 1e-6)
            fb = idx.frame_at(max(a, b - 1e-6))
            if fb >= fa:
                segs.append((fa, fb))
        self.segments = sorted(set(segs))
        self._refresh_segments()

    def import_segments(self):
        if not self._need_video():
            return
        from PySide6.QtWidgets import QFileDialog
        f, _ = QFileDialog.getOpenFileName(self, "Importar tramos", str(self.case.root), "CSV (*.csv *.txt)")
        if not f:
            return
        try:
            items = ops.segments_from_csv(f)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Importar tramos", str(e))
            return
        self._set_segments_from_times([(a, b) for a, b, _ in items])
        toast(self, f"{len(self.segments)} tramos importados", Path(f).name)

    def save_segments(self):
        if not self.segments:
            QMessageBox.information(self, "Guardar tramos", "No hay tramos en la lista.")
            return
        base = self.case.sub("cortes") / f"{Path(self.state.path).stem}_tramos.csv"
        from .dialogs.save import save_dialog
        f = save_dialog(self, "Guardar tramos", str(base), "CSV (*.csv)")
        if f:
            ops.segments_to_csv(self._seg_times(), f)
            toast(self, "Tramos guardados", Path(f).name, folder=str(Path(f).parent))

    def invert_segments(self):
        if not self.segments or not self._need_video():
            return
        n = len(self.state.index)
        out, cur = [], 0
        for a, b in sorted(self.segments):
            if a > cur:
                out.append((cur, a - 1))
            cur = max(cur, b + 1)
        if cur <= n - 1:
            out.append((cur, n - 1))
        self.segments = out
        self._refresh_segments()

    def split_segments(self):
        if not self._need_video():
            return
        sec, ok = QInputDialog.getDouble(self, "Dividir en tramos", "Duración de cada tramo (segundos):", 60.0, 0.1,
                                         86400.0, 2)
        if not ok:
            return
        idx = self.state.index
        total = idx.times[-1] + idx.duration_of(len(idx) - 1)
        r = self._range()
        a0, b0 = (idx.times[r[0]], idx.times[r[1]] + idx.duration_of(r[1])) if r else (0.0, total)
        items, t = [], a0
        while t < b0 - 1e-6:
            items.append((t, min(b0, t + sec)))
            t += sec
        if len(items) > 2000:
            QMessageBox.warning(self, "Dividir", f"Saldrían {len(items)} tramos. Elija una duración mayor.")
            return
        self._set_segments_from_times(items)
        toast(self, f"{len(self.segments)} tramos creados", "Pulse «Exportar…» para guardarlos sin recodificar.")

    def chapters_from_segments(self):
        if not self._need_video():
            return
        if not self.segments:
            QMessageBox.information(self, "Capítulos", "Añada antes uno o más tramos a la lista.")
            return
        names = self._seg_times()
        ext = Path(self.state.path).suffix.lower()
        ext = ext if ext in (".mp4", ".mkv", ".mov", ".m4v") else ".mkv"
        out = ask_file(self, self.case.sub("conversiones") / f"{Path(self.state.path).stem}_capitulos{ext}",
                       "Guardar copia con capítulos", [self.state.path])
        if out is None:
            return
        run_with_progress(self, "Añadiendo capítulos", ops.add_chapters, self.state.path, out, names,
                          duration=self._dur(),
                          on_done=lambda r, _s=self.state.source(): finish(self, self.case, _s, "Copia con capítulos", r,
                                                   {"capitulos": [[round(a, 6), round(b, 6), t] for a, b, t in names]}))

    def _chapter(self, d: int):
        try:
            n = self.p.chapters or 0
            if n:
                self.p.chapter = max(0, min(n - 1, (self.p.chapter or 0) + d))
            else:
                self.statusBar().showMessage("Este archivo no tiene capítulos", 3000)
        except Exception:
            pass

    def open_playlist(self):
        """Varios archivos elegidos a mano: lista explícita en ese orden (panel «Archivos»)."""
        last = self.settings.value("last_dir", str(Path.home()))
        files, _ = QFileDialog.getOpenFileNames(self, "Lista de reproducción", last, VIDEO_FILTER)
        if files:
            self.settings.setValue("last_dir", str(Path(files[0]).parent))
            self._open_many(files)
            self.set_files_visible(True)
            self.statusBar().showMessage(f"Lista: 1 de {len(files)} · Av Pág o {MOD}+Mayús+→ siguiente", 6000)

    def playlist_step(self, d: int):
        self.file_step(d)

    # ================================================================== lista común y pestaña de exploración (F2)
    def open_entry(self, e, pin: bool = False, start_t=None):
        """Abre una entrada de la lista. Un clic: en la pestaña de exploración (se reutiliza); doble clic o
        «Fijar»: en una pestaña propia, que ya no se sustituye al pasar de archivo."""
        if e is None:
            return
        if not Path(e.path).is_file() and not self._missing_entry(e):
            return
        p = str(Path(e.path).resolve())
        for i, d in enumerate(self.docs):
            if d["path"] == p:
                if i != self._cur_doc:
                    self.doc_tabs.setCurrentIndex(i)
                if pin:
                    self._pin_tab(i)
                self.files.set_current(e.id)
                if start_t is not None:
                    QTimer.singleShot(250, lambda: (self.state.path == p) and (self._pause_for_step(),
                                                                                self.seek_abs(float(start_t))))
                return
        start = start_t if start_t is not None else self._nav_start_time(e)
        ex = next((i for i, d in enumerate(self.docs) if d.get("explore")), None)
        if ex is None:
            self._remember_pos()
            self.open_file(p, new_tab=True, start_t=start)
            self.docs[self._cur_doc]["explore"] = not pin
        elif ex == self._cur_doc:
            self.open_file(p, new_tab=False, start_t=start)
            self.docs[ex]["explore"] = not pin
        else:
            # la pestaña de exploración está detrás: se cambia su contenido sin cargar el anterior
            self._remember_pos()
            self._save_doc()
            gone = self.docs[ex]
            self.strips.drop(gone.get("path", ""))
            self.docs[ex] = {"path": p, "explore": not pin, "start_t": start, "view": gone.get("view")}
            self.doc_tabs.setTabText(ex, Path(p).name)
            self.doc_tabs.setTabToolTip(ex, privacy.shown(p))
            self.doc_tabs.setCurrentIndex(ex)
        self._set_tab_look(self._cur_doc)
        self.files.set_current(e.id)

    def _pin_tab(self, i: int | None = None):
        i = self._cur_doc if i is None or i is False else i
        if 0 <= i < len(self.docs) and self.docs[i].get("explore"):
            self.docs[i]["explore"] = False
            self._set_tab_look(i)
            self.statusBar().showMessage("Pestaña fijada: ya no se sustituye al pasar de archivo", 4000)

    def _set_tab_look(self, i: int):
        if not (0 <= i < len(self.docs)) or i >= self.doc_tabs.count():
            return
        d = self.docs[i]
        name = Path(d["path"]).name
        ex = bool(d.get("explore"))
        self.doc_tabs.setTabText(i, ("◌ " if ex else "") + name)
        self.doc_tabs.setTabToolTip(i, privacy.shown(d["path"]) + ("\n\nPestaña de exploración: se reutiliza al pasar de archivo. "
                                                     "Doble clic en la lista o «Fijar pestaña» para conservarla."
                                                     if ex else ""))

    def _remember_pos(self):
        """Guarda la última posición del archivo que se deja (para «volver a la última posición»)."""
        if not getattr(self, "files", None) or not self.state.path or self.state.is_image:
            return
        e = self.files.model.by_path(self.state.path)
        if e is None:
            return
        try:
            e.last_pos = self._target_time()
            dur = self.p.duration
            if dur:
                e.meta["duration"] = float(dur)
        except Exception:
            pass
        self._last_left = (e.last_pos, e.meta.get("duration"))
        if getattr(self, "case_state", None) is not None:
            if not self.case_state.visit(e.path, e.last_pos, self.privacy_mode()) and self.case_state.last_error:
                self.statusBar().showMessage(self.case_state.last_error, 8000)

    def _nav_start_time(self, e):
        """Dónde empezar el archivo al que se pasa, según la preferencia (y nunca en fotos)."""
        if e.kind == "foto":
            return None
        mode = str(self.settings.value("nav/start", "inicio"))
        t_prev, d_prev = None, None
        if self.state.path and not self.state.is_image:
            try:
                t_prev, d_prev = self._target_time(), self.p.duration
            except Exception:
                pass
        if mode == "ultima":
            return e.last_pos
        if mode == "relativo" and t_prev:
            return float(t_prev)
        if mode == "porcentaje" and t_prev and d_prev:
            return f"{max(0.0, min(100.0, 100.0 * t_prev / d_prev)):.4f}%"
        return None

    def _nav_source(self) -> str | None:
        """Colección por la que se navega desde el archivo visible (U06): «lista» si está en la lista de
        archivos; si no, «carpeta» para una foto (las fotos de su carpeta). El contador, las flechas, Inicio/Fin
        y las ayudas usan SIEMPRE esta misma colección."""
        if not self.state.path:
            return None
        fl = getattr(self, "files", None)
        if fl is not None and fl.contains(self.state.path):
            return "lista"
        return "carpeta" if self.state.is_image else None

    def file_step(self, d: int) -> bool:
        """Archivo anterior/siguiente en el orden filtrado de la lista (fotos y vídeos juntos). Una foto que no
        está en la lista pasa a la foto vecina de su carpeta, como dice su contador."""
        if self._nav_source() == "carpeta":
            return self.photo_step(d)
        fl = getattr(self, "files", None)
        if fl is None or not fl.model.entries:
            self.statusBar().showMessage("La lista está vacía: abra una carpeta o varios archivos", 4000)
            return False
        e = fl.neighbor(self.state.path, d)
        if e is None:
            self.statusBar().showMessage("No hay más archivos en la lista" if fl.visible() else
                                         "Ningún archivo de la lista pasa el filtro", 3000)
            return False
        self.open_entry(e)
        return True

    def file_edge(self, last: bool):
        if self._nav_source() == "carpeta":
            self.photo_go(-1 if last else 0)
            return
        e = self.files.edge(last)
        if e is not None:
            self.open_entry(e)

    def _focus_file_search(self):
        self.set_files_visible(True)
        self.files.focus_search()

    def _missing_entry(self, e) -> bool:
        """El archivo de la lista no está (¿unidad retirada?): buscarlo, reintentar o saltar."""
        e.refresh_stat()
        self.files.model.touch(e)
        if not e.missing:
            return True
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Archivo no disponible")
        box.setText(f"No se encuentra:\n{e.path}")
        box.setInformativeText("Puede que la unidad se haya retirado o que el archivo se haya movido. Nada se ha "
                               "borrado de la lista.")
        find = box.addButton("Buscar el archivo…", QMessageBox.AcceptRole)
        retry = box.addButton("Reintentar", QMessageBox.ActionRole)
        box.addButton("Saltar", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is find:
            f, _ = QFileDialog.getOpenFileName(self, f"¿Dónde está {e.name}?", str(Path(e.path).parent), VIDEO_FILTER)
            if f and self.files.model.relocate(e, f):
                return True
            return False
        if box.clickedButton() is retry:
            e.refresh_stat()
            self.files.model.touch(e)
            return not e.missing
        return False

    def _set_photo_secs(self):
        v, ok = QInputDialog.getInt(self, "Fotos al pasar solo", "Segundos que se muestra cada foto al pasar solo de "
                                    "un archivo a otro (0 = saltar las fotos):",
                                    int(self.settings.value("playback/photo_secs", 3)), 0, 120)
        if ok:
            self.settings.setValue("playback/photo_secs", v)

    def _at_end(self):
        """Fin de un vídeo reproduciéndose: según la preferencia, quedarse, repetir o pasar al siguiente."""
        mode = str(self.settings.value("playback/at_end", "parar"))
        if mode == "parar":
            return
        if mode == "repetir":
            self.seek_now(0.0)
            self.p.pause = False
            return
        self._advance_auto(wrap=mode == "repetir_lista")

    def _advance_auto(self, wrap: bool):
        fl = self.files
        secs = int(self.settings.value("playback/photo_secs", 3))
        cur, tries = self.state.path, 0
        vis = fl.visible()
        while tries < len(vis) + 1:
            tries += 1
            e = fl.neighbor(cur, 1)
            if e is None and wrap:
                e = fl.edge(False)
                if e is not None and e.path == self.state.path and e.kind == "video":
                    self.seek_now(0.0)
                    self.p.pause = False
                    return
            if e is None:
                self.statusBar().showMessage("Fin de la lista", 4000)
                return
            if e.kind == "foto" and secs <= 0:
                cur = e.path
                continue
            self._autoplay = e.kind == "video"
            prev = Path(self.state.path).name if self.state.path else ""
            self.open_entry(e)
            toast(self, "Archivo siguiente", f"{e.name}. Es un archivo independiente de «{prev}»: su tiempo empieza "
                                             "de nuevo y no se enlaza con el anterior sin comprobarlo.")
            if e.kind == "foto":
                path = e.path
                QTimer.singleShot(secs * 1000, lambda: self.state.path and str(Path(path).resolve()) ==
                                  self.state.path and self._advance_auto(wrap))
            return

    # ------------------------------------------------------------------ modo Ver | Pericial (0.11)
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
        from .services import perf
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

    def _toggle_cache_persist(self, on: bool):
        from .services import cache
        cache.ENABLED = bool(on)
        self.settings.setValue("cache/persist", "true" if on else "false")

    def manage_cache(self):
        from .services import cache
        n = cache.size_bytes()
        box = QMessageBox(self)
        box.setWindowTitle("Caché")
        box.setText(f"Índices y análisis guardados: {human_size(n)}.\nMiniaturas en memoria: "
                    f"{human_size(self.strips.total_bytes())}.")
        box.setInformativeText("La caché solo evita repetir trabajo al volver a abrir un archivo. Nunca sustituye a la "
                               "huella SHA-256, que se calcula siempre sobre el archivo.")
        clear = box.addButton("Vaciar", QMessageBox.DestructiveRole)
        box.addButton("Cerrar", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is clear:
            k = cache.clear()
            self.strips.clear(keep=self.state.path)
            toast(self, "Caché", f"Vaciada ({k} archivos de índice).")

    def _update_status_chips(self):
        """Estado del archivo visible en palabras: verificación del índice y ajustes de la vista."""
        if not hasattr(self, "idx_chip"):
            return
        st = self.state
        if not st.path or st.is_image:
            self.idx_chip.setVisible(bool(st.path))
            self.idx_chip.setText("Foto" if st.path else "")
            self.idx_chip.setToolTip("")
        else:
            a = st.analysis
            tip = ""
            if a is not None and not a.cancelled:
                stt = a.stats()
                if a.decode_errors or a.partial:
                    txt, tip = "⚠ Incompleto", "FFmpeg encontró errores al leer el archivo: puede faltar parte."
                elif a.raw_stream:
                    txt, tip = "⏱ Tiempo reconstruido", ("Los tiempos no los grabó la cámara: los calcula el programa (flujo "
                                                             "sin contenedor o copia de un grabador).")
                elif stt.get("ties"):
                    txt, tip = "⚠ PTS ambiguo", "Hay fotogramas con el mismo tiempo de presentación."
                else:
                    txt, tip = "✓ Verificado", "Índice exacto: todos los fotogramas decodificados."
            elif st.analysis_running:
                txt, tip = "… Verificando", "Analizando todos los fotogramas."
            elif len(st.index):
                txt, tip = "Índice provisional", ("Números de fotograma según los paquetes del archivo. "
                                                  "«Analizar archivo» (Ctrl+Mayús+A) los verifica.")
            else:
                txt, tip = "Vista previa", "Aún no se ha leído el índice de fotogramas."
            self.idx_chip.setText(txt)
            self.idx_chip.setToolTip(tip)
            self.idx_chip.setVisible(True)
        adj = bool(st.path) and self._view_adjusted()
        heard = self.listening()
        self.adj_chip.setText(("Imagen y audio ajustados" if heard else "Ajustada") if adj else "Audio mejorado" if heard else
                              "Sin ajustes" if st.path else "")
        self.adj_chip.setToolTip("\n".join(x for x in (
            "La vista tiene ajustes de imagen (solo en pantalla)." if adj else "",
            f"Se oye con la mejora de la escucha: {self.listen_text()}." if heard else "") if x))
        self.adj_chip.setVisible(bool(st.path))

    def _view_adjusted(self) -> bool:
        try:
            return bool(any(self.view_eq()) or self.sharpen.value() or self.lv_black.value()
                        or self.lv_white.value() != 100 or self.curve.currentIndex() or self.histeq.isChecked()
                        or self.gray.isChecked() or self.deint.isChecked() or int(self.rot.currentData() or 0) % 360)
        except Exception:
            return False

    def show_mode_help(self):
        QMessageBox.information(self, "Modos Ver, Editar y Pericial", self.MODE_HELP)

    def set_work_mode(self, mode: str):
        """Cómo se procesa: «rapido» (tarjeta gráfica) o «pericial» (procesador). Va con el modo."""
        ops.MODE = mode
        self.settings.setValue("work_mode", mode)

    def set_watch_indicator(self, folder):
        if folder:
            self.watch_lbl.setText(f"👁 Vigilando {Path(folder).name}")
            self.watch_lbl.setToolTip(f"Carpeta vigilada: {folder}\nClic para ver o detener")
        self.watch_lbl.setVisible(bool(folder))

    def watch_folder(self):
        from .dialogs.watch_dialog import WatchDialog
        if getattr(self, "_watch", None) is None:
            self._watch = WatchDialog(self.case, self)
        self._watch.show()
        self._watch.raise_()

    def join_videos(self):
        initial = [self.state.path] if self.state.path and not self.state.is_image else []
        JoinDialog(self.case, initial, self).exec()

    def batch_encode(self):
        initial = [self.state.path] if self.state.path and not self.state.is_image else []
        BatchEncodeDialog(self.case, initial, self).exec()

    def batch_remux(self):
        initial = [self.state.path] if self.state.path and not self.state.is_image else []
        BatchRemuxDialog(self.case, initial, self).exec()

    # ================================================================== modo foto / vídeo
    def _apply_mode(self):
        """La interfaz cambia según lo abierto: foto (sin línea de tiempo ni reproducción, con sus
        herramientas) o vídeo."""
        img = bool(self.state.path) and self.state.is_image
        self.timeline.setVisible(not img)
        self.transport.setVisible(not img)
        if self.isVisible():
            QTimer.singleShot(0, self._fit_to_screen)  # bienvenida, foto y vídeo no miden lo mismo
        self.photo_bar.setVisible(img)
        per = self.tools_mode()  # Editar y Pericial
        for a in self._video_tb:
            a.setVisible(per and not img)
        for a in self._photo_tb:
            a.setVisible(per and img)
        QTimer.singleShot(0, self._fit_toolbar)
        for i in (2, 3):  # Tramo y Medir solo tienen sentido en vídeo
            self.tabs.setTabVisible(i, not img)
        if img and self.tabs.currentIndex() in (2, 3):
            self.tabs.setCurrentIndex(1)
        if img:
            self._photo_bar_update()  # contador al abrir (no esperar a la primera señal del reproductor)
        self.deint.setVisible(not img)
        self.aspect_row.setVisible(not img)
        self.aspect_lbl.setVisible(not img and bool(self.aspect_lbl.text()))
        self.auto_video_btn.setVisible(not img)
        for wdg in (self.ana_title, self.verdict_lbl):
            wdg.setVisible(not img)
        if img:
            self.ana_bar.hide()
        self._menu_state()  # Editar vídeo: solo con un vídeo abierto (V06)

    def _photo_folder(self) -> list[str]:
        if not self.state.path:
            return []
        folder = Path(self.state.path).parent
        # la fecha de la carpeta cambia al añadir o quitar archivos: así las fotos nuevas aparecen (0.13.4)
        try:
            key = (str(folder), folder.stat().st_mtime_ns)
        except OSError:
            key = (str(folder), 0)
        if getattr(self, "_photo_dir", None) != key:
            try:
                files = [str(f) for f in folder.iterdir() if f.is_file() and media.is_image(str(f))
                         and not f.name.startswith(".")]
            except OSError:
                files = []
            files.sort(key=lambda f: [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", Path(f).name)])
            self._photo_dir, self._photo_files = key, files
        return self._photo_files

    def photo_go(self, i: int):
        if self._nav_source() == "lista":
            self.file_edge(i != 0)
            return
        files = self._photo_folder()
        if files:
            self.open_file(files[i], new_tab=False)

    def photo_step(self, d: int) -> bool:
        # con lista, ← → recorren la lista activa (también los vídeos si el filtro es «Todos»)
        if self._nav_source() == "lista":
            return self.file_step(d)
        files = self._photo_folder()
        if not files:
            return False
        try:
            i = files.index(self.state.path)
        except ValueError:
            i = 0
        j = i + d
        if 0 <= j < len(files):
            self.open_file(files[j], new_tab=False)
            return True
        self.statusBar().showMessage("No hay más fotos en esta carpeta", 2500)
        return False

    def _photo_bar_update(self):
        if not self.state.is_image:
            return
        # la misma cuenta que la lista de archivos («3 de 11»): antes se contaban solo las fotos de la
        # carpeta y no coincidía con la lista
        # El contador cuenta la MISMA colección por la que van las flechas (U06): la lista (fotos y vídeos,
        # con su filtro) si la foto está en ella; si no, las fotos de su carpeta.
        src = self._nav_source()
        if src == "lista":
            pos = self.files.position_of(self.state.path)
            if pos:
                self.photo_pos.setText(f"Archivo {pos[0]} de {pos[1]}")
                self.photo_pos.setToolTip("Posición en la lista de archivos (fotos y vídeos, con el filtro actual).\n"
                                          "← → y los botones ‹ › de la barra superior recorren esta lista.")
            else:
                self.photo_pos.setText("Fuera del filtro")
                self.photo_pos.setToolTip("Esta foto está en la lista, pero el filtro actual la oculta.")
        else:
            files = self._photo_folder()
            pos = (files.index(self.state.path) + 1, len(files)) if self.state.path in files else None
            self.photo_pos.setText(f"Foto {pos[0]} de {pos[1]}" if pos else "—")
            self.photo_pos.setToolTip("Posición entre las fotos de su carpeta (no está en la lista de archivos).\n"
                                      "← → y los botones ‹ › de la barra superior recorren esas fotos.")
        vs = self.state.view_full or self.view._video_size()
        if vs:
            self.photo_size.setText(f"{vs[0]}×{vs[1]} · {vs[0] * vs[1] / 1e6:.1f} MP")
            self.photo_size.setToolTip(f"{vs[0]} × {vs[1]} píxeles, {vs[0] * vs[1] / 1e6:.1f} megapíxeles"
                                       + (" (la vista está reducida; exportaciones, ficha y huella usan el "
                                          "original)" if self.state.view_full else ""))
        self.photo_zoom.setText(self._photo_scale_text())

    def _fit_scale(self) -> float | None:
        """Píxeles de pantalla por píxel de la foto cuando se ve ajustada a la ventana."""
        vs = self.view._video_size()
        if not vs:
            return None
        w, h = vs
        if self.rot.currentData() in (90, 270):
            w, h = h, w
        W, H = self.view.width(), self.view.height()
        if not W or not H:
            return None
        fit = min(W / w, H / h)
        return fit * self.view.devicePixelRatioF()

    def _view_ratio(self) -> float:
        """Píxeles de la vista por píxel del original (1 si la vista no está reducida)."""
        vs = self.view._video_size()
        full = self.state.view_full
        if vs and full and full[0]:
            return vs[0] / full[0]
        return 1.0

    def _photo_scale_text(self) -> str:
        """Escala respecto al ORIGINAL (U07): con una vista reducida, 100 % de la vista no es 100 % del original."""
        f = self._fit_scale()
        if not f:
            return "—"
        ratio = self._view_ratio()
        pct = f * self.view.zoom_factor() * ratio * 100
        tip = "Escala actual: píxeles de pantalla por cada 100 píxeles del original."
        if ratio < 0.999:
            tip += (f"\nLa vista es una copia reducida ({ratio * 100:.0f} % del original): no muestra más detalle "
                    "que esa copia. Ver › «Ver la foto a resolución completa» carga el original.")
        self.photo_zoom.setToolTip(tip)
        return ("Ajustada · " if self.view.zoom_factor() == 1 else "") + f"{pct:.0f} %" + \
            (" ·R" if ratio < 0.999 else "")

    def photo_actual_size(self):
        """1:1 = un píxel del original en un píxel de la pantalla, también por debajo del ajuste a la ventana
        (fotos pequeñas). Con una vista reducida se ofrece cargar el original."""
        import math
        f = self._fit_scale()
        if not f:
            return
        from PySide6.QtCore import QPointF
        ratio = self._view_ratio()
        if ratio < 0.999:
            # 1 px de la vista reducida = 1 px de pantalla es lo más que se puede sin cargar el original
            self.view.set_zoom(math.log2(1 / f), QPointF(self.view.width() / 2, self.view.height() / 2),
                               allow_below_fit=True)
            box = QMessageBox(QMessageBox.Question, "Tamaño real",
                              f"La foto se ve con una copia reducida al {ratio * 100:.0f} % para ir fluido. "
                              "Para ver de verdad un píxel del original por píxel de pantalla hay que cargar el "
                              "original a resolución completa (puede tardar y usar mucha memoria).", parent=self)
            load = box.addButton("Cargar a resolución completa", QMessageBox.AcceptRole)
            box.addButton("Seguir con la vista reducida", QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() is load:
                self.load_full_resolution(then_actual=True)
            return
        self.view.set_zoom(math.log2(1 / f), QPointF(self.view.width() / 2, self.view.height() / 2),
                           allow_below_fit=True)
        QTimer.singleShot(50, self._photo_bar_update)

    def _full_res_menu(self):
        if not self.state.is_image:
            self.statusBar().showMessage("Solo para fotos", 3000)
        elif not self.state.view_full:
            self.statusBar().showMessage("Esta foto ya se ve a resolución completa", 3000)
        else:
            self.load_full_resolution()

    def load_full_resolution(self, then_actual: bool = False):
        """Carga en el visor el original a resolución completa (en segundo plano)."""
        if not self.state.is_image or not self.state.view_full:
            return
        src = self.state.path

        def done(path, src=src):
            if self.state.path != src:
                Path(path).unlink(missing_ok=True)
                return
            self.state.view_path = path
            self.state.view_full = None
            self._loadfile(path)
            if then_actual:
                QTimer.singleShot(300, self.photo_actual_size)
            QTimer.singleShot(300, self._photo_bar_update)
        self.tasks.start("Cargando la foto a resolución completa",
                         lambda progress=None, cancelled=None: ops.full_res_view(src, self.tmp),
                         on_done=done, on_fail=lambda m: QMessageBox.warning(self, "Resolución completa", m))

    def photo_rotate(self, deg: int):
        i = (self.rot.currentIndex() + (1 if deg > 0 else -1)) % self.rot.count()
        self.rot.setCurrentIndex(i)
        QTimer.singleShot(50, self._photo_bar_update)

    def _show_gps(self):
        g = self.state.gps
        if not g:
            self.gps_lbl.hide()
            return
        self.gps_lbl.setText(f"📍 <b>{geo.decimal(g)}</b><br><span style='font-size:90%'>{geo.dms_text(g)}</span>"
                             + (f"<br>Altitud {g['alt']:.0f} m" if g.get("alt") is not None else "")
                             + (f" · Dirección {g['direction']:.0f}° ({geo.compass(g['direction'])})"
                                if g.get("direction") is not None else "")
                             + f"<br><a href='{geo.osm_url(g)}'>Ver en OpenStreetMap</a> · "
                               f"<a href='{geo.google_url(g)}'>Google Maps</a>")
        self.gps_lbl.show()

    def open_map(self):
        g = self.state.gps
        if not g:
            QMessageBox.information(self, "Ubicación", "Este archivo no tiene datos de ubicación (GPS).")
            return
        QDesktopServices.openUrl(QUrl(geo.osm_url(g)))

    def rotate(self):
        if self._need_video():
            RotateDialog(self.state, self.case, self).exec()

    def extract_audio(self):
        if not self._need_video():
            return
        mode, ok = QInputDialog.getItem(self, "Extraer audio", "Formato:", list(ops.AUDIO_FORMATS), 0, False)
        if not ok:
            return
        dur = media.fnum((self.state.info or {}).get("format", {}).get("duration"))
        out_dir = ask_dir(self, self.case.sub("audio"), "¿Dónde guardar el audio?")
        if out_dir is None:
            return
        run_with_progress(self, "Extrayendo audio", ops.extract_audio, self.state.path, out_dir,
                          Path(self.state.path).stem, ops.AUDIO_FORMATS[mode], duration=dur,
                          on_done=lambda r, _s=self.state.source(): finish(self, self.case, _s, "Extracción de audio", r))

    # ================================================================== versión 0.6
    EVENT_KINDS = {"silence": ("Silencio", "#f59e0b"), "black": ("Imagen negra", "#64748b"),
                   "freeze": ("Imagen congelada", "#ef4444"), "motion": ("Movimiento", "#22a559")}

    def _dur(self) -> float | None:
        return media.fnum((self.state.info or {}).get("format", {}).get("duration"))

    def extract_all(self):
        if self._need_video():
            out_dir = ask_dir(self, self.case.sub("pistas"), "¿Dónde guardar las pistas?")
            if out_dir is None:
                return
            run_with_progress(self, "Extrayendo pistas", ops.extract_all_streams, self.state.path,
                              out_dir, Path(self.state.path).stem,
                              on_done=lambda r, _s=self.state.source(): finish(self, self.case, _s, "Extracción de todas las pistas", r))

    def _schedule_wave(self):
        """Forma de onda del archivo abierto, 1,5 s después de abrirlo. UN temporizador que se reinicia: al pasar
        rápido por varios archivos solo se pide la del último (auditoría de rendimiento 0.11.0: cada carga
        dejaba su propio temporizador y se pedían seis ondas para el sexto vídeo)."""
        if not hasattr(self, "_wave_timer"):
            self._wave_timer = QTimer(self)
            self._wave_timer.setSingleShot(True)
            self._wave_timer.setInterval(1500)
            self._wave_timer.timeout.connect(lambda: self.wave_act.isChecked() and self.toggle_wave(True))
        self._wave_timer.stop()
        if self.wave_act.isChecked() and self.state.path and not self.state.is_image:
            self._wave_timer.start()

    def toggle_wave(self, on: bool):
        from .hashing import file_sig
        self._wave_gen = getattr(self, "_wave_gen", 0) + 1
        if not on or not self.state.path or self.state.is_image:
            if hasattr(self, "_wave_timer"):
                self._wave_timer.stop()
            self.timeline.set_wave([], 0.0)
            return
        if not any(s.get("codec_type") == "audio" for s in (self.state.info or {}).get("streams", [])):
            self.statusBar().showMessage("Este archivo no tiene audio", 4000)
            self.wave_act.setChecked(False)
            return
        path, gen = self.state.path, self._wave_gen
        key = (path, file_sig(path))
        cache = self.__dict__.setdefault("_wave_cache", {})
        if key in cache:
            cache[key] = cache.pop(key)  # el más reciente al final
            self.timeline.set_wave(*cache[key])
            return
        running = self.__dict__.setdefault("_wave_running", {})
        if key in running:
            running[key] = gen  # ya se está calculando: el resultado servirá a esta petición
            return
        running[key] = gen

        def done(res):
            running.pop(key, None)
            cache[key] = res
            while len(cache) > 8:
                cache.pop(next(iter(cache)))
            # un resultado antiguo nunca sustituye a la onda actual: mismo archivo, misma versión, onda activa
            if path == self.state.path and self.wave_act.isChecked() and file_sig(path) == key[1]:
                self.timeline.set_wave(*res)

        def failed(msg):
            running.pop(key, None)
        run_with_progress(self, "Calculando forma de onda", ops.audio_envelope, path, 6000,
                          duration=self._dur(), on_done=done, on_fail=failed)

    def set_audio_delay(self):
        cur = float(self.p.audio_delay or 0.0) * 1000
        v, ok = QInputDialog.getDouble(self, "Desfase de audio", "Milisegundos (+ el audio suena más tarde, − antes):",
                                       cur, -60000, 60000, 1)
        if ok:
            self.p.audio_delay = v / 1000.0
            self.statusBar().showMessage(f"Desfase de audio: {v:+.0f} ms (solo en la reproducción)", 5000)

    def set_sub_delay(self):
        cur = float(self.p.sub_delay or 0.0) * 1000
        v, ok = QInputDialog.getDouble(self, "Desfase de subtítulos", "Milisegundos (+ más tarde, − antes):",
                                       cur, -60000, 60000, 1)
        if ok:
            self.p.sub_delay = v / 1000.0

    def save_av_offset(self):
        if not self._need_video():
            return
        off = float(self.p.audio_delay or 0.0)
        v, ok = QInputDialog.getDouble(self, "Copia con desfase", "Desfase del audio en milisegundos:", off * 1000,
                                       -60000, 60000, 1)
        if not ok:
            return
        ext = Path(self.state.path).suffix if Path(self.state.path).suffix.lower() in (".mp4", ".mkv", ".mov") else ".mkv"
        out = ask_file(self, self.case.sub("conversiones") / f"{Path(self.state.path).stem}_desfase{v:+.0f}ms{ext}",
                       "Guardar copia con desfase", [self.state.path])
        if out is None:
            return
        run_with_progress(self, "Aplicando desfase", ops.apply_av_offset, self.state.path, out, v / 1000.0,
                          duration=self._dur(),
                          on_done=lambda r, _s=self.state.source(): finish(self, self.case, _s, "Copia con desfase de audio", r,
                                                   {"desfase_ms": v}))

    def replace_audio(self):
        if not self._need_video():
            return
        from PySide6.QtWidgets import QFileDialog
        f, _ = QFileDialog.getOpenFileName(self, "Audio nuevo", str(Path(self.state.path).parent),
                                           "Audio o vídeo (*.wav *.mp3 *.m4a *.aac *.flac *.ogg *.opus *.wma *.mp4 "
                                           "*.mov *.mkv);;Todos (*)")
        if not f:
            return
        from .dialogs.quick_form import ask_form
        v = ask_form(self, "Sustituir o añadir audio",
                     [("mode", "Qué hacer:", "choice", (["Sustituir el audio original", "Añadir como pista adicional"],
                                                       0)),
                      ("off", "Desfase del audio nuevo:", "float", (0.0, -600000.0, 600000.0, 1, " ms"))],
                     f"Audio nuevo: {Path(f).name}. Desfase positivo = suena más tarde.")
        if v is None:
            return
        mode, off = v["mode"], v["off"]
        m = "replace" if mode.startswith("Sustituir") else "add"
        ext = {".mp4": ".mp4", ".m4v": ".mp4", ".mov": ".mov"}.get(Path(self.state.path).suffix.lower(), ".mkv")
        out = ask_file(self, self.case.sub("conversiones") / f"{Path(self.state.path).stem}_audio_{m}{ext}",
                       "Guardar vídeo con el audio nuevo", [self.state.path, f])
        if out is None:
            return
        details = {"audio": f, "modo": m, "desfase_ms": off}
        src, dur, case, snap = self.state.path, self._dur(), self.case, self.state.source()

        def job(progress=None, cancelled=None):
            from .hashing import sha256
            res = ops.replace_audio(src, f, out, m, off / 1000.0, progress=progress, cancelled=cancelled,
                                    duration=dur)
            details["audio_sha256"] = sha256(f)  # huella del audio en segundo plano
            return res

        run_with_progress(self, "Audio", job,
                          on_done=lambda r: finish(self, case, snap, "Sustitución/adición de audio", r, details))

    def normalize_audio(self):
        if not self.state.path or self.state.is_image:
            self._need_video()  # avisa una sola vez de que hace falta un vídeo
            return
        if not any(s.get("codec_type") == "audio" for s in (self.state.info or {}).get("streams", [])):
            QMessageBox.information(self, "Normalizar", "Este archivo no tiene audio.")
            return
        ext = {".mp4": ".mp4", ".m4v": ".mp4", ".mov": ".mov"}.get(Path(self.state.path).suffix.lower(), ".mkv")
        out = ask_file(self, self.case.sub("conversiones") / f"{Path(self.state.path).stem}_normalizado{ext}",
                       "Guardar copia normalizada", [self.state.path])
        if out is None:
            return
        run_with_progress(self, "Normalizando sonoridad", ops.normalize_audio, self.state.path, out,
                          duration=self._dur(),
                          on_done=lambda r, _s=self.state.source(): finish(self, self.case, _s, "Normalización de sonoridad", r,
                                                   {"objetivo_lufs": -16}))

    def detect_events(self, kind: str):
        if not self.state.path or self.state.is_image:
            return
        if kind == "silence" and not any(s.get("codec_type") == "audio"
                                         for s in (self.state.info or {}).get("streams", [])):
            QMessageBox.information(self, "Detectar silencios", "Este archivo no tiene audio.")
            return
        label, color = self.EVENT_KINDS[kind]
        path = self.state.path

        def done(evs):
            if path != self.state.path:
                return
            self.events = [e for e in self.events if e[2] != kind] + [(a, b, kind) for a, b in evs]
            self.events.sort()
            self.timeline.set_events([(a, b, self.EVENT_KINDS[k][1]) for a, b, k in self.events])
            self.case.log(f"Detección: {label.lower()}", entrada=path, entrada_sha256=self.state.sha256,
                          detalles={"tramos": [[round(a, 3), round(b, 3)] for a, b in evs[:1000]]})
            total = sum(b - a for a, b in evs)
            toast(self, f"{label}: {len(evs)} tramo(s)",
                  f"{total:.1f} s en total. Marcados en la línea de tiempo · Analizar › Lista de eventos detectados."
                  if evs else "No se ha encontrado ninguno.")

        run_with_progress(self, f"Detectando {label.lower()}", ops.detect_events, path, kind,
                          duration=self._dur(), on_done=done)

    def show_events(self):
        if not self.events:
            QMessageBox.information(self, "Eventos", "Todavía no hay eventos detectados. Use Analizar › "
                                                     "Buscar momentos con movimiento, o Detectar imagen negra, imagen "
                                                     "congelada o silencios.")
            return
        from PySide6.QtWidgets import QListWidget, QListWidgetItem, QVBoxLayout
        dlg = QDialog(self)
        dlg.setAttribute(Qt.WA_DeleteOnClose)
        dlg.setWindowTitle("Eventos detectados")
        dlg.resize(460, 420)
        lay = QVBoxLayout(dlg)
        lst = QListWidget()
        for a, b, k in self.events:
            it = QListWidgetItem(f"{self.EVENT_KINDS[k][0]}:  {human_time(a)} – {human_time(b)}  ({b - a:.2f} s)")
            it.setData(Qt.UserRole, a)
            lst.addItem(it)
        lst.itemDoubleClicked.connect(lambda it: self.seek_abs(it.data(Qt.UserRole)))
        lay.addWidget(QLabel("Doble clic para ir al inicio del tramo:"))
        lay.addWidget(lst)
        dlg.show()

    def extract_subs(self):
        if self._need_video():
            out_dir = ask_dir(self, self.case.sub("subtitulos"), "¿Dónde guardar los subtítulos?")
            if out_dir is None:
                return
            run_with_progress(self, "Extrayendo subtítulos", ops.extract_subtitles, self.state.path,
                              out_dir, Path(self.state.path).stem,
                              on_done=lambda r, _s=self.state.source(): finish(self, self.case, _s, "Extracción de subtítulos", r))

    def _fill_sub_menu(self):
        m = self.sub_menu
        m.clear()
        tracks = [t for t in (self.p.track_list or []) if t.get("type") == "sub"]
        off = m.addAction("Sin subtítulos", lambda: setattr(self.p, "sid", "no"))
        off.setCheckable(True)
        off.setChecked(not any(t.get("selected") for t in tracks))
        for t in tracks:
            label = f"{t.get('id')}: {t.get('lang') or ''} {t.get('title') or ''} ({t.get('codec')})"
            a = m.addAction(label, lambda tid=t.get("id"): setattr(self.p, "sid", tid))
            a.setCheckable(True)
            a.setChecked(bool(t.get("selected")))
        m.addSeparator()
        m.addAction("Cargar archivo de subtítulos…", self._load_subs)

    def _load_subs(self):
        f, _ = QFileDialog.getOpenFileName(self, "Subtítulos", str(Path(self.state.path or Path.home()).parent),
                                           "Subtítulos (*.srt *.ass *.ssa *.vtt *.sub);;Todos (*)")
        if f:
            self.p.command("sub-add", f, "select")

    # ------------------------------------------------------------------ escenas
    def detect_scenes(self):
        if not self._need_video():
            return
        thr, ok = QInputDialog.getDouble(self, "Detectar cambios de escena",
                                         "Sensibilidad (0,1 = muy sensible · 0,5 = solo cortes claros):", 0.3, 0.05,
                                         0.9, 2)
        if not ok:
            return
        dur = media.fnum((self.state.info or {}).get("format", {}).get("duration"))
        path = self.state.path

        def done(times):
            if path != self.state.path:
                return
            self.scenes = times
            self.timeline.set_scenes(times)
            self.case.log("Detección de cambios de escena", entrada=path, entrada_sha256=self.state.sha256,
                          detalles={"umbral": thr, "cambios": len(times), "tiempos": [round(t, 6) for t in times[:500]]})
            toast(self, f"{len(times)} cambios de escena",
                  "Marcados en violeta en la línea de tiempo. Alt + Re Pág / Av Pág para saltar entre ellos.")

        run_with_progress(self, "Detectando cambios de escena", ops.detect_scenes, path, thr, duration=dur,
                          on_done=done)

    def goto_scene(self, d: int):
        if not self.scenes:
            if self.state.path and not self.state.is_image:
                self.statusBar().showMessage("No hay cambios de escena: búsquelos con Analizar › Detectar cambios de "
                                             "escena", 4000)
            return
        t = self._time() or 0.0
        if d > 0:
            nxt = [s for s in self.scenes if s > t + 0.001]
            if nxt:
                self.p.pause = True
                self.seek_abs(nxt[0])
        else:
            prv = [s for s in self.scenes if s < t - 0.001]
            if prv:
                self.p.pause = True
                self.seek_abs(prv[-1])

    # ------------------------------------------------------------------ comparar
    def compare_with(self):
        if not self._need_video():
            return
        f, _ = QFileDialog.getOpenFileName(self, "Vídeo para comparar", str(Path(self.state.path).parent),
                                           VIDEO_FILTER)
        if not f:
            return
        mode, ok = QInputDialog.getItem(self, "Comparar", "Modo:", [
            "Lado a lado", "Diferencia (resalta lo que cambia entre los dos)", "Superpuestos al 50 %"], 0, False)
        if not ok:
            return
        ref = "[vid2][vid1]scale2ref=w=oh*mdar:h=ih[v2][v1]" if mode == "Lado a lado" else "[vid2][vid1]scale2ref[v2][v1]"
        if mode == "Lado a lado":
            vgraph = f"{ref};[v1][v2]hstack[vo]"
        elif mode.startswith("Diferencia"):
            vgraph = f"{ref};[v1]format=yuv444p[a];[v2]format=yuv444p[b];[a][b]blend=all_mode=difference[vo]"
        else:
            vgraph = f"{ref};[v1]format=yuv444p[a];[v2]format=yuv444p[b];[a][b]blend=all_mode=normal:all_opacity=0.5[vo]"
        has_audio = any(s.get("codec_type") == "audio" for s in (self.state.info or {}).get("streams", []))
        graph = vgraph + (";[aid1]anull[ao]" if has_audio else "")
        t = self._time() or 0.0
        self.compare_file = f
        self._apply_aspect()
        try:
            self.p["lavfi-complex"] = graph
            self._loadfile(self.state.view_path, external_files=f, start=str(t))
            self.p.pause = True
        except Exception as e:  # noqa: BLE001
            self.compare_file = None
            self._apply_aspect()
            QMessageBox.warning(self, "Comparar", f"No se pudo comparar: {e}")
            return
        self.case.log("Comparación visual", entrada=self.state.path, entrada_sha256=self.state.sha256,
                      detalles={"comparado_con": f, "modo": mode})
        toast(self, "Comparando", f"{Path(self.state.path).name}  ↔  {Path(f).name}\nComparar › Terminar comparación "
                                  "para volver.", timeout_ms=9000)

    def end_compare(self):
        if not self.compare_file:
            return
        t = self._time() or 0.0
        self.compare_file = None
        self._apply_aspect()
        self.p["lavfi-complex"] = ""
        self._loadfile(self.state.view_path, start=str(t))
        self.p.pause = True

    # ------------------------------------------------------------------ medir
    def mark_measure(self, key: str):
        if not len(self.state.index) or self.state.is_image:
            return
        self.meas[key] = self.current_frame()
        self.request_analysis(quiet=True)  # la medición se valida con el índice exacto (se conserva el punto)
        self.tabs.setCurrentIndex(3)
        self._update_measure()

    def clear_measure(self):
        self.meas = {"a": None, "b": None}
        if hasattr(self, "meas_rows"):
            self._update_measure()

    def _measure_values(self) -> dict | None:
        """A y B se conservan tal como se marcaron (A puede ser posterior a B); el intervalo y la
        velocidad se calculan con el valor absoluto y se indica el sentido."""
        a, b = self.meas["a"], self.meas["b"]
        idx = self.state.index
        if a is None or b is None or not len(idx) or not (0 <= a < len(idx)) or not (0 <= b < len(idx)):
            return None
        lo, hi = sorted((a, b))
        dt = idx.times[hi] - idx.times[lo]
        n = hi - lo
        vs = media.main_video_stream(self.state.info or {}) or {}
        fps = media.parse_rate(vs.get("r_frame_rate"))
        an = self.state.analysis
        distinct = None
        if an and hi < len(an.near_dup):
            distinct = sum(1 for i in range(lo + 1, hi + 1) if not an.near_dup[i])
        d = self.dist.value()
        return {"a": a, "b": b, "ta": idx.times[a], "tb": idx.times[b], "frames": n, "dt": dt,
                "sentido": "B posterior a A" if b > a else ("B anterior a A" if b < a else "mismo fotograma"),
                "dt_nominal": n / fps if fps else None, "fps": fps, "distinct": distinct, "dist": d,
                "ms": d / dt if d and dt > 0 else None}

    def _update_measure(self, *_):
        idx = self.state.index
        for k, val in self.meas_rows.items():
            f = self.meas[k]
            for b in self.nudge_btns[k]:
                b.setEnabled(f is not None)
            val.setText(f"{f} · {human_time(idx.times[f])}" if f is not None and len(idx) and f < len(idx) else "—")
        self.timeline.set_measure([idx.times[f] if f is not None and f < len(idx) else None
                                   for f in (self.meas["a"], self.meas["b"])] if len(idx) else [])
        v = self._measure_values()
        if not v:
            self.meas_out.setText("Marque el punto A y el punto B (teclas A y B) en los fotogramas que quiera medir.")
            self.speed_out.setText("—")
            return
        if v["a"] == v["b"]:
            self.meas_out.setText("A y B están en el mismo fotograma: no hay intervalo que medir.")
            self.speed_out.setText("—")
            return
        lines = [f"<b>{v['frames']}</b> intervalos de fotograma · <b>{v['dt']:.6f} s</b> de intervalo PTS "
                 f"({v['sentido']})"]
        if v["dt_nominal"] is not None:
            diff = v["dt_nominal"] - v["dt"]
            warn = abs(diff) > max(0.0005, 0.01 * v["dt"])
            col = theme.colors()["warn"] if warn else theme.colors()["muted"]
            lines.append(f"<span style='color:{col}'>Con {v['fps']:.3f} fps declarados serían {v['dt_nominal']:.6f} s "
                         f"({diff:+.6f} s)</span>")
        if v["distinct"] is not None:
            lines.append(f"{v['distinct']} fotogramas distintos (sin contar repetidos)")
        wcol = theme.colors()["warn"]
        lines += [f"<span style='color:{wcol}'>⚠ {w}</span>" for w in self.measure_warnings()]
        self.meas_out.setText("<br>".join(lines))
        if v["ms"]:
            self.speed_out.setText(f"≈ {v['ms'] * 3.6:.1f} km/h  ·  {v['ms']:.2f} m/s\n(media, según los tiempos "
                                   "del archivo)")
        else:
            self.speed_out.setText("Indique la distancia para calcular la velocidad")

    def _measure_text(self) -> str:
        v = self._measure_values()
        if not v:
            return ""
        t = (f"Archivo: {self.state.path}\nSHA-256: {self.state.sha256}\n"
             f"Punto A: fotograma {v['a']} ({v['ta']:.6f} s)\nPunto B: fotograma {v['b']} ({v['tb']:.6f} s)\n"
             f"Sentido: {v['sentido']}\n"
             f"Intervalos: {v['frames']}\nIntervalo PTS (tiempos de presentación del archivo): {v['dt']:.6f} s\n"
             "Nota: el intervalo PTS equivale al tiempo real de la escena solo si el reloj de la cámara y la "
             "grabación son fieles.\n")
        if v["dt_nominal"] is not None:
            t += f"Tiempo con fps declarados ({v['fps']:.3f}): {v['dt_nominal']:.6f} s\n"
        if v["distinct"] is not None:
            t += f"Fotogramas distintos: {v['distinct']}\n"
        if v["ms"]:
            t += (f"Distancia: {v['dist']:.2f} m\nVelocidad media: {v['ms']:.2f} m/s ≈ {v['ms'] * 3.6:.1f} km/h "
                  "(distancia / intervalo PTS)\n")
        return t

    def log_measure(self):
        v = self._measure_values()
        if not v:
            return
        if not self.state.sha256:
            QMessageBox.information(self, "Medición", "Espere a que termine de calcularse la huella SHA-256 del "
                                                      "archivo: la medición se registra siempre con ella.")
            return
        self.case.log("Medición entre fotogramas", entrada=self.state.path, entrada_sha256=self.state.sha256,
                      detalles={k: (round(x, 6) if isinstance(x, float) else x) for k, x in v.items()})
        toast(self, "Medición añadida al registro", self._measure_text().splitlines()[-1])

    # ================================================================== aceleración
    _HW_NAMES = {"videotoolbox": "VideoToolbox (Apple)", "d3d11va": "Direct3D 11", "dxva2": "DXVA2",
                 "nvdec": "NVIDIA NVDEC", "cuda": "NVIDIA CUDA", "vaapi": "VA-API", "vdpau": "VDPAU",
                 "qsv": "Intel Quick Sync", "vulkan": "Vulkan", "drm": "DRM", "mediacodec": "MediaCodec"}

    def hw_status(self) -> dict:
        """Qué está acelerado ahora mismo."""
        try:
            cur = str(self.p.hwdec_current or "")  # p["…"] lee la opción, que no existe: siempre decía «por software»
        except Exception:
            cur = ""
        base = cur.replace("-copy", "")
        sw_gl = bool(getattr(self.view, "software_gl", False))
        return {
            "hwdec_on": self.settings.value("hwdec", True, bool),
            "hwdec": cur if cur not in ("", "no") else "",
            "hwdec_name": self._HW_NAMES.get(base, base) + (" (copia)" if cur.endswith("-copy") else ""),
            "gl": getattr(self.view, "gl_renderer", "") or "?",
            "software_gl": sw_gl,
            "shaders": not sw_gl,
            "histeq": self.histeq.isChecked(),
        }

    def _hw_update(self):
        if self.state.is_image:
            self.hw_lbl.setText("")
            return
        h = self.hw_status()
        if h["hwdec"]:
            self.hw_lbl.setText(f"⚡ GPU · {h['hwdec_name']}")
            self.hw_lbl.setToolTip("El vídeo se decodifica en la tarjeta gráfica. Clic para ver el detalle.")
        else:
            self.hw_lbl.setText("Decodificación por software")
            self.hw_lbl.setToolTip("Este vídeo se decodifica con el procesador (formato no admitido por la "
                                   "gráfica, opción desactivada o filtro activo). Clic para ver el detalle.")

    def show_hw(self):
        h = self.hw_status()
        ok, no = "✅", "—"
        hw_txt = (f"{ok} Sí: {h['hwdec_name']}" if h["hwdec"] else
                  (f"{no} No para este archivo (el códec o la gráfica no lo admiten, o «Ecualizar histograma» "
                   f"está activo)" if self.state.path and not self.state.is_image else
                   f"{no} Sin vídeo abierto") if h["hwdec_on"] else f"{no} Desactivada en Ver › Rendimiento › Decodificación por hardware")
        rows = [
            ("Reproducción (decodificar el vídeo)", hw_txt),
            ("Dibujo en pantalla, zoom y giro", (f"{ok} Tarjeta gráfica (OpenGL: {h['gl']})" if not h["software_gl"]
                                                else f"{no} Sin aceleración: {h['gl']}")),
            ("Brillo, contraste, gamma, saturación", f"{ok} Tarjeta gráfica (instantáneo)" if not h["software_gl"]
             else f"{no} Procesador"),
            ("Niveles, curvas, grises, nitidez", f"{ok} Tarjeta gráfica (sombreador, instantáneo)" if h["shaders"]
             else f"{no} Procesador (filtros de FFmpeg)"),
            ("Ecualizar histograma", f"{ok} Tarjeta gráfica (histograma de cada fotograma)" if h["shaders"]
             else f"{no} Procesador (filtros de FFmpeg)"),
            ("Recodificar, unir, estabilizar, GIF", f"{ok} Decodificación por hardware (si falla, se repite por "
                                                    "software automáticamente)"),
            ("Miniaturas para arrastrar", f"{ok} Decodificación por hardware"),
            ("Codificar al exportar", "Buscando codificadores por hardware…"),
            ("Análisis forense, fotogramas exportados, corte inteligente, huellas",
             f"{no} Procesador a propósito (imprescindible): resultado exacto y reproducible, igual en "
             "cualquier equipo"),
        ]
        d = QDialog(self)
        d.setWindowTitle("Aceleración por hardware")
        d.resize(760, 360)
        lay = QVBoxLayout(d)
        t = QTableWidget(len(rows), 2)
        t.horizontalHeader().setVisible(False)
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QTableWidget.NoEditTriggers)
        t.setWordWrap(True)
        t.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        t.horizontalHeader().setStretchLastSection(True)
        for r, (k, v) in enumerate(rows):
            t.setItem(r, 0, QTableWidgetItem(k))
            t.setItem(r, 1, QTableWidgetItem(v))
        t.resizeRowsToContents()
        lay.addWidget(t)
        note = QLabel("Al recodificar, el perfil por hardware de este equipo aparece el primero y es el que se "
                      "elige por defecto. Los perfiles sin pérdida y de edición (FFV1, ProRes, DNxHR, todos los "
                      "fotogramas clave) usan el procesador porque la gráfica no los ofrece.")
        note.setWordWrap(True)
        lay.addWidget(note)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(d.reject)
        lay.addWidget(bb)

        def enc_done(found):
            try:
                txt = (f"{ok} Disponibles: " + "; ".join(found)) if found else \
                      f"{no} Este equipo no tiene codificadores por hardware compatibles"
                # la fila «Codificar al exportar» (antes se escribía en la 5 y se perdía «Recodificar…»; F-09)
                t.setItem(next(i for i, (k, _v) in enumerate(rows) if k == "Codificar al exportar"), 1,
                          QTableWidgetItem(txt))
                t.resizeRowsToContents()
            except RuntimeError:
                pass
        self._jobs.append(jobs.start(lambda progress=None, cancelled=None: ops.register_hw_presets(),
                                     on_done=enc_done))
        d.exec()
        d.deleteLater()

    # ================================================================== ayuda
    def show_frame_types(self):
        d = QDialog(self)
        d.setWindowTitle("Tipos de fotograma")
        d.resize(640, 680)
        lay = QVBoxLayout(d)
        from PySide6.QtWidgets import QTextBrowser
        tb = QTextBrowser()
        tb.setHtml(frame_types_html())
        lay.addWidget(tb)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(d.reject)
        lay.addWidget(bb)
        d.exec()

    def show_keys(self):
        d = QDialog(self)
        d.setWindowTitle("Atajos de teclado")
        d.resize(560, 620)
        lay = QVBoxLayout(d)
        rows = []
        for sec, items in SHORTCUTS:
            rows.append((sec, None))
            rows += items
        t = QTableWidget(len(rows), 2)
        t.horizontalHeader().setVisible(False)
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QTableWidget.NoEditTriggers)
        t.setShowGrid(False)
        t.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        t.horizontalHeader().setStretchLastSection(True)
        for r, (k, desc) in enumerate(rows):
            it = QTableWidgetItem(k)
            if desc is None:
                f = it.font()
                f.setBold(True)
                it.setFont(f)
                t.setSpan(r, 0, 1, 2)
            else:
                it.setFont(theme.mono_font(theme.FONT_S))
                t.setItem(r, 1, QTableWidgetItem(desc))
            t.setItem(r, 0, it)
        lay.addWidget(t)
        b = QPushButton("Cerrar")
        b.clicked.connect(d.accept)
        lay.addWidget(b, 0, Qt.AlignRight)
        d.exec()

    def about(self):
        from . import build_commit as _build_commit
        QMessageBox.about(self, APP_NAME, (
            f"<b>{APP_NAME} {APP_VERSION}</b><br>Reproductor, analizador y conversor de vídeo para peritos.<br>"
            f"Autor: {APP_AUTHOR}<br>"
            f"Commit: <code>{_build_commit()}</code><br><br>"
            f"Motor de vídeo: libmpv · FFmpeg {tools.ffmpeg_version()}<br>"
            f"exiftool: {tools.exiftool_version() or 'no incluido'}<br>"
            f"Iconos: Lucide (ISC)<br>Configuración: {config_dir()}"))

    def closeEvent(self, e):
        running = bool(self.tasks.tasks)
        if running and QMessageBox.question(
                self, APP_NAME, "Hay tareas en marcha. Si cierra ahora se cancelan y sus archivos a medio crear se "
                                "eliminan. ¿Cerrar de todos modos?") != QMessageBox.Yes:
            e.ignore()
            return
        self.case.note_opened()
        if self.case.pending:
            lost = self.case.queue_failed
            QMessageBox.warning(self, APP_NAME, f"{len(self.case.pending)} anotación(es) del registro de custodia no se "
                                                f"han podido guardar en la carpeta del caso ({self.case.error}).\n\n"
                                                + ("Se han guardado aparte y se añadirán al registro la próxima vez "
                                                   "que abra este caso." if not lost else
                                                   f"ATENCIÓN: {lost} de ellas tampoco se pudieron guardar aparte "
                                                   "(¿disco lleno?) y se perderán al cerrar. Libere espacio o "
                                                   "exporte ahora el registro (Caso > Registro de custodia)."))
        if self.isFullScreen():
            self.toggle_fullscreen()
        self.keep_work()
        self.save_session()
        from .services import guard
        guard.remove_provider(getattr(self, "_guard_provider", None))
        errlog.listen(None)
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("windowState", self.saveState(self.LAYOUT_VERSION))
        jobs.cancel_all()
        self.timer.stop()
        # nada pendiente puede hablar ya con los reproductores cerrados (un ajuste de imagen en cola llegaba a
        # mpv ya terminado y cerraba el programa de golpe)
        self._closing = True
        from .ui import undo_keys
        undo_keys.remove_key_filter(getattr(self, "_space_filter", None))
        undo_keys.remove_key_filter(getattr(self, "_undo_keys", None))
        for t in self.findChildren(QTimer):  # todos: el salto que esperaba respuesta de mpv hacía lo mismo (0.16.0)
            t.stop()
        for v in list(self._views):
            v.shutdown()
        shutil.rmtree(self.tmp, ignore_errors=True)
        super().closeEvent(e)

    def event(self, e):
        if e.type() == QEvent.WindowStateChange and not self.isFullScreen() and self.toolbar.isHidden():
            # salida de pantalla completa con el botón del sistema (p. ej. el verde de macOS)
            self._restore_after_fullscreen()
            from .ui.feedback import _relayout
            QTimer.singleShot(150, lambda: _relayout(self))
        return super().event(e)
