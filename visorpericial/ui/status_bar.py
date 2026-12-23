"""Barra de estado con la versión y el autor siempre a la vista, abajo a la izquierda (0.15.1).

Qt pinta los mensajes pasajeros («Copiado…», «Marcador…») en la esquina izquierda y mientras tanto esconde lo que
haya allí. Por eso el rótulo no se añade como un elemento más: tiene su hueco propio, reservado con el margen
izquierdo de la barra, y los mensajes se pintan a continuación."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QRect, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QLabel, QStatusBar, QStyle, QStyleOption, QWidget

LEFT = 8  # separación con el borde de la ventana
GAP = 14  # separación entre el rótulo y lo que venga detrás


class StatusBar(QStatusBar):
    def __init__(self, text: str, tooltip: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self._right: list[QWidget] = []
        self.pinned = QLabel(text, self)
        self.pinned.setObjectName("appVersion")
        self.pinned.setTextFormat(Qt.PlainText)
        self.pinned.setToolTip(tooltip)
        self._place()

    def addPermanentWidget(self, w: QWidget, stretch: int = 0):
        self._right.append(w)
        super().addPermanentWidget(w, stretch)

    def _place(self):
        w = self.pinned.sizeHint().width()
        self.pinned.setGeometry(LEFT, 0, w, self.height())
        if self.contentsMargins().left() != LEFT + w + GAP:
            self.setContentsMargins(LEFT + w + GAP, 0, 0, 0)

    def message_rect(self) -> QRect:
        """Hueco de los mensajes: entre el rótulo y los indicadores de la derecha."""
        left = self.contentsMargins().left()
        right = min([w.x() for w in self._right if w.isVisible()], default=self.width()) - GAP // 2
        return QRect(left, 0, max(0, right - left), self.height())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place()

    def event(self, e):
        done = super().event(e)
        # al cambiar el tema o el tamaño de letra, el rótulo cambia de ancho
        if e.type() in (QEvent.LayoutRequest, QEvent.StyleChange, QEvent.FontChange, QEvent.Show, QEvent.Polish):
            self._place()
        return done

    def paintEvent(self, e):
        msg = self.currentMessage()
        if not msg:
            super().paintEvent(e)
            return
        p = QPainter(self)
        opt = QStyleOption()
        opt.initFrom(self)
        self.style().drawPrimitive(QStyle.PE_PanelStatusBar, opt, p, self)
        r = self.message_rect()
        p.setPen(self.palette().windowText().color())
        p.drawText(r, Qt.AlignLeft | Qt.AlignVCenter | Qt.TextSingleLine,
                   self.fontMetrics().elidedText(msg, Qt.ElideRight, r.width()))
