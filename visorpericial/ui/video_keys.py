"""Teclas del vídeo con el foco en una lista (0.14.1).

Las listas de Qt se quedan con las letras (saltan al elemento que empieza así) y con las flechas laterales. Tras
elegir un vídeo con un clic, «I» abría otro archivo y las flechas no pasaban de fotograma. Con este filtro la
lista conserva solo sus teclas; las demás llegan a la ventana."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt

LIST_KEYS = {Qt.Key_Up, Qt.Key_Down, Qt.Key_Return, Qt.Key_Enter, Qt.Key_F2, Qt.Key_Tab, Qt.Key_Backtab,
             Qt.Key_Delete, Qt.Key_Backspace}


class VideoKeysFilter(QObject):
    def eventFilter(self, _obj, e):
        if e.type() != QEvent.KeyPress or e.key() in LIST_KEYS:
            return False
        if e.key() == Qt.Key_A and e.modifiers() & Qt.ControlModifier:
            return False  # seleccionar todo
        e.ignore()  # sin atender: sigue hacia la ventana, que es quien mueve el vídeo
        return True


def install(view) -> VideoKeysFilter:
    f = VideoKeysFilter(view)
    view.installEventFilter(f)
    return f
