"""Diálogo compacto con varios parámetros a la vez (auditoría 0.11.1, U-04): sustituye las cadenas de dos o tres
ventanas QInputDialog seguidas (GIF animado, imágenes a vídeo, sustituir audio)."""
from __future__ import annotations

from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QSpinBox,
                               QVBoxLayout)

from ..ui.decimal_spin import DecimalSpinBox


def ask_form(parent, title: str, fields: list[tuple], note: str = "") -> dict | None:
    """`fields`: (clave, etiqueta, tipo, opciones). Tipos: «int» (valor, mín, máx, paso, sufijo), «float» (valor,
    mín, máx, decimales, sufijo) y «choice» (lista, índice). Devuelve {clave: valor} o None si se cancela."""
    d = QDialog(parent)
    d.setWindowTitle(title)
    lay = QVBoxLayout(d)
    if note:
        lab = QLabel(note)
        lab.setWordWrap(True)
        lab.setObjectName("muted")
        lay.addWidget(lab)
    form = QFormLayout()
    lay.addLayout(form)
    getters = {}
    for key, label, kind, opts in fields:
        if kind == "int":
            val, lo, hi, *rest = opts
            w = QSpinBox()
            w.setRange(lo, hi)
            if rest and rest[0]:
                w.setSingleStep(rest[0])
            if len(rest) > 1 and rest[1]:
                w.setSuffix(rest[1])
            w.setValue(val)
            getters[key] = w.value
        elif kind == "float":
            val, lo, hi, *rest = opts
            w = DecimalSpinBox()
            w.setDecimals(rest[0] if rest else 2)
            w.setRange(lo, hi)
            if len(rest) > 1 and rest[1]:
                w.setSuffix(rest[1])
            w.setValue(val)
            getters[key] = w.value
        else:
            items, idx = opts
            w = QComboBox()
            w.addItems(list(items))
            w.setCurrentIndex(idx)
            getters[key] = w.currentText
        w.setObjectName(f"field_{key}")
        form.addRow(label, w)
    bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    bb.button(QDialogButtonBox.Ok).setText("Continuar")
    bb.button(QDialogButtonBox.Cancel).setText("Cancelar")
    bb.accepted.connect(d.accept)
    bb.rejected.connect(d.reject)
    lay.addWidget(bb)
    d.setMinimumWidth(380)
    ok = d.exec() == QDialog.Accepted
    vals = {k: g() for k, g in getters.items()}
    d.deleteLater()
    return vals if ok else None
