"""Registro de errores (0.16.3): lo que ha fallado, para leerlo, copiarlo o guardarlo y poder enviarlo."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QFontDatabase, QTextCursor
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton,
                               QVBoxLayout)

from ..services import errlog

EMPTY = "No hay ningún error anotado."


class ErrorLogDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Registro de errores")
        self.resize(760, 480)
        lay = QVBoxLayout(self)
        info = QLabel("Aquí se anota lo que falla en la aplicación, con la versión y el sistema. No lleva las rutas ni los "
                      "nombres de sus archivos y no sale de este equipo: si pide ayuda, cópielo o guárdelo y envíelo.")
        info.setWordWrap(True)
        lay.addWidget(info)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.text.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        lay.addWidget(self.text, 1)
        row = QHBoxLayout()
        self.copy_btn = QPushButton("Copiar todo")
        self.copy_btn.clicked.connect(lambda: QApplication.clipboard().setText(self.text.toPlainText()))
        self.save_btn = QPushButton("Guardar como…")
        self.save_btn.clicked.connect(self.save)
        self.folder_btn = QPushButton("Abrir la carpeta")
        self.folder_btn.clicked.connect(self.open_folder)
        self.clear_btn = QPushButton("Vaciar…")
        self.clear_btn.clicked.connect(self.clear)
        close = QPushButton("Cerrar")
        close.clicked.connect(self.reject)
        for b in (self.copy_btn, self.save_btn, self.folder_btn, self.clear_btn):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)
        self.reload()

    def reload(self):
        txt = errlog.read().strip()
        self.text.setPlainText(txt or EMPTY)
        self.text.moveCursor(QTextCursor.End)  # lo más reciente, a la vista
        self.text.moveCursor(QTextCursor.StartOfLine)
        for b in (self.copy_btn, self.save_btn, self.clear_btn):
            b.setEnabled(bool(txt))

    def save(self):
        from .save import ask_file
        dest = ask_file(self, Path.home() / f"errores_visor_pericial_{datetime.now():%Y%m%d}.txt",
                        "Guardar el registro de errores")
        if dest:
            try:
                dest.write_text(self.text.toPlainText(), encoding="utf-8")
            except OSError as e:
                QMessageBox.warning(self, "Registro de errores", f"No se ha podido guardar: {e}")

    def open_folder(self):
        errlog.folder().mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(errlog.folder())))

    def clear(self):
        if QMessageBox.question(self, "Registro de errores", "¿Borrar todo lo anotado? No se puede deshacer.") == \
                QMessageBox.Yes:
            errlog.clear()
            self.reload()
