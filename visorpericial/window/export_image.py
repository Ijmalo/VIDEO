"""Exportar imágenes: el fotograma, las fotos, secuencias y la hoja de contactos. Parte de la ventana principal (ver
mainwindow.py)."""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QGridLayout, QLabel, QMessageBox,
                               QVBoxLayout)

from .. import APP_NAME, media, operations as ops
from ..dialogs.ops_dialogs import PhotoDialog, finish, run_with_progress
from ..dialogs.save import ask_dir, ask_file
from ..dialogs.tools_dialogs import ExportFrameDialog
from ..hashing import file_sig
from ..media import human_size, human_time
from ..services import aspect


class ExportImageMixin:
    # ================================================================== fotogramas
    def contact_sheet(self):
        from ..dialogs.f5_dialogs import ContactSheetDialog
        ContactSheetDialog(self).exec()

    def export_frame(self):
        if not self.state.path:
            return
        if self.state.is_image:
            self.export_photo_view()
            return
        self._export_frame_dialog()

    def export_frame_again(self):
        """Exporta el fotograma actual como el último de ESTE vídeo (mismas opciones y carpeta), sin preguntar.
        Si aún no se ha exportado ninguno de este vídeo, o su carpeta ya no existe, pregunta como siempre."""
        if not self.state.path:
            return
        if self.state.is_image:
            self.export_photo_view()
            return
        self._export_frame_dialog(repeat=True)

    def _export_frame_dialog(self, repeat: bool = False):
        if not self._need_video():
            return
        # Se fija UNA sola vez qué fotograma se exporta (en pausa), antes de mostrar el diálogo: el
        # número del título, el del archivo y los píxeles corresponden siempre al mismo instante.
        self._pause_for_step()
        idx = self.state.index
        i = self.current_frame()
        if not (0 <= i < len(idx)):
            QMessageBox.information(self, "Exportar fotograma", "Aún no se conoce la posición exacta del vídeo. "
                                                                "Espere un momento y vuelva a intentarlo.")
            return
        if not self._source_ok("Exportar fotograma"):
            return
        t, gap, exact_idx = idx.times[i], idx.seek_gap(i), bool(getattr(idx, "exact", False))
        skip = idx.tie_skip(i)
        st_ctx = self._stamp_context(None, idx)  # instantánea única, antes del diálogo
        chain = self.view_filter_chain(full=True)
        info, choice = self.state.info or {}, self.aspect
        size = aspect.target(info, choice)  # tamaño con la proporción corregida; None = no hace falta
        prev = self._frame_export_prefs.get(self.state.path) if repeat else None
        if prev is not None and not Path(prev["folder"]).is_dir():
            prev = None  # la carpeta de la vez anterior ya no existe: se pregunta
        if prev is None:
            dlg = ExportFrameDialog(i, self, adjusted=bool(chain), size=size,
                                    has_date=media.recording_start(self.state.info or {}) is not None)
            if not dlg.exec():
                return
            if self.state.index is not idx:
                QMessageBox.information(self, "Exportar fotograma",
                                        "Mientras estaba abierto el diálogo terminó el análisis y el índice de "
                                        "fotogramas ha cambiado. Para que la imagen, su número y sus datos "
                                        "coincidan, vuelva a pulsar Exportar fotograma. No se ha exportado nada.")
                return
            opts = {"fmt": dlg.fmt.currentText(), "annotate": dlg.annotate.isChecked(),
                    "st_keys": dlg.stamp_opts.fields(), "st_pos": dlg.stamp_opts.position(),
                    "st_text": dlg.stamp_opts.free_text(), "enhanced": dlg.enhanced.isChecked(),
                    "aspect": dlg.aspect.isChecked()}
        else:
            opts = prev
        if not opts.get("aspect", True):
            size = None
        asp_desc = aspect.describe(info, choice) if size else ""
        fmt, annotate = opts["fmt"], opts["annotate"]
        st_keys, st_pos, st_text = opts["st_keys"], opts["st_pos"], opts["st_text"]
        chain = self.view_filter_chain(full=True, size=size) if opts["enhanced"] and chain else []
        adj_desc = self._adjust_description(full=True) if chain else ""
        if chain and asp_desc:
            adj_desc += f", {asp_desc}"
        ext = ops.IMAGE_FORMATS[fmt]
        case = self.case  # el caso se fija al lanzar: el registro va siempre al caso de origen
        name = f"{Path(self.state.path).stem}_f{i:06d}{ext}"
        if prev is not None:
            out = ops.unique_path(Path(prev["folder"]) / name)  # nunca escribe encima de uno anterior
        else:
            out = ask_file(self, case.sub("fotogramas") / name, "Guardar fotograma", [self.state.path])
        if out is None:
            return
        self._frame_export_prefs[self.state.path] = {**opts, "folder": str(out.parent)}
        vs = media.main_video_stream(self.state.info or {}) or {}
        src, sha0 = self.state.path, self.sha_of(self.state.path)

        def done(res):
            from ..hashing import sha256
            from ..state import SourceRef
            sha = res.src_sha
            hashes = getattr(res, "hashes", None) or {}
            stamp = datetime.now().astimezone().isoformat(timespec='seconds')
            sidecar = ops.unique_path(out.with_suffix(out.suffix + ".txt"))
            sidecar.write_text(
                f"Origen: {src}\nSHA-256 origen: {sha}\nFotograma: {i}\n"
                f"Tiempo: {human_time(t)} ({t:.6f} s)\nPTS (como ffprobe): {t + st_ctx['st']:.6f} s\n"
                f"Imagen: {out.name}\nSHA-256 imagen: {hashes.get(str(out))}\n"
                f"Exportado: {stamp}\n"
                f"Numeración: {'índice exacto' if exact_idx else 'índice provisional (análisis sin terminar)'}\n"
                f"Fotograma original decodificado, sin ajustes de imagen\n"
                + (f"Color: {res.notes}\n" if res.notes else ""), encoding="utf-8")
            res.outputs.append(str(sidecar))
            st_ctx["sha"] = sha
            to_stamp = []  # (imagen, copia, datos, título)
            square = getattr(res, "square", None)  # copia con la proporción corregida
            if annotate:
                # los datos se imprimen en la imagen que se ve bien; el fotograma tal cual queda siempre limpio
                to_stamp.append((square or str(out), ops.unique_path(out.with_name(out.stem + "_con_datos.png")),
                                 self._stamp_rows(st_ctx, st_keys, i, st_text)
                                 + ([("Proporción", f"corregida a {size[0]}×{size[1]}")] if square else []),
                                 f"{APP_NAME} · fotograma {i}"))
            details = {"fotograma": i, "tiempo": t, "pts": round(t + st_ctx["st"], 6), "pista": vs.get("index"),
                       "indice": "exacto (todos los fotogramas decodificados)" if exact_idx
                       else "provisional (tiempos de paquete; el análisis aún no había terminado)"}
            if skip:
                details["mismo_pts_que_anteriores"] = skip
            if linear:
                details["extraccion"] = "por número de orden desde el principio (flujo sin contenedor)"
            if res.notes:
                details["color"] = res.notes
            if annotate:
                details.update(datos_impresos=st_keys, posicion_datos=st_pos, nota_impresa=st_text or None)
            if square:
                side3 = ops.unique_path(Path(square + ".txt"))
                side3.write_text(
                    f"COPIA CON LA PROPORCIÓN CORREGIDA (derivada) - no son los píxeles originales\n"
                    f"Original: {out.name}\nOrigen: {src}\nSHA-256 origen: {sha}\nFotograma: {i}\n"
                    f"Tiempo: {human_time(t)} ({t:.6f} s)\nImagen: {Path(square).name}\n"
                    f"SHA-256 imagen: {hashes.get(square)}\nExportado: {stamp}\n"
                    f"Cambio: {asp_desc}\nFiltros FFmpeg: {','.join(aspect.filters(size))}\n", encoding="utf-8")
                res.outputs.append(str(side3))
                details.update(copia_proporcion=square, proporcion=asp_desc)
            enh = getattr(res, "enhanced", None)
            if enh:
                side2 = ops.unique_path(Path(enh + ".txt"))
                side2.write_text(
                    f"COPIA DERIVADA (MEJORADA) - no es el fotograma original\n"
                    f"Original: {out.name}\nOrigen: {src}\nSHA-256 origen: {sha}\nFotograma: {i}\n"
                    f"Tiempo: {human_time(t)} ({t:.6f} s)\nImagen: {Path(enh).name}\n"
                    f"SHA-256 imagen: {hashes.get(enh)}\n"
                    f"Exportado: {stamp}\n"
                    f"Ajustes de imagen: {adj_desc}\nFiltros FFmpeg (en este orden): {','.join(chain)}\n"
                    f"Calculada con FFmpeg a partir del fotograma original; puede diferir ligeramente de lo que "
                    f"muestra la pantalla, que usa la tarjeta gráfica.\n", encoding="utf-8")
                res.outputs.append(str(side2))
                details.update(copia_mejorada=enh, ajustes=adj_desc, filtros=chain)
                if annotate:
                    to_stamp.append((enh, ops.unique_path(Path(enh).with_name(Path(enh).stem + "_con_datos.png")),
                                     self._stamp_rows(st_ctx, st_keys, i, st_text) + [("Ajustes", adj_desc)],
                                     f"{APP_NAME} · COPIA MEJORADA (derivado) · fotograma {i}"))

            def end(_r=None):
                finish(self, case, SourceRef(src, sha), "Exportación de fotograma", res, details)
            if not to_stamp:
                return end()

            # imprimir los datos en un fotograma 4K tarda de 0,4 a 1 s: fuera del hilo de la interfaz, que se
            # quedaba parada (0.13.4)
            def stamp_all(progress=None, cancelled=None):
                for img, dst, rows, title in to_stamp:
                    ops.stamp_image(img, dst, rows, st_pos, title)
                    res.outputs.append(str(dst))
                    res.hashes = {**hashes, **(getattr(res, "hashes", None) or {}), str(dst): sha256(str(dst))}

            def failed(msg):
                # el fotograma ya está exportado: se registra igualmente y se avisa
                res.notes = (res.notes + "\n" if res.notes else "") + f"⚠ No se pudieron imprimir los datos: {msg}"
                end()
            self.tasks.start("Imprimiendo los datos en la copia", stamp_all, on_done=end, on_fail=failed)

        sig, linear = st_ctx["sig"], st_ctx["linear"]

        def job(progress=None, cancelled=None):
            from ..hashing import sha256
            ops.check_source(src, sig)
            made = []
            try:
                res = ops.export_frame(src, out, t, gap, vs.get("index"), skip=skip, ordinal=i, linear=linear)
                made += res.outputs
                if size:
                    sq = ops.unique_path(out.with_name(out.stem + "_proporcion" + out.suffix))
                    r3 = ops.export_frame(src, sq, t, gap, vs.get("index"), aspect.filters(size), skip=skip, ordinal=i,
                                          linear=linear)
                    made.append(str(sq))
                    res.outputs.append(str(sq))
                    res.command = list(res.command) + [";"] + list(r3.command)
                    res.square = str(sq)
                if chain:
                    enh = ops.unique_path(out.with_name(out.stem + "_mejorado" + out.suffix))
                    r2 = ops.export_frame(src, enh, t, gap, vs.get("index"), chain, skip=skip, ordinal=i,
                                          linear=linear)
                    made.append(str(enh))
                    res.outputs.append(str(enh))
                    res.command = list(res.command) + [";"] + list(r2.command)
                    res.enhanced = str(enh)
                # si la huella del original aún se estaba calculando, se calcula aquí (en segundo plano):
                # la ficha y el registro nunca quedan con «SHA-256 origen: None»
                res.src_sha = sha0 or sha256(src)
                ops.check_source(src, sig)  # el original no ha cambiado mientras se extraía
            except BaseException:
                for f in made:
                    Path(f).unlink(missing_ok=True)
                raise
            return res

        # siempre por procesador (píxeles exactos): se registra como pericial
        run_with_progress(self, f"Exportando fotograma {i}", ops.in_mode(job, "pericial"), on_done=done)

    def export_sequence(self):
        """Exportar fotogramas como imágenes: el vídeo entero o el tramo marcado, cada imagen con su nº
        de fotograma y su marca de tiempo en el nombre, más un índice CSV con tiempos y huellas.
        Todo se escribe en una carpeta oculta «.<nombre>.en_curso» que solo se renombra a su nombre final
        si la exportación termina bien: si se cancela o falla, se borra entera y no queda nada a medias."""
        if not self._need_video():
            return
        from ..dialogs.tools_dialogs import FramesExportDialog
        if not self._source_ok("Exportar fotogramas"):
            return
        idx = self.state.index
        r = self._range()
        st_ctx = self._stamp_context(None, idx)  # instantánea única, antes del diálogo
        info, choice = self.state.info or {}, self.aspect
        size = aspect.target(info, choice)  # tamaño con la proporción corregida; None = no hace falta
        dlg = FramesExportDialog(len(idx), r, self, has_date=media.recording_start(info) is not None, size=size)
        if not dlg.exec():
            return
        if self.state.index is not idx:
            QMessageBox.information(self, "Exportar fotogramas",
                                    "Mientras estaba abierto el diálogo terminó el análisis y el índice de "
                                    "fotogramas ha cambiado. Para que las imágenes, sus números y sus datos "
                                    "coincidan, vuelva a pulsar Exportar fotogramas. No se ha exportado nada.")
            return
        a, b = (r if (dlg.scope() == "tramo" and r) else (0, len(idx) - 1))
        n = b - a + 1
        out_mode = dlg.mode()  # limpias / datos / ambas
        size = size if dlg.aspect.isChecked() else None
        if n > 3000 and QMessageBox.question(
                self, "Exportar fotogramas", f"Se van a crear {n} imágenes"
                + (" (y otras tantas con los datos impresos)" if out_mode == "ambas" else "")
                + ". Puede tardar y ocupar mucho espacio. ¿Continuar?") != QMessageBox.Yes:
            return
        ext = ops.IMAGE_FORMATS[dlg.fmt.currentText()]
        st_keys, st_pos, st_text = dlg.stamp_opts.fields(), dlg.stamp_opts.position(), dlg.stamp_opts.free_text()
        stem = Path(self.state.path).stem
        case = self.case
        base = ask_dir(self, case.sub("fotogramas"), f"¿Dónde guardar los {n} fotogramas? (se creará una subcarpeta)")
        if base is None:
            return
        whole = (a, b) == (0, len(idx) - 1)
        out_name = f"{stem}_todos_f{a:06d}-f{b:06d}" if whole else f"{stem}_f{a:06d}-f{b:06d}"
        src, sha0 = self.state.path, self.sha_of(self.state.path)
        snap_times = st_ctx["times"][a:b + 1]
        exact_idx = st_ctx["exact_idx"]
        t_a, t_b, gap, skip = idx.times[a], idx.times[b], idx.seek_gap(a), idx.tie_skip(a)
        vs_index, sig, linear = st_ctx["vs_index"], st_ctx["sig"], st_ctx["linear"]
        st_ext = ext if ext in (".png", ".jpg", ".tiff") else ".png"  # formatos que se pueden escribir con texto
        sanitize = ops.SANITIZE

        def job(progress=None, cancelled=None):
            import shutil as _sh
            import uuid as _uuid
            from ..hashing import sha256
            ops.check_source(src, sig)
            st_ctx["sha"] = sha0 or sha256(src)
            work = Path(base) / f".{out_name}.en_curso_{_uuid.uuid4().hex[:8]}"
            work.mkdir(parents=True)
            try:
                # «solo con datos»: los fotogramas limpios se sacan a una subcarpeta de trabajo y se quitan
                clean_dir = work / "limpias_trabajo" if out_mode == "datos" else work
                clean_dir.mkdir(exist_ok=True)
                both = bool(size) and out_mode != "datos"  # dos pasadas: las imágenes tal cual y las corregidas
                part = (0.6 if out_mode != "limpias" else 0.9) / (2 if both else 1)
                sub = (lambda v: progress(part * v)) if progress else None
                # «solo con datos» no entrega las imágenes tal cual: se sacan ya corregidas
                res = ops.export_sequence(src, clean_dir, stem, ext, t_a, t_b, a, gap, sub, cancelled, count=n,
                                          times=snap_times, stream_index=vs_index, skip=skip, linear=linear,
                                          filters=aspect.filters(size) if out_mode == "datos" else None)
                squared = []
                if both:
                    sq_dir = work / "proporcion_corregida"
                    sq_dir.mkdir()
                    sub2 = (lambda v: progress(part * (1 + v))) if progress else None
                    r2 = ops.export_sequence(src, sq_dir, stem, ext, t_a, t_b, a, gap, sub2, cancelled, count=n,
                                             times=snap_times, stream_index=vs_index, skip=skip, linear=linear,
                                             filters=aspect.filters(size))
                    squared = r2.outputs
                    res.command = list(res.command) + [";"] + list(r2.command)
                stamped = []
                if out_mode != "limpias":
                    sd = work if out_mode == "datos" else work / "con_datos"
                    sd.mkdir(exist_ok=True)
                    extra = [("Proporción", f"corregida a {size[0]}×{size[1]}")] if size else []
                    for k, f in enumerate(squared or res.outputs):
                        if cancelled and cancelled():
                            raise RuntimeError("Operación cancelada")
                        o = sd / (Path(f).stem + ("" if out_mode == "datos" else "_datos") + st_ext)
                        ops.stamp_image(f, o, self._stamp_rows(st_ctx, st_keys, a + k, st_text) + extra,
                                        st_pos, f"{APP_NAME} · fotograma {a + k}")
                        stamped.append(str(o))
                        if progress and k % 20 == 0:
                            progress(0.6 + 0.3 * k / max(1, len(res.outputs)))
                ops.check_source(src, sig)  # el origen no ha cambiado mientras se extraía
                if sanitize:
                    # antes del índice CSV: las huellas que recoge son las de las imágenes ya limpias
                    clean = ops.sanitize_result(ops.Result(list(res.outputs) + squared + stamped, ""))
                    res.sanitized, res.notes = True, ((res.notes + "\n") if res.notes else "") + clean.notes
                csv_path = work / f"{stem}_indice_fotogramas.csv"
                if out_mode == "datos":
                    ops.write_frame_index(csv_path, list(range(a, b + 1)), snap_times, stamped, None, None,
                                          st_ctx["st"])
                    _sh.rmtree(clean_dir, ignore_errors=True)
                    outs = stamped + [str(csv_path)]
                else:
                    ops.write_frame_index(csv_path, list(range(a, b + 1)), snap_times, res.outputs, None, stamped,
                                          st_ctx["st"])
                    outs = res.outputs + squared + stamped + [str(csv_path)]
                # publicar: la carpeta de trabajo pasa a tener su nombre definitivo de una vez
                final = ops.unique_path(Path(base) / out_name)
                os.replace(work, final)
            except BaseException:
                _sh.rmtree(work, ignore_errors=True)
                raise
            res.outputs = [str(final / Path(o).relative_to(work)) for o in outs]
            res.src_sha = st_ctx["sha"]
            return res

        def done(res):
            from ..state import SourceRef
            details = {"desde": a, "hasta": b, "fotogramas": n, "alcance": "vídeo entero" if whole else "tramo",
                       "pista": vs_index, "pts_primero": round(t_a + st_ctx["st"], 6),
                       "imagenes": {"limpias": "limpias", "datos": "con los datos impresos",
                                    "ambas": "limpias y con los datos impresos"}[out_mode],
                       "datos_impresos": st_keys if out_mode != "limpias" else [],
                       "posicion_datos": st_pos if out_mode != "limpias" else "",
                       "indice": "exacto" if exact_idx else "provisional (análisis sin terminar)"}
            if size:
                details["proporcion"] = aspect.describe(info, choice)
            if out_mode != "limpias":
                details["nota_impresa"] = st_text or None
            if skip:
                details["mismo_pts_que_anteriores"] = skip
            if linear:
                details["extraccion"] = "por número de orden desde el principio (flujo sin contenedor)"
            finish(self, case, SourceRef(src, res.src_sha), "Exportación de fotogramas", res, details)

        # siempre por procesador (píxeles exactos): se registra como pericial
        run_with_progress(self, f"Exportando {n} fotogramas", ops.in_mode(job, "pericial"), on_done=done)

    # ================================================================== fotos
    def photo_contents(self):
        """Vídeo de una Live Photo o de una foto en movimiento, ráfagas, pares 3D, páginas y mapas de profundidad."""
        path = self.state.path
        if not path or not self.state.is_image:
            return
        from ..services import embedded
        from ..state import SourceRef
        case, sig = self.case, file_sig(path)

        def ask(c):
            if self.state.path != path:
                return
            if not c:
                QMessageBox.information(self, "Contenido de la foto", "\n".join(
                    ["Esta foto no lleva dentro ningún vídeo ni otras imágenes, y no hay un .MOV de Live Photo con su "
                     "mismo nombre en la carpeta."] + c.notes))
                return
            found = []
            if c.live:
                found.append(f"• Live Photo de iPhone: su vídeo es «{Path(c.live).name}», en la misma carpeta.")
            if c.video:
                found.append(f"• Foto en movimiento: un vídeo de {human_size(c.video[1])} dentro de la foto.")
            if c.images > 1:
                found.append(f"• {c.images} imágenes en el mismo archivo.")
            if c.depth:
                found.append("• Mapa de profundidad (modo retrato).")
            box = QMessageBox(QMessageBox.Information, "Contenido de la foto", "\n".join(found), QMessageBox.NoButton, self)
            live = box.addButton("Abrir el vídeo de la Live Photo", QMessageBox.ActionRole) if c.live else None
            ext = None
            if c.video or c.images > 1 or c.depth:
                box.setInformativeText("Al extraer, el vídeo se copia idéntico y las imágenes salen en PNG, en la carpeta "
                                       "del caso. El original no se toca.")
                ext = box.addButton("Extraer", QMessageBox.AcceptRole)
            box.addButton("Cerrar", QMessageBox.RejectRole)
            box.exec()
            if live is not None and box.clickedButton() is live:
                self.open_file(c.live)
            elif ext is not None and box.clickedButton() is ext:
                run_with_progress(self, "Extrayendo el contenido de la foto", job, c, on_done=done)

        def job(c, progress=None, cancelled=None):
            ops.check_source(path, sig)
            return embedded.extract(path, case.sub("fotos"), c, progress, cancelled)

        def done(res):
            finish(self, case, SourceRef(path, self.sha_of(path)), "Extracción del contenido de una foto", res, {})
            videos = [o for o in res.outputs if o.endswith(".mp4")]
            if videos and self.state.path == path:
                self.open_file(videos[0])
        self.tasks.start("Examinando la foto", lambda progress=None, cancelled=None: embedded.inspect(path), on_done=ask)

    def export_photo_view(self, zone: bool = False):
        """Exporta la foto con los ajustes, el giro y (opcional) solo la zona ampliada."""
        if not self.state.path or not self.state.is_image:
            return
        frac = self.view.visible_fraction()
        filters = self.view_filter_chain()
        rot = int(self.rot.currentData() or 0)
        d = QDialog(self)
        d.setWindowTitle("Exportar foto")
        lay = QVBoxLayout(d)
        fmt = QComboBox()
        fmt.addItems(list(ops.IMAGE_FORMATS))
        fmt.setCurrentIndex(int(self.settings.value("photo_exp_fmt", 0)))
        g = QGridLayout()
        g.addWidget(QLabel("Formato:"), 0, 0)
        g.addWidget(fmt, 0, 1)
        lay.addLayout(g)
        c_adj = QCheckBox("Aplicar los ajustes de imagen" + ("" if filters else " (no hay ninguno)"))
        c_adj.setChecked(bool(filters))
        c_adj.setEnabled(bool(filters))
        c_rot = QCheckBox(f"Aplicar el giro de la vista ({rot}°)" if rot else "Giro: ninguno")
        c_rot.setChecked(bool(rot))
        c_rot.setEnabled(bool(rot))
        c_zone = QCheckBox("Solo la zona ampliada que se ve en pantalla" if frac else
                           "Solo la zona ampliada (amplíe primero con la rueda o el recuadro)")
        c_zone.setEnabled(bool(frac))
        c_zone.setChecked(bool(frac) and zone)
        for c in (c_adj, c_rot, c_zone):
            lay.addWidget(c)
        note = QLabel("Se crea una copia nueva; el original no se modifica. Junto a la copia se guarda un "
                      ".txt con la huella del original y lo que se ha aplicado.")
        note.setObjectName("muted")
        note.setWordWrap(True)
        lay.addWidget(note)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        lay.addWidget(bb)
        ok = d.exec()
        d.deleteLater()
        if not ok:
            return
        self.settings.setValue("photo_exp_fmt", fmt.currentIndex())
        ext = ops.IMAGE_FORMATS[fmt.currentText()]
        use_f = filters if c_adj.isChecked() else []
        use_r = rot if c_rot.isChecked() else 0
        use_c = frac if c_zone.isChecked() else None
        tag = "_vista" + ("_zona" if use_c else "")
        src = self.state.path
        out = ask_file(self, self.case.sub("fotos") / f"{Path(src).stem}{tag}{ext}", "Guardar foto", [src])
        if out is None:
            return
        view = self.state.view_path or src
        sha = self.state.sha256
        applied = (["ajustes: " + ", ".join(use_f)] if use_f else []) + ([f"giro {use_r}°"] if use_r else []) + \
                  ([f"zona {use_c[0]:.3f},{use_c[1]:.3f} – {use_c[2]:.3f},{use_c[3]:.3f} (fracciones)"] if use_c else [])

        case = self.case

        def done(res):
            from ..state import SourceRef
            sha_ = res.src_sha
            side = ops.unique_path(out.with_suffix(out.suffix + ".txt"))
            side.write_text(f"Origen: {src}\nSHA-256 origen: {sha_}\nImagen: {out.name}\n"
                            f"SHA-256 imagen: {(getattr(res, 'hashes', None) or {}).get(str(out))}\n"
                            f"Exportado: {datetime.now().astimezone().isoformat(timespec='seconds')}\n"
                            f"Aplicado: {'; '.join(applied) or 'nada (imagen original decodificada)'}\n",
                            encoding="utf-8")
            res.outputs.append(str(side))
            finish(self, case, SourceRef(src, sha_), "Exportación de foto tal como se ve", res,
                   {"aplicado": applied})

        reduced, tmp = bool(self.state.view_full), self.tmp

        def job(progress=None, cancelled=None):
            # con fotos enormes la vista es una copia reducida: se exporta desde la resolución completa
            from ..hashing import sha256
            base = ops.full_res_view(src, tmp) if reduced else view
            res = ops.export_image_view(base, out, use_f, use_r, use_c, progress, cancelled)
            res.src_sha = sha or sha256(src)  # nunca «SHA-256 origen: None»
            return res
        run_with_progress(self, "Exportando foto", job, on_done=done)

    def strip_photo_meta(self, only_gps: bool):
        if not self.state.path or not self.state.is_image:
            return
        src = self.state.path
        tag = "_sin_gps" if only_gps else "_sin_metadatos"
        out = ask_file(self, self.case.sub("fotos") / f"{Path(src).stem}{tag}{Path(src).suffix}",
                       "Guardar copia sin " + ("ubicación" if only_gps else "metadatos"), [src])
        if out is None:
            return
        run_with_progress(self, "Quitando metadatos",
                          lambda progress=None, cancelled=None: ops.strip_metadata(src, out, only_gps),
                          on_done=lambda res, _s=self.state.source(): finish(self, self.case, _s,
                                                     "Copia sin ubicación" if only_gps else "Copia sin metadatos",
                                                     res, {"pixeles": "idénticos al original"}))

    def photos(self):
        initial = [self.state.path] if self.state.is_image and self.state.path else []
        PhotoDialog(self.case, initial, self).exec()
