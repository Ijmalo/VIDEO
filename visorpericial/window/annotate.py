"""El editor de marcas («Anotar») y los datos que se escriben sobre la imagen. Parte de la ventana principal (ver
mainwindow.py)."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QMessageBox

from .. import media, operations as ops
from ..media import human_time
from ..services import aspect


class AnnotateMixin:
    # ================================================================== editor de marcas
    def annotate(self):
        """«Anotar»: congela la selección (foto o fotograma en pausa, confirmado por mpv), prepara la
        base sin pérdida con las correcciones del visor en segundo plano y abre el editor. No pregunta dónde
        guardar: el destino se elige al exportar."""
        if not self.state.path:
            return
        if not self._release_marks_editor():
            return
        # Petición con su contexto (caso, documento, generación): si cambia mientras se espera a que el vídeo
        # se detenga o mientras se prepara la imagen, la petición caduca y no se abre nada.
        self._annot_seq = getattr(self, "_annot_seq", 0) + 1
        self._annot_req = self._annot_token()
        if self.state.is_image:
            self._annotate_now()
            return
        if not self._need_video():
            return
        self._pause_for_step()
        self._annot_wait = 0
        self._annotate_when_settled()

    def _annot_token(self) -> tuple:
        return (getattr(self, "_annot_seq", 0), str(self.case.root), self.state.path, self._gen)

    def _annot_valid(self) -> bool:
        return getattr(self, "_annot_req", None) == self._annot_token()

    def _release_marks_editor(self) -> bool:
        """Hay un editor abierto: si es la MISMA imagen (archivo, pista y fotograma) se trae al frente; si es
        otra, se cierra solo cuando no tiene cambios o el perito decide qué hacer con ellos."""
        ed = getattr(self, "marks_editor", None)
        if ed is None:
            return True
        try:
            sel = ed.sel
        except RuntimeError:
            self.marks_editor = None
            return True
        root = getattr(sel, "case_root", None)
        same_case = root is None or str(root) == str(self.case.root)
        # misma imagen = mismo caso, mismo archivo Y la misma versión del archivo (firma), y en vídeo la
        # misma pista y fotograma (auditoría 0.10.1, A02: el editor del caso A se reactivaba desde el caso B)
        same = same_case and sel.src == self.state.path and (
            not getattr(sel, "sig", None) or not self.state.file_sig or sel.sig == self.state.file_sig)
        if same and sel.kind == "video":
            vs = (media.main_video_stream(self.state.info or {}) or {}).get("index")
            same = sel.ordinal == self.current_frame() and sel.stream_index == vs
        if same:
            ed.raise_()
            ed.activateWindow()
            return False
        if ed.has_changes():
            where = (f"{Path(sel.src).name}" + (f", fotograma {sel.ordinal}" if sel.kind == "video" else ""))
            if not same_case:
                where += f", del caso «{Path(root).name}»"
            box = QMessageBox(QMessageBox.Question, "Anotar",
                              f"El editor de marcas abierto tiene cambios en otra imagen ({where}). "
                              + ("Esos cambios pertenecen a OTRO caso y no se pasarán a este. " if not same_case
                                 else "") + "¿Qué desea hacer?", parent=self)
            b_save = box.addButton("Guardar borrador y marcar esta" if same_case
                                   else "Guardar borrador en su caso y marcar esta", QMessageBox.AcceptRole)
            b_back = box.addButton("Volver al editor", QMessageBox.RejectRole)
            box.addButton(QMessageBox.Cancel)
            box.exec()
            if box.clickedButton() is b_back:
                ed.raise_()
                ed.activateWindow()
                return False
            if box.clickedButton() is not b_save or not ed.save_draft():
                return False
        ed.close()
        self.marks_editor = None
        return True

    def _settled(self) -> bool:
        """mpv ha llegado al fotograma pedido y lo ha pintado (no queda ningún salto ni paso en curso)."""
        return (self._want_t is None and self._step_target is None and not getattr(self, "_seek_busy", False)
                and bool(self.p.pause))

    def _annotate_when_settled(self):
        if not self._annot_valid():
            self.statusBar().showMessage("«Anotar» cancelado: cambió el archivo o el caso.", 4000)
            return
        if self._settled():
            self._annotate_now()
            return
        self._annot_wait = getattr(self, "_annot_wait", 0) + 1
        if self._annot_wait > 75:  # unos 3 s
            QMessageBox.information(self, "Anotar", "El vídeo aún no ha llegado al fotograma pedido. "
                                    "Espere un momento y vuelva a pulsar «Anotar».")
            return
        self.statusBar().showMessage("Esperando a que el vídeo se detenga en el fotograma…", 1500)
        QTimer.singleShot(40, self._annotate_when_settled)

    def _annotate_selection(self):
        from ..services.capture import Selection
        src = self.state.path
        rot = int(self.rot.currentData() or 0) % 360
        common = dict(src=src, sig=self.state.file_sig, sha=self.sha_of(src), case_root=str(self.case.root),
                      rotation=rot, visible=self.view.visible_fraction())
        if self.state.is_image:
            chain = self.view_filter_chain()
            return Selection("photo", filters=tuple(chain), adj_desc=self._adjust_description() if chain else "",
                             view_path=self.state.view_path or src, reduced=bool(self.state.view_full), **common)
        idx = self.state.index
        i = self.current_frame()
        if not (0 <= i < len(idx)):
            return None
        info = self.state.info or {}
        vs = media.main_video_stream(info) or {}
        chain = self.view_filter_chain(full=True, rotate=False)
        t = idx.times[i]
        return Selection("video", stream_index=vs.get("index"), ordinal=i, t=t, pts=round(t + media.start_time(info), 6),
                         gap=idx.seek_gap(i), tie_skip=idx.tie_skip(i), index_exact=bool(getattr(idx, "exact", False)),
                         linear=media.is_raw_stream(info), total=len(idx), filters=tuple(chain),
                         size=aspect.target(info, self.aspect), size_desc=aspect.describe(info, self.aspect),
                         adj_desc=self._adjust_description(full=True) if chain else "", **common)

    def _annotate_now(self):
        if not self._source_ok("Anotar"):
            return
        sel = self._annotate_selection()
        if sel is None:
            QMessageBox.information(self, "Anotar", "Aún no se conoce la posición exacta del vídeo. Espere un "
                                                           "momento y vuelva a intentarlo.")
            return
        from ..services.capture import capture
        work = Path(self.tmp) / f"marcas_{sel.session}"
        st_ctx = self._stamp_context(sel.sha) if sel.kind == "video" else None

        def rows(o):
            if sel.kind == "video":
                ctx = dict(st_ctx, sha=self._marks_sha.get(sel.session) or sel.sha)
                keys = ["fotograma", "tiempo", "pts", "archivo", "sha", "resolucion", "exportado", "caso"]
                return self._stamp_rows(ctx, keys, sel.ordinal)  # «Contenido» lo pone el editor según la salida
            return [("Archivo", Path(sel.src).name), ("SHA-256", self._marks_sha.get(sel.session) or sel.sha or "—"),
                    ("Exportado", datetime.now().astimezone().strftime("%d/%m/%Y %H:%M:%S %z")),
                    ("Caso", Path(sel.case_root).name)]  # «Contenido» lo pone el editor según la salida

        req = self._annot_token()
        self._annot_req = req

        def done(cap):
            import shutil
            from ..dialogs.annotate_dialog import MarksEditor
            if req != self._annot_token() or getattr(self, "marks_editor", None) is not None:
                shutil.rmtree(work, ignore_errors=True)  # petición caducada: no se abre un editor de otro contexto
                self.statusBar().showMessage("«Anotar» descartado: cambió el archivo o el caso.", 4000)
                return
            self._marks_sha[sel.session] = cap.sha
            ed = MarksEditor(self, sel, cap, work, stamp_rows=rows)
            self.marks_editor = ed
            ed.show()

        def failed(msg):
            import shutil
            shutil.rmtree(work, ignore_errors=True)
            QMessageBox.critical(self, "Anotar", msg)

        what = f"Preparando el fotograma {sel.ordinal}" if sel.kind == "video" else "Preparando la foto"
        self.tasks.start(what, ops.in_mode(lambda progress=None, cancelled=None: capture(sel, work, progress, cancelled),
                                           "pericial"), on_done=done, on_fail=failed)

    # ================================================================== datos sobre la imagen
    def _stamp_context(self, sha: str | None, idx=None) -> dict:
        """Instantánea ÚNICA de todo lo que identifica la extracción (archivo, firma, pista, índice, tipos,
        repetidos, tiempos): se toma ANTES de mostrar el diálogo y de ella salen los píxeles, el nombre, la
        ficha, los datos impresos, el CSV y el registro. Si el análisis termina mientras tanto, esta copia
        no cambia (y la exportación se detiene para que se vuelva a elegir con el índice nuevo)."""
        idx = idx if idx is not None else self.state.index
        info, an = self.state.info or {}, self.state.analysis
        vs = media.main_video_stream(info) or {}
        same = bool(an) and len(an.times) == len(idx)  # el análisis corresponde a este índice
        return {"src": self.state.path, "sha": sha, "n": len(idx), "st": media.start_time(info),
                "idx": idx, "times": list(idx.times), "exact_idx": bool(getattr(idx, "exact", False)),
                "types": list(idx.types or (an.types if same else [])),
                "keys": set(idx.keyframes), "near": list(an.near_dup) if same else None,
                "exact": list(an.exact_dup) if same else None, "rec": media.recording_start(info),
                "rec_field": media.recording_field(info),
                "res": f"{vs.get('width')}×{vs.get('height')}" if vs.get("width") else "—",
                "case": Path(str(self.case.root)).name, "vs_index": vs.get("index"),
                "linear": media.is_raw_stream(info), "sig": self.state.file_sig}

    @staticmethod
    def _stamp_rows(ctx: dict, keys: list[str], i: int, free_text: str = "") -> list[tuple[str, str]]:
        from datetime import timedelta
        t = ctx["times"][i]
        rows = []
        for k in ops.order_stamp_keys(list(keys)):
            if k == "fotograma":
                rows.append(("Fotograma", f"{i}  (de 0 a {ctx['n'] - 1})"))
            elif k == "tiempo":
                rows.append(("Tiempo", f"{human_time(t)}  ({t:.6f} s)"))
            elif k == "pts":
                rows.append(("PTS", f"{t + ctx['st']:.6f} s"))
            elif k == "tipo":
                ft = ctx["types"][i] if i < len(ctx["types"]) else ""
                rows.append(("Tipo", (ft or "—") + (" · clave" if i in ctx["keys"] else "")))
            elif k == "repetido":
                near, exact = ctx["near"], ctx["exact"]
                if near is None or i >= len(near):
                    v = "sin analizar"
                elif exact[i]:
                    v = "IDÉNTICO al anterior (misma suma de control)"
                elif near[i]:
                    v = "REPETIDO (sin cambios apreciables)"
                else:
                    v = "no: imagen nueva"
                rows.append(("Repetido", v))
            elif k == "delta":
                tt = ctx["times"]
                j = i + 1
                while j < len(tt) and tt[j] <= t:
                    j += 1
                if j < len(tt):
                    v = f"{(tt[j] - t) * 1000:.3f} ms" + (" (hasta el siguiente tiempo distinto)" if j > i + 1 else "")
                else:  # último fotograma: el archivo no dice cuánto dura; no se inventa
                    v = "desconocida (último fotograma)"
                rows.append(("Duración Δ", v))
            elif k == "fecha" and ctx["rec"] is not None:
                d = ctx["rec"] + timedelta(seconds=t)
                zone = d.strftime("%z") if d.tzinfo else "zona horaria desconocida"
                rows.append(("Fecha metad.", d.strftime("%d/%m/%Y %H:%M:%S.") + f"{d.microsecond // 1000:03d}"
                             + f" {zone} ({ctx.get('rec_field') or 'metadatos'}, sin verificar)"))
            elif k == "camara":
                from ..services import telemetry
                try:
                    v = telemetry.load(ctx["src"]).text_at(t) or "sin datos de la cámara en este instante"
                except Exception as e:  # noqa: BLE001  (un dato opcional no impide exportar el fotograma)
                    v = f"no se han podido leer ({e})"
                rows.append(("Cámara", v))
            elif k == "archivo":
                rows.append(("Archivo", Path(ctx["src"]).name))
            elif k == "sha":
                rows.append(("SHA-256", ctx["sha"] or "—"))
            elif k == "resolucion":
                rows.append(("Resolución", ctx["res"]))
            elif k == "exportado":
                rows.append(("Exportado", datetime.now().astimezone().strftime("%d/%m/%Y %H:%M:%S %z")))
            elif k == "caso":
                rows.append(("Caso", ctx["case"]))
        if free_text:
            rows.append(("Nota", free_text))
        return rows
