"""Aviso al abrir una grabación de videovigilancia que FFmpeg no lee directamente (0.14.0)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QLabel, QVBoxLayout)

from ..ui.decimal_spin import DecimalSpinBox

CODECS = {"h264": "H.264", "hevc": "H.265", "m4v": "MPEG-4"}


class DvrDialog(QDialog):
    """Explica qué es el archivo y, si se puede, ofrece crear la copia legible. El original no se toca."""

    def __init__(self, path: str, found, parent=None):
        super().__init__(parent)
        self.found = found
        self.setWindowTitle("Grabación de videovigilancia" if found.readable or found.brand else
                            "Vídeo incompleto" if found.details.get("incompleto") else "Archivo no reconocido")
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)
        name = Path(path).name
        self.fps = None
        if not found.readable:
            what = (f"«{name}» es una grabación de {found.brand}." if found.brand
                    else f"«{name}» es un vídeo MP4 o MOV incompleto: le falta el índice que se escribe al terminar de "
                         "grabar, y sin él no se puede abrir." if found.details.get("incompleto")
                    else f"«{name}» no tiene un formato que el programa reconozca.")
            text = f"{what}\n\n{found.advice}"
        elif found.kind == "xm":
            text = (f"«{name}» es una grabación de un grabador {found.brand}, con vídeo {CODECS[found.codec]} dentro de un "
                    f"envoltorio propio.\n\nEmpieza el {found.start:%d/%m/%Y a las %H:%M:%S} según el reloj del grabador.\n\n"
                    "Se puede crear una copia MKV que se ve en cualquier programa. El vídeo y el sonido se copian sin "
                    "recodificar y el original no se modifica.")
        else:
            text = (f"«{name}» tiene un envoltorio que el programa no conoce, pero dentro se ha encontrado vídeo "
                    f"{CODECS[found.codec]}.\n\nSe puede crear una copia MKV sin recodificar. El original no se modifica. "
                    "Compruebe la copia con el reproductor del fabricante: puede haber zonas dañadas o faltar imágenes, y "
                    "el archivo no da la frecuencia de forma legible.")
        self.label = QLabel(text)
        self.label.setWordWrap(True)
        lay.addWidget(self.label)
        if found.kind == "flujo":
            form = QFormLayout()
            self.fps = DecimalSpinBox()
            self.fps.setRange(0.5, 240)
            self.fps.setDecimals(3)
            self.fps.setValue(found.fps or 25.0)
            self.fps.setToolTip("De este valor dependen todos los tiempos y las velocidades que se midan en la copia.")
            form.addRow("Fotogramas por segundo (supuesto):", self.fps)
            lay.addLayout(form)
        bb = QDialogButtonBox()
        if found.readable:
            bb.addButton("Crear copia legible", QDialogButtonBox.AcceptRole)
            bb.addButton("Ahora no", QDialogButtonBox.RejectRole)
        else:
            bb.addButton("Cerrar", QDialogButtonBox.RejectRole)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def showEvent(self, e):
        # Qt calcula mal el alto de un texto largo con saltos de línea y lo cortaba
        self.label.ensurePolished()
        self.label.setMinimumWidth(460)
        self.label.setMinimumHeight(self.label.heightForWidth(460))
        self.adjustSize()
        super().showEvent(e)
