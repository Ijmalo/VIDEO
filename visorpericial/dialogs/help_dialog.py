"""Ventana de ayuda con buscador (F1 o el botón «?» de la barra superior). El contenido está en
`visorpericial/help.py`."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QSplitter,
                               QTextBrowser, QVBoxLayout, QWidget)

from .. import APP_NAME, APP_VERSION, help as H
from ..glossary import GLOSSARY
from ..ui import theme


class HelpDialog(QDialog):
    def __init__(self, parent=None, query: str = ""):
        super().__init__(parent)
        self.setWindowTitle(f"Ayuda de {APP_NAME} {APP_VERSION}")
        self.resize(1040, 720)
        lay = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setObjectName("helpSearch")
        self.search.setPlaceholderText("Buscar en la ayuda (p. ej. recortar, exportar fotograma, no se ve, ctrl+k…)")
        self.search.setClearButtonEnabled(True)
        lay.addWidget(self.search)
        split = QSplitter(Qt.Horizontal)
        self.topics = QListWidget()
        self.topics.setObjectName("helpTopics")
        self.topics.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.topics.setTextElideMode(Qt.ElideRight)
        self.view = QTextBrowser()
        self.view.setObjectName("helpView")
        self.view.setOpenLinks(False)  # los enlaces van de un apartado a otro
        self.view.document().setDocumentMargin(16)
        self.view.anchorClicked.connect(self._link)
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
        split.setSizes([330, 710])
        lay.addWidget(split, 1)
        foot = QHBoxLayout()
        self.back_btn = QPushButton("Volver")
        self.back_btn.setIcon(theme.icon("chevron-left"))
        self.back_btn.setToolTip("Volver al apartado anterior (Alt+←)")
        self.back_btn.setAutoDefault(False)
        self.back_btn.setEnabled(False)
        self.back_btn.clicked.connect(self.go_back)
        QShortcut(QKeySequence("Alt+Left"), self, self.go_back)
        foot.addWidget(self.back_btn)
        note = QLabel("F1 abre esta ayuda · «?» muestra los atajos de teclado")
        note.setObjectName("muted")
        foot.addWidget(note)
        foot.addStretch(1)
        lay.addLayout(foot)
        self._bodies: dict[str, str] = {}
        self._trail: list[tuple[str, str]] = []  # (búsqueda, apartado) de los que se ha venido por un enlace
        self.search.textChanged.connect(self.render)
        self.topics.currentItemChanged.connect(lambda it, _old: self._show(it))
        self.search.setText(query)
        self.render(query)
        self.search.setFocus()

    # ------------------------------------------------------------------ lista
    def render(self, text: str = ""):
        """Sin búsqueda, todos los apartados por grupos; con ella, los que la contienen, el más parecido primero."""
        found = H.search(text, GLOSSARY) if text.strip() else None
        self.topics.blockSignals(True)
        self.topics.clear()
        if found is None:
            self._bodies = {}
            for group, items in H.contents(GLOSSARY):
                self._header(group)
                for t, body in items:
                    self._add(t, body)
        else:
            self._bodies = {}
            for t, body in found:
                self._add(t, body)
        self.topics.blockSignals(False)
        n = len(self._bodies)
        self.count.setText("Sin resultados" if not n else f"{n} apartado{'s' if n != 1 else ''}")
        if n:
            self._select(next(iter(self._bodies)))
        else:
            self.view.setHtml("<p>No se ha encontrado nada. Pruebe con otra palabra (p. ej. «recortar», «fotograma», "
                              "«caso») o borre la búsqueda para ver todos los apartados.</p>")

    def _header(self, text: str):
        it = QListWidgetItem(text.upper())
        it.setFlags(Qt.NoItemFlags)
        f = it.font()
        f.setPixelSize(theme.FONT_S - 1)
        f.setBold(True)
        it.setFont(f)
        it.setForeground(QColor(theme.colors()["muted"]))
        it.setTextAlignment(Qt.AlignLeft | Qt.AlignBottom)
        it.setSizeHint(QSize(0, theme.FONT_S * 2 + (6 if self.topics.count() else 0)))
        self.topics.addItem(it)

    def _add(self, title: str, body: str):
        self._bodies[title] = body
        it = QListWidgetItem(title)
        it.setData(Qt.UserRole, title)
        it.setToolTip(title)
        self.topics.addItem(it)

    def _select(self, title: str) -> bool:
        for i in range(self.topics.count()):
            it = self.topics.item(i)
            if it.data(Qt.UserRole) == title:
                if self.topics.currentItem() is it:
                    self._show(it)
                else:
                    self.topics.setCurrentItem(it)
                self.topics.scrollToItem(it)
                return True
        return False

    # ------------------------------------------------------------------ texto
    def current_topic(self) -> str:
        it = self.topics.currentItem()
        return (it.data(Qt.UserRole) or "") if it is not None else ""

    def _show(self, it):
        title = it.data(Qt.UserRole) if it is not None else None
        if not title:
            return
        c = theme.colors()
        body = H.highlight(self._bodies[title], self.search.text(), f"background-color:{c['range']};color:#000000")
        self.view.document().setDefaultStyleSheet(
            f"a {{ color:{c['accent']}; text-decoration:none; }} p, li {{ margin-bottom:7px; }} "
            "h3 { margin-top:14px; margin-bottom:4px; } "
            f"table {{ margin-top:6px; margin-bottom:6px; border-collapse:collapse; border-color:{c['muted']}; }}")
        self.view.setHtml(f"<h2>{title}</h2>{body}")

    # ------------------------------------------------------------------ enlaces
    def _link(self, url: QUrl):
        if url.scheme() == H.SCHEME:
            self.open_topic(url.path(QUrl.FullyDecoded))

    def open_topic(self, title: str):
        """Va a un apartado por su título. «Volver» regresa a donde se estaba, con su búsqueda."""
        here = (self.search.text(), self.current_topic())
        if self._go("", title):
            self._trail.append(here)
            self.back_btn.setEnabled(True)

    def go_back(self):
        if self._trail:
            self._go(*self._trail.pop())
            self.back_btn.setEnabled(bool(self._trail))

    def _go(self, query: str, title: str) -> bool:
        if self.search.text() != query:
            self.search.setText(query)  # rehace la lista
        return self._select(title)
