"""Deshacer y rehacer en toda la ventana (Ctrl+Z). Parte de la ventana principal (ver mainwindow.py)."""
from __future__ import annotations

from PySide6.QtWidgets import QApplication


class UndoMixin:
    # ================================================================== deshacer (Ctrl+Z en toda la ventana)
    # Cada cambio que se hace en la ventana (tramo A–B, segmentos, marcadores, ajustes de imagen, lista de
    # archivos) deja una entrada; Ctrl+Z la deshace y Ctrl+Mayús+Z la rehace. Los campos de texto conservan su
    # propio deshacer, y el editor de marcas el suyo.
    _UNDOABLE = {"mark_in": "Punto A", "mark_out": "Punto B", "clear_range": "Quitar tramo A–B",
                 "_range_dragged": "Mover tramo A–B", "add_segment": "Añadir segmento",
                 "remove_segment": "Quitar segmento", "invert_segments": "Invertir tramos",
                 "split_segments": "Dividir en tramos", "import_segments": "Importar tramos",
                 "_set_segments_from_times": "Tramos", "_segment_edit": "Editar segmento",
                 "_segment_delete": "Quitar segmento"}

    def _init_undo(self):
        self._undo_stack: list[dict] = []
        self._redo_stack: list[dict] = []
        self._undo_busy = False
        self._undo_depth = 0
        self._mk_prev = None
        for name, label in self._UNDOABLE.items():
            fn = getattr(self, name, None)
            if fn is not None:
                setattr(self, name, self._undoable(fn, label))

    def _range_snapshot(self):
        return (self.state.path if hasattr(self, "state") else None, getattr(self, "in_f", None),
                getattr(self, "out_f", None), tuple(getattr(self, "segments", []) or []))

    def _range_restore(self, snap):
        path, a, b, segs = snap
        if path != self.state.path:
            self.statusBar().showMessage("Ese cambio era de otro archivo: ábralo para deshacerlo", 4000)
            return False
        self.in_f, self.out_f, self.segments = a, b, list(segs)
        self._update_range(show=a is not None or b is not None)
        self._refresh_segments()
        return True

    def _undoable(self, fn, label: str):
        import functools

        @functools.wraps(fn)
        def wrapped(*a, **k):
            if self._undo_busy or self._undo_depth:
                return fn(*a, **k)
            before = self._range_snapshot()
            self._undo_depth += 1
            try:
                return fn(*a, **k)
            finally:
                self._undo_depth -= 1
                after = self._range_snapshot()
                if after != before:
                    self.push_undo(label, lambda b=before: self._range_restore(b),
                                   lambda a2=after: self._range_restore(a2), coalesce=fn.__name__)
        return wrapped

    def push_undo(self, label: str, undo, redo, coalesce: str | None = None):
        """Anota un cambio deshacible. `coalesce`: los cambios seguidos del mismo tipo en menos de 1 s (arrastrar)
        se juntan en uno."""
        import time
        if self._undo_busy:
            return
        now = time.monotonic()
        last = self._undo_stack[-1] if self._undo_stack else None
        if coalesce and last is not None and last.get("coalesce") == coalesce and now - last["t"] < 1.0:
            last["redo"], last["t"] = redo, now
        else:
            self._undo_stack.append({"label": label, "undo": undo, "redo": redo, "t": now, "coalesce": coalesce})
            del self._undo_stack[:-200]
        self._redo_stack.clear()
        self._undo_buttons()

    def _undo_buttons(self):
        for act, st, verb in ((getattr(self, "undo_act", None), self._undo_stack, "Deshacer"),
                              (getattr(self, "redo_act", None), self._redo_stack, "Rehacer")):
            if act is not None:
                act.setEnabled(bool(st))
                act.setText(f"{verb} «{st[-1]['label']}»" if st else verb)

    def _text_focus(self) -> bool:
        from PySide6.QtWidgets import QAbstractSpinBox, QLineEdit, QPlainTextEdit, QTextEdit
        f = QApplication.focusWidget()
        return isinstance(f, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox))

    def undo_any(self):
        """Ctrl+Z. Con otra ventana de la aplicación delante (p. ej. el editor de marcas), es suya: en el Mac la
        barra de menús lo mandaba aquí. Con el foco en un campo de texto, deshace el texto solo si hay algo
        que deshacer en él; si no, deshace el último cambio de la ventana (0.13.0)."""
        if self._forward_undo("undo"):
            return
        from ..ui.undo_keys import text_can
        if self._text_focus() and text_can(QApplication.focusWidget(), "undo"):
            QApplication.focusWidget().undo() if hasattr(QApplication.focusWidget(), "undo") else None
            return
        self._step_undo(self._undo_stack, self._redo_stack, "undo", "Deshecho")

    def redo_any(self):
        if self._forward_undo("redo"):
            return
        from ..ui.undo_keys import text_can
        if self._text_focus() and text_can(QApplication.focusWidget(), "redo"):
            QApplication.focusWidget().redo() if hasattr(QApplication.focusWidget(), "redo") else None
            return
        self._step_undo(self._redo_stack, self._undo_stack, "redo", "Rehecho")

    def _forward_undo(self, kind: str) -> bool:
        aw = QApplication.activeWindow()
        if aw is None or aw is self:
            return False
        st = getattr(aw, "undo", None)
        from PySide6.QtGui import QUndoStack
        if isinstance(st, QUndoStack):
            (st.undo if kind == "undo" else st.redo)()
            return True
        return False

    def _step_undo(self, src: list, dst: list, key: str, word: str):
        from ..ui.feedback import toast
        if not src:
            self.statusBar().showMessage("Nada que " + ("deshacer" if key == "undo" else "rehacer"), 2500)
            return
        e = src.pop()
        self._undo_busy = True
        try:
            ok = e[key]()
        finally:
            self._undo_busy = False
        if ok is False:  # no se pudo (otro archivo): la entrada se conserva
            src.append(e)
        else:
            dst.append(e)
            toast(self, f"{word}: {e['label']}", "Ctrl+Z deshace · Ctrl+Mayús+Z rehace", timeout_ms=2500)
        self._undo_buttons()

    def _markers_snapshot(self):
        import copy
        return [copy.deepcopy(m) for m in self.marker_store.items]

    def _markers_restore(self, items):
        import copy
        self.marker_store.items = [copy.deepcopy(m) for m in items]
        self.marker_store.save()
        self.markers_panel.refresh()
        self._markers_changed()

    def _markers_undo_note(self):
        """Los cambios de marcadores (añadir, borrar, renombrar, clasificar) se detectan aquí, vengan de donde
        vengan, comparando con el estado anterior."""
        now = self._markers_snapshot()
        prev = self._mk_prev
        self._mk_prev = now

        def by_hand(ms):  # sin lo que MarkerStore.verify completa solo al conocerse la huella o el índice exacto:
            # eso creaba un paso «Editar marcador» que nadie había hecho y pedía un Ctrl+Z de más (0.13.5)
            return [(m.id, m.path, m.t, m.name, m.category, m.color, m.comment) for m in ms]
        if prev is None or self._undo_busy or by_hand(prev) == by_hand(now):
            return
        label = ("Añadir marcador" if len(now) > len(prev) else "Borrar marcador" if len(now) < len(prev)
                 else "Editar marcador")
        self.push_undo(label, lambda p=prev: self._markers_restore(p), lambda n=now: self._markers_restore(n))
