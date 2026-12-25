"""Panel «Archivos»: abrir carpeta, añadir archivos, buscar, filtrar, miniaturas y lista guardada.

Una selección única por identificador estable, compartida con la pestaña de exploración, los botones y
el teclado. Un clic abre el archivo en la pestaña de exploración (reutilizable); doble clic o «Fijar»
lo deja en una pestaña propia."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QItemSelectionModel, QObject, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QFileDialog, QHBoxLayout,
                               QLabel, QLineEdit, QListView, QMenu, QMessageBox, QPushButton, QStackedWidget,
                               QTableView, QToolButton, QVBoxLayout, QWidget)

from .. import media, privacy
from ..ui import video_keys
from .media_list import COLUMNS, FILTERS, STATUSES, MediaEntry, MediaFilterProxy, MediaListModel, scan
from .thumbs import ThumbCache


class _Bridge(QObject):
    batch = Signal(list)


VIEWS = {"compacta": "Compacta", "detalles": "Detalles", "miniaturas": "Miniaturas"}


class FilesPanel(QWidget):
    openRequested = Signal(object, bool)  # (MediaEntry, fijar en pestaña propia)
    listChanged = Signal()

    _manual_before: bool | None = None  # tipo de orden antes del último cambio (para deshacerlo)

    def __init__(self, scheduler, settings, parent=None, icon_fn=None):
        super().__init__(parent)
        self.sched = scheduler
        self.settings = settings
        self.icon_fn = icon_fn
        self.model = MediaListModel(self)
        self.proxy = MediaFilterProxy(self)
        self.proxy.setSourceModel(self.model)
        self.thumbs = ThumbCache(scheduler, parent=self)
        self.thumbs.ready.connect(self._thumb_ready)
        self.model.icon_provider = self._icon
        self.current_id: int | None = None
        self._scan_ticket = None
        # Exploraciones en curso por testigo, con la GENERACIÓN de la lista: al sustituir la lista (otra carpeta)
        # los lotes que aún lleguen de exploraciones anteriores se descartan; añadir carpetas no cancela las otras.
        self._list_gen = 0
        self._scans: dict[object, object] = {}
        self._bridge = _Bridge()
        self._bridge.batch.connect(self._add_batch)
        self._open_timer = QTimer(self)
        self._open_timer.setSingleShot(True)
        self._open_timer.setInterval(140)  # al bajar con las flechas se abre el último (no cada uno)
        self._open_timer.timeout.connect(self._open_current)
        self._build()
        self.model.changedEntries.connect(self._update_pos)
        self.proxy.layoutChanged.connect(self._update_pos)
        self.proxy.rowsInserted.connect(self._update_pos)
        self.proxy.modelReset.connect(self._update_pos)
        for sig in (self.proxy.rowsInserted, self.proxy.rowsRemoved, self.proxy.modelReset):
            sig.connect(self._fit_name)
        self.setAcceptDrops(True)

    # ------------------------------------------------------------------ interfaz
    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(4)

        def tb(text, tip, fn):
            b = QToolButton()
            b.setText(text)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            top.addWidget(b)
            return b
        self.open_dir_btn = tb("Carpeta", "Abrir una carpeta y mostrar sus fotos y vídeos", lambda: self.choose_folder())
        self.add_btn = tb("Añadir…", "Añadir archivos o una carpeta a la lista", self._add_menu)
        self.more_btn = tb("…", "Guardar o abrir la lista, refrescar, vaciar", self._more_menu)
        # en un panel estrecho los botones con texto pasan a icono (con su nombre en la ayuda) en lugar de
        # cortarse en «Abr…eta» (revisión 0.11.0, R07)
        from ..ui import theme
        self._compactable = []
        for b, icon in ((self.open_dir_btn, "folder-open"), (self.add_btn, "plus")):
            b.setIcon(theme.icon(icon))
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            b.setToolTip(f"{b.text().rstrip('…')}: {b.toolTip()}")
            b.setAccessibleName(b.text().rstrip("…"))
            self._compactable.append(b)
        self._top = top
        self._full_top_w = None
        top.addStretch(1)
        lay.addLayout(top)
        self.sub_chk = QCheckBox("Incluir subcarpetas")
        self.sub_chk.setChecked(str(self.settings.value("files/recursive", "false")).lower() == "true")
        self.sub_chk.toggled.connect(lambda on: self.settings.setValue("files/recursive", "true" if on else "false"))
        lay.addWidget(self.sub_chk)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar por nombre…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._search_changed)
        lay.addWidget(self.search)
        row = QHBoxLayout()
        self.filter = QComboBox()
        for k, v in FILTERS.items():
            self.filter.addItem(v, k)
        self.filter.currentIndexChanged.connect(lambda: self._filter_changed())
        self.view_mode = QComboBox()
        for k, v in VIEWS.items():
            self.view_mode.addItem(v, k)
        self.view_mode.currentIndexChanged.connect(lambda: self.set_view(self.view_mode.currentData()))
        row.addWidget(self.filter, 1)
        row.addWidget(self.view_mode)
        lay.addLayout(row)
        self.stack = QStackedWidget()
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(0, Qt.AscendingOrder)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(24)
        self.table.setTextElideMode(Qt.ElideMiddle)  # lo que distingue dos grabaciones suele ir al final del nombre
        head = self.table.horizontalHeader()
        head.setStretchLastSection(True)
        self._name_w = None  # ancho del nombre elegido a mano; None = todo lo que quepa junto a la duración
        fm = self.table.fontMetrics()
        for c, longest in ((2, "00:00:00"), (3, "0000.0 MB"), (4, "0000-00-00 00:00")):
            self.table.setColumnWidth(c, max(fm.horizontalAdvance(longest), fm.horizontalAdvance(COLUMNS[c]) + 8) + 16)
        head.sectionResized.connect(self._name_resized)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setIconSize(QSize(16, 16))
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.icons = QListView()
        self.icons.setModel(self.proxy)
        self.icons.setViewMode(QListView.IconMode)
        self.icons.setResizeMode(QListView.Adjust)
        self.icons.setIconSize(QSize(144, 96))
        self.icons.setGridSize(QSize(160, 130))
        self.icons.setUniformItemSizes(True)
        self.icons.setLayoutMode(QListView.Batched)
        self.icons.setBatchSize(60)
        self.icons.setWordWrap(True)
        self.icons.setMovement(QListView.Static)
        self.icons.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.icons.setEditTriggers(QAbstractItemView.NoEditTriggers)
        for v in (self.table, self.icons):
            # arrastrar filas cambia el orden de reproducción; soltar archivos de fuera los añade
            v.setDragEnabled(True)
            v.setAcceptDrops(True)
            v.setDropIndicatorShown(True)
            v.setDragDropMode(QAbstractItemView.DragDrop)
            v.setDefaultDropAction(Qt.MoveAction)
            v.viewport().installEventFilter(self)
            v.clicked.connect(self._clicked)
            v.doubleClicked.connect(self._double)
            v.activated.connect(self._double)
            v.setContextMenuPolicy(Qt.CustomContextMenu)
            video_keys.install(v)  # tras un clic, I, O y las flechas laterales son para el vídeo (0.14.1)
            v.customContextMenuRequested.connect(lambda pos, v=v: self._context(v, pos))
            v.selectionModel().currentChanged.connect(self._current_changed)
        from PySide6.QtGui import QKeySequence, QShortcut
        for v in (self.table, self.icons):
            for key in (QKeySequence.Delete, QKeySequence("Ctrl+Backspace")):  # Supr; en Mac, Cmd+Borrar
                sc = QShortcut(key, v)
                sc.setContext(Qt.WidgetWithChildrenShortcut)
                sc.activated.connect(self.remove_selected)
        self.stack.addWidget(self.table)
        self.stack.addWidget(self.icons)
        lay.addWidget(self.stack, 1)
        self.empty = QLabel("Abra una carpeta o arrastre aquí fotos y vídeos.")
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setObjectName("muted")
        lay.addWidget(self.empty)
        bottom = QHBoxLayout()
        self.pos_lbl = QLabel("")
        self.pos_lbl.setObjectName("muted")
        self.show_btn = QPushButton("Mostrar")
        self.show_btn.setToolTip("Quitar el filtro para ver el archivo abierto")
        self.show_btn.clicked.connect(self.reveal_current)
        self.show_btn.hide()
        bottom.addWidget(self.pos_lbl, 1)
        bottom.addWidget(self.show_btn)
        lay.addLayout(bottom)
        self.scan_lbl = QLabel("")
        self.scan_lbl.setObjectName("muted")
        self.scan_lbl.setWordWrap(True)
        self.scan_lbl.hide()
        lay.addWidget(self.scan_lbl)
        v0 = str(self.settings.value("files/view", "detalles"))
        self.view_mode.setCurrentIndex(max(0, list(VIEWS).index(v0) if v0 in VIEWS else 1))
        self.set_view(self.view_mode.currentData())
        self._update_pos()

    def _icon(self, e: MediaEntry):
        return self.icon_fn(e) if self.icon_fn else None

    def set_view(self, mode: str):
        self.settings.setValue("files/view", mode)
        if mode == "miniaturas":
            self.model.thumb_provider = self.thumbs.get
            self.stack.setCurrentWidget(self.icons)
        else:
            self.model.thumb_provider = None
            self.thumbs.cancel_all()
            self.stack.setCurrentWidget(self.table)
            for c in range(1, self.model.columnCount()):
                # el tipo no se muestra: lo dice el icono de cada archivo (0.15.0)
                self.table.setColumnHidden(c, mode == "compacta" or c == 1)
            self._fit_name()
        self.select_id(self.current_id, scroll=True)

    def _fit_name(self, *_):
        """El nombre ocupa lo que deja la duración, o toda la lista si es largo; el resto de datos se ve desplazándola.
        Antes se repartían el sitio entre todas las columnas y el nombre quedaba en «cam…»."""
        if self.table.isColumnHidden(2):  # vista compacta: solo el nombre (la última visible se estira sola)
            return
        view = self.table.viewport().width()
        fm = self.table.fontMetrics()
        longest = sorted((e.name for e in self.model.entries), key=len)[-5:]
        need = max((fm.horizontalAdvance(n) for n in longest), default=0) + 16 + 24  # con su icono
        w = self._name_w or max(140, min(view, max(need, view - self.table.columnWidth(2))))
        self._fitting = True
        self.table.setColumnWidth(0, w)
        self._fitting = False

    def _name_resized(self, section: int, _old: int, new: int):
        if section == 0 and not getattr(self, "_fitting", False) and QApplication.mouseButtons() & Qt.LeftButton:
            self._name_w = new  # lo arrastró el usuario: se respeta

    def active_view(self) -> QAbstractItemView:
        return self.stack.currentWidget()

    def _thumb_ready(self, eid: int):
        r = self.model.row_of(eid)
        if r >= 0:
            ix = self.model.index(r, 0)
            self.model.dataChanged.emit(ix, ix, [Qt.DecorationRole])

    # ------------------------------------------------------------------ altas
    def choose_folder(self, start: str | None = None):
        d = QFileDialog.getExistingDirectory(self, "Abrir carpeta",
                                             start or str(self.settings.value("last_dir", str(Path.home()))))
        if d:
            self.open_folder(d, recursive=self.sub_chk.isChecked())

    def _add_menu(self):
        m = QMenu(self)
        m.addAction("Añadir archivos…", self.add_files_dialog)
        m.addAction("Añadir carpeta…", lambda: self._add_folder_dialog())
        m.exec(self.add_btn.mapToGlobal(self.add_btn.rect().bottomLeft()))

    def add_files_dialog(self):
        from ..window.common import VIDEO_FILTER
        files, _ = QFileDialog.getOpenFileNames(self, "Añadir archivos a la lista",
                                                str(self.settings.value("last_dir", str(Path.home()))), VIDEO_FILTER)
        if files:
            self.add_paths(files, manual=True)

    def _add_folder_dialog(self):
        d = QFileDialog.getExistingDirectory(self, "Añadir carpeta", str(self.settings.value("last_dir",
                                                                                              str(Path.home()))))
        if d:
            self.start_scan(d, self.sub_chk.isChecked(), replace=False)

    def _more_menu(self):
        m = QMenu(self)
        m.addAction("Refrescar", self.refresh)
        m.addSeparator()
        m.addAction("Guardar lista…", self.save_list_dialog)
        m.addAction("Abrir lista…", self.load_list_dialog)
        m.addSeparator()
        m.addAction("Ordenar por nombre (orden natural)", self.sort_natural)
        m.addAction("Ordenar por tipo (fotos y vídeos)", lambda: self.table.sortByColumn(1, Qt.AscendingOrder))
        m.addAction("Vaciar la lista", self.clear_list)
        m.exec(self.more_btn.mapToGlobal(self.more_btn.rect().bottomLeft()))

    def open_folder(self, folder: str, recursive: bool = False, select: str | None = None):
        """Sustituye la lista por el contenido de una carpeta (fotos y vídeos)."""
        self.settings.setValue("last_dir", folder)
        self.start_scan(folder, recursive, replace=True, select=select)

    def start_scan(self, folder: str, recursive: bool, replace: bool, select: str | None = None):
        from ..services import scheduler as S
        if replace:
            self._cancel_scans()
            self._list_gen += 1
        else:
            for tok, (fold, tk) in list(self._scans.items()):
                if fold == folder:  # la misma carpeta otra vez: vale la exploración nueva
                    tk.cancel()
                    self._scans.pop(tok, None)
        if replace:
            self.model.clear()
            self.model.root = folder
            self.thumbs.clear()
        self._pending_select = select
        self.scan_lbl.setText(f"Leyendo {Path(folder).name}…")
        self.scan_lbl.show()
        bridge = self._bridge
        gen, tok = self._list_gen, object()

        def job(progress=None, cancelled=None):
            return scan(folder, recursive, on_batch=lambda b: bridge.batch.emit([gen, tok, list(b)]),
                        cancelled=cancelled)
        self._scan_ticket = self.sched.submit(job, priority=S.EXPLICIT, tag=("scan", folder), name="explorar carpeta",
                                              on_done=lambda res: self._scan_done(res, gen, tok))
        self._scans[tok] = (folder, self._scan_ticket)
        if select:
            # el archivo abierto aparece enseguida, aunque la carpeta tarde en leerse
            self.add_paths([select], manual=False, quiet=True)
            self.set_current_path(select)

    def _cancel_scans(self):
        for _fold, tk in self._scans.values():
            tk.cancel()
        self._scans.clear()
        self._scan_ticket = None

    BATCH_BUDGET_S = 0.006  # tiempo máximo de la interfaz por turno para incorporar filas
    BATCH_CHUNK = 200

    def _add_batch(self, payload):
        """Los lotes de la exploración se encolan y se incorporan en turnos cortos (≤ 6 ms), devolviendo el
        control a Qt entre uno y otro: abrir una carpeta grande no congela la ventana (auditoría de rendimiento
        0.11.0: 5.000 archivos la paraban 4,8 s)."""
        if isinstance(payload, list) and len(payload) == 3 and not isinstance(payload[0], str):
            gen, tok, paths = payload
            if gen != self._list_gen or tok not in self._scans:
                return  # lote de una exploración cancelada o de una lista anterior
        else:
            gen, paths = self._list_gen, payload
        pend = self.__dict__.setdefault("_pending_batches", [])
        for i in range(0, len(paths), self.BATCH_CHUNK):
            pend.append((gen, paths[i:i + self.BATCH_CHUNK]))
        if not getattr(self, "_batch_timer_on", False):
            self._batch_timer_on = True
            QTimer.singleShot(0, self._drain_batches)

    def _drain_batches(self):
        import time
        t0 = time.perf_counter()
        pend = self.__dict__.get("_pending_batches") or []
        added = False
        while pend and time.perf_counter() - t0 < self.BATCH_BUDGET_S:
            gen, paths = pend.pop(0)
            if gen != self._list_gen:
                continue  # de una carpeta anterior: nunca reaparece
            self.model.add_paths(paths)
            added = True
        if added:
            if self._pending_select:
                self.set_current_path(self._pending_select)
            self.listChanged.emit()
        if pend:
            QTimer.singleShot(0, self._drain_batches)
        else:
            self._batch_timer_on = False

    def batches_pending(self) -> bool:
        return bool(self.__dict__.get("_pending_batches"))

    def _scan_done(self, res: dict, gen=None, tok=None):
        if gen is not None and (gen != self._list_gen or tok not in self._scans):
            return
        self._scans.pop(tok, None)
        if not self._scans:
            self._scan_ticket = None
        n, errs, loops = res.get("found", 0), res.get("errors", []), res.get("skipped_loops", 0)
        msg = []
        if errs:
            msg.append(f"⚠ {len(errs)} carpeta(s) o archivo(s) sin acceso (se han omitido).")
        if loops:
            msg.append(f"{loops} enlace(s) a carpetas ya recorridas omitidos.")
        if not n and not len(self.model.entries):
            msg.append("No hay fotos ni vídeos en esta carpeta.")
        self.scan_lbl.setText(" ".join(msg))
        self.scan_lbl.setToolTip(privacy.shown_lines(errs[:30]))
        self.scan_lbl.setVisible(bool(msg))
        if self._pending_select:
            self.set_current_path(self._pending_select)
            self._pending_select = None
        self._update_pos()

    def add_paths(self, paths: list[str], manual: bool = True, quiet: bool = False) -> list[MediaEntry]:
        files, dirs = [], []
        for p in paths:
            pp = Path(p)
            if pp.is_dir():
                dirs.append(str(pp))
            elif media.is_media(str(pp)) or pp.is_file():
                files.append(str(pp))
        out = self.model.add_paths(files, manual=manual if files and not self.model.entries else None) \
            if files else []
        for d in dirs:
            self.start_scan(d, self.sub_chk.isChecked(), replace=False)
        if not quiet:
            self.listChanged.emit()
        self._update_pos()
        return out

    def refresh(self):
        for e in self.model.entries:
            e.refresh_stat()
        if self.model.root and not self.model.manual_order:
            self.start_scan(self.model.root, self.sub_chk.isChecked(), replace=False)
        self.model.layoutChanged.emit()
        self._update_pos()

    def sort_natural(self):
        if self.model.manual_order:
            self.model.manual_order = False
            self.model.resort()
        self.table.sortByColumn(0, Qt.AscendingOrder)
        self.proxy.invalidate()
        self._update_pos()

    def clear_list(self):
        if self.model.entries and QMessageBox.question(
                self, "Vaciar la lista", "¿Quitar todos los archivos de la lista? (No se borra nada del disco.)") \
                != QMessageBox.Yes:
            return
        self._cancel_scans()
        self._list_gen += 1
        self.thumbs.clear()
        self.model.clear()
        self.current_id = None
        self.listChanged.emit()

    # ------------------------------------------------------------------ listas guardadas
    def save_list_dialog(self):
        from ..dialogs.save import save_dialog
        dest = save_dialog(self, "Guardar lista", str(Path(self.settings.value(
            "last_dir", str(Path.home()))) / "lista.vplista.json"), "Lista de Visor Pericial (*.json)")
        if dest:
            try:
                self.model.save(dest, self.current_id, self.filters())
            except OSError as e:
                QMessageBox.warning(self, "Guardar lista", f"No se pudo guardar: {e}")

    def load_list_dialog(self):
        src, _ = QFileDialog.getOpenFileName(self, "Abrir lista", str(self.settings.value("last_dir",
                                                                                          str(Path.home()))),
                                             "Lista de Visor Pericial (*.json)")
        if src:
            self.load_list(src)

    def load_list(self, src: str) -> bool:
        try:
            sel, filt, warn = self.model.load(src)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Abrir lista", f"No se pudo leer la lista: {e}")
            return False
        self.thumbs.clear()
        self.set_filters(filt)
        if warn:
            self.scan_lbl.setText(f"⚠ {len(warn)} archivo(s) de la lista no están disponibles (¿unidad retirada?). "
                                  "Se conservan marcados.")
            self.scan_lbl.setToolTip(privacy.shown_lines(warn[:30]))
            self.scan_lbl.show()
        if sel:
            e = self.model.by_path(sel)
            if e is not None and not e.missing:
                self.set_current(e.id)
                self.openRequested.emit(e, False)
        self.listChanged.emit()
        return True

    def filters(self) -> dict:
        return {"texto": self.search.text(), "tipo": self.filter.currentData()}

    def set_filters(self, f: dict):
        if not isinstance(f, dict):
            return
        self.search.setText(str(f.get("texto") or ""))
        k = f.get("tipo")
        i = self.filter.findData(k) if k else 0
        self.filter.setCurrentIndex(max(0, i))

    # ------------------------------------------------------------------ selección y navegación
    def _search_changed(self, t: str):
        self.proxy.set_text(t)
        self._update_pos()

    def _filter_changed(self):
        self.proxy.pinned_id = None
        self.proxy.set_kind(self.filter.currentData())
        self._update_pos()

    def entry_at(self, proxy_index) -> MediaEntry | None:
        if not proxy_index.isValid():
            return None
        return self.model.entries[self.proxy.mapToSource(proxy_index).row()]

    def _clicked(self, ix):
        e = self.entry_at(ix)
        if e is not None:
            self._open_timer.stop()
            self.current_id = e.id
            self.openRequested.emit(e, False)

    def _double(self, ix):
        e = self.entry_at(ix)
        if e is not None:
            # «doubleClicked» y «activated» llegan los dos en un mismo doble clic (Windows, Linux): se abre
            # una sola vez (auditoría 0.11.1, F-11)
            import time
            now = time.monotonic()
            if getattr(self, "_last_double", (None, 0.0))[0] == e.id and now - self._last_double[1] < 0.4:
                return
            self._last_double = (e.id, now)
            self._open_timer.stop()
            self.current_id = e.id
            self.openRequested.emit(e, True)

    def _current_changed(self, cur, _prev):
        if getattr(self, "_programmatic", False):
            return
        e = self.entry_at(cur)
        if e is not None and e.id != self.current_id:
            self._kbd_target = e.id
            self._open_timer.start()

    def _open_current(self):
        e = self.model.by_id(getattr(self, "_kbd_target", None) or -1)
        if e is not None and e.id != self.current_id:
            self.current_id = e.id
            self.openRequested.emit(e, False)

    def _top_width(self) -> int:
        m = self.layout().contentsMargins()
        btns = self._compactable + [self.more_btn]
        return sum(b.sizeHint().width() for b in btns) + self._top.spacing() * (len(btns) - 1) + m.left() + m.right()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if not getattr(self, "_compactable", None):
            return
        if self._full_top_w is None:
            self._full_top_w = self._top_width()  # con texto
        style = Qt.ToolButtonIconOnly if self.width() < self._full_top_w else Qt.ToolButtonTextBesideIcon
        for b in self._compactable:
            if b.toolButtonStyle() != style:
                b.setToolButtonStyle(style)

    def privacy_changed(self):
        """Las ayudas de la lista se piden al vuelo: basta con avisar a las vistas (R08)."""
        n = self.model.rowCount()
        if n:
            self.model.dataChanged.emit(self.model.index(0, 0),
                                        self.model.index(n - 1, self.model.columnCount() - 1))
        if not privacy.ON:
            return
        self.scan_lbl.setToolTip("")  # podía llevar rutas de un recorrido anterior

    def set_current_path(self, path: str | None):
        e = self.model.by_path(path)
        self.set_current(e.id if e else None)

    def set_current(self, eid: int | None):
        """Selección única compartida: el archivo visible queda marcado en la lista."""
        self.current_id = eid
        self.select_id(eid, scroll=True)
        self._update_pos()

    def select_id(self, eid: int | None, scroll: bool = False):
        v = self.active_view()
        if eid is None:
            return
        r = self.model.row_of(eid)
        if r < 0:
            return
        pix = self.proxy.mapFromSource(self.model.index(r, 0))
        self._programmatic = True
        try:
            if pix.isValid():
                v.selectionModel().setCurrentIndex(pix, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
                if scroll:
                    v.scrollTo(pix)
            else:
                v.selectionModel().clearSelection()
        finally:
            self._programmatic = False

    def visible(self) -> list[MediaEntry]:
        return self.proxy.visible_entries()

    def _vis_row(self, e: MediaEntry | None) -> int:
        """Fila de la entrada en el orden filtrado, sin recorrer la lista (-1 si el filtro la oculta)."""
        if e is None:
            return -1
        r = self.model.row_of(e.id)
        if r < 0:
            return -1
        pi = self.proxy.mapFromSource(self.model.index(r, 0))
        return pi.row() if pi.isValid() else -1

    def _vis_entry(self, j: int) -> MediaEntry:
        return self.model.entries[self.proxy.mapToSource(self.proxy.index(j, 0)).row()]

    def neighbor(self, path: str | None, d: int) -> MediaEntry | None:
        """Siguiente/anterior en el orden filtrado. Salta los no disponibles (sin bucles)."""
        n = self.proxy.rowCount()
        if not n:
            return None
        start = self._vis_row(self.model.by_path(path))
        if start < 0:
            # el visible no está en el filtro: se parte del primero/último según el sentido
            start = -1 if d > 0 else n
        j = start
        for _ in range(n):
            j += d
            if not (0 <= j < n):
                return None
            e = self._vis_entry(j)
            if not e.missing:
                e.refresh_stat()
                if not e.missing:
                    return e
            self.model.touch(e)
        return None

    def edge(self, last: bool) -> MediaEntry | None:
        # recorre desde el extremo sin construir la lista entera de visibles (R-05)
        n = self.proxy.rowCount()
        for j in (range(n - 1, -1, -1) if last else range(n)):
            e = self._vis_entry(j)
            e.refresh_stat()
            if not e.missing:
                return e
        return None

    def contains(self, path: str | None) -> bool:
        return self.model.by_path(path) is not None

    def position_of(self, path: str | None) -> tuple[int, int] | None:
        """(posición, total) del archivo en el orden filtrado de la lista, como «3 de 11»; None si no está."""
        r = self._vis_row(self.model.by_path(path))
        return (r + 1, self.proxy.rowCount()) if r >= 0 else None

    def _update_pos(self):
        nv = self.proxy.rowCount()  # sin construir la lista de visibles
        n_all = len(self.model.entries)
        self.empty.setVisible(n_all == 0)
        self.stack.setVisible(n_all > 0)
        cur = self.model.by_id(self.current_id) if self.current_id else None
        r = self._vis_row(cur)
        if cur is not None and r >= 0:
            self.pos_lbl.setText(f"{r + 1} de {nv}" + (f" (de {n_all})" if nv != n_all else ""))
            self.show_btn.hide()
        elif cur is not None:
            self.pos_lbl.setText(f"Fuera del filtro · {nv} de {n_all}")
            self.show_btn.show()
        else:
            self.pos_lbl.setText(f"{nv} archivo(s)" + (f" de {n_all}" if nv != n_all else "")
                                 if n_all else "")
            self.show_btn.hide()

    def reveal_current(self):
        """Muestra el archivo abierto aunque el filtro lo oculte (sin cambiar lo que se ve)."""
        self.proxy.pinned_id = self.current_id
        self.proxy.invalidate()
        self.select_id(self.current_id, scroll=True)
        self._update_pos()

    # ------------------------------------------------------------------ menú contextual
    def selected_entries(self) -> list[MediaEntry]:
        v = self.active_view()
        rows = {self.proxy.mapToSource(ix).row() for ix in v.selectionModel().selectedIndexes()}
        return [self.model.entries[r] for r in sorted(rows)]

    def _context(self, view, pos):
        ix = view.indexAt(pos)
        e = self.entry_at(ix)
        sel = self.selected_entries() or ([e] if e else [])
        m = QMenu(self)
        if e is not None:
            m.addAction("Abrir", lambda: self.openRequested.emit(e, False))
            m.addAction("Fijar en una pestaña propia", lambda: self.openRequested.emit(e, True))
            m.addSeparator()
            fav = m.addAction("Favorito")
            fav.setCheckable(True)
            fav.setChecked(e.favorite)
            fav.toggled.connect(lambda on: [self.model.set_favorite(x, on) for x in sel] and self.listChanged.emit())
            sm = m.addMenu("Estado")
            for k, v in STATUSES.items():
                a = sm.addAction(v, lambda k=k: [self.model.set_status(x, k) for x in sel] and self.listChanged.emit())
                a.setCheckable(True)
                a.setChecked(e.status == k)
            m.addSeparator()
            m.addAction("Subir en la lista", lambda: self.model.move(e.id, -1) and self._after_move(e.id))
            m.addAction("Bajar en la lista", lambda: self.model.move(e.id, 1) and self._after_move(e.id))
            m.addAction("Mostrar en la carpeta", lambda: self._reveal_in_folder(e.path))
            m.addSeparator()
            m.addAction(f"Quitar de la lista ({len(sel)})  ·  Supr" if len(sel) > 1 else "Quitar de la lista  ·  Supr",
                        lambda: self.remove_entries(sel))
        else:
            m.addAction("Abrir carpeta…", self.choose_folder)
            m.addAction("Añadir archivos…", self.add_files_dialog)
        m.exec(view.viewport().mapToGlobal(pos))

    # ------------------------------------------------------------------ reordenar arrastrando
    def eventFilter(self, obj, ev):
        from PySide6.QtCore import QEvent
        views = {self.table.viewport(): self.table, self.icons.viewport(): self.icons}
        v = views.get(obj)
        if v is self.table and ev.type() == QEvent.Resize:
            self._fit_name()
        if v is not None and ev.type() in (QEvent.DragEnter, QEvent.DragMove) and (
                ev.mimeData().hasFormat(MediaListModel.MIME) or ev.mimeData().hasUrls()):
            ev.setDropAction(Qt.MoveAction if ev.mimeData().hasFormat(MediaListModel.MIME) else Qt.CopyAction)
            ev.accept()
            return ev.type() == QEvent.DragEnter
        if v is not None and ev.type() == QEvent.Drop:
            md = ev.mimeData()
            if md.hasFormat(MediaListModel.MIME):
                ids = [int(x) for x in bytes(md.data(MediaListModel.MIME)).decode().split(",") if x]
                self.move_ids_to(ids, self._drop_row(v, ev.position().toPoint()))
                ev.setDropAction(Qt.CopyAction)  # el movimiento ya está hecho: la vista no debe borrar nada
                ev.accept()
                return True
            if md.hasUrls():
                self.dropEvent(ev)
                return True
        return super().eventFilter(obj, ev)

    def _drop_row(self, view, pos) -> int:
        """Fila visible delante de la que se suelta (al final si se suelta en vacío)."""
        ix = view.indexAt(pos)
        n = self.proxy.rowCount()
        if not ix.isValid():
            return n
        r = view.visualRect(ix)
        after = (pos.x() > r.center().x()) if view is self.icons else (pos.y() > r.center().y())
        return ix.row() + (1 if after else 0)

    def move_ids_to(self, ids: list[int], row: int):
        """Mueve esas entradas delante de la fila visible `row`, en el orden en que se ven."""
        vis = [self.proxy.mapToSource(self.proxy.index(i, 0)).row() for i in range(self.proxy.rowCount())]
        vis_ids = [self.model.entries[r].id for r in vis]
        moving = [i for i in vis_ids if i in set(ids)]
        if not moving:
            return
        before = [e.id for e in self.model.entries]
        self._manual_before = self.model.manual_order
        anchor = next((i for i in vis_ids[row:] if i not in set(moving)), None)
        rest = [i for i in vis_ids if i not in set(moving)]
        pos = rest.index(anchor) if anchor is not None else len(rest)
        new_vis = rest[:pos] + moving + rest[pos:]
        # con un filtro o una búsqueda solo se reordenan los visibles, en los huecos que ya ocupaban: los
        # ocultos se quedan en su sitio (auditoría 0.11.1, F-03: antes pasaban todos al final)
        vis_set = set(vis_ids)
        it = iter(new_vis)
        order = [next(it) if i in vis_set else i for i in before]
        if self.model.set_order(order):
            self._after_move(moving[0])
            self._select_ids(moving)
            self.listChanged.emit()
            self._undo_note("Cambiar el orden de la lista", before)

    def _select_ids(self, ids):
        v = self.active_view()
        sm = v.selectionModel()
        sm.clearSelection()
        for eid in ids:
            r = self.model.row_of(eid)
            if r >= 0:
                ix = self.proxy.mapFromSource(self.model.index(r, 0))
                sm.select(ix, QItemSelectionModel.Select | QItemSelectionModel.Rows)

    def _undo_note(self, label: str, before_ids: list[int], removed: list | None = None):
        """Anota el cambio de la lista en el deshacer general de la ventana (Ctrl+Z)."""
        win = self.window()
        if not hasattr(win, "push_undo"):
            return
        after_ids = [e.id for e in self.model.entries]
        after_manual = self.model.manual_order
        before_manual = self._manual_before if self._manual_before is not None else after_manual
        self._manual_before = None

        def restore(ids, put_back, take_out, manual):
            if put_back:
                self.model.restore_entries(put_back)
            if take_out:
                self.model.remove_ids({e.id for e in take_out})
            self.model.set_order(ids)
            # se vuelve también al tipo de orden que había: deshacer en una lista en orden natural no la deja
            # en orden manual para siempre (F-03)
            self.model.manual_order = manual
            if not manual:
                self.model.resort()
                self.table.sortByColumn(0, Qt.AscendingOrder)
                self.proxy.invalidate()
                self.select_id(ids[0] if ids else None, scroll=True)
                self.listChanged.emit()
            else:
                self._after_move(ids[0] if ids else None)
            self._update_pos()
        win.push_undo(label, lambda: restore(before_ids, removed, None, before_manual),
                      lambda: restore(after_ids, None, removed, after_manual))

    def _after_move(self, eid):
        self.table.sortByColumn(-1, Qt.AscendingOrder)
        self.proxy.invalidate()
        self.select_id(eid, scroll=True)
        self.listChanged.emit()

    def remove_entries(self, entries: list[MediaEntry]):
        """Quita de la lista: nunca elimina nada del disco. Se avisa y se puede deshacer (Ctrl+Z)."""
        entries = [e for e in entries if e is not None]
        if not entries:
            return
        before = [e.id for e in self.model.entries]
        self._manual_before = self.model.manual_order
        for e in entries:
            self.thumbs.forget(e.id)
        self.model.remove_ids({e.id for e in entries})
        if self.current_id and self.model.by_id(self.current_id) is None:
            self.current_id = None
        self.listChanged.emit()
        self._update_pos()
        self._undo_note("Quitar de la lista", before, removed=list(entries))
        from ..ui.feedback import toast
        n = len(entries)
        toast(self, f"{n} archivo{'s' if n != 1 else ''} quitado{'s' if n != 1 else ''} de la lista",
              "No se ha borrado nada del disco. Ctrl+Z para deshacer.")

    def remove_selected(self):
        self.remove_entries(self.selected_entries())

    @staticmethod
    def _reveal_in_folder(path: str):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))

    # ------------------------------------------------------------------ arrastrar y soltar
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.add_paths(paths, manual=True)
            e.acceptProposedAction()

    def focus_search(self):
        self.search.setFocus()
        self.search.selectAll()
