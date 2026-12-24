"""Tareas en segundo plano con progreso en la barra de estado y avisos discretos (toasts)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QTimer, QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QProgressBar, QToolButton, QWidget

from .. import jobs
from . import theme


MAX_VISIBLE = 3  # avisos a la vista a la vez; los anteriores siguen en «Avisos» de la barra de estado
_HISTORY: list[dict] = []  # todos los avisos de la sesión (hora, nivel, título, texto, carpeta)


class Toast(QFrame):
    """Aviso discreto en la esquina inferior derecha del visor, sin tapar la imagen: una sola línea si todo ha ido
    bien, y hasta cuatro si hay un problema, porque lo que hay que saber no puede quedar cortado (0.15.0). El texto
    completo está en la descripción emergente y en el historial «Avisos» de la barra de estado (todos los
    cambios quedan avisados ahí aunque el aviso ya se haya cerrado)."""

    def __init__(self, parent: QWidget, title: str, text: str = "", level: str = "ok", folder: str | None = None,
                 timeout_ms: int = 7000):
        super().__init__(parent)
        self.setObjectName("toast")
        c = theme.colors()
        import html
        from datetime import datetime
        title, text = str(title or ""), str(text or "")
        _HISTORY.append({"hora": datetime.now().strftime("%H:%M:%S"), "nivel": level, "titulo": title,
                         "texto": text, "carpeta": folder})
        del _HISTORY[:-300]
        win = parent.window() if parent is not None else None
        if win is not None and hasattr(win, "avisos_changed"):
            try:
                win.avisos_changed()
            except Exception:  # noqa: BLE001 - un aviso nunca debe romper la operación que lo da
                pass
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 3, 4, 3)
        lay.setSpacing(8)
        dot = QLabel()
        dot.setFixedSize(8, 8)
        dot.setStyleSheet(f"background:{c.get(level, c['ok'])};border-radius:4px")
        lay.addWidget(dot, 0, Qt.AlignVCenter)
        first = text.splitlines()[0] if text else ""
        self.label = QLabel()
        self.label.setTextFormat(Qt.PlainText)  # nombres de archivo con < o & se ven tal cual
        full = title + (" · " + first if first else "")
        avail = min(420, max(240, (parent.width() if parent is not None else 800) // 3))
        f = self.label.font()
        f.setPixelSize(theme.FONT_M)  # se mide con la letra con la que se verá (antes del estilo aún tiene otra)
        self.label.setFont(f)
        fm = self.label.fontMetrics()
        if level in ("warn", "alert") and fm.horizontalAdvance(full) > avail:
            room = Qt.TextWordWrap
            while fm.boundingRect(0, 0, avail, 9999, room, full).height() > fm.lineSpacing() * 4 + 2:
                full = full[:-8].rstrip() + "…" if not full.endswith("…") else full[:-9].rstrip() + "…"
            self.label.setWordWrap(True)
            self.label.setText(full)
            self.label.setFixedSize(avail, fm.boundingRect(0, 0, avail, 9999, room, full).height() + 2)
        else:
            self.label.setText(fm.elidedText(full, Qt.ElideRight, avail))
        tip = "<b>" + html.escape(title) + "</b>" + ("<br>" + html.escape(text).replace("\n", "<br>") if text else "")
        self.setToolTip(tip)
        self.label.setToolTip(tip)
        lay.addWidget(self.label, 1)
        if folder:
            b = QToolButton()
            b.setObjectName("small")
            b.setIcon(theme.icon("folder-open", size=14))
            b.setToolTip("Mostrar en carpeta")
            b.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(folder)))
            lay.addWidget(b, 0, Qt.AlignVCenter)
        x = QToolButton()
        x.setObjectName("small")
        x.setIcon(theme.icon("x", size=12))
        x.setToolTip("Cerrar aviso")
        x.clicked.connect(self.close_toast)
        lay.addWidget(x, 0, Qt.AlignVCenter)
        self.adjustSize()
        self.setFixedSize(self.sizeHint().width(), max(26, self.sizeHint().height()))
        st = _stack(parent)
        st.append(self)
        while len(st) > MAX_VISIBLE:  # los más antiguos se retiran (siguen en el historial)
            st[0].close_toast()
        _relayout(parent)
        self.show()
        self.raise_()
        self._fade(0.0, 1.0)
        # siempre se retiran solos; los errores duran más (y siguen en el historial)
        if not timeout_ms:
            timeout_ms = 20000
        if level in ("warn", "alert"):
            timeout_ms = max(timeout_ms, 9000)
        QTimer.singleShot(min(timeout_ms, 6000) if level == "ok" else timeout_ms, self.close_toast)

    def close_toast(self):
        try:
            p = self.parentWidget()
        except RuntimeError:  # ya cerrado
            return
        if p is not None:
            st = _stack(p)
            if self in st:
                st.remove(self)
        if p is not None:
            try:
                _relayout(p)
            except RuntimeError:
                pass
        if getattr(self, "_closing", False):
            return
        self._closing = True
        anim = self._fade(1.0, 0.0)
        if anim is None:
            self.hide()
            self.deleteLater()
        else:
            anim.finished.connect(self.hide)
            anim.finished.connect(self.deleteLater)

    def _fade(self, a: float, b: float):
        """Entrada y salida suaves (120 ms de transparencia)."""
        from PySide6.QtCore import QPropertyAnimation
        from PySide6.QtWidgets import QGraphicsOpacityEffect
        try:
            eff = self.graphicsEffect()
            if eff is None:
                eff = QGraphicsOpacityEffect(self)
                self.setGraphicsEffect(eff)
            anim = QPropertyAnimation(eff, b"opacity", self)
            anim.setDuration(120)
            anim.setStartValue(a)
            anim.setEndValue(b)
            anim.start()
            self._anim = anim
            return anim
        except RuntimeError:
            return None


class ToastAnchorWatcher(QObject):
    """Recoloca los avisos cuando cambia de tamaño la zona del visor."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win

    def eventFilter(self, obj, ev):
        from PySide6.QtCore import QEvent
        if ev.type() == QEvent.Resize:
            try:
                _relayout(self.win)
            except RuntimeError:
                pass
        return False


def history() -> list[dict]:
    return list(_HISTORY)


def _stack(parent) -> list:
    if not hasattr(parent, "_toasts"):
        parent._toasts = []
    return parent._toasts


def _relayout(parent):
    if hasattr(parent, "toast_anchor"):
        right, bottom = parent.toast_anchor()
    else:
        right, bottom = parent.width(), parent.height() - 36
    y = bottom - 4
    for t in reversed(_stack(parent)):
        y -= t.height() + 4
        t.move(right - t.width() - 10, y)


def toast(parent, title, text="", level="ok", folder=None, timeout_ms=7000):
    win = parent.window() if parent else None
    return Toast(win, title, text, level, folder, timeout_ms)


def _elapsed(s: float) -> str:
    m = int(s // 60)
    return f"{m} min" if m < 60 else f"{m // 60} h {m % 60} min"


class TaskBar(QWidget):
    """Indicador de tareas en la barra de estado (nombre, progreso y cancelar)."""

    STALL = 120.0  # segundos sin que FFmpeg avance para avisar

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.label = QLabel()
        self.bar = QProgressBar()
        self.bar.setFixedWidth(140)
        self.bar.setRange(0, 1000)
        self.cancel = QToolButton()
        self.cancel.setObjectName("small")
        self.cancel.setIcon(theme.icon("x", size=14))
        self.cancel.setToolTip("Cancelar")
        self.cancel.clicked.connect(self._cancel)
        for w in (self.label, self.bar, self.cancel):
            lay.addWidget(w)
        self.tasks: list[tuple[str, jobs.Job, list]] = []
        self.history: list[dict] = []  # tareas terminadas en esta sesión (centro de tareas)
        self._told: set[jobs.Job] = set()  # paradas de las que ya se ha avisado
        self.watch = QTimer(self)
        self.watch.setInterval(5000)
        self.watch.timeout.connect(self._check)
        self.hide()

    def start(self, title: str, fn, *args, on_done=None, on_fail=None, **kwargs) -> jobs.Job:
        prog = [0.0]
        entry = None

        def progress(v):
            prog[0] = v
            self._refresh()

        def finished(*_):
            if entry in self.tasks:
                self.tasks.remove(entry)
            self._told.discard(job)
            self._refresh()

        def note(estado, detalle=""):
            from datetime import datetime
            self.history.append({"hora": datetime.now().strftime("%H:%M:%S"), "titulo": title, "estado": estado,
                                 "detalle": str(detalle or "")})
            del self.history[:-200]

        def done(res):
            note("Terminada", "\n".join(map(str, getattr(res, "outputs", None) or [])) if res is not None else "")
            finished()
            if on_done:
                on_done(res)

        def fail(msg):
            note("Cancelada" if "cancelad" in str(msg).lower() else "Error", msg)
            finished()
            if on_fail:
                on_fail(msg)
            else:
                toast(self, title, msg, level="alert", timeout_ms=0)

        job = jobs.start(fn, *args, on_done=done, on_fail=fail, on_progress=progress, **kwargs)
        job.title = title
        from ..services import errlog
        errlog.doing(title)  # con su nombre a la vista: los trabajos internos no le dirían nada a quien lo lea
        entry = (title, job, prog)
        self.tasks.append(entry)
        self._refresh()
        return job

    def _cancel(self):
        """Con una sola tarea, la cancela; con varias, pregunta cuál (antes cancelaba siempre la última)."""
        if len(self.tasks) == 1:
            self.tasks[0][1].cancel()
            return
        if not self.tasks:
            return
        from PySide6.QtWidgets import QMenu
        m = QMenu(self)
        for title, job, prog in list(self.tasks):
            m.addAction(f"Cancelar «{title}» ({int(prog[0] * 100)} %)", job.cancel)
        m.addSeparator()
        m.addAction("Cancelar todas", lambda: [j.cancel() for _t, j, _p in list(self.tasks)])
        m.exec(self.cancel.mapToGlobal(self.cancel.rect().bottomLeft()))

    def stall_text(self, job) -> str:
        """«sin avanzar desde hace 3 min» si FFmpeg se ha quedado parado en esa tarea; vacío si avanza."""
        s = job.stalled()
        return f"sin avanzar desde hace {_elapsed(s)}" if s >= self.STALL else ""

    def _check(self):
        """Avisa, una vez por parada, de la tarea que ha dejado de avanzar. No la detiene: hay pasos lentos que no dan
        señales (el final de un archivo muy grande, una paleta de GIF…) y solo el usuario sabe si le compensa esperar."""
        for title, job, _prog in list(self.tasks):
            text = self.stall_text(job)
            if not text:
                self._told.discard(job)
            elif job not in self._told:
                self._told.add(job)
                from ..services import errlog
                errlog.note("Una tarea ha dejado de avanzar", text=title)
                toast(self, f"«{title}» no avanza",
                      "Lleva más de dos minutos sin avanzar. Puede que esté en un paso lento: si quiere, espere. Si sigue "
                      "igual, cancélela con la × de la barra de abajo y repítala con otro formato. El original no se toca y "
                      "no queda nada a medias.", level="warn", timeout_ms=20000)
        self._refresh()

    def _refresh(self):
        if not self.tasks:
            self.watch.stop()
            self.hide()
            return
        if not self.watch.isActive():
            self.watch.start()
        title, job, prog = self.tasks[-1]
        extra = f" (+{len(self.tasks) - 1})" if len(self.tasks) > 1 else ""
        stall = self.stall_text(job)
        self.label.setText(f"{title}{extra}" + (f" · {stall}" if stall else ""))
        self.bar.setValue(int(prog[0] * 1000))
        self.show()


def folder_of(paths: list[str]) -> str | None:
    return str(Path(paths[0]).parent) if paths else None
