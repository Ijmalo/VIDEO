"""Planificador de trabajos en segundo plano.

Ordena el trabajo por prioridad (lo que el usuario está mirando, lo que ha pedido expresamente, lo que
el programa adelanta por su cuenta) y limita cuántos trabajos secundarios corren a la vez según el
perfil de rendimiento. Cada trabajo lleva una etiqueta (el documento y su «generación»): al cambiar de
archivo se cancelan los trabajos oportunistas del anterior, se detienen sus procesos hijos y sus
resultados tardíos se descartan. Las exportaciones confirmadas no pasan por aquí: siguen ligadas a su
instantánea y solo se detienen si el usuario las cancela."""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Any, Callable

from PySide6.QtCore import QObject, QTimer

from .. import jobs

VIEW, EXPLICIT, BACKGROUND, OPPORTUNISTIC = 0, 1, 2, 3
PRIORITY_NAMES = {VIEW: "vista", EXPLICIT: "pedido", BACKGROUND: "fondo", OPPORTUNISTIC: "oportunista"}
_SEQ = itertools.count()


@dataclass(eq=False)
class Ticket:
    fn: Callable
    args: tuple
    kwargs: dict
    priority: int
    tag: Any
    name: str
    on_done: Callable | None = None
    on_fail: Callable | None = None
    on_progress: Callable | None = None
    seq: int = field(default_factory=lambda: next(_SEQ))
    job: jobs.Job | None = None
    cancelled: bool = False
    finished: bool = False
    timer: QTimer | None = None

    def cancel(self):
        self.cancelled = True
        if self.timer is not None:
            self.timer.stop()
        if self.job is not None:
            self.job.cancel()

    @property
    def running(self) -> bool:
        return self.job is not None and not self.finished


class Scheduler(QObject):
    """`limit()` devuelve cuántos trabajos de fondo/oportunistas pueden correr a la vez."""

    def __init__(self, limit: Callable[[], int] | None = None, parent=None):
        super().__init__(parent)
        self._limit = limit or (lambda: 2)
        self.queue: list[Ticket] = []
        self.waiting: list[Ticket] = []  # con espera (delay_ms) aún sin entrar en la cola
        self.running: list[Ticket] = []
        self.history: list[tuple] = []  # (nombre, resultado, etiqueta) de los últimos trabajos (diagnóstico)

    # ------------------------------------------------------------------ alta
    def submit(self, fn: Callable, *args, priority: int = BACKGROUND, tag: Any = None, name: str = "",
               on_done=None, on_fail=None, on_progress=None, delay_ms: int = 0, **kwargs) -> Ticket:
        t = Ticket(fn, args, kwargs, priority, tag, name or getattr(fn, "__name__", "trabajo"),
                   on_done, on_fail, on_progress)
        if delay_ms > 0:
            t.timer = QTimer(self)
            t.timer.setSingleShot(True)
            t.timer.timeout.connect(lambda: self._enqueue(t))
            self.waiting.append(t)
            t.timer.start(delay_ms)
        else:
            self._enqueue(t)
        return t

    def _enqueue(self, t: Ticket):
        if t in self.waiting:
            self.waiting.remove(t)
        if t.cancelled:
            return
        self.queue.append(t)
        self.queue.sort(key=lambda x: (x.priority, x.seq))
        self._pump()

    # ------------------------------------------------------------------ ejecución
    def _secondary_running(self) -> int:
        return sum(1 for t in self.running if t.priority >= BACKGROUND)

    def _pump(self):
        i = 0
        while i < len(self.queue):
            t = self.queue[i]
            if t.cancelled:
                self.queue.pop(i)
                continue
            if t.priority >= BACKGROUND and self._secondary_running() >= max(1, self._limit()):
                i += 1
                continue
            self.queue.pop(i)
            self._start(t)

    def _start(self, t: Ticket):
        def done(res, t=t):
            self._finish(t, "ok")
            if not t.cancelled and t.on_done:
                t.on_done(res)

        def fail(msg, t=t):
            self._finish(t, "cancelado" if t.cancelled else "error")
            if not t.cancelled and t.on_fail:
                t.on_fail(msg)

        t.job = jobs.start(t.fn, *t.args, on_done=done, on_fail=fail,
                           on_progress=(lambda v, t=t: (not t.cancelled and t.on_progress) and t.on_progress(v)),
                           **t.kwargs)
        self.running.append(t)

    def _finish(self, t: Ticket, how: str):
        t.finished = True
        if t in self.running:
            self.running.remove(t)
        self.history.append((t.name, how, t.tag))
        del self.history[:-50]
        self._pump()

    # ------------------------------------------------------------------ cancelación
    def cancel(self, pred: Callable[[Ticket], bool]) -> int:
        n = 0
        for t in list(self.waiting) + list(self.queue) + list(self.running):
            if not t.cancelled and pred(t):
                t.cancel()
                n += 1
        self.queue = [t for t in self.queue if not t.cancelled]
        self.waiting = [t for t in self.waiting if not t.cancelled]
        self._pump()
        return n

    def cancel_tag(self, tag) -> int:
        return self.cancel(lambda t: t.tag == tag)

    def cancel_other_tags(self, keep, max_priority: int = BACKGROUND) -> int:
        """Cancela los trabajos de otros documentos con prioridad >= max_priority (los secundarios)."""
        return self.cancel(lambda t: t.tag != keep and t.priority >= max_priority)

    def pending(self, tag=None) -> list[Ticket]:
        return [t for t in self.waiting + self.queue + self.running
                if not t.cancelled and (tag is None or t.tag == tag)]

    def wait_all(self, ms: int = 3000):
        for t in list(self.running):
            if t.job is not None:
                t.job.wait(ms)
