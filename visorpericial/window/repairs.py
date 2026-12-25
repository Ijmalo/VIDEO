"""Archivos que no se abren bien: grabadores (DVR) y vídeos dañados. Parte de la ventana principal (ver
mainwindow.py)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QDialog, QMessageBox

from .. import operations as ops
from ..dialogs.ops_dialogs import finish
from ..hashing import file_sig
from ..ui.feedback import toast


class RepairsMixin:
    # ================================================================== grabadores y reparación
    def offer_dvr(self, path: str, found, again: bool = False):
        """Grabación que no se abre directamente: explica qué es y ofrece la copia legible (services/dvr.py). Se
        pregunta una vez por archivo y sesión, salvo que se pida desde el menú (`again`)."""
        from ..dialogs.dvr_dialog import DvrDialog
        asked = self.__dict__.setdefault("_dvr_asked", set())
        self.verdict_lbl.setText("Este archivo no se puede ver directamente"
                                 + (f" ({found.brand})" if found.brand else ""))
        if not self.isVisible():  # el examen puede terminar cuando la ventana ya se ha cerrado
            return
        if path in asked and not again:
            toast(self, "Este archivo no se puede ver directamente", found.advice or
                  "Para crear la copia: Archivo › Reparar vídeo o crear copia legible de una grabación.", level="warn")
            return
        asked.add(path)  # antes de preguntar: el mismo archivo puede examinarse dos veces a la vez
        d = DvrDialog(path, found, self)
        ok = d.exec() == QDialog.Accepted
        if ok and found.readable:
            if found.kind == "mp4":
                self.make_repair(path, found, d.reference, d.fps.value() if d.fps and not d.reference else None)
            else:
                self.make_dvr_copy(path, found, d.fps.value() if d.fps else None)

    def ask_dvr(self):
        """Archivo › Crear copia legible: vuelve a ofrecerla para el archivo abierto."""
        path = self.state.path
        if not path or self.state.is_image:
            QMessageBox.information(self, "Copia legible", "Abra primero la grabación.")
            return

        def done(res):
            found = (res[1] or {}).get("_dvr")
            if found is None:
                QMessageBox.information(self, "Copia legible", "Este archivo ya se puede ver directamente: no hace falta "
                                                               "ninguna copia.")
                return
            self.offer_dvr(path, found, again=True)
        self.tasks.start("Examinando el archivo", self._probe_job, path, on_done=done)

    def make_dvr_copy(self, path: str, found, fps: float | None = None):
        from ..services import dvr
        from ..state import SourceRef
        case = self.case
        sig = file_sig(path)
        sha0 = self.sha_of(path)
        out = ops.unique_path(case.sub("conversiones") / f"{Path(path).stem}_legible.mkv")

        def job(progress=None, cancelled=None):
            from ..hashing import sha256
            ops.check_source(path, sig)
            # sin «Limpiar metadatos»: la copia lleva anotado de dónde sale y que sus tiempos son reconstruidos
            with ops.custody(False) as pub:
                res = dvr.convert(path, out, found, fps, progress, cancelled)
            res.hashes = {o: r.sha256 for o, r in pub.records.items()}
            res.src_sha = sha0 or sha256(path)
            ops.check_source(path, sig)
            return res

        def done(res):
            details = {"formato": found.brand, "codec": found.codec, "sin_recodificar": True, "notas": res.notes}
            if found.start:
                details["hora_segun_grabador"] = found.start.isoformat(sep=" ")
            finish(self, case, SourceRef(path, res.src_sha), "Copia legible de grabación de videovigilancia", res, details)
            if self.state.path == path:
                self.open_file(res.outputs[0])

        self.tasks.start("Creando la copia legible", job, on_done=done,
                         on_fail=lambda m: QMessageBox.warning(self, "Copia legible", m))

    def make_repair(self, path: str, found, reference: str | None = None, fps: float | None = None):
        """Copia reparada de un MP4 o MOV sin índice (services/repair.py)."""
        from ..services import repair
        from ..state import SourceRef
        case = self.case
        sig = file_sig(path)
        sha0 = self.sha_of(path)
        ext = ".mov" if Path(path).suffix.lower() in (".mov", ".qt") else ".mp4"
        out = ops.unique_path(case.sub("conversiones") / f"{Path(path).stem}_reparado{ext}")

        def job(progress=None, cancelled=None):
            from ..hashing import sha256
            ops.check_source(path, sig)
            # sin «Limpiar metadatos»: la copia lleva anotado que está reparada y que sus tiempos son reconstruidos
            with ops.custody(False) as pub:
                res, plan = repair.repair(path, out, found.details["dano"], reference, fps, progress, cancelled)
            res.hashes = {o: r.sha256 for o, r in pub.records.items()}
            res.src_sha = sha0 or sha256(path)
            res.plan = plan
            res.ref_sha = sha256(reference) if reference else None
            ops.check_source(path, sig)
            return res

        def done(res):
            details = {"sin_recodificar": True, "tiempos": "originales" if res.plan.exact_times else "reconstruidos",
                       "fotogramas_recuperados": res.plan.frames or None, "con_sonido": res.plan.audio or None,
                       "bytes_sin_interpretar": res.plan.lost or None, "notas": res.notes}
            if reference:
                details["video_de_referencia"] = {"archivo": reference, "sha256": res.ref_sha}
            finish(self, case, SourceRef(path, res.src_sha), "Reparación de vídeo incompleto", res,
                   {k: v for k, v in details.items() if v is not None})
            if self.state.path == path:
                self.open_file(res.outputs[0])

        self.tasks.start("Reparando el vídeo", job, on_done=done,
                         on_fail=lambda m: QMessageBox.warning(self, "Reparar vídeo", m))
