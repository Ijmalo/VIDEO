"""Tareas en segundo plano para que la interfaz no se bloquee."""
from __future__ import annotations

import traceback
from typing import Any, Callable

from PySide6.QtCore import QThread, Signal

_RUNNING: set["Job"] = set()


class Job(QThread):
    progress = Signal(float)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn: Callable[..., Any], *args, **kwargs):
        super().__init__()
        self._fn = fn
        self._args = args
        self._kwargs = kwargs
        self._cancel = False
        _RUNNING.add(self)
        self.finished.connect(lambda: _RUNNING.discard(self))

    def cancel(self):
        self._cancel = True

    def is_cancelled(self) -> bool:
        return self._cancel

    def run(self):
        try:
            res = self._fn(*self._args, progress=self.progress.emit, cancelled=self.is_cancelled, **self._kwargs)
            self.done.emit(res)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self.failed.emit(str(e))


def start(fn, *args, on_done=None, on_fail=None, on_progress=None, **kwargs) -> Job:
    job = Job(fn, *args, **kwargs)
    if on_done:
        job.done.connect(on_done)
    if on_fail:
        job.failed.connect(on_fail)
    if on_progress:
        job.progress.connect(on_progress)
    job.start()
    return job


def cancel_all():
    for j in list(_RUNNING):
        j.cancel()
    for j in list(_RUNNING):
        j.wait(3000)
