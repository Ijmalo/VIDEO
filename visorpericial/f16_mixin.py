"""Funciones de la versión 0.16.0 en la ventana principal: datos de la cámara, momentos con movimiento, informe del caso
y mejora de la escucha."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QMessageBox

from . import media
from .ui.feedback import toast


class F16Mixin:
    # ================================================================== lo que piden las ventanas auxiliares
    def current_time(self) -> float:
        """Segundo que se está viendo."""
        return self._target_time() or 0.0

    def duration_seconds(self) -> float:
        info = self.state.info or {}
        idx = self.state.index
        return (idx.times[-1] + idx.duration_of(len(idx) - 1)) if len(idx) else \
            media.fnum(info.get("format", {}).get("duration"), 0.0) or 0.0

    # ================================================================== datos de la cámara
    def show_telemetry(self):
        """Analizar ▸ Datos de la cámara: velocidad, posición, hora GPS y acelerómetro (services/telemetry.py)."""
        from .services import telemetry
        if not self._need_video():
            return
        path = self.state.path
        old = getattr(self, "_tel_dlg", None)
        if old is not None and old.path == path:
            old.raise_()
            old.activateWindow()
            return

        def done(tel):
            if self.state.path != path:
                return
            if not tel:
                QMessageBox.information(self, "Datos de la cámara", "\n\n".join([
                    "Este vídeo no lleva datos de la cámara (velocidad, posición o acelerómetro) que el programa pueda leer.",
                    *tel.notes,
                    "Muchas cámaras de coche los guardan solo si tienen antena GPS, y algunas en un archivo aparte. Al "
                    "convertir o reenviar el vídeo por mensajería se pierden: use el archivo original de la tarjeta."]))
                return
            from .dialogs.telemetry_dialog import TelemetryDialog
            dlg = self._tel_dlg = TelemetryDialog(self, tel, path)
            dlg.destroyed.connect(lambda *_: setattr(self, "_tel_dlg", None))
            dlg.show()
            self._refresh_hud()

        self.tasks.start("Leyendo los datos de la cámara", telemetry.load, path, self.duration_seconds(), on_done=done,
                         on_fail=lambda m: QMessageBox.warning(self, "Datos de la cámara", m))

    def tel_on_video(self) -> bool:
        return str(self.settings.value("tel/on_video", "false")).lower() == "true"

    def set_tel_on_video(self, on: bool):
        self.settings.setValue("tel/on_video", "true" if on else "false")
        self._refresh_hud()

    def _tel_shown(self) -> bool:
        """¿Hay que poner los datos de la cámara sobre el vídeo que se está viendo?"""
        from .services import telemetry
        if not self.tel_on_video() or self.state.is_image:
            return False
        return bool(telemetry.loaded(self.state.path))

    def _hud_text(self, base: str, t: float) -> str:
        if not self._tel_shown():
            return base
        from .services import telemetry
        line = telemetry.loaded(self.state.path).text_at(t) or "Sin datos de la cámara"
        return f"{base}\n{line}" if self.hud_act.isChecked() else line

    def _refresh_hud(self):
        self._toggle_hud(self.hud_act.isChecked())
        if self.state.path and not self.state.is_image:
            self.hud.setText(self._hud_text(media.human_time(self.current_time()), self.current_time()))
            self.hud.adjustSize()

    def export_telemetry(self, tel, kind: str):
        from .dialogs.save import save_dialog
        from .operations import unique_path
        from .services import guard, telemetry
        src = self.state.source()
        stem = Path(src.path).stem
        name = f"{stem}_datos_camara.csv" if kind == "csv" else f"{stem}_recorrido.gpx"
        dest = save_dialog(self, "Guardar los datos de la cámara", str(unique_path(self.case.sub("informes") / name)),
                           "CSV (*.csv)" if kind == "csv" else "GPX (*.gpx)")
        if not dest:
            return
        try:
            guard.check_dest(dest, [src.path])
            if kind == "csv":
                idx = self.state.index
                telemetry.write_csv(tel, dest, idx.frame_at if len(idx) else None)
            else:
                telemetry.write_gpx(tel, dest, stem)
        except OSError as e:
            QMessageBox.warning(self, "Datos de la cámara", f"No se pudo guardar: {e}")
            return
        from . import operations as ops
        self.case.log("Datos de la cámara exportados", entrada=src.path, entrada_sha256=src.sha256 or self.sha_of(src.path),
                      salidas=ops.outputs_with_hash([dest]),
                      detalles={**dict(telemetry.summary(tel)), "tiempos_del_archivo": tel.exact, "notas": tel.notes})
        toast(self, "Datos de la cámara guardados", Path(dest).name, folder=str(Path(dest).parent))

    # ================================================================== momentos con movimiento
    def find_motion(self):
        """Analizar ▸ Buscar momentos con movimiento (services/motion.py)."""
        from PySide6.QtWidgets import QDialog

        from .dialogs.motion_dialog import MotionDialog, MotionOptions
        from .services import motion
        if not self._need_video():
            return
        path, src, dur = self.state.path, self.state.source(), self.duration_seconds()
        zone = self.view.visible_video_rect() if self.view.visible_fraction() else None
        opts = MotionOptions(self, dur, zone is not None)
        if opts.exec() != QDialog.Accepted:
            return
        zone = zone if opts.zone.isChecked() else None
        fast = bool(opts.mode.currentData())
        vs = media.main_video_stream(self.state.info or {}) or {}

        def done(act):
            if self.state.path != path:
                return
            old = getattr(self, "_motion_dlg", None)
            if old is not None:
                old.close()
            dlg = self._motion_dlg = MotionDialog(self, act, path)
            dlg.destroyed.connect(lambda *_: setattr(self, "_motion_dlg", None)
                                  if getattr(self, "_motion_dlg", None) is dlg else None)
            self.case.log("Búsqueda de movimiento", entrada=path, entrada_sha256=src.sha256 or self.sha_of(path), detalles={
                "busqueda": "rápida (fotogramas clave)" if fast else f"{act.fps:g} imágenes por segundo",
                "zona_px": "ancho {}, alto {}, x {}, y {}".format(*zone) if zone else "toda la imagen",
                "sensibilidad": dlg.level.currentData(),
                "momentos": [[round(a, 2), round(b, 2)] for a, b in dlg.found[:1000]], "notas": act.notes})
            dlg.show()

        self.tasks.start("Buscando movimiento", motion.analyze, path, dur, zone, fast, vs.get("index"), on_done=done,
                         on_fail=lambda m: QMessageBox.warning(self, "Buscar movimiento", m))

    def show_motion(self, path: str, spans: list[tuple[float, float]]):
        """Los momentos encontrados, en verde en la línea de tiempo y en la lista de eventos."""
        if self.state.path != path:
            return
        self.events = sorted([e for e in self.events if e[2] != "motion"] + [(a, b, "motion") for a, b in spans])
        self.timeline.set_events([(a, b, self.EVENT_KINDS[k][1]) for a, b, k in self.events])

    def motion_to_markers(self, path: str, spans: list[tuple[float, float]]):
        from .library.markers import TemporalMarker
        if self.state.path != path or not spans:
            return
        if len(spans) > 200:
            QMessageBox.information(self, "Marcadores", f"Son {len(spans)} momentos: demasiados para marcarlos todos. Baje la "
                                    "sensibilidad o búsquelos solo en una zona de la imagen.")
            return
        idx, info, sha = self.state.index, self.state.info or {}, self.sha_of(path)
        have = {round(m.t, 2) for m in self.marker_store.for_path(path)}
        n = 0
        for i, (a, b) in enumerate(spans, 1):
            f = idx.frame_at(a) if len(idx) else None
            t = idx.times[f] if f is not None else a
            if round(t, 2) in have:
                continue
            self.marker_store.add(TemporalMarker(
                path=path, t=float(t), ordinal=f, pts=round(t + media.start_time(info), 6), name=f"Movimiento {i}",
                comment=f"Dura unos {b - a:.0f} s (búsqueda automática)", sha256=sha, sig=self.state.file_sig,
                exact_index=bool(getattr(idx, "exact", False))))
            n += 1
        self.markers_panel.refresh()
        self._markers_changed()
        toast(self, f"{n} marcadores añadidos", "Con las teclas . y , se pasa de uno a otro.")

    def motion_to_segments(self, path: str, spans: list[tuple[float, float]]):
        if self.state.path != path or not spans or not len(self.state.index):
            return
        before = len(self.segments)
        self._set_segments_from_times([(a, b) for a, b, *_ in self._seg_times()] + list(spans))
        toast(self, f"{len(self.segments) - before} segmentos añadidos",
              "Están en el panel derecho, en «Varios segmentos». «Exportar…» los guarda sin recodificar.")

    # ================================================================== informe del caso
    def case_report(self):
        """Caso ▸ Informe del caso: un PDF con todo lo que hay en el caso (services/case_report.py)."""
        import tempfile

        from PySide6.QtWidgets import QDialog

        from . import report
        from .dialogs.case_report_dialog import CaseReportDialog
        from .dialogs.ops_dialogs import run_with_progress
        from .dialogs.save import save_dialog
        from .operations import unique_path
        from .services import case_report as cr
        case = self.case
        data = cr.collect(case, self.marker_store)
        if not data.originals and not data.pictures and not data.measures and not data.markers:
            QMessageBox.information(self, "Informe del caso", "Este caso todavía está vacío: abra algún archivo, exporte "
                                    "fotogramas o guarde mediciones, y vuelva a esta función.")
            return
        dlg = CaseReportDialog(data, self)
        if dlg.exec() != QDialog.Accepted:
            return
        form, sections, pictures = dlg.form(), dlg.sections(), dlg.pictures() if "imagenes" in dlg.sections() else []
        try:
            cr.save_form(case.root, form)
        except OSError:
            pass  # solo sirve para no volver a escribirlo la próxima vez
        dest = save_dialog(self, "Guardar el informe del caso", str(unique_path(case.sub("informes") / "informe_del_caso.pdf")),
                           "PDF (*.pdf)")
        if not dest:
            return
        tmp = tempfile.TemporaryDirectory(prefix="visor_informe_")

        def work(progress=None, cancelled=None):
            return cr.prepare(data, pictures, Path(tmp.name), dlg.verify.isChecked(), "camara" in sections, progress, cancelled)

        def done(small):
            title = form.get("titulo") or "Informe del caso"
            try:
                report.write_pdf(cr.body(data, form, sections, pictures, small), dest, title,
                                 {Path(f).name: f for f, _w, _h in small.values()},
                                 " · ".join(x for x in (title, form.get("referencia")) if x))
                if not Path(dest).is_file() or not Path(dest).stat().st_size:
                    raise OSError("el archivo no se ha podido escribir")
            except OSError as e:
                QMessageBox.warning(self, "Informe del caso", f"No se pudo guardar: {e}")
                return
            finally:
                tmp.cleanup()
            from . import operations as ops
            bad = [Path(o.path).name for o in data.originals if o.check.startswith("⚠")]
            bad += [Path(d["archivo"]).name for d in data.derived if str(d.get("comprobacion") or "").startswith("⚠")]
            case.log("Informe del caso", salidas=ops.outputs_with_hash([dest]), detalles={
                "apartados": [t for k, t in cr.SECTIONS if k in sections], "imagenes_incluidas": len(small),
                "huellas_comprobadas": dlg.verify.isChecked(), "con_problemas": bad})
            toast(self, "Informe del caso guardado", Path(dest).name + (
                f"\n⚠ No se pudo confirmar la huella de {len(bad)} archivo(s); el informe dice cuáles." if bad else ""),
                level="warn" if bad or data.warnings else "ok", folder=str(Path(dest).parent), timeout_ms=0 if bad else 9000)

        run_with_progress(self, "Preparando el informe del caso", work, on_done=done, on_fail=lambda _m: tmp.cleanup())

    # ================================================================== mejora de la escucha
    def listen_settings(self) -> dict:
        """Ajustes de audio del vídeo que se está viendo (services/listen.py). Vacío: ninguno."""
        return getattr(self, "_listen", None) or {}

    def listening(self) -> bool:
        from .services import listen
        s = self.listen_settings()
        return bool(s.get("on") and listen.changes(s) and self.can_listen())

    def listen_text(self) -> str:
        from .services import listen
        return listen.describe(self.listen_settings())

    def _audio_stream(self) -> dict:
        """La pista de audio que suena (la elegida en Audio ▸ Pista de audio)."""
        tracks = [x for x in (self.state.info or {}).get("streams", []) if x.get("codec_type") == "audio"]
        try:
            now = next((t.get("ff-index") for t in (self.p.track_list or []) if t.get("type") == "audio" and t.get("selected")), None)
        except Exception:  # noqa: BLE001 — mpv sin archivo cargado
            now = None
        return next((x for x in tracks if x.get("index") == now), tracks[0] if tracks else {})

    def can_listen(self) -> bool:
        return bool(self.state.path and not self.state.is_image and self._audio_stream())

    def audio_channels(self) -> int:
        return int(self._audio_stream().get("channels") or 0)

    def set_listen(self, settings: dict, measure: bool = True):
        """Cambia los ajustes de audio y los pone en el reproductor. Con `measure`, si hace falta conocer el ruido se mide."""
        from .services import listen
        old = self.listen_settings()
        if settings.get("profile") and settings.get("channel", "") != old.get("channel", "") and old.get("profile"):
            settings = dict(settings, profile=None, profile_from="")  # otro canal tiene otro ruido
        self._listen = dict(settings)
        af = listen.chain(settings, live=True) if settings.get("on") else ""
        if getattr(self.view, "listen_af", "") != af:
            try:
                self.p.af = f"lavfi=[{af}]" if af else ""
                self.view.listen_af = af
            except Exception as e:  # noqa: BLE001 — un filtro que falte no puede dejar el vídeo sin sonido
                self.p.af = ""
                self.view.listen_af = ""
                toast(self, "Mejorar la escucha", f"El reproductor no admite este ajuste: {e}", level="warn")
        if measure and settings.get("on") and settings.get("denoise") and not settings.get("profile") and self.can_listen():
            self.measure_noise(False)
        dlg = getattr(self, "_listen_dlg", None)
        if dlg is not None:
            dlg.load()
        self._update_status_chips()

    def measure_noise(self, from_range: bool):
        """Mide el ruido en el tramo marcado, o en los momentos más callados cerca de donde se está."""
        from .services import listen
        if not self.can_listen():
            return
        span = None
        if from_range:
            r = self._range()
            if not r:
                self._need_range("Medir el ruido")
                return
            idx = self.state.index
            span = (idx.times[r[0]], idx.times[r[1]] + idx.duration_of(r[1]))
        path, channel = self.state.path, self.listen_settings().get("channel", "")
        key = (path, channel, span)
        if getattr(self, "_measuring", None) == key:
            return
        self._measuring = key

        def done(profile):
            self._measuring = None
            now = self.listen_settings()
            if self.state.path != path or now.get("channel", "") != channel:
                return
            text = f"en el tramo de {media.human_time(span[0])} a {media.human_time(span[1])}" if span else \
                "en los momentos más callados"
            self.set_listen(dict(now, profile=profile, profile_from=text, on=True, denoise=now.get("denoise") or 20))

        def fail(m):
            self._measuring = None
            QMessageBox.warning(self, "Medir el ruido", m)
        self.tasks.start("Midiendo el ruido", listen.noise_profile, path, self._audio_stream().get("index"), channel, span,
                         self.current_time(), self.duration_seconds(), on_done=done, on_fail=fail)

    def show_listen(self):
        """Audio ▸ Mejorar la escucha."""
        from .dialogs.listen_dialog import ListenDialog
        if not self._need_video():
            return
        if not self.can_listen():
            QMessageBox.information(self, "Mejorar la escucha", "Este archivo no tiene audio.")
            return
        old = getattr(self, "_listen_dlg", None)
        if old is not None:
            old.raise_()
            old.activateWindow()
            return
        dlg = self._listen_dlg = ListenDialog(self)
        dlg.destroyed.connect(lambda *_: setattr(self, "_listen_dlg", None))
        dlg.show()

    def export_listen(self):
        from PySide6.QtWidgets import QFileDialog

        from .dialogs.ops_dialogs import finish, run_with_progress
        from .operations import unique_path
        from .services import guard, listen
        if not self.can_listen():
            return
        s = listen.normal(self.listen_settings())
        if s["denoise"] and not s["profile"]:
            toast(self, "Mejorar la escucha", "Todavía se está midiendo el ruido. Inténtelo en un momento.", level="warn")
            return
        src = self.state.source()
        video = {".mp4": ".mp4", ".m4v": ".mp4", ".mov": ".mov"}.get(Path(src.path).suffix.lower(), ".mkv")
        kinds = {"Sonido sin pérdida, WAV (*.wav)": ".wav", "Sonido comprimido, M4A (*.m4a)": ".m4a", "Sonido, MP3 (*.mp3)": ".mp3",
                 f"Vídeo con este sonido (*{video})": video}
        start = unique_path(self.case.sub("conversiones") / f"{Path(src.path).stem}_audio_mejorado.wav")
        name, chosen = QFileDialog.getSaveFileName(self, "Guardar copia con el audio mejorado", str(start), ";;".join(kinds))
        if not name:
            return
        out = Path(name)
        want = kinds.get(chosen, ".wav")
        if out.suffix.lower() not in kinds.values():
            out = out.with_name(out.name + want)
        elif out.suffix.lower() != want and out == start:  # cambió el tipo y dejó el nombre propuesto
            out = unique_path(out.with_suffix(want))
        try:
            guard.check_dest(out, [src.path])
        except Exception as e:  # noqa: BLE001 — es un original
            QMessageBox.warning(self, "Mejorar la escucha", str(e))
            return
        stream = self._audio_stream().get("index")
        run_with_progress(self, "Guardando el audio mejorado", listen.export, src.path, out, s, stream,
                          duration=self.duration_seconds(),
                          on_done=lambda r: finish(self, self.case, src, "Copia con el audio mejorado", r, {
                              "mejora": listen.describe(s), "pista": stream, "filtros_de_audio": listen.chain(s),
                              "nivel_del_ruido_por_bandas_db": s["profile"]}))
