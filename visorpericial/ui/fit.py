"""Ninguna ventana secundaria mayor que la pantalla (auditoría 0.10.1, U03).

Muchos diálogos piden al abrirse un tamaño cómodo en un monitor grande (1100×760, 1200×760…). En un portátil
de 1366×768, y más al 125-150 %, la esquina inferior (donde están Aceptar y Cancelar) quedaba fuera. Un único
filtro de eventos, instalado en la aplicación, ajusta CADA diálogo al mostrarse: tamaño inicial limitado al
área útil de la pantalla de su ventana madre y posición dentro de ella."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QAbstractButton, QApplication, QBoxLayout, QCheckBox, QDialog, QDialogButtonBox,
                               QFrame, QLabel, QScrollArea, QVBoxLayout, QWidget)

_installed = None


def fit_window(w: QWidget) -> None:
    """Ajusta tamaño y posición de una ventana al área útil de su pantalla (la de su madre, si tiene)."""
    try:
        if not w.isVisible() or w.isMaximized() or w.isFullScreen():
            return
    except RuntimeError:  # ya destruida
        return
    parent = w.parentWidget()
    scr = (parent.window().screen() if parent is not None else None) or w.screen() \
        or QGuiApplication.primaryScreen()
    if scr is None:
        return
    av = scr.availableGeometry()
    fg = w.frameGeometry()
    fw, fh = max(0, fg.width() - w.width()), max(0, fg.height() - w.height())
    aw, ah = av.width() - fw, av.height() - fh
    nw, nh = min(w.width(), aw), min(w.height(), ah)
    if (nw, nh) != (w.width(), w.height()):
        w.resize(max(nw, 1), max(nh, 1))
    fg = w.frameGeometry()
    x = min(max(fg.x(), av.x()), av.x() + max(0, av.width() - fg.width()))
    y = min(max(fg.y(), av.y()), av.y() + max(0, av.height() - fg.height()))
    if (x, y) != (fg.x(), fg.y()):
        w.move(x, y)


def _is_footer(item) -> bool:
    """¿Es la fila de botones del pie (Aceptar/Cancelar, a veces con una casilla al lado)?"""
    w = item.widget()
    if w is not None:
        return isinstance(w, QDialogButtonBox)
    lay = item.layout()
    if lay is None:
        return False
    has_button, ok = False, True
    for i in range(lay.count()):
        sub = lay.itemAt(i)
        sw = sub.widget()
        if sw is None:
            if sub.layout() is not None:
                ok = False
            continue
        if isinstance(sw, (QDialogButtonBox, QAbstractButton)) and not isinstance(sw, QCheckBox):
            has_button = True
        elif not isinstance(sw, (QCheckBox, QLabel)):
            ok = False
    return has_button and ok


def make_scrollable(dlg: QWidget) -> bool:
    """Pone el cuerpo de un diálogo en una zona con desplazamiento y deja fija la fila de botones del pie. Solo
    para diálogos cuyo mínimo no cabe en la pantalla: así Aceptar y Cancelar siempre están a la vista."""
    lay = dlg.layout()
    if not isinstance(lay, QBoxLayout) or getattr(dlg, "_vp_scrollable", False):
        return False
    dlg._vp_scrollable = True
    items = []
    while lay.count():
        st = lay.stretch(0)
        items.append((lay.takeAt(0), st))
    footer = []
    while items and _is_footer(items[-1][0]):
        footer.insert(0, items.pop())
    body = QWidget()
    bl = QVBoxLayout(body)
    bl.setContentsMargins(0, 0, 0, 0)
    bl.setSpacing(lay.spacing())
    for it, st in items:
        if it.widget() is not None:
            bl.addWidget(it.widget(), st)
        elif it.layout() is not None:
            bl.addLayout(it.layout(), st)
        else:
            bl.addItem(it)
    sa = QScrollArea()
    sa.setObjectName("dialogBody")
    sa.setFrameShape(QFrame.NoFrame)
    sa.setWidgetResizable(True)
    sa.setWidget(body)
    lay.addWidget(sa, 1)
    for it, st in footer:
        if it.widget() is not None:
            lay.addWidget(it.widget(), st)
        elif it.layout() is not None:
            lay.addLayout(it.layout(), st)
    return True


def _avail_for(w: QWidget):
    parent = w.parentWidget()
    scr = (parent.window().screen() if parent is not None else None) or w.screen() \
        or QGuiApplication.primaryScreen()
    return scr.availableGeometry() if scr is not None else None


# margen para la barra de título del sistema, que aún no se conoce antes de mostrar la ventana
TITLE_ALLOWANCE = 32


def ensure_fits(dlg: QWidget) -> None:
    av = _avail_for(dlg)
    if av is None:
        return
    ms = dlg.minimumSizeHint().expandedTo(dlg.minimumSize())
    if ms.width() > av.width() or ms.height() > av.height() - TITLE_ALLOWANCE:
        if make_scrollable(dlg):
            dlg.setMinimumSize(0, 0)
            lay = dlg.layout()
            if lay is not None:
                lay.invalidate()


class _DialogFitter(QObject):
    def eventFilter(self, obj, ev):  # noqa: N802 (API de Qt)
        if ev.type() == QEvent.Show and isinstance(obj, QDialog) and obj.isWindow():
            ensure_fits(obj)
            fit_window(obj)
            QTimer.singleShot(0, lambda o=obj: fit_window(o))  # y otra vez con el marco ya conocido
        return False


def install(app: QApplication | None = None) -> None:
    global _installed
    app = app or QApplication.instance()
    if app is None or _installed is not None:
        return
    _installed = _DialogFitter(app)
    app.installEventFilter(_installed)
