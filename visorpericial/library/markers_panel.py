"""Panel «Marcadores» (F5): todos los marcadores temporales del caso, editables en la propia tabla;
pulsar uno abre su archivo en ese instante y «Volver» regresa al punto de antes."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QGridLayout, QHeaderView, QLabel,
                               QPushButton, QStyledItemDelegate, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..media import human_time
from ..ui import video_keys
from .markers import CATEGORIES, MarkerStore

COLS = ["", "Archivo", "Tiempo", "Fotograma", "Nombre", "Categoría", "Comentario", "Estado"]
EDITABLE = {4: "name", 6: "comment"}


class _CatDelegate(QStyledItemDelegate):
    def createEditor(self, parent, option, index):
        cb = QComboBox(parent)
        for k, (label, _c) in CATEGORIES.items():
            cb.addItem(label, k)
        return cb

    def setEditorData(self, editor, index):
        editor.setCurrentIndex(max(0, editor.findData(index.data(Qt.UserRole + 1))))

    def setModelData(self, editor, model, index):
        model.setData(index, editor.currentText(), Qt.DisplayRole)
        model.setData(index, editor.currentData(), Qt.UserRole + 1)


class MarkersPanel(QWidget):
    openRequested = Signal(object)     # TemporalMarker
    addRequested = Signal()
    backRequested = Signal()
    chronologyRequested = Signal()
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.store: MarkerStore | None = None
        self.current_path: str | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        top = QGridLayout()  # dos filas: en una sola se cortaban en el panel estrecho (0.15.0)
        self.add_btn = QPushButton("Añadir (N)")
        self.add_btn.setToolTip("Añadir un marcador en el instante actual del vídeo (N)")
        self.add_btn.clicked.connect(self.addRequested)
        top.addWidget(self.add_btn, 0, 0)
        self.back_btn = QPushButton("Volver")
        self.back_btn.setToolTip("Volver al archivo y al instante en que estaba antes de ir a un marcador")
        self.back_btn.clicked.connect(self.backRequested)
        self.back_btn.setEnabled(False)
        top.addWidget(self.back_btn, 0, 1)
        self.del_btn = QPushButton("Borrar")
        self.del_btn.clicked.connect(self._delete)
        top.addWidget(self.del_btn, 1, 0)
        self.chrono_btn = QPushButton("Cronología…")
        self.chrono_btn.setToolTip("Cronología del archivo actual: tiempos relativos a un instante cero")
        self.chrono_btn.clicked.connect(self.chronologyRequested)
        top.addWidget(self.chrono_btn, 1, 1)
        lay.addLayout(top)
        self.only_cur = QCheckBox("Solo los del archivo actual")
        self.only_cur.toggled.connect(lambda _b: self.refresh())
        lay.addWidget(self.only_cur)
        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.table.setItemDelegateForColumn(5, _CatDelegate(self.table))
        video_keys.install(self.table)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.ResizeToContents)
        h.setSectionResizeMode(6, QHeaderView.Stretch)
        self.table.itemChanged.connect(self._edited)
        self.table.cellClicked.connect(self._clicked)
        lay.addWidget(self.table, 1)
        self.info = QLabel()
        self.info.setObjectName("muted")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        self._loading = False

    def set_store(self, store: MarkerStore):
        self.store = store
        self.refresh()

    def set_current_path(self, path: str | None):
        self.current_path = path
        if self.only_cur.isChecked():
            self.refresh()

    def refresh(self):
        self._loading = True
        try:
            self.table.setRowCount(0)
            if self.store is None:
                return
            items = self.store.for_path(self.current_path) if self.only_cur.isChecked() else \
                sorted(self.store.items, key=lambda m: (Path(m.path).name.lower(), m.t))
            for m in items:
                r = self.table.rowCount()
                self.table.insertRow(r)
                sw = QTableWidgetItem("●")
                sw.setForeground(QColor(m.colour))
                sw.setData(Qt.UserRole, m.id)
                vals = [sw, QTableWidgetItem(Path(m.path).name), QTableWidgetItem(human_time(m.t)),
                        QTableWidgetItem("" if m.ordinal is None else str(m.ordinal)), QTableWidgetItem(m.name),
                        QTableWidgetItem(CATEGORIES.get(m.category, ("?",))[0]), QTableWidgetItem(m.comment),
                        QTableWidgetItem(m.status())]
                vals[5].setData(Qt.UserRole + 1, m.category)
                for c, it in enumerate(vals):
                    if c not in EDITABLE and c != 5:
                        it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                    if c == 1:
                        from .. import privacy
                        it.setToolTip(privacy.shown(m.path))
                    self.table.setItem(r, c, it)
                    it.setData(Qt.UserRole, m.id)
            if self.store.problem:
                self.info.setText("⚠ " + self.store.problem)
            else:
                n_prov = sum(1 for m in self.store.items if m.provisional)
                self.info.setText(f"{len(self.store.items)} marcador(es) en el caso"
                                  + (f" · {n_prov} provisional(es) hasta verificar índice y huella" if n_prov else "")
                                  + ". Cada archivo tiene su propio reloj: no se comparan horas entre cámaras.")
        finally:
            self._loading = False

    def _mid(self, row: int) -> str | None:
        it = self.table.item(row, 0)
        return it.data(Qt.UserRole) if it else None

    def _clicked(self, row, col):
        if self.store is None or col in EDITABLE or col == 5:
            return
        m = self.store.get(self._mid(row))
        if m is not None:
            self.openRequested.emit(m)

    def _edited(self, it: QTableWidgetItem):
        if self._loading or self.store is None:
            return
        mid = it.data(Qt.UserRole)
        c = it.column()
        if c in EDITABLE:
            self.store.update(mid, **{EDITABLE[c]: it.text()})
        elif c == 5:
            cat = it.data(Qt.UserRole + 1)
            if cat in CATEGORIES:
                self.store.update(mid, category=cat)
                # después de cerrar el editor de la celda: rehacer la tabla dentro de su propia señal es
                # inseguro (F-14)
                from PySide6.QtCore import QTimer
                QTimer.singleShot(0, self.refresh)
        self.changed.emit()

    def selected_id(self) -> str | None:
        r = self.table.currentRow()
        return self._mid(r) if r >= 0 else None

    def _delete(self):
        mid = self.selected_id()
        if mid and self.store is not None:
            self.store.remove(mid)
            self.refresh()
            self.changed.emit()
