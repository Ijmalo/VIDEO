"""Qué se pone en el informe del caso: portada, apartados e imágenes con su pie (0.16.0)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QImageReader, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QGridLayout, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton, QTabWidget,
                               QVBoxLayout, QWidget)

from ..services import case_report as cr

HINTS = {"titulo": "Informe del caso", "referencia": "p. ej. Diligencias previas 123/2026", "perito": "Nombre y número profesional",
         "solicitante": "Juzgado, compañía, particular…"}


class CaseReportDialog(QDialog):
    def __init__(self, data: cr.Data, parent=None):
        super().__init__(parent)
        self.data = data
        self.setWindowTitle("Informe del caso")
        self.resize(820, 600)
        old = cr.load_form(data.root)
        lay = QVBoxLayout(self)
        intro = QLabel("Reúne en un solo PDF lo que hay guardado en el caso. No cambia ningún archivo.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        tabs = self.tabs = QTabWidget()
        lay.addWidget(tabs, 1)

        first = QWidget()
        form = QFormLayout(first)
        self.fields = {}
        for key, text in cr.FIELDS:
            e = self.fields[key] = QLineEdit(str(old.get(key) or ""))
            e.setPlaceholderText(HINTS[key])
            form.addRow(text + ":", e)
        self.text = QPlainTextEdit(str(old.get("texto") or ""))
        self.text.setPlaceholderText("Objeto del informe, método seguido, observaciones… (opcional)")
        self.text.setMinimumHeight(90)
        form.addRow("Texto:", self.text)
        box = QWidget()
        grid = QGridLayout(box)
        grid.setContentsMargins(0, 0, 0, 0)
        off = set(old.get("sin") or [])
        count = {"archivos": len(data.originals), "imagenes": len(data.pictures), "mediciones": len(data.measures),
                 "cronologia": len(data.markers), "operaciones": len(data.entries), "derivados": len(data.derived)}
        self.checks = {}
        for i, (key, text) in enumerate(cr.SECTIONS):
            n = count.get(key)
            c = self.checks[key] = QCheckBox(text + ("" if n is None else f" ({n})"))
            c.setEnabled(n != 0)
            c.setChecked(n != 0 and key not in off)
            grid.addWidget(c, i // 2, i % 2)
        form.addRow("Apartados:", box)
        self.verify = QCheckBox("Comprobar ahora que ningún archivo ha cambiado (vuelve a calcular las huellas; tarda más si "
                                "los vídeos son grandes)")
        self.verify.setChecked(old.get("comprobar", True) is not False)
        form.addRow("Huellas:", self.verify)
        tabs.addTab(first, "Contenido")

        second = QWidget()
        h = QHBoxLayout(second)
        left = QVBoxLayout()
        note = QLabel("Marque las imágenes que van en el informe. Arrástrelas para cambiar el orden.")
        note.setWordWrap(True)
        left.addWidget(note)
        self.list = QListWidget()
        self.list.setDragDropMode(QAbstractItemView.InternalMove)
        left.addWidget(self.list, 1)
        row = QHBoxLayout()
        for text, on in (("Marcar todas", True), ("Desmarcar todas", False)):
            b = QPushButton(text)
            b.setAutoDefault(False)
            b.clicked.connect(lambda _=False, on=on: self._mark(on))
            row.addWidget(b)
        row.addStretch(1)
        left.addLayout(row)
        h.addLayout(left, 1)
        right = QVBoxLayout()
        self.preview = QLabel("Elija una imagen")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setFixedWidth(340)
        self.preview.setMinimumHeight(220)
        right.addWidget(self.preview, 1)
        self.caption = QLineEdit()
        self.caption.setPlaceholderText("Pie de foto (si se deja vacío, se pone de dónde sale)")
        self.caption.setEnabled(False)
        self.caption.textEdited.connect(self._captioned)
        right.addWidget(self.caption)
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setFixedWidth(340)
        right.addWidget(self.info)
        h.addLayout(right)
        tabs.addTab(second, "Imágenes")
        remembered = old.get("imagenes") if isinstance(old.get("imagenes"), dict) else {}
        pics = list(data.pictures)
        order = {k: n for n, k in enumerate(remembered)}
        pics.sort(key=lambda p: order.get(self._key(p), len(order)))  # las nuevas, detrás de las ya ordenadas
        for p in pics:
            saved = remembered.get(self._key(p))
            if isinstance(saved, dict):
                p.chosen, p.caption = bool(saved.get("si")), str(saved.get("pie") or "")
            it = QListWidgetItem(Path(p.path).name)
            it.setData(Qt.UserRole, data.pictures.index(p))
            here = Path(p.path).is_file()
            it.setFlags((it.flags() | Qt.ItemIsUserCheckable) & ~Qt.ItemIsDropEnabled if here else Qt.ItemIsSelectable)
            it.setCheckState(Qt.Checked if p.chosen and here else Qt.Unchecked)
            it.setToolTip(p.describe() + ("" if here else "\nEl archivo ya no está en su sitio"))
            self.list.addItem(it)
        self.list.currentItemChanged.connect(lambda it, _old: self._show(it))
        self.list.itemChanged.connect(lambda _it: self._count())
        bb = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.ok = bb.addButton("Crear el PDF…", QDialogButtonBox.AcceptRole)
        self.ok.setDefault(True)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._count()

    @staticmethod
    def _key(p: cr.Picture) -> str:
        return f"{Path(p.path).name}:{p.sha256 or ''}"  # dos fotogramas iguales tienen la misma huella

    def _pic(self, it) -> cr.Picture:
        return self.data.pictures[it.data(Qt.UserRole)]

    def _count(self):
        n = sum(self.list.item(i).checkState() == Qt.Checked for i in range(self.list.count()))
        self.tabs.setTabText(1, f"Imágenes ({n} de {self.list.count()})")

    def _mark(self, on: bool):
        for i in range(self.list.count()):
            if self.list.item(i).flags() & Qt.ItemIsUserCheckable:
                self.list.item(i).setCheckState(Qt.Checked if on else Qt.Unchecked)

    def _show(self, it):
        self.caption.setEnabled(it is not None)
        if it is None:
            return
        p = self._pic(it)
        self.caption.setText(p.caption)
        self.info.setText(f"{p.describe()}\n{p.when}")
        rd = QImageReader(p.path)
        size = rd.size()
        if size.isValid():
            rd.setScaledSize(size.scaled(QSize(340, 300), Qt.KeepAspectRatio))
        img = rd.read()
        if img.isNull():
            self.preview.setPixmap(QPixmap())
            self.preview.setText("Sin vista previa")
        else:
            self.preview.setPixmap(QPixmap.fromImage(img))

    def _captioned(self, text: str):
        it = self.list.currentItem()
        if it is not None:
            self._pic(it).caption = text.strip()

    # ---------------------------------------------------------------- resultado
    def pictures(self) -> list[cr.Picture]:
        items = [self.list.item(i) for i in range(self.list.count())]
        return [self._pic(it) for it in items if it.checkState() == Qt.Checked]

    def sections(self) -> set[str]:
        return {k for k, c in self.checks.items() if c.isChecked()}

    def form(self) -> dict:
        items = [self.list.item(i) for i in range(self.list.count())]
        d = {k: e.text().strip() for k, e in self.fields.items()}
        return dict(d, texto=self.text.toPlainText().strip(), comprobar=self.verify.isChecked(),
                    sin=[k for k, c in self.checks.items() if c.isEnabled() and not c.isChecked()],
                    imagenes={self._key(self._pic(it)): {"si": it.checkState() == Qt.Checked, "pie": self._pic(it).caption}
                              for it in items})
