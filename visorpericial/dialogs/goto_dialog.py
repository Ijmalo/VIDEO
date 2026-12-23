"""«Ir a un tiempo…» (0.15.0): se escribe el tiempo y se ve a qué fotograma corresponde antes de ir."""
from __future__ import annotations

import re

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QLineEdit, QVBoxLayout

from .. import media
from ..media import human_time

_CLOCK = re.compile(r"(?:(?:(\d+):)?(\d+):)?(\d+(?:\.\d*)?|\.\d+)")
_UNITS = re.compile(r"(?:(\d+)\s*h(?:oras?)?)?\s*(?:(\d+)\s*m(?:in(?:utos?)?)?)?\s*"
                    r"(?:(\d+(?:\.\d+)?)\s*(?:s(?:eg(?:undos?)?)?)?)?")


def parse_time(text: str) -> float | None:
    """Segundos de «12:35», «1:02:03,5», «00:12:35.250», «75», «12m35s» o «1 h 5 min». None si no se entiende.
    Los minutos y segundos tras los dos puntos no pueden pasar de 59 (12:75 suele ser un error al teclear)."""
    s = str(text or "").strip().lower().replace(",", ".")
    if not s:
        return None
    m = _CLOCK.fullmatch(s)
    if m:
        h, mi, sec = int(m[1] or 0), int(m[2] or 0), float(m[3])
        if (m[2] and sec >= 60) or (m[1] and mi >= 60):
            return None
        return h * 3600 + mi * 60 + sec
    m = _UNITS.fullmatch(s)
    if m and any(m.groups()):
        return int(m[1] or 0) * 3600 + int(m[2] or 0) * 60 + float(m[3] or 0)
    return None


class GotoTimeDialog(QDialog):
    """`value`: el tiempo elegido en segundos, o None si se cancela."""

    def __init__(self, state, now: float, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Ir a un tiempo")
        self.value: float | None = None
        self.index = state.index
        # hasta que se lea el índice, la duración que declara el archivo
        self.end = self.index.times[-1] if len(self.index) else \
            media.fnum((state.info or {}).get("format", {}).get("duration"))
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Tiempo desde el inicio del vídeo:"))
        self.edit = QLineEdit(human_time(now))
        self.edit.selectAll()
        self.edit.setAccessibleName("Tiempo desde el inicio del vídeo")
        self.edit.textChanged.connect(self._changed)
        lay.addWidget(self.edit)
        note = QLabel("Por ejemplo 12:35 · 1:02:03,5 · 75 (segundos) · 12m35s")
        note.setObjectName("muted")
        lay.addWidget(note)
        self.out = QLabel()
        self.out.setWordWrap(True)
        self.out.setMinimumWidth(320)
        lay.addWidget(self.out)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.ok = bb.button(QDialogButtonBox.Ok)
        self.ok.setText("Ir")
        bb.button(QDialogButtonBox.Cancel).setText("Cancelar")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._changed()

    def _changed(self, *_):
        t = parse_time(self.edit.text())
        if t is not None and self.end and t > self.end + 0.5:
            self.out.setText(f"El vídeo termina en {human_time(self.end)}.")
            t = None
        elif t is None:
            self.out.setText("Escriba un tiempo como los del ejemplo." if self.edit.text().strip() else "")
        elif len(self.index):
            i = self.index.frame_at(t)
            self.out.setText(f"Irá al fotograma {i} ({human_time(self.index.times[i])}).")
        else:
            self.out.setText(f"Irá a {human_time(t)}.")
        self.value = t
        self.ok.setEnabled(t is not None)

    def accept(self):
        if self.value is not None:
            super().accept()

    def reject(self):
        self.value = None
        super().reject()
