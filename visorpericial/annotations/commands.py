"""Historial reversible del editor de marcas: cada paso guarda el estado vectorial antes y después
(marcas, correcciones del editor y recorte), nunca mapas de bits. Un arrastre completo es un solo paso."""
from __future__ import annotations

import copy

from PySide6.QtGui import QUndoCommand


def snapshot(editor) -> dict:
    doc = editor.doc
    return {"marks": [m.clone() for m in doc.marks], "image": dict(doc.image),
            "crop": copy.deepcopy(editor.crop_frac), "rot": editor.rot, "stamp_next": doc.stamp_next}


def restore(editor, snap: dict):
    doc = editor.doc
    doc.marks = [m.clone() for m in snap["marks"]]
    doc.image = dict(snap["image"])
    doc.stamp_next = snap.get("stamp_next", doc.stamp_next)
    editor.crop_frac = copy.deepcopy(snap["crop"])
    editor.rot = snap.get("rot", editor.rot)
    editor.state_restored()


class StateCommand(QUndoCommand):
    def __init__(self, editor, before: dict, after: dict, text: str):
        super().__init__(text)
        self.editor, self.before, self.after = editor, before, after
        self._first = True

    def redo(self):
        if self._first:  # el cambio ya está hecho al registrarlo
            self._first = False
            return
        restore(self.editor, self.after)

    def undo(self):
        restore(self.editor, self.before)
