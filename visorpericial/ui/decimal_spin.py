"""Casilla numérica con decimales que admite punto y coma (0.14.1).

Las casillas de Qt siguen el idioma del sistema y toman el otro separador por el de los miles: en un equipo en
español, escribir «25.5» daba 255 y la velocidad salía diez veces mayor. Aquí el punto y la coma son siempre
el separador decimal, y el número se muestra con punto, como el resto de cifras del programa."""
from __future__ import annotations

import re

from PySide6.QtCore import QLocale
from PySide6.QtGui import QValidator
from PySide6.QtWidgets import QDoubleSpinBox

_PLAIN = re.compile(r"[+-]?(\d+([.,]\d*)?|[.,]\d+)")
# miles y decimales a la vez, con separadores distintos: 1.250,75 o 1,250.75
_GROUPED = re.compile(r"[+-]?\d{1,3}(?P<g>[.,])\d{3}((?P=g)\d{3})*(?!(?P=g))[.,]\d*")
_PARTIAL = re.compile(r"[+-]?[\d.,]*")


def parse_decimal(text: str) -> float | None:
    """Número escrito con punto o coma decimal; None si no se entiende (nunca se adivina)."""
    t = text.strip().replace("\u00a0", "").replace(" ", "")
    if _PLAIN.fullmatch(t):
        return float(t.replace(",", "."))
    m = _GROUPED.fullmatch(t)
    if m:
        return float(t.replace(m.group("g"), "").replace(",", "."))
    return None


class DecimalSpinBox(QDoubleSpinBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        loc = QLocale.c()
        loc.setNumberOptions(QLocale.OmitGroupSeparator)
        self.setLocale(loc)

    def _core(self, text: str) -> str:
        pre, suf = self.prefix(), self.suffix()
        if pre and text.startswith(pre):
            text = text[len(pre):]
        if suf and text.endswith(suf):
            text = text[:-len(suf)]
        elif suf and text.endswith(suf.strip()):
            text = text[:-len(suf.strip())]
        return text.strip()

    def valueFromText(self, text: str) -> float:
        if self.specialValueText() and text == self.specialValueText():
            return self.minimum()
        v = parse_decimal(self._core(text))
        return self.value() if v is None else round(v, self.decimals())

    def validate(self, text: str, pos: int):
        if self.specialValueText() and text == self.specialValueText():
            return QValidator.Acceptable, text, pos
        core = self._core(text)
        if not _PARTIAL.fullmatch(core) or (core.startswith("-") and self.minimum() >= 0):
            return QValidator.Invalid, text, pos
        v = parse_decimal(core)
        if v is not None and (round(v, self.decimals()) > self.maximum() or v < min(0, self.minimum())):
            return QValidator.Invalid, text, pos  # se pasa del límite: la tecla no entra, en vez de recortar después
        if v is None or not self.minimum() <= round(v, self.decimals()) <= self.maximum():
            return QValidator.Intermediate, text, pos  # a medio escribir: al salir se queda el valor anterior
        return QValidator.Acceptable, text, pos

    def fixup(self, text: str) -> str:
        return text  # la de Qt quita las comas: «25,5» pasaría a 255
