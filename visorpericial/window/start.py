"""Pantalla de inicio y archivos recientes. Parte de la ventana principal (ver mainwindow.py)."""
from __future__ import annotations

import os
import threading
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QScrollArea, QSizePolicy, QToolButton,
                               QVBoxLayout, QWidget)

from .. import APP_NAME, media
from ..ui import theme
from .common import MAX_RECENT
from .widgets import _section


class StartMixin:
    # ================================================================== pantalla de inicio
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

    # ================================================================== recientes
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
