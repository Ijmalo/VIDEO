"""Ventana de ayuda con buscador (F1 o el botón «?» de la barra superior). El contenido está en
`visorpericial/help.py`."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QSplitter, QTextBrowser,
                               QVBoxLayout, QWidget)

from .. import APP_NAME, APP_VERSION, help as H
from ..glossary import GLOSSARY


class HelpDialog(QDialog):
    def __init__(self, parent=None, query: str = ""):
        super().__init__(parent)
        self.setWindowTitle(f"Ayuda de {APP_NAME} {APP_VERSION}")
        self.resize(980, 680)
        lay = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setObjectName("helpSearch")
        self.search.setPlaceholderText("Buscar en la ayuda (p. ej. recortar, exportar fotograma, modo editar, "
                                       "huella…)")
        self.search.setClearButtonEnabled(True)
        lay.addWidget(self.search)
        split = QSplitter(Qt.Horizontal)
        self.topics = QListWidget()
        self.topics.setObjectName("helpTopics")
        self.view = QTextBrowser()
        self.view.setObjectName("helpView")
        self.view.setOpenExternalLinks(False)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(self.topics, 1)
        self.count = QLabel()
        self.count.setObjectName("muted")
        ll.addWidget(self.count)
        split.addWidget(left)
        split.addWidget(self.view)
        split.setStretchFactor(1, 3)
        split.setSizes([300, 680])
        lay.addWidget(split, 1)
        foot = QHBoxLayout()
        note = QLabel("F1 abre esta ayuda · «?» muestra los atajos de teclado")
        note.setObjectName("muted")
        foot.addWidget(note)
        lay.addLayout(foot)
        self._items: list[tuple[str, str]] = []
        self.search.textChanged.connect(self.render)
        self.topics.currentRowChanged.connect(self._show)
        self.search.setText(query)
        self.render(query)
        self.search.setFocus()

    def render(self, text: str = ""):
        self._items = H.search(text, GLOSSARY)
        self.topics.blockSignals(True)
        self.topics.clear()
        for t, _b in self._items:
            self.topics.addItem(t)
        self.topics.blockSignals(False)
        n = len(self._items)
        self.count.setText("Sin resultados" if not n else f"{n} apartado{'s' if n != 1 else ''}")
        if n:
            self.topics.setCurrentRow(0)
            self._show(0)
        else:
            self.view.setHtml("<p>No se ha encontrado nada. Pruebe con otra palabra (p. ej. «recortar», "
                              "«fotograma», «caso»).</p>")

    def _show(self, row: int):
        if 0 <= row < len(self._items):
            t, body = self._items[row]
            self.view.setHtml(f"<h2>{t}</h2>{body}")
