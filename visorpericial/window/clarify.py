"""Aclarar una matrícula u otro detalle uniendo varios fotogramas. Parte de la ventana principal (ver mainwindow.py)."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QMessageBox

from .. import media, operations as ops
from ..media import human_time
from ..services import aspect


class ClarifyMixin:
    CLARIFY = "Aclarar matrícula o detalle"

    def clarify_plate(self):
        """Analizar › Aclarar matrícula o detalle (services/clarify.py). Parte del fotograma que se está viendo."""
        if not self._need_video() or not self._source_ok(self.CLARIFY):
            return
        self._pause_for_step()
        self._clarify_token = (self.state.path, self._gen)
        self._clarify_tries = 0
        self._clarify_when_settled()

    def _clarify_when_settled(self):
        if self._clarify_token != (self.state.path, self._gen) or getattr(self, "_closing", False):
            return
        if self._settled():
            self._clarify_open()
            return
        self._clarify_tries += 1
        if self._clarify_tries > 75:  # unos 3 s, como «Anotar»
            QMessageBox.information(self, self.CLARIFY, "El vídeo aún no ha llegado al fotograma pedido. Espere un momento y "
                                    "vuelva a intentarlo.")
            return
        QTimer.singleShot(40, self._clarify_when_settled)

    def _clarify_open(self):
        from ..services import clarify
        idx, info = self.state.index, self.state.info or {}
        i = self.current_frame()
        if not 0 <= i < len(idx):
            QMessageBox.information(self, self.CLARIFY, "Aún no se conoce la posición exacta del vídeo. Espere un momento y "
                                    "vuelva a intentarlo.")
            return
        old = getattr(self, "_clarify_dlg", None)
        if old is not None:
            if old.src.path == self.state.path and old.ref == i:
                old.raise_()
                old.activateWindow()
                return
            old.close()
        vs = media.main_video_stream(info) or {}
        # de los ajustes del visor solo el desentrelazado y el giro: los demás son para verlo, y aquí se parte del original
        chain = tuple(f for f in self.view_filter_chain(full=True) if f.startswith(("bwdif", "transpose")))
        size, stored = aspect.target(info, self.aspect), aspect.stored_size(info)
        par = (size[0] / stored[0]) / (size[1] / stored[1]) if size and stored else 1.0
        if int(self.rot.currentData() or 0) % 180:
            par = 1 / par
        notes = []
        if vs.get("field_order") in ("tt", "bb", "tb", "bt") and not self.deint.isChecked():
            notes.append("⚠ El vídeo está entrelazado: active antes «Desentrelazar» en el panel Imagen.")
        path, case = self.state.path, self.case
        ctx = {"sig": self.state.file_sig, "case": case, "par": par, "visible": self.view.visible_fraction(), "notes": notes,
               "start": media.start_time(info), "exact": bool(getattr(idx, "exact", False)), "token": self._clarify_token,
               "aspect": aspect.describe(info, self.aspect), "rebuilt": media.times_rebuilt(info)}
        src = clarify.Source(path, list(idx.times), vs.get("index"), media.is_raw_stream(info), chain, idx)

        def first(progress=None, cancelled=None):
            img = next(clarify.read_frames(src, i, 1, cancelled), None)
            if img is None:
                raise RuntimeError("No se ha podido leer este fotograma.")
            return img

        def done(img):
            if self._clarify_token != ctx["token"] or self.state.path != path or getattr(self, "_closing", False):
                return
            from ..dialogs.clarify_dialog import ClarifyDialog
            dlg = self._clarify_dlg = ClarifyDialog(self, src, i, img, ctx)
            dlg.destroyed.connect(lambda *_: setattr(self, "_clarify_dlg", None)
                                  if getattr(self, "_clarify_dlg", None) is dlg else None)
            dlg.show()

        self.tasks.start("Preparando el fotograma", first, on_done=done,
                         on_fail=lambda m: QMessageBox.warning(self, self.CLARIFY, m))

    def save_clarified(self, dlg):
        """Guarda el resultado, el fotograma suelto para comparar y una ficha, y lo anota en el registro."""
        from ..dialogs.ops_dialogs import finish, run_with_progress
        from ..dialogs.save import save_dialog
        from ..services import clarify, guard
        from ..state import SourceRef
        res, src, ctx = dlg.result, dlg.src, dlg.ctx
        if res is None:
            return
        case, stem = ctx["case"], Path(src.path).stem
        folder = case.sub("fotogramas")
        name = save_dialog(dlg, "Guardar la imagen aclarada", str(ops.unique_path(folder / f"{stem}_f{dlg.ref:06d}_aclarada.png")),
                           "Imagen PNG (*.png);;Imagen TIFF (*.tif)")
        if not name:
            return
        out = Path(name)
        if out.suffix.lower() not in (".png", ".tif", ".tiff"):
            out = ops.unique_path(out.with_name(out.name + ".png"))
        single = ops.unique_path(out.with_name(out.stem + "_un_fotograma" + out.suffix))
        try:
            guard.check_dest(out, [src.path])
        except Exception as e:  # noqa: BLE001 — es un original
            QMessageBox.warning(dlg, self.CLARIFY, str(e))
            return
        d = res["details"]
        t = src.times[dlg.ref]
        details = {**d, "tiempo": t, "pts": round(t + ctx["start"], 6), "pista": src.stream_index,
                   "indice": "exacto" if ctx["exact"] else "provisional", "filtros_antes_de_unir": list(src.filters),
                   "proporcion_del_pixel": round(ctx["par"], 5), "copia_de_comparacion": str(single)}
        if ctx["aspect"]:
            details["proporcion_del_video"] = ctx["aspect"]
        if ctx["rebuilt"]:
            details["tiempos"] = "reconstruidos: no los grabó la cámara"

        def done(r):
            used, left = d["fotogramas_unidos"], d["fotogramas_no_usados"]
            card = ops.unique_path(out.with_name(out.name + ".txt"))
            known = getattr(r, "hashes", None) or {}
            card.write_text("\n".join([
                "IMAGEN ACLARADA (COPIA DERIVADA) - no es un fotograma original",
                f"Imagen: {out.name}", f"SHA-256 imagen: {known.get(str(out)) or ops.outputs_with_hash([str(out)])[0]['sha256']}",
                f"Para comparar, un solo fotograma: {single.name}", f"Origen: {src.path}", f"SHA-256 origen: {r.src_sha}",
                f"Fotograma de referencia: {d['fotograma_de_referencia']}  ({human_time(t)}, {t:.6f} s)",
                f"Fotogramas unidos ({len(used)}): {', '.join(map(str, used))}",
                "Fotogramas no usados: " + ("; ".join(f"{k} ({v})" for k, v in left.items()) or "ninguno"),
                f"Método: {d['metodo']} de los fotogramas, alineados por correlación (Lucas-Kanade) e interpolación bicúbica",
                f"Esquinas de la zona en el fotograma de referencia (px): {d['esquinas_px']}",
                f"Enderezada: {'sí' if d['enderezada'] else 'no'}" + (f", proporción {d['proporcion']}" if d["proporcion"] else ""),
                f"Ampliación: {d['ampliacion']}   Nitidez: {d['nitidez_pct']} %   Contraste: "
                + (f"estirado entre {d['contraste_estirado_entre'][0]} y {d['contraste_estirado_entre'][1]}"
                   if d["contraste_estirado_entre"] else "sin cambiar"),
                f"Guardado: {datetime.now().astimezone().isoformat(timespec='seconds')}",
                "La posición de cada fotograma está en el registro de custodia del caso.", ""]), encoding="utf-8")
            r.outputs.append(str(card))
            finish(self, case, SourceRef(src.path, r.src_sha), "Imagen aclarada", r, details)

        run_with_progress(self, "Guardando la imagen aclarada", clarify.export, res, src, ctx["sig"], self.sha_of(src.path), out,
                          single, on_done=done)
