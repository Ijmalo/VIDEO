"""Ctrl+Z / Ctrl+Mayús+Z que siempre llegan a la ventana que está delante (0.13.0).

En el Mac la barra de menús es de toda la aplicación: con el editor de marcas delante, Cmd+Z lo pedían a la
vez el «Deshacer» del menú de la ventana principal y el del editor, y Qt no ejecutaba ninguno (atajo
ambiguo). Además, con el foco en un campo de texto sin nada que deshacer, la tecla se perdía.

Este filtro, instalado en la aplicación, se queda la combinación cuando la ventana indicada está delante:
- si el foco está en un campo de texto con algo que deshacer (o rehacer), lo deja al campo;
- si no, llama a la función de deshacer (o rehacer) de esa ventana."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QApplication

_TEXT = ("QLineEdit", "QTextEdit", "QPlainTextEdit", "QAbstractSpinBox")


def _kind(e) -> str | None:
    if not hasattr(e, "matches"):
        return None
    if e.matches(QKeySequence.Undo):
        return "undo"
    if e.matches(QKeySequence.Redo):
        return "redo"
    return None


def text_can(fw, kind: str) -> bool:
    """¿El campo de texto con el foco tiene algo que deshacer/rehacer él mismo?"""
    if fw is None or not any(fw.inherits(c) for c in _TEXT):
        return False
    if fw.inherits("QAbstractSpinBox"):
        from PySide6.QtWidgets import QLineEdit
        fw = fw.findChild(QLineEdit)
        if fw is None:
            return False
    if fw.inherits("QLineEdit"):
        return fw.isUndoAvailable() if kind == "undo" else fw.isRedoAvailable()
    doc = fw.document()
    return doc.isUndoAvailable() if kind == "undo" else doc.isRedoAvailable()


class UndoKeyFilter(QObject):
    def __init__(self, window, undo, redo):
        super().__init__(window)
        self.window, self.fns = window, {"undo": undo, "redo": redo}

    def eventFilter(self, obj, e):
        t = e.type()
        if t not in (QEvent.ShortcutOverride, QEvent.KeyPress):
            return False
        kind = _kind(e)
        if kind is None:
            return False
        w = self.window
        try:
            if QApplication.activeWindow() is not w or QApplication.activePopupWidget() is not None:
                return False
            modal = QApplication.activeModalWidget()
            if modal is not None and modal is not w:
                return False
        except RuntimeError:  # ventana ya destruida
            return False
        fw = QApplication.focusWidget()
        if text_can(fw, kind):
            return False  # el campo deshace su propio texto
        if fw is not None and obj is not fw:
            return False  # el mismo evento llega primero al widget con el foco: una sola vez
        if t == QEvent.ShortcutOverride:
            e.accept()  # ningún atajo (ni el del menú de la otra ventana) se la queda
            return False
        self.fns[kind]()
        return True


class _Router(QObject):
    """UN solo filtro en la aplicación para todas las teclas especiales de todas las ventanas: los demás
    eventos (pintar, ratón, temporizadores…) salen al momento. (Con un filtro por ventana, cada evento de la
    aplicación pasaba por todos ellos.)"""

    def __init__(self):
        super().__init__()
        self.filters: list = []

    def eventFilter(self, obj, e):
        if e.type() not in (QEvent.ShortcutOverride, QEvent.KeyPress):
            return False
        for f in list(self.filters):
            try:
                if f.eventFilter(obj, e):
                    return True
            except RuntimeError:  # su ventana ya no existe
                self.remove(f)
        return False

    def remove(self, f):
        if f in self.filters:
            self.filters.remove(f)


_router: _Router | None = None


def add_key_filter(f: QObject) -> QObject:
    """Registra un filtro de teclas (con su ventana como madre) en el filtro único de la aplicación. Se
    quita solo cuando se destruye."""
    global _router
    app = QApplication.instance()
    if _router is None or getattr(_router, "_app", None) is not app:
        _router = _Router()
        _router._app = app
        app.installEventFilter(_router)
    _router.filters.append(f)
    f.destroyed.connect(lambda *_a, r=_router, ff=f: r.remove(ff))
    return f


def remove_key_filter(f: QObject | None):
    if _router is not None and f is not None:
        _router.remove(f)


def install(window, undo, redo) -> UndoKeyFilter:
    return add_key_filter(UndoKeyFilter(window, undo, redo))
