"""El tramo A–B, el bucle, los segmentos y los capítulos. Parte de la ventana principal (ver mainwindow.py)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QInputDialog, QMessageBox

from .. import operations as ops
from ..dialogs.ops_dialogs import finish, run_with_progress
from ..dialogs.save import ask_dir, ask_file
from ..media import human_time
from ..ui.feedback import toast


class SegmentsMixin:
    # ================================================================== tramo
    def mark_in(self):
        if len(self.state.index):
            self.in_f = self.current_frame()
            if self.out_f is not None and self.out_f < self.in_f:
                self.out_f = None
            self._update_range(show=True)

    def mark_out(self):
        if len(self.state.index):
            self.out_f = self.current_frame()
            if self.in_f is not None and self.in_f > self.out_f:
                self.in_f = None
            self._update_range(show=True)

    def clear_range(self):
        self.in_f = self.out_f = None
        self.loop_btn.setChecked(False)
        self._update_range()

    def _range_dragged(self, a, b):
        idx = self.state.index
        if not len(idx):
            return
        if a is not None:
            self.in_f = idx.frame_at(a)
        if b is not None:
            self.out_f = idx.frame_at(b)
        self._update_range(show=True)
        # Mostrar el fotograma exacto del asa soltada (la salida es el último fotograma incluido).
        f = self.in_f if self.timeline.last_handle == "in" else self.out_f
        if f is not None:
            self.timeline.position = idx.times[f]
            self.seek_now(idx.times[f])

    def _goto_mark(self, key: str):
        f = self.in_f if key == "in" else self.out_f
        if f is not None:
            self.goto_frame(f)

    def _range(self) -> tuple[int, int] | None:
        n = len(self.state.index)
        if not n or (self.in_f is None and self.out_f is None):
            return None
        return (self.in_f if self.in_f is not None else 0, self.out_f if self.out_f is not None else n - 1)

    def _range_buttons(self):
        """Los botones que trabajan con el tramo o con los segmentos, solo si los hay; si no, dicen qué falta."""
        for btns, on, why in ((self._range_btns, self.in_f is not None or self.out_f is not None,
                               "Marque antes un tramo: entrada (I) y salida (O)"),
                              (self._seg_btns, bool(self.segments), "Añada antes algún tramo a la lista")):
            for b in btns:
                if b.property("tip") is None:
                    b.setProperty("tip", b.toolTip())
                b.setEnabled(on)
                b.setToolTip(b.property("tip") if on else why)

    def _update_range(self, show: bool = False):
        self._range_buttons()
        r = self._range()
        idx = self.state.index
        for key, f in (("in", self.in_f), ("out", self.out_f)):
            self.range_rows[key].setText(f"{f} · {human_time(idx.times[f])}" if f is not None and len(idx) else "—")
        if not r:
            self.timeline.set_range(None, None)
            self.range_len.setText("Marque la entrada (I) y la salida (O), o arrastre las asas naranjas de la línea "
                                   "de tiempo.")
            self._apply_loop(self.loop_btn.isChecked())
            return
        a, b = r
        ta, tb = idx.times[a], idx.times[b] + idx.duration_of(b)
        self.timeline.set_range(idx.times[a], tb)
        self.range_len.setText(f"{b - a + 1} fotogramas · {tb - ta:.3f} s")
        if show:  # solo cuando el usuario marca el tramo, no al cambiar de pestaña o abrir
            self.tabs.setCurrentIndex(2)
        self._apply_loop(self.loop_btn.isChecked())

    def _apply_loop(self, on: bool):
        r = self._range()
        # sin tramo el bucle no se puede activar: el botón queda desactivado y sin marcar (V04: quedaba
        # marcado aunque mpv no repetía nada)
        self.loop_btn.setEnabled(bool(r))
        if hasattr(self, "_loop_panel_btn"):
            self._loop_panel_btn.setEnabled(bool(r))
        if on and not r:
            self.loop_btn.setChecked(False)  # vuelve a entrar con on=False
            self.statusBar().showMessage("Marque antes un tramo (I y O) para repetirlo en bucle", 4000)
            return
        try:
            if on and r:
                idx = self.state.index
                base = self._time_base()
                self.p["ab-loop-a"] = max(0.0, idx.times[r[0]] + base)
                self.p["ab-loop-b"] = idx.times[r[1]] + idx.duration_of(r[1]) * 0.5 + base
            else:
                self.p["ab-loop-a"] = "no"
                self.p["ab-loop-b"] = "no"
        except Exception:
            pass

    def _need_range(self, what: str) -> tuple[int, int] | None:
        r = self._range()
        if not r:
            self.tabs.setCurrentIndex(2)
            QMessageBox.information(self, what, "Marque antes la entrada (I) y la salida (O) del tramo, o arrastre las "
                                                "asas naranjas de la línea de tiempo.")
        return r

    # ================================================================== segmentos
    def add_segment(self):
        r = self._range()
        if not r:
            self._need_range("Añadir segmento")
            return
        self.segments.append(r)
        self.segments.sort()
        self._refresh_segments()
        self.clear_range()

    def remove_segment(self):
        row = self.seg_list.currentRow()
        if 0 <= row < len(self.segments):
            self.segments.pop(row)
            self._refresh_segments()

    def _refresh_segments(self, selected: int | None = None):
        self._range_buttons()
        idx = self.state.index
        self.seg_list.clear()
        spans = []
        for n, (a, b) in enumerate(self.segments):
            try:
                ta, tb = idx.times[a], idx.times[b] + idx.duration_of(b)
            except (IndexError, TypeError):
                continue
            spans.append((ta, tb))
            self.seg_list.addItem(f"{n + 1}.  {a}–{b}   ({human_time(ta)} · {tb - ta:.2f} s)")
        self.timeline.set_segments(spans, selected)
        if selected is not None and 0 <= selected < self.seg_list.count():
            self.seg_list.setCurrentRow(selected)

    def _segment_clicked(self, n: int):
        """Clic en un segmento de la línea de tiempo: queda elegido también en la lista del panel."""
        if 0 <= n < self.seg_list.count():
            self.seg_list.setCurrentRow(n)

    def _segment_edit(self, n: int):
        """Doble clic en un segmento: pasa a ser el tramo (con sus asas) para ajustarlo y volver a añadirlo."""
        if not (0 <= n < len(self.segments)):
            return
        a, b = self.segments.pop(n)
        self._refresh_segments()
        self.in_f, self.out_f = a, b
        self._update_range()
        self.goto_frame(a)
        toast(self, f"Segmento {n + 1} en edición", "Ajuste las asas naranjas y pulse «Añadir tramo» para "
                                                   "volver a guardarlo. Ctrl+Z lo deshace.")
        # Deshacer/rehacer: lo anota _undoable con la foto completa (segmentos + asas A–B), N-02.

    def _segment_delete(self, n: int):
        if not (0 <= n < len(self.segments)):
            return
        self.segments.pop(n)
        self._refresh_segments()
        toast(self, f"Segmento {n + 1} quitado", "Ctrl+Z lo vuelve a poner.")

    def export_segments(self):
        if not self._need_video():
            return
        if not self.segments:
            QMessageBox.information(self, "Segmentos", "Marque un tramo y pulse «Añadir tramo» para cada segmento.")
            return
        mode, ok = QInputDialog.getItem(self, "Exportar segmentos", "¿Cómo?",
                                        ["Un archivo por segmento", "Todos unidos en un archivo"], 0, False)
        if not ok:
            return
        idx = self.state.index
        segs = []
        for a, b in self.segments:
            k = idx.prev_key(a)
            segs.append((idx.times[k], idx.times[b] + idx.duration_of(b), k, b))
        ext = Path(self.state.path).suffix
        out_dir = ask_dir(self, self.case.sub("cortes"), "¿Dónde guardar los segmentos?")
        if out_dir is None:
            return
        run_with_progress(self, f"Exportando {len(segs)} segmentos", ops.cut_segments, self.state.path, segs,
                          out_dir, Path(self.state.path).stem, ext, mode.startswith("Todos"),
                          on_done=lambda r, _s=self.state.source(): finish(self, self.case, _s, "Segmentos sin pérdida", r,
                                                   {"segmentos": [[s[2], s[3]] for s in segs],
                                                    "unidos": mode.startswith("Todos")}))

    # ================================================================== importar, guardar y transformar segmentos
    def _seg_times(self) -> list[tuple[float, float, str]]:
        idx = self.state.index
        return [(idx.times[a], idx.times[b] + idx.duration_of(b), f"Tramo {n + 1}")
                for n, (a, b) in enumerate(self.segments)]

    def _set_segments_from_times(self, items: list[tuple[float, float]]):
        idx = self.state.index
        segs = []
        for a, b in items:
            fa = idx.frame_at(a + 1e-6)
            fb = idx.frame_at(max(a, b - 1e-6))
            if fb >= fa:
                segs.append((fa, fb))
        self.segments = sorted(set(segs))
        self._refresh_segments()

    def import_segments(self):
        if not self._need_video():
            return
        from PySide6.QtWidgets import QFileDialog
        f, _ = QFileDialog.getOpenFileName(self, "Importar tramos", str(self.case.root), "CSV (*.csv *.txt)")
        if not f:
            return
        try:
            items = ops.segments_from_csv(f)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Importar tramos", str(e))
            return
        self._set_segments_from_times([(a, b) for a, b, _ in items])
        toast(self, f"{len(self.segments)} tramos importados", Path(f).name)

    def save_segments(self):
        if not self.segments:
            QMessageBox.information(self, "Guardar tramos", "No hay tramos en la lista.")
            return
        base = self.case.sub("cortes") / f"{Path(self.state.path).stem}_tramos.csv"
        from ..dialogs.save import save_dialog
        f = save_dialog(self, "Guardar tramos", str(base), "CSV (*.csv)")
        if f:
            ops.segments_to_csv(self._seg_times(), f)
            toast(self, "Tramos guardados", Path(f).name, folder=str(Path(f).parent))

    def invert_segments(self):
        if not self.segments or not self._need_video():
            return
        n = len(self.state.index)
        out, cur = [], 0
        for a, b in sorted(self.segments):
            if a > cur:
                out.append((cur, a - 1))
            cur = max(cur, b + 1)
        if cur <= n - 1:
            out.append((cur, n - 1))
        self.segments = out
        self._refresh_segments()

    def split_segments(self):
        if not self._need_video():
            return
        sec, ok = QInputDialog.getDouble(self, "Dividir en tramos", "Duración de cada tramo (segundos):", 60.0, 0.1,
                                         86400.0, 2)
        if not ok:
            return
        idx = self.state.index
        total = idx.times[-1] + idx.duration_of(len(idx) - 1)
        r = self._range()
        a0, b0 = (idx.times[r[0]], idx.times[r[1]] + idx.duration_of(r[1])) if r else (0.0, total)
        items, t = [], a0
        while t < b0 - 1e-6:
            items.append((t, min(b0, t + sec)))
            t += sec
        if len(items) > 2000:
            QMessageBox.warning(self, "Dividir", f"Saldrían {len(items)} tramos. Elija una duración mayor.")
            return
        self._set_segments_from_times(items)
        toast(self, f"{len(self.segments)} tramos creados", "Pulse «Exportar…» para guardarlos sin recodificar.")

    # ================================================================== capítulos
    def chapters_from_segments(self):
        if not self._need_video():
            return
        if not self.segments:
            QMessageBox.information(self, "Capítulos", "Añada antes uno o más tramos a la lista.")
            return
        names = self._seg_times()
        ext = Path(self.state.path).suffix.lower()
        ext = ext if ext in (".mp4", ".mkv", ".mov", ".m4v") else ".mkv"
        out = ask_file(self, self.case.sub("conversiones") / f"{Path(self.state.path).stem}_capitulos{ext}",
                       "Guardar copia con capítulos", [self.state.path])
        if out is None:
            return
        run_with_progress(self, "Añadiendo capítulos", ops.add_chapters, self.state.path, out, names,
                          duration=self._dur(),
                          on_done=lambda r, _s=self.state.source(): finish(self, self.case, _s, "Copia con capítulos", r,
                                                   {"capitulos": [[round(a, 6), round(b, 6), t] for a, b, t in names]}))

    def _chapter(self, d: int):
        try:
            n = self.p.chapters or 0
            if n:
                self.p.chapter = max(0, min(n - 1, (self.p.chapter or 0) + d))
            else:
                self.statusBar().showMessage("Este archivo no tiene capítulos", 3000)
        except Exception:
            pass
