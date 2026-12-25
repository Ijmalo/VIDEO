"""Lo que se calcula de cada documento en segundo plano: datos, huella, índice y análisis. Parte de la ventana
principal (ver mainwindow.py)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QMessageBox

from .. import geo, media, operations as ops, tools
from ..dialogs.ops_dialogs import run_with_progress
from ..hashing import file_hashes, file_sig
from ..media import human_size, human_time
from ..ui import theme
from ..ui.feedback import toast


class DocJobsMixin:
    # ================================================================== trabajos del documento (F1)
    @property
    def _S(self):
        from ..services import scheduler
        return scheduler

    def _doc_tag(self):
        return ("doc", self.state.path, self._gen)

    def _new_generation(self):
        """Nuevo documento visible: se cancelan los trabajos pendientes o en marcha de los anteriores
        (sondeos, índices, huellas, análisis, miniaturas) y se detienen sus procesos."""
        self._gen += 1
        keep = self._doc_tag()
        self.sched.cancel(lambda t: isinstance(t.tag, tuple) and t.tag and t.tag[0] == "doc" and t.tag != keep)
        self._hash_ticket = self._ana_ticket = None
        self.ana_bar.hide()
        self.hash_bar.hide()

    def _submit_doc(self, fn, *args, priority, name, on_done=None, on_fail=None, on_progress=None,
                    delay_ms: int = 0):
        """Trabajo ligado al documento visible: si al terminar ya se ve otro, o la ventana se
        ha cerrado (y con ella el reproductor), el resultado se descarta."""
        tag = self._doc_tag()

        def ok(res, tag=tag):
            if tag == self._doc_tag() and on_done and not getattr(self, "_closing", False):
                on_done(res)

        def ko(msg, tag=tag):
            if tag == self._doc_tag() and on_fail and not getattr(self, "_closing", False):
                on_fail(msg)
        return self.sched.submit(fn, *args, priority=priority, tag=tag, name=name, on_done=ok, on_fail=ko,
                                 on_progress=(lambda v, tag=tag: tag == self._doc_tag() and on_progress(v))
                                 if on_progress else None, delay_ms=delay_ms)

    def _dwell_ms(self, kind: str) -> int:
        """Cuánto esperar sobre un archivo antes de lanzar cada trabajo secundario (navegar deprisa no
        lanza nada). En la modalidad Análisis se lanza casi enseguida."""
        if self.modality == "analisis":
            return {"hash": 350, "index": 0, "meta": 350, "strip": 350, "analysis": 350}[kind]
        return {"hash": 2000, "index": 350, "meta": 600, "strip": 1000, "analysis": 0}[kind]

    def _schedule_hash(self, now: bool = False):
        st = self.state
        if not st.path or st.hashes:
            return
        t = getattr(self, "_hash_ticket", None)
        if t is not None and not t.cancelled and not t.finished:
            if not now or t.running:
                return
            t.cancel()  # estaba esperando: se lanza ya, con prioridad de petición expresa
        self.hash_lbl.setText("calculando…" if now or self.modality == "analisis" else
                              "pendiente: se calcula al quedarse en el archivo")
        path, case = st.path, self.case

        def started_progress(v):
            self.hash_bar.show()
            self.hash_bar.setValue(int(v * 100))
        self._hash_ticket = self._submit_doc(
            file_hashes, path, priority=self._S.EXPLICIT if now else self._S.BACKGROUND, name="huella",
            delay_ms=0 if now else self._dwell_ms("hash"),
            on_done=lambda h, p=path, c=case: self._hash_done(h, p, c),
            on_progress=started_progress, on_fail=lambda m: self.hash_lbl.setText("Error: " + m))

    def _auto_hash(self):
        """Al abrir un archivo: en Pericial la huella se calcula sola; en Ver y Editar no se lee el archivo
        entero en segundo plano (se calcula al exportar, al verificar o al pasar a Pericial)."""
        if self.modality == "analisis":
            self._schedule_hash()
        elif self.state.path and not self.state.hashes:
            t = getattr(self, "_hash_ticket", None)
            if t is None or t.cancelled or t.finished:
                self.hash_lbl.setText("se calcula al exportar o en modo Pericial")

    def _request_meta(self, delay_ms: int | None = None):
        """Metadatos ampliados (ExifTool) del archivo visible, si faltan y no están ya pedidos."""
        st = self.state
        if not st.path or st.exif is not None or st.gps is not None:
            return
        if any(t.name == "metadatos" for t in self.sched.pending(self._doc_tag())):
            return
        self._submit_doc(self._meta_job, st.path, st.info, st.is_image, priority=self._S.OPPORTUNISTIC,
                         name="metadatos", delay_ms=self._dwell_ms("meta") if delay_ms is None else delay_ms,
                         on_done=self._meta_done)

    def ensure_hash(self):
        """Una operación va a necesitar la huella: si aún no está, se calcula ya."""
        self._schedule_hash(now=True)

    @staticmethod
    def _probe_job(path, progress=None, cancelled=None):
        """Ficha básica: ffprobe y, en fotos, la orientación y datos EXIF que lee Pillow (rápido)."""
        try:
            info = media.probe(path)
        except Exception as e:  # noqa: BLE001
            info = {"error": str(e)}
        image = media.is_image(path) or media.probe_says_image(info)
        if not image:
            from ..services import dvr
            try:
                found = dvr.inspect(path, info)
            except Exception:  # noqa: BLE001  (la detección nunca debe impedir abrir un archivo)
                found = None
            if found is not None:
                info = {**(info or {}), "_dvr": found}
        basic = ops.pillow_exif(path) if image else None
        if image and basic is not None:
            from ..services import embedded
            if embedded.find_live(path):
                basic["Vídeo asociado"] = "Live Photo: archivo .MOV con el mismo nombre"
            elif Path(path).suffix.lower() in embedded.MOTION_EXTS and embedded.find_video(path):
                basic["Vídeo asociado"] = "Foto en movimiento: lleva un vídeo dentro"
        return path, info, basic

    @staticmethod
    def _meta_job(path, info, image, progress=None, cancelled=None):
        """Metadatos ampliados (exiftool) y ubicación: no hacen falta para ver el archivo."""
        exif = tools.exiftool_json(path)
        try:
            gps = geo.locate(path, info, image)
        except Exception:
            gps = None
        return path, exif, gps

    @staticmethod
    def _index_job(path, info, progress=None, cancelled=None):
        """Índice de paquetes (rápido, provisional) y, si ya se analizó antes este mismo archivo, el
        análisis guardado en la caché (se reconoce por tamaño, fecha y muestras del contenido)."""
        from ..services import cache
        fp = cache.sample_fingerprint(path)
        an = cache.load("analisis", path, fp)
        if an:
            a = cache.analysis_from_dict(an)
            return path, a.to_index(), a
        d = cache.load("paquetes", path, fp)
        if d:
            return path, cache.index_from_dict(d), None
        idx = media.packet_index(path, info)
        if fp and cache.sample_fingerprint(path) == fp and len(idx):
            cache.save("paquetes", path, fp, cache.index_to_dict(idx))
        return path, idx, None

    @staticmethod
    def _analysis_job(path, info, progress=None, cancelled=None):
        from ..services import cache
        fp = cache.sample_fingerprint(path)
        a = media.analyze_frames(path, info, progress=progress, cancelled=cancelled)
        if not a.cancelled and fp and cache.sample_fingerprint(path) == fp:
            cache.save("analisis", path, fp, cache.analysis_to_dict(a))
        return a

    def _probe_done(self, res):
        path, info, basic = res
        found = info.pop("_dvr", None) if info else None
        if path != self.state.path:
            return
        if found is not None:
            # sin ficha: lo que FFmpeg cree leer aquí no es de fiar, y al volver a la pestaña se examina otra vez
            self.state.info = None
            self._update_file_meta()
            self._show_unreadable()
            self.state.changed.emit()
            self.offer_dvr(path, found)
            return
        self._bases.pop(path, None)  # se vuelve a leer: el archivo puede haber cambiado
        self.state.info = info if info and "error" not in info else None
        self._apply_aspect()  # ya se sabe el tamaño y la forma del píxel
        self.state.exif_basic = basic
        if not self.state.is_image and media.probe_says_image(self.state.info):
            # Sin extensión conocida, pero FFmpeg dice que es una imagen: pasar a modo foto.
            self.state.is_image = True
            self.state.index = media.FrameIndex()
            self._apply_mode()
        if self.state.is_image:
            QTimer.singleShot(200, self._photo_bar_update)
        self._update_file_meta()
        self.state.changed.emit()
        ps = getattr(self, "_pending_start", None)
        self._pending_start = None
        dur = media.fnum((self.state.info or {}).get("format", {}).get("duration"))
        if isinstance(ps, (int, float)) and dur and ps > dur:
            toast(self, "Archivo más corto", f"Este archivo dura {human_time(dur)}: se muestra su final en lugar de "
                                             f"{human_time(ps)}.", level="accent")
        if info and "error" in info and not self.state.is_image:
            self._show_unreadable()
            QMessageBox.warning(self, "Abrir", "FFmpeg no reconoce este archivo:\n" + info["error"])
            return
        self._after_probe()

    def _after_probe(self, restoring: bool = False):
        """Trabajos secundarios del documento, cada uno tras su espera (ver _dwell_ms)."""
        st = self.state
        if not st.path:
            return
        video = not st.is_image and st.info and media.main_video_stream(st.info)
        # En Ver no se lanza ExifTool al abrir: la ficha y el panel Archivo están ocultos. Se pide al pasar a
        # Editar o Pericial, o al abrir la ficha técnica (N-01).
        if getattr(self, "ui_mode", "pericial") != "ver":
            self._request_meta()
        if not video:
            self._update_status_chips()
            return
        if not len(st.index) and not st.analysis:
            self._submit_doc(self._index_job, st.path, st.info, priority=self._S.BACKGROUND, name="índice",
                             delay_ms=self._dwell_ms("index"), on_done=self._index_done)
        elif self.modality == "analisis" and st.analysis is None and not st.analysis_error:
            self._start_analysis(st.path)
        self._start_strip(delay_ms=self._dwell_ms("strip"))
        self._update_status_chips()

    def _meta_done(self, res):
        path, exif, gps = res
        if path != self.state.path:
            return
        self.state.exif = exif
        self.state.gps = gps
        self._show_gps()
        self.state.changed.emit()

    def _index_done(self, res):
        path, idx, an = res
        if path != self.state.path:
            return
        if an is not None and self.state.analysis is None:
            # análisis ya hecho antes con este mismo contenido: se recupera de la caché
            self.state.index = media.FrameIndex()
            self._analysis_done(an, path, self.case, from_cache=True)
        elif not self.state.analysis:
            self.state.index = idx
            self.timeline.set_keyframes([idx.times[k] for k in idx.keyframes if k < len(idx.times)])
            if self.modality == "analisis" and not self.state.analysis_error:
                self._start_analysis(path)
        self._update_status_chips()
        self._work_apply()
        self._verify_markers()
        self.state.changed.emit()

    # ================================================================== análisis completo
    def request_analysis(self, quiet: bool = False):
        """«Analizar archivo»: lanza (si falta) el análisis completo del archivo visible, con prioridad
        de petición expresa. No cambia nada de lo que se está viendo."""
        st = self.state
        if not st.path or st.is_image or not st.info or not media.main_video_stream(st.info):
            return
        self.ensure_hash()
        if st.analysis is None and not st.analysis_error:
            self._start_analysis(st.path, explicit=True)
        elif not quiet and st.analysis is not None:
            toast(self, "Análisis", "Este archivo ya está analizado.")

    def _start_analysis(self, path: str, explicit: bool = False):
        if not path:
            return
        t = getattr(self, "_ana_ticket", None)
        if t is not None and not t.cancelled and not t.finished:
            if not explicit or t.running:
                return
            t.cancel()
        self.ana_bar.setValue(0)
        self.ana_bar.show()
        self.verdict_lbl.setText("Analizando la cadencia de fotogramas…")
        self.state.analysis_running = True
        self._ana_ticket = self._submit_doc(
            self._analysis_job, path, self.state.info,
            priority=self._S.EXPLICIT if explicit else self._S.BACKGROUND, name="análisis",
            delay_ms=0 if explicit else self._dwell_ms("analysis"),
            on_done=lambda a, p=path, c=self.case: self._analysis_done(a, p, c),
            on_fail=lambda m, p=path: self._analysis_failed(m, p),
            on_progress=self._analysis_progress)
        self._update_status_chips()

    def _show_analysis(self, a):
        if a.count and not a.partial:
            # el índice provisional (paquetes) se sustituye por el exacto: las marcas se trasladan por su
            # TIEMPO, no por su número, para que sigan señalando la misma imagen
            new = a.to_index()
            if len(self.state.index):
                self._remap_marks(self.state.index, new)
            self.state.index = new
        self.timeline.set_marks([t for t, d in zip(a.times, a.near_dup) if d])
        level, text = a.verdict()
        color = theme.colors()[{"ok": "ok", "aviso": "warn", "alerta": "alert"}[level]]
        self.verdict_lbl.setText(f"<span style='color:{color};font-size:16pt'>●</span> {text}")
        return level, text

    def _remap_marks(self, old, new):
        def m(f):
            if f is None or not len(new):
                return None
            if 0 <= f < len(old):
                return new.frame_at(old.times[f])
            return max(0, min(f, len(new) - 1))
        self.in_f, self.out_f = m(self.in_f), m(self.out_f)
        if getattr(self, "meas", None):
            self.meas = {k: m(v) for k, v in self.meas.items()}
        self.segments = [(m(x), m(y)) for x, y in (self.segments or []) if m(x) is not None and m(y) is not None]
        if self.segments or self.timeline.segments:
            self._refresh_segments()

    def _update_file_meta(self):
        info = self.state.info or {}
        parts = [human_size(media.fnum(info.get("format", {}).get("size")))]
        vs = media.main_video_stream(info)
        if vs:
            parts.append(f"{vs.get('width')}×{vs.get('height')}")
            parts.append((vs.get("codec_name") or "").upper())
            fps = media.parse_rate(vs.get("avg_frame_rate")) or media.parse_rate(vs.get("r_frame_rate"))
            if fps and not self.state.is_image:
                parts.append(f"{fps:.3f} fps")
        dur = media.fnum(info.get("format", {}).get("duration"))
        if dur and not self.state.is_image:
            parts.append(human_time(dur))
        if self.state.is_image and "Vídeo asociado" in (self.state.exif_basic or {}):
            parts.append("con vídeo")
        self.file_meta.setText(" · ".join(p for p in parts if p))

    def _analysis_progress(self, v):
        self.ana_bar.setValue(int(v * 100))
        self.state.analysisProgress.emit(v)

    def _analysis_done(self, a, path: str | None = None, case=None, from_cache: bool = False):
        if path is not None and path != self.state.path:
            return  # era de otra pestaña: se repetirá al volver a ella
        self.ana_bar.hide()
        self.state.analysis_running = False
        if a.cancelled or not self.state.path:
            return
        self.state.analysis = a
        level, text = self._show_analysis(a)
        self._work_apply()
        self._verify_markers()
        self._update_range()
        self._refresh_segments()
        if hasattr(self, "meas_rows"):
            self._update_measure()
        self.state.changed.emit()
        self._update_status_chips()
        st = a.stats()
        det = {k: st.get(k) for k in ("frames", "nominal_fps", "real_fps", "fps_from_median", "cfr",
                                      "exact_duplicates", "near_duplicates", "gaps")}
        if from_cache and self.modality != "analisis":
            return  # revisitar un archivo ya analizado no añade asientos al registro
        if from_cache:
            det["origen"] = ("resultado guardado de un análisis anterior de este mismo archivo (mismo tamaño, "
                             "fecha y muestras del contenido)")
        # el registro va al caso que estaba activo al lanzar el análisis (no al que haya ahora)
        (case or self.case).log("Análisis de fotogramas", entrada=self.state.path, entrada_sha256=self.state.sha256,
                                detalles=det, modo="pericial")  # el análisis lo hace siempre el procesador
        if level != "ok":
            toast(self, "Atención a la cadencia de fotogramas", text, level="warn" if level == "aviso" else "alert",
                  timeout_ms=12000)

    def _analysis_failed(self, msg, path: str | None = None):
        if path is not None and path != self.state.path:
            return
        self.ana_bar.hide()
        self.state.analysis_running = False
        self.state.analysis_error = msg
        self.verdict_lbl.setText("No se pudo analizar: " + msg)
        self.state.changed.emit()

    # ================================================================== huella del original
    def sha_of(self, path: str | None) -> str | None:
        """Huella SHA-256 ya calculada de un archivo abierto (en esta pestaña o en otra)."""
        if not path:
            return None
        # Solo si el archivo en disco sigue siendo el mismo que se midió: si se sustituyó por otro con
        # la misma ruta, la huella guardada ya no le corresponde y hay que calcularla de nuevo.
        now = file_sig(path)
        if self.state.path == path and self.state.sha256:
            return self.state.sha256 if self.state.hashes.get("sig") == now else None
        for d in self.docs:
            h = ((d.get("state") or {}).get("hashes") or {})
            if d.get("path") == path and h.get("sha256"):
                return h["sha256"] if h.get("sig") == now else None
        return None

    def _source_ok(self, what: str) -> bool:
        """El archivo abierto sigue siendo el mismo que se analizó. Si se ha modificado o sustituido en el
        disco, el índice de fotogramas, la huella y la vista ya no le corresponden: no se exporta nada."""
        path = self.state.path
        if path and self.state.file_sig and file_sig(path) != self.state.file_sig:
            QMessageBox.warning(self, what, "El archivo ha cambiado en el disco desde que se abrió (otro tamaño o "
                                            "fecha de modificación). La huella, el índice de fotogramas y la vista "
                                            "ya no le corresponden.\n\nCierre esta pestaña y vuelva a abrir el "
                                            "archivo para trabajar con la versión actual. No se ha exportado nada.")
            return False
        return True

    def _hash_done(self, h, path: str | None = None, case=None):
        if path is not None and path != self.state.path:
            return  # la huella era de otra pestaña: nunca se mezcla con el archivo que se ve
        self.hash_bar.hide()
        if not h:
            return
        self.state.hashes = h
        self.hash_lbl.setText(h["sha256"])
        self._verify_markers()
        if getattr(self, "_verify_first", None) == self.state.path:
            self._verify_first = None
            toast(self, "Huella calculada", "No había una huella anterior de este archivo con la que comparar. "
                                            "Queda anotada: desde ahora «Verificar integridad» dirá si ha cambiado.",
                  level="info")
        (case or self.case).log("Archivo abierto (solo lectura)", entrada=self.state.path, entrada_sha256=h["sha256"],
                      detalles={"md5": h["md5"], "tamaño_bytes": Path(self.state.path).stat().st_size})
        self.state.changed.emit()

    def verify_hash(self):
        if not self.state.path:
            return
        path, before = self.state.path, self.state.sha256
        if not before:
            # sin huella anterior no hay nada con lo que comparar: se calcula, se anota y se explica (0.13.4)
            self._verify_first = path
            self.statusBar().showMessage("Calculando la huella del original…", 4000)
            self.ensure_hash()
            return

        def done(h):
            ok = bool(h and h["sha256"] == before)
            self.case.log("Verificación de integridad", entrada=path, entrada_sha256=h["sha256"] if h else None,
                          detalles={"sha256_al_abrir": before, "coincide": ok})
            if ok:
                toast(self, "Integridad verificada", "La huella coincide: el original no ha cambiado.")
            else:
                QMessageBox.critical(self, "Integridad", "¡La huella NO coincide con la calculada al abrir!")

        run_with_progress(self, "Recalculando huella", file_hashes, path, on_done=done)

    # ================================================================== caché de índices
    def _toggle_cache_persist(self, on: bool):
        from ..services import cache
        cache.ENABLED = bool(on)
        self.settings.setValue("cache/persist", "true" if on else "false")

    def manage_cache(self):
        from ..services import cache
        n = cache.size_bytes()
        box = QMessageBox(self)
        box.setWindowTitle("Caché")
        box.setText(f"Índices y análisis guardados: {human_size(n)}.\nMiniaturas en memoria: "
                    f"{human_size(self.strips.total_bytes())}.")
        box.setInformativeText("La caché solo evita repetir trabajo al volver a abrir un archivo. Nunca sustituye a la "
                               "huella SHA-256, que se calcula siempre sobre el archivo.")
        clear = box.addButton("Vaciar", QMessageBox.DestructiveRole)
        box.addButton("Cerrar", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is clear:
            k = cache.clear()
            self.strips.clear(keep=self.state.path)
            toast(self, "Caché", f"Vaciada ({k} archivos de índice).")
