"""Ayuda: buscador, glosario, atajos y Acerca de. Parte de la ventana principal (ver mainwindow.py)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHeaderView, QMessageBox, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout)

from .. import APP_AUTHOR, APP_NAME, APP_VERSION, tools
from ..glossary import GLOSSARY, frame_types_html
from ..paths import config_dir
from ..ui import theme
from .common import SHORTCUTS


class HelpMixin:
    # ================================================================== ayuda
    def show_help(self, query: str = ""):
        """Ayuda de la aplicación con buscador (0.13.0). Una sola ventana: si ya está abierta, se trae delante."""
        from ..dialogs.help_dialog import HelpDialog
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
        from .. import build_commit as _build_commit
        QMessageBox.about(self, APP_NAME, (
            f"<b>{APP_NAME} {APP_VERSION}</b><br>Reproductor, analizador y conversor de vídeo para peritos.<br>"
            f"Autor: {APP_AUTHOR}<br>"
            f"Commit: <code>{_build_commit()}</code><br><br>"
            f"Motor de vídeo: libmpv · FFmpeg {tools.ffmpeg_version()}<br>"
            f"exiftool: {tools.exiftool_version() or 'no incluido'}<br>"
            f"Iconos: Lucide (ISC)<br>Configuración: {config_dir()}"))
