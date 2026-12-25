"""Piezas con las que se monta la ventana principal: botones, barras que se adaptan al ancho y etiquetas."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QApplication, QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QToolButton, QWidget

from ..ui import theme
from ..ui.feedback import toast
from ..ui.menu_button import MenuButton


def _tb(text: str = "", icon: str | None = None, tip: str = "", slot=None, name: str | None = None,
        checkable: bool = False, kind=QToolButton) -> QToolButton:
    b = kind()
    if text:
        b.setText(" " + text)
        b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
    else:
        b.setToolButtonStyle(Qt.ToolButtonIconOnly)
    if icon:
        b.setProperty("iconName", icon)
        b.setIcon(theme.icon(icon, "#ffffff" if name in ("play", "primary") else None))
        b.setIconSize(theme.icon_size())
    if tip:
        b.setToolTip(tip)
        b.setAccessibleName((text or tip.split(" (")[0]).strip())
    if name:
        b.setObjectName(name)
    elif not text:
        b.setObjectName("icon")
    if checkable:
        b.setCheckable(True)
    if slot:
        b.clicked.connect(slot)
    # con el tabulador sí (accesible, con foco visible); con el ratón no, para que después del clic las flechas
    # sigan moviendo el vídeo (auditoría 0.10.1, V07: con NoFocus no se llegaba a ningún botón con Tab)
    b.setFocusPolicy(Qt.TabFocus)
    return b


def _menu_tb(text: str, icon: str, tip: str) -> MenuButton:
    return _tb(text, icon, tip, kind=MenuButton)


class _Transport(QWidget):
    """Barra inferior del vídeo. Nunca obliga a la ventana a ser más ancha que la pantalla (auditoría 0.10.1,
    U01): según el ancho disponible va en una fila, en dos (información arriba; botones y controles abajo) o en
    tres. Las lecturas opcionales (posición del puntero, Δ, tipo de fotograma) se ocultan antes que los
    botones, y la lanzadera (Jog/Shuttle) va siempre en su propia fila plegable."""

    def __init__(self):
        super().__init__()
        self.info_w, self.tr_w, self.rt_w = QWidget(), QWidget(), QWidget()
        self.jog_w: QWidget | None = None
        self.optional: list[tuple[QWidget, object]] = []  # (widget, «¿permitido ahora?»), por prioridad
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(12, 8, 12, 8)
        self.grid.setHorizontalSpacing(8)
        self.grid.setVerticalSpacing(6)
        self._rows = None
        # Preferred (no Ignored): el mínimo de la barra (tres filas, sin lecturas opcionales) cuenta para el
        # mínimo de la ventana, y el ajuste a la pantalla oculta un panel antes que cortar botones (revisión
        # 0.11.0, R07: con los dos paneles al 150 % la barra quedaba en 240 px y se cortaban los controles)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)

    def _w(self, w: QWidget) -> int:
        return w.minimumSizeHint().width()

    def _core(self, w: QWidget) -> int:
        """Ancho mínimo de una parte sin sus lecturas opcionales visibles."""
        n = self._w(w)
        lay = w.layout()
        for o, _ok in self.optional:
            if o.isVisibleTo(self) and o.parentWidget() is w:
                n -= o.width() + (lay.spacing() if lay else 0)
        return n

    def _need(self, rows: int, core: bool = False) -> int:
        f = self._core if core else self._w
        m = self.grid.contentsMargins()
        sp = self.grid.horizontalSpacing()
        i, t, r = f(self.info_w), f(self.tr_w), f(self.rt_w)
        n = {1: i + t + r + 2 * sp, 2: max(i, t + r + sp), 3: max(i, t, r)}[rows]
        return n + m.left() + m.right()

    def minimumSizeHint(self):  # noqa: N802 (API de Qt)
        s = super().minimumSizeHint()
        return QSize(self._need(3, core=True), s.height())

    def set_jog(self, jog: QWidget):
        self.jog_w = jog
        self._rows = None
        self.arrange()

    def arrange(self, rows: int = 1):
        if rows != self._rows:
            self._rows = rows
            for w in (self.info_w, self.tr_w, self.rt_w) + ((self.jog_w,) if self.jog_w else ()):
                self.grid.removeWidget(w)
            for c in range(5):
                self.grid.setColumnStretch(c, 0)
            if rows == 1:
                self.grid.addWidget(self.info_w, 0, 0)
                self.grid.setColumnStretch(1, 1)
                self.grid.addWidget(self.tr_w, 0, 2)
                self.grid.setColumnStretch(3, 1)
                self.grid.addWidget(self.rt_w, 0, 4)
                last = 1
            elif rows == 2:
                self.grid.addWidget(self.info_w, 0, 0, 1, 3, Qt.AlignLeft)
                self.grid.addWidget(self.tr_w, 1, 0, Qt.AlignLeft)
                self.grid.setColumnStretch(1, 1)
                self.grid.addWidget(self.rt_w, 1, 2, Qt.AlignRight)
                last = 2
            else:
                self.grid.addWidget(self.info_w, 0, 0, Qt.AlignLeft)
                self.grid.addWidget(self.tr_w, 1, 0, Qt.AlignLeft)
                self.grid.addWidget(self.rt_w, 2, 0, Qt.AlignLeft)
                self.grid.setColumnStretch(0, 1)
                last = 3
            if self.jog_w is not None:
                # la lanzadera ocupa solo las columnas en uso: con 5 columnas en 2 o 3 filas, Qt sumaba el
                # espaciado de columnas vacías y la fila de botones quedaba más estrecha que su mínimo y los
                # botones se montaban (0.11.1, con la letra en píxeles)
                self.grid.addWidget(self.jog_w, last, 0, 1, {1: 5, 2: 3, 3: 1}[rows], Qt.AlignCenter)
            self.updateGeometry()

    def _plan(self, width: int) -> tuple[int, list[bool]]:
        """Filas y lecturas opcionales visibles para un ancho, calculado SIN tocar los widgets (cambiar la
        visibilidad para medir provocaba un bucle de recolocaciones con escalas de pantalla altas)."""
        m = self.grid.contentsMargins()
        sp = self.grid.horizontalSpacing()
        core = {id(p): self._core(p) for p in (self.info_w, self.tr_w, self.rt_w)}
        extra = {id(p): 0 for p in (self.info_w, self.tr_w, self.rt_w)}

        def need(rows):
            i, t, r = (core[id(p)] + extra[id(p)] for p in (self.info_w, self.tr_w, self.rt_w))
            return {1: i + t + r + 2 * sp, 2: max(i, t + r + sp), 3: max(i, t, r)}[rows] + m.left() + m.right()
        rows = 1 if width >= need(1) else 2 if width >= need(2) else 3
        vis = []
        for o, ok in self.optional:
            parent = o.parentWidget()
            add = o.width() + ((parent.layout().spacing() if parent and parent.layout() else 0))
            if ok() and parent is not None and id(parent) in extra:
                extra[id(parent)] += add
                if need(rows) <= width:
                    vis.append(True)
                    continue
                extra[id(parent)] -= add
            vis.append(False)
        return rows, vis

    def relayout(self, width: int | None = None):
        width = self.width() if width is None else width
        rows, vis = self._plan(width)
        for (o, _ok), v in zip(self.optional, vis):
            if o.isVisibleTo(self) != v:
                o.setVisible(v)
        self.arrange(rows)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.relayout(e.size().width())


class WrapLabel(QLabel):
    """Etiqueta para textos sin espacios (nombres de archivo, rutas, huellas): se parten en varias líneas en
    lugar de salirse del panel y quedar cortados. QLabel solo parte por los espacios, así que se intercalan
    puntos de corte invisibles para mostrarlo; `raw()` devuelve siempre el texto original, que es lo que se
    copia con el botón «Copiar» (al seleccionar a mano se copiarían también los puntos de corte)."""
    ZWSP = "\u200b"

    def __init__(self, text: str = "", group: int = 0, parent=None):
        super().__init__(parent)
        self._group = group  # >0: huella en bloques de `group` caracteres separados por espacios
        self._raw = ""
        self.setWordWrap(True)
        self.setTextFormat(Qt.PlainText)
        self.setMinimumWidth(1)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setText(text)

    def setText(self, text: str):  # noqa: N802 (API de Qt)
        self._raw = text or ""
        t = self._raw
        if self._group and t and all(c in "0123456789abcdefABCDEF" for c in t):
            t = " ".join(t[i:i + self._group] for i in range(0, len(t), self._group))
        elif t:
            out, run = [], 0
            for ch in t:
                out.append(ch)
                run = 0 if ch.isspace() else run + 1
                if ch in "/\\_-.@ ·" or run >= 12:
                    out.append(self.ZWSP)
                    run = 0
            t = "".join(out)
        super().setText(t)

    def raw(self) -> str:
        return self._raw

    def text(self) -> str:  # noqa: D401 (como QLabel.text, sin los puntos de corte ni los bloques)
        return self._raw


def _copy_btn(tip: str, getter) -> QToolButton:
    b = _tb(icon="copy", tip=tip, name="small")
    b.setIconSize(QSize(14, 14))
    b.clicked.connect(lambda: (QApplication.clipboard().setText(getter() or ""), toast(
        b.window(), "Copiado", (getter() or "")[:80])))
    return b


def _section_row(text: str, *widgets) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.addWidget(_section(text))
    row.addStretch(1)
    for w in widgets:
        row.addWidget(w)
    return row


class _PhotoBar(QWidget):
    """Barra inferior de las fotos. Las lecturas opcionales (tamaño, posición del puntero) se muestran solo
    si caben: en una ventana estrecha se ocultan en lugar de obligar a la ventana a ser más ancha."""

    def __init__(self):
        super().__init__()
        self.optional: list[tuple[QWidget, object]] = []  # (lectura, función «¿permitida ahora?»)

    def relayout(self):
        lay = self.layout()
        if lay is None:
            return
        used = lay.minimumSize().width()
        for w, _ok in self.optional:
            if w.isVisibleTo(self):
                used -= w.width() + lay.spacing()
        for w, ok in self.optional:
            v = bool(ok()) and used + w.width() + lay.spacing() <= self.width()
            if v:
                used += w.width() + lay.spacing()
            if w.isVisibleTo(self) != v:  # solo lo que cambia (evita bucles de recolocación)
                w.setVisible(v)

    def minimumSizeHint(self):  # noqa: N802 (API de Qt)
        """El mínimo NO cuenta las lecturas opcionales: si no caben se ocultan (antes las contaba y la barra
        impedía estrechar la ventana: auditoría 0.10.1, U01)."""
        s = super().minimumSizeHint()
        lay = self.layout()
        w = s.width()
        for o, _ok in self.optional:
            if o.isVisibleTo(self):
                w -= o.width() + (lay.spacing() if lay else 0)
        return QSize(max(0, w), s.height())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.relayout()


def _section(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("section")
    return lab
