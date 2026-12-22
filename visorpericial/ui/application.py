"""QApplication propia: recibe los archivos que el sistema pide abrir (0.13.4).

En el Mac, «Abrir con» y el doble clic en el Finder no pasan la ruta como argumento: envían un evento
QFileOpenEvent a la aplicación. Se atiende aquí (en `event`, que solo recibe los eventos de la propia
aplicación) y no con un filtro, que se ejecutaría en Python con cada evento de toda la interfaz."""
from __future__ import annotations

from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication


class VisorApplication(QApplication):
    def __init__(self, argv):
        super().__init__(argv)
        self._open_fn = None
        self._pending: list[str] = []  # archivos pedidos antes de que exista la ventana

    def set_open_handler(self, fn) -> None:
        """`fn(rutas)` abre los archivos; se le entregan también los que llegaron antes."""
        self._open_fn = fn
        pending, self._pending = self._pending, []
        if pending:
            fn(pending)

    def event(self, e) -> bool:
        if e.type() == QEvent.FileOpen:
            path = e.file()
            if path:
                if self._open_fn is not None:
                    self._open_fn([path])
                else:
                    self._pending.append(path)
                return True
        return super().event(e)
