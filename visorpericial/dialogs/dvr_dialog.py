"""Aviso al abrir una grabación de videovigilancia que FFmpeg no lee directamente (0.14.0)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QMessageBox,
                               QPushButton, QVBoxLayout)

from ..ui.decimal_spin import DecimalSpinBox

CODECS = {"h264": "H.264", "hevc": "H.265", "m4v": "MPEG-4"}


class DvrDialog(QDialog):
    """Explica qué es el archivo y, si se puede, ofrece crear la copia legible. El original no se toca."""

    def __init__(self, path: str, found, parent=None):
        super().__init__(parent)
        self.found = found
        self.path = path
        self.reference: str | None = None
        self.setWindowTitle("Vídeo incompleto" if found.kind == "mp4" else
                            "Grabación de videovigilancia" if found.readable or found.brand else "Archivo no reconocido")
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)
        name = Path(path).name
        self.fps = None
        if not found.readable:
            what = (f"«{name}» es una grabación de {found.brand}." if found.brand
                    else f"«{name}» no tiene un formato que el programa reconozca.")
            text = f"{what}\n\n{found.advice}"
        elif found.kind == "mp4":
            text = self._repair_text(name, found.details["dano"])
        elif found.kind == "genetec":
            text = (f"«{name}» es una grabación de {found.brand}, con vídeo {CODECS[found.codec]} dentro de un envoltorio propio."
                    f"\n\nEmpieza el {found.start:%d/%m/%Y a las %H:%M:%S} en hora universal (UTC), según el sistema que la grabó."
                    "\n\nSe puede crear una copia MKV que se ve en cualquier programa. El vídeo y el sonido se copian sin "
                    "recodificar, con el tiempo de cada imagen, y el original no se modifica.\n\nGenetec no publica cómo es este "
                    "formato: compruebe la copia con Genetec Video Player antes de aportarla.")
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
        if found.kind == "mp4" and found.details["dano"].kind == "sin_indice":
            lay.addLayout(self._repair_form(found))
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
            self.ok_btn = bb.addButton("Crear copia reparada" if found.kind == "mp4" else "Crear copia legible",
                                       QDialogButtonBox.AcceptRole)
            bb.addButton("Ahora no", QDialogButtonBox.RejectRole)
        else:
            bb.addButton("Cerrar", QDialogButtonBox.RejectRole)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        if found.kind == "mp4" and found.details["dano"].kind == "sin_indice":
            self._set_reference(found.details.get("referencia"))

    # ---- vídeos MP4 y MOV sin índice (services/repair.py)
    @staticmethod
    def _repair_text(name: str, damage) -> str:
        head = (f"«{name}» es un vídeo MP4 o MOV incompleto: le falta el índice, que se escribe al terminar de grabar. Suele "
                "pasar cuando la cámara se apaga de golpe (un impacto, la batería) o cuando la copia se corta a medias.\n\n"
                "Compruebe primero si el archivo pesa lo mismo que en la tarjeta o en el equipo de origen; si no, vuelva a "
                "copiarlo.\n\n")
        if damage.kind == "indice":
            return head + ("El índice que escribió la cámara está en el archivo, pero fuera de su sitio. Se puede crear una "
                           "copia que se ve, con los tiempos originales. El original no se modifica.")
        return head + ("El vídeo puede seguir dentro. Se puede crear una copia reparada, sin recodificar, a partir de otro "
                       "vídeo que sí se abra, grabado con la misma cámara y los mismos ajustes. El original no se modifica."
                       "\n\nLos tiempos se reconstruyen con la frecuencia de ese otro vídeo.")

    def _repair_form(self, found):
        form = QFormLayout()
        self.ref_lbl = QLabel()
        self.ref_lbl.setWordWrap(True)
        self.ref_btn = QPushButton("Elegir…")
        self.ref_btn.clicked.connect(self._choose_reference)
        row = QHBoxLayout()
        row.addWidget(self.ref_lbl, 1)
        row.addWidget(self.ref_btn)
        form.addRow("Vídeo de referencia:", row)
        damage = found.details["dano"]
        if damage.own_params:
            self.fps = DecimalSpinBox()
            self.fps.setRange(0.5, 480)
            self.fps.setDecimals(3)
            self.fps.setValue(damage.fps or 30.0)
            self.fps.setToolTip("Solo se usa si no hay vídeo de referencia. De este valor dependen todos los tiempos y las "
                                "velocidades que se midan en la copia.")
            form.addRow("Fotogramas por segundo (supuesto):", self.fps)
        return form

    def _set_reference(self, ref: str | None):
        self.reference = ref
        own = self.found.details["dano"].own_params
        self.ref_lbl.setText(Path(ref).name if ref else "Ninguno: la copia no llevará sonido" if own else "Ninguno")
        self.ref_lbl.setToolTip(ref or "")
        if self.fps is not None:
            self.fps.setEnabled(not ref)
        self.ok_btn.setEnabled(bool(ref) or own)

    def _choose_reference(self):
        from ..services import repair
        f, _ = QFileDialog.getOpenFileName(self, "Otro vídeo de la misma cámara que sí se abra", str(Path(self.path).parent),
                                           "Vídeos MP4 y MOV (*.mp4 *.mov *.m4v *.3gp *.MP4 *.MOV *.M4V *.3GP)")
        if not f:
            return
        if not repair.is_reference(f):
            QMessageBox.warning(self, "Vídeo de referencia", f"«{Path(f).name}» no sirve de referencia: tiene que ser un "
                                "vídeo MP4 o MOV entero, en H.264 o H.265, de la misma cámara.")
            return
        self._set_reference(f)

    def showEvent(self, e):
        # Qt calcula mal el alto de un texto largo con saltos de línea y lo cortaba
        self.label.ensurePolished()
        self.label.setMinimumWidth(460)
        self.label.setMinimumHeight(self.label.heightForWidth(460))
        self.adjustSize()
        super().showEvent(e)
