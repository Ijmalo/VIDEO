"""Avisos de la sesión con su texto completo (0.15.0). Se abre con la campana de la barra de estado."""
from __future__ import annotations

import html

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QTextBrowser, QVBoxLayout

from ..ui import theme
from ..ui.feedback import history


class NoticesDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Avisos de esta sesión")
        self.resize(640, 440)
        self.items = history()[::-1]
        lay = QVBoxLayout(self)
        self.text = QTextBrowser()
        self.text.setOpenLinks(False)
        self.text.anchorClicked.connect(self._open)
        c = theme.colors()
        out = []
        for n, h in enumerate(self.items):
            body = html.escape(h["texto"]).replace("\n", "<br>")
            out.append(f"<p style='margin-bottom:10px'><span style='color:{c.get(h['nivel'], c['ok'])}'>●</span> "
                       f"<span style='color:{c['muted']}'>{h['hora']}</span> <b>{html.escape(h['titulo'])}</b>"
                       + (f"<br>{body}" if body else "")
                       + (f"<br><a href='#{n}'>Mostrar en carpeta</a>" if h.get("carpeta") else "") + "</p>")
        self.text.setHtml("".join(out) or "<p>Todavía no hay avisos.</p>")
        lay.addWidget(self.text)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.button(QDialogButtonBox.Close).setText("Cerrar")
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _open(self, url: QUrl):
        n = url.fragment()
        if n.isdigit() and int(n) < len(self.items):
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.items[int(n)]["carpeta"]))
