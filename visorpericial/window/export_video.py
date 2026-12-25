"""Exportar vídeo: recortar, cambiar de formato, recodificar, GIF, unir y procesar en lote. Parte de la ventana
principal (ver mainwindow.py)."""
from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtWidgets import QMessageBox

from .. import APP_NAME, operations as ops
from ..dialogs.ops_dialogs import CutDialog, RemuxDialog, finish, run_with_progress, sanitize_details
from ..dialogs.save import ask_file
from ..dialogs.tools_dialogs import BatchEncodeDialog, BatchRemuxDialog, JoinDialog, RotateDialog
from ..services import aspect
from ..ui.feedback import toast


class ExportVideoMixin:
    # ================================================================== comprobaciones previas
    def _need_video(self) -> bool:
        if not self.state.path:
            return False
        if self.state.is_image:
            QMessageBox.information(self, APP_NAME, "Esta función es para vídeo. Para fotos use «Fotos».")
            return False
        if self.state.unreadable:
            QMessageBox.information(self, APP_NAME, "Este archivo no se puede ver, así que no hay fotogramas que "
                                                    "exportar, medir ni recortar.")
            return False
        if not len(self.state.index):
            self.ensure_index()
            QMessageBox.information(self, APP_NAME, "Se está leyendo el índice de fotogramas del archivo. "
                                                    "Vuelva a intentarlo en un momento.")
            return False
        self.ensure_hash()  # la operación lo registrará con la huella del original
        return True

    def ensure_index(self):
        """Pide ya el índice de fotogramas (sin esperar a que el usuario se quede en el archivo)."""
        st = self.state
        if st.is_image or not st.info or len(st.index) or st.analysis:
            return
        if any(t.name == "índice" for t in self.sched.pending(self._doc_tag()) if t.running):
            return
        self.sched.cancel(lambda t: t.tag == self._doc_tag() and t.name == "índice")
        self._submit_doc(self._index_job, st.path, st.info, priority=self._S.EXPLICIT, name="índice",
                         on_done=self._index_done)

    # ================================================================== recortar y convertir
    def cut(self):
        if not self._need_video():
            return
        r = self._need_range("Recortar")
        if r:
            CutDialog(self.state, self.case, r[0], r[1], self).exec()

    def quick_cut(self, mode: str):
        """Recorte sin pérdida directo, sin la ventana de opciones: «smart» (corte inteligente, exacto) o
        «snap» (copia tal cual desde el fotograma clave anterior). Solo pregunta dónde guardarlo."""
        if not self._need_video():
            return
        r = self._need_range("Recortar")
        if not r:
            return
        from ..dialogs.ops_dialogs import CutDialog
        d = CutDialog(self.state, self.case, r[0], r[1], self)
        self._quick_cut_dlg = d  # sigue viva hasta que termine el trabajo (registra el resultado)
        if not d.run_preset(mode):
            QMessageBox.information(self, "Recortar", "El corte inteligente no es posible con este vídeo. Use "
                                                      "«sin recodificar nada» o «Recortar con más opciones».")

    def remux(self):
        if self._need_video():
            RemuxDialog(self.state, self.case, self).exec()

    def encode(self):
        if not self._need_video():
            return
        r = self._range()
        rng = None
        if r:
            idx = self.state.index
            rng = (idx.times[r[0]], idx.times[r[1]] + idx.duration_of(r[1]))
            rng = rng + (r[0],)
        from ..dialogs.process_dialog import ProcessDialog
        ProcessDialog(self.state, self.case, rng, self.view_filter_chain(), self.view.visible_video_rect(),
                      self.tmp, self).exec()

    def export_gif(self):
        if not self._need_video():
            return
        r = self._need_range("GIF animado")
        if not r:
            return
        idx = self.state.index
        a, b = idx.times[r[0]], idx.times[r[1]] + idx.duration_of(r[1])
        if b - a > 60 and QMessageBox.question(self, "GIF animado", f"El tramo dura {b - a:.0f} s y el GIF será muy "
                                                                    "grande. ¿Continuar?") != QMessageBox.Yes:
            return
        from ..dialogs.quick_form import ask_form
        v = ask_form(self, "GIF animado", [("fps", "Fotogramas por segundo:", "int", (10, 1, 30, 1, "")),
                                           ("width", "Ancho máximo:", "int", (640, 120, 1920, 40, " px"))],
                     f"Tramo de {b - a:.1f} s. Menos fotogramas por segundo o menos ancho = GIF más ligero.")
        if v is None:
            return
        fps, width = v["fps"], v["width"]
        out = ask_file(self, self.case.sub("fotogramas") / f"{Path(self.state.path).stem}_f{r[0]:06d}-f{r[1]:06d}.gif",
                       "Guardar GIF animado")
        if out is None:
            return
        vf = self.view_filter_chain(size=aspect.target(self.state.info, self.aspect))
        run_with_progress(self, "GIF animado", ops.make_gif, self.state.path, out, a, b, fps, width, vf,
                          on_done=lambda res, _s=self.state.source(): finish(self, self.case, _s, "GIF animado", res,
                                                     {"tramo": list(r), "fps": fps, "ancho": width, "ajustes": vf}))

    def images_to_video(self):
        from PySide6.QtWidgets import QFileDialog
        files, _ = QFileDialog.getOpenFileNames(self, "Imágenes para el vídeo", str(self.case.root),
                                                "Imágenes (*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp)")
        if not files:
            return
        files = sorted(files, key=lambda f: [int(t) if t.isdigit() else t.lower()
                                             for t in re.split(r"(\d+)", Path(f).name)])
        from ..dialogs.quick_form import ask_form
        presets = ops.available_presets()
        v = ask_form(self, "Imágenes a vídeo", [("fps", "Fotogramas por segundo:", "float", (25.0, 0.1, 240.0, 3, "")),
                                               ("preset", "Perfil:", "choice", (presets, 0))],
                     f"{len(files)} imágenes, en orden natural de nombre.")
        if v is None:
            return
        fps, preset = v["fps"], v["preset"]
        out = ask_file(self, self.case.sub("recodificados") / (Path(files[0]).stem + "_secuencia"
                                                             + ops.ENCODE_PRESETS[preset]["ext"]), "Guardar vídeo")
        if out is None:
            return

        case = self.case

        def job(progress=None, cancelled=None):
            from ..hashing import sha256
            res = ops.images_to_video(files, out, fps, preset, progress=progress, cancelled=cancelled)
            res.inputs_sha = [{"archivo": f, "sha256": sha256(f)} for f in files]  # en segundo plano
            return res

        def done(res):
            case.log("Vídeo a partir de imágenes", entrada=None, entrada_sha256=None,
                     salidas=[{"archivo": p, "sha256": (res.hashes or {}).get(p)} for p in res.outputs],
                     comando=res.command, detalles=sanitize_details(res, {"imagenes": res.inputs_sha, "fps": fps,
                                                                           "perfil": preset}))
            toast(self, "Vídeo creado", Path(out).name + (f"\n{res.notes}" if res.notes else ""),
                  level="warn" if res.notes else "ok", folder=str(out.parent), timeout_ms=0 if res.notes else 9000)

        run_with_progress(self, "Imágenes a vídeo", job, on_done=done)

    def rotate(self):
        if self._need_video():
            RotateDialog(self.state, self.case, self).exec()

    # ================================================================== varios archivos
    def join_videos(self):
        initial = [self.state.path] if self.state.path and not self.state.is_image else []
        JoinDialog(self.case, initial, self).exec()

    def batch_encode(self):
        initial = [self.state.path] if self.state.path and not self.state.is_image else []
        BatchEncodeDialog(self.case, initial, self).exec()

    def batch_remux(self):
        initial = [self.state.path] if self.state.path and not self.state.is_image else []
        BatchRemuxDialog(self.case, initial, self).exec()
