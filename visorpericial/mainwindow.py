"""Ventana principal: la crea, reúne sus partes y atiende los avisos de Qt (teclado, tamaño, arrastrar, cierre).

El resto de sus funciones está repartido por temas en la carpeta window/ y en f6_mixin.py, f7_mixin.py y f16_mixin.py."""
from __future__ import annotations

import shutil
import tempfile
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QSettings, QTimer, Qt, Signal
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QLineEdit, QMainWindow, QMessageBox

from . import APP_NAME, jobs, operations as ops
from .f16_mixin import F16Mixin
from .f6_mixin import F6Mixin
from .f7_mixin import F7Mixin
from .paths import config_dir
from .player import MpvWidget
from .services import errlog
from .state import MediaState
from .ui import theme
from .ui.feedback import TaskBar
from .window.annotate import AnnotateMixin
from .window.audio import AudioMixin
from .window.build import BuildMixin
from .window.case import CaseMixin
from .window.clarify import ClarifyMixin
from .window.detect import DetectMixin
from .window.doc_jobs import DocJobsMixin
from .window.documents import DocumentsMixin
from .window.export_image import ExportImageMixin
from .window.export_video import ExportVideoMixin
from .window.files import FilesMixin
from .window.help import HelpMixin
from .window.image import ImageMixin
from .window.layout import LayoutMixin
from .window.markers import MarkersMixin
from .window.menus import MenusMixin
from .window.modes import ModesMixin
from .window.photo import PhotoMixin
from .window.playback import PlaybackMixin
from .window.repairs import RepairsMixin
from .window.segments import SegmentsMixin
from .window.side_panel import SidePanelMixin
from .window.start import StartMixin
from .window.status import StatusMixin
from .window.undo import UndoMixin
from .window.views import ViewsMixin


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


class MainWindow(QMainWindow, ViewsMixin, BuildMixin, StartMixin, SidePanelMixin, MarkersMixin, LayoutMixin,
                 ModesMixin, StatusMixin, MenusMixin, UndoMixin, CaseMixin, DocumentsMixin, DocJobsMixin,
                 RepairsMixin, PlaybackMixin, SegmentsMixin, ImageMixin, AnnotateMixin, ClarifyMixin, ExportImageMixin,
                 ExportVideoMixin, FilesMixin, PhotoMixin, AudioMixin, DetectMixin, HelpMixin, F6Mixin, F7Mixin,
                 F16Mixin):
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

    # ================================================================== avisos de Qt
    # Tienen que estar aquí: en las partes de window/, que van detrás de QMainWindow, Qt no las llamaría.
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

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        # arrastrar abre exactamente lo que se suelta: nunca se añade el resto de la carpeta
        self._open_many([u.toLocalFile() for u in e.mimeData().urls()], siblings=False)

    def keyReleaseEvent(self, e):
        if e.key() == Qt.Key_S and not e.isAutoRepeat():
            self._slow_hold(False)
            return
        if e.key() == Qt.Key_K and not e.isAutoRepeat():
            self._k_down = False
            return
        super().keyReleaseEvent(e)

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
