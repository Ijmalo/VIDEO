"""Sonido y subtítulos: onda, desfase, sustituir, normalizar y extraer. Parte de la ventana principal (ver
mainwindow.py)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

from .. import media, operations as ops
from ..dialogs.ops_dialogs import finish, run_with_progress
from ..dialogs.save import ask_dir, ask_file


class AudioMixin:
    # ================================================================== extraer
    def extract_audio(self):
        if not self._need_video():
            return
        mode, ok = QInputDialog.getItem(self, "Extraer audio", "Formato:", list(ops.AUDIO_FORMATS), 0, False)
        if not ok:
            return
        dur = media.fnum((self.state.info or {}).get("format", {}).get("duration"))
        out_dir = ask_dir(self, self.case.sub("audio"), "¿Dónde guardar el audio?")
        if out_dir is None:
            return
        run_with_progress(self, "Extrayendo audio", ops.extract_audio, self.state.path, out_dir,
                          Path(self.state.path).stem, ops.AUDIO_FORMATS[mode], duration=dur,
                          on_done=lambda r, _s=self.state.source(): finish(self, self.case, _s, "Extracción de audio", r))

    def extract_all(self):
        if self._need_video():
            out_dir = ask_dir(self, self.case.sub("pistas"), "¿Dónde guardar las pistas?")
            if out_dir is None:
                return
            run_with_progress(self, "Extrayendo pistas", ops.extract_all_streams, self.state.path,
                              out_dir, Path(self.state.path).stem,
                              on_done=lambda r, _s=self.state.source(): finish(self, self.case, _s, "Extracción de todas las pistas", r))

    # ================================================================== onda
    def _schedule_wave(self):
        """Forma de onda del archivo abierto, 1,5 s después de abrirlo. UN temporizador que se reinicia: al pasar
        rápido por varios archivos solo se pide la del último (auditoría de rendimiento 0.11.0: cada carga
        dejaba su propio temporizador y se pedían seis ondas para el sexto vídeo)."""
        if not hasattr(self, "_wave_timer"):
            self._wave_timer = QTimer(self)
            self._wave_timer.setSingleShot(True)
            self._wave_timer.setInterval(1500)
            self._wave_timer.timeout.connect(lambda: self.wave_act.isChecked() and self.toggle_wave(True))
        self._wave_timer.stop()
        if self.wave_act.isChecked() and self.state.path and not self.state.is_image:
            self._wave_timer.start()

    def toggle_wave(self, on: bool):
        from ..hashing import file_sig
        self._wave_gen = getattr(self, "_wave_gen", 0) + 1
        if not on or not self.state.path or self.state.is_image:
            if hasattr(self, "_wave_timer"):
                self._wave_timer.stop()
            self.timeline.set_wave([], 0.0)
            return
        if not any(s.get("codec_type") == "audio" for s in (self.state.info or {}).get("streams", [])):
            self.statusBar().showMessage("Este archivo no tiene audio", 4000)
            self.wave_act.setChecked(False)
            return
        path, gen = self.state.path, self._wave_gen
        key = (path, file_sig(path))
        cache = self.__dict__.setdefault("_wave_cache", {})
        if key in cache:
            cache[key] = cache.pop(key)  # el más reciente al final
            self.timeline.set_wave(*cache[key])
            return
        running = self.__dict__.setdefault("_wave_running", {})
        if key in running:
            running[key] = gen  # ya se está calculando: el resultado servirá a esta petición
            return
        running[key] = gen

        def done(res):
            running.pop(key, None)
            cache[key] = res
            while len(cache) > 8:
                cache.pop(next(iter(cache)))
            # un resultado antiguo nunca sustituye a la onda actual: mismo archivo, misma versión, onda activa
            if path == self.state.path and self.wave_act.isChecked() and file_sig(path) == key[1]:
                self.timeline.set_wave(*res)

        def failed(msg):
            running.pop(key, None)
        run_with_progress(self, "Calculando forma de onda", ops.audio_envelope, path, 6000,
                          duration=self._dur(), on_done=done, on_fail=failed)

    # ================================================================== desfase, sustituir y normalizar
    def set_audio_delay(self):
        cur = float(self.p.audio_delay or 0.0) * 1000
        v, ok = QInputDialog.getDouble(self, "Desfase de audio", "Milisegundos (+ el audio suena más tarde, − antes):",
                                       cur, -60000, 60000, 1)
        if ok:
            self.p.audio_delay = v / 1000.0
            self.statusBar().showMessage(f"Desfase de audio: {v:+.0f} ms (solo en la reproducción)", 5000)

    def set_sub_delay(self):
        cur = float(self.p.sub_delay or 0.0) * 1000
        v, ok = QInputDialog.getDouble(self, "Desfase de subtítulos", "Milisegundos (+ más tarde, − antes):",
                                       cur, -60000, 60000, 1)
        if ok:
            self.p.sub_delay = v / 1000.0

    def save_av_offset(self):
        if not self._need_video():
            return
        off = float(self.p.audio_delay or 0.0)
        v, ok = QInputDialog.getDouble(self, "Copia con desfase", "Desfase del audio en milisegundos:", off * 1000,
                                       -60000, 60000, 1)
        if not ok:
            return
        ext = Path(self.state.path).suffix if Path(self.state.path).suffix.lower() in (".mp4", ".mkv", ".mov") else ".mkv"
        out = ask_file(self, self.case.sub("conversiones") / f"{Path(self.state.path).stem}_desfase{v:+.0f}ms{ext}",
                       "Guardar copia con desfase", [self.state.path])
        if out is None:
            return
        run_with_progress(self, "Aplicando desfase", ops.apply_av_offset, self.state.path, out, v / 1000.0,
                          duration=self._dur(),
                          on_done=lambda r, _s=self.state.source(): finish(self, self.case, _s, "Copia con desfase de audio", r,
                                                   {"desfase_ms": v}))

    def replace_audio(self):
        if not self._need_video():
            return
        from PySide6.QtWidgets import QFileDialog
        f, _ = QFileDialog.getOpenFileName(self, "Audio nuevo", str(Path(self.state.path).parent),
                                           "Audio o vídeo (*.wav *.mp3 *.m4a *.aac *.flac *.ogg *.opus *.wma *.mp4 "
                                           "*.mov *.mkv);;Todos (*)")
        if not f:
            return
        from ..dialogs.quick_form import ask_form
        v = ask_form(self, "Sustituir o añadir audio",
                     [("mode", "Qué hacer:", "choice", (["Sustituir el audio original", "Añadir como pista adicional"],
                                                       0)),
                      ("off", "Desfase del audio nuevo:", "float", (0.0, -600000.0, 600000.0, 1, " ms"))],
                     f"Audio nuevo: {Path(f).name}. Desfase positivo = suena más tarde.")
        if v is None:
            return
        mode, off = v["mode"], v["off"]
        m = "replace" if mode.startswith("Sustituir") else "add"
        ext = {".mp4": ".mp4", ".m4v": ".mp4", ".mov": ".mov"}.get(Path(self.state.path).suffix.lower(), ".mkv")
        out = ask_file(self, self.case.sub("conversiones") / f"{Path(self.state.path).stem}_audio_{m}{ext}",
                       "Guardar vídeo con el audio nuevo", [self.state.path, f])
        if out is None:
            return
        details = {"audio": f, "modo": m, "desfase_ms": off}
        src, dur, case, snap = self.state.path, self._dur(), self.case, self.state.source()

        def job(progress=None, cancelled=None):
            from ..hashing import sha256
            res = ops.replace_audio(src, f, out, m, off / 1000.0, progress=progress, cancelled=cancelled,
                                    duration=dur)
            details["audio_sha256"] = sha256(f)  # huella del audio en segundo plano
            return res

        run_with_progress(self, "Audio", job,
                          on_done=lambda r: finish(self, case, snap, "Sustitución/adición de audio", r, details))

    def normalize_audio(self):
        if not self.state.path or self.state.is_image:
            self._need_video()  # avisa una sola vez de que hace falta un vídeo
            return
        if not any(s.get("codec_type") == "audio" for s in (self.state.info or {}).get("streams", [])):
            QMessageBox.information(self, "Normalizar", "Este archivo no tiene audio.")
            return
        ext = {".mp4": ".mp4", ".m4v": ".mp4", ".mov": ".mov"}.get(Path(self.state.path).suffix.lower(), ".mkv")
        out = ask_file(self, self.case.sub("conversiones") / f"{Path(self.state.path).stem}_normalizado{ext}",
                       "Guardar copia normalizada", [self.state.path])
        if out is None:
            return
        run_with_progress(self, "Normalizando sonoridad", ops.normalize_audio, self.state.path, out,
                          duration=self._dur(),
                          on_done=lambda r, _s=self.state.source(): finish(self, self.case, _s, "Normalización de sonoridad", r,
                                                   {"objetivo_lufs": -16}))

    # ================================================================== subtítulos
    def extract_subs(self):
        if self._need_video():
            out_dir = ask_dir(self, self.case.sub("subtitulos"), "¿Dónde guardar los subtítulos?")
            if out_dir is None:
                return
            run_with_progress(self, "Extrayendo subtítulos", ops.extract_subtitles, self.state.path,
                              out_dir, Path(self.state.path).stem,
                              on_done=lambda r, _s=self.state.source(): finish(self, self.case, _s, "Extracción de subtítulos", r))

    def _fill_sub_menu(self):
        m = self.sub_menu
        m.clear()
        tracks = [t for t in (self.p.track_list or []) if t.get("type") == "sub"]
        off = m.addAction("Sin subtítulos", lambda: setattr(self.p, "sid", "no"))
        off.setCheckable(True)
        off.setChecked(not any(t.get("selected") for t in tracks))
        for t in tracks:
            label = f"{t.get('id')}: {t.get('lang') or ''} {t.get('title') or ''} ({t.get('codec')})"
            a = m.addAction(label, lambda tid=t.get("id"): setattr(self.p, "sid", tid))
            a.setCheckable(True)
            a.setChecked(bool(t.get("selected")))
        m.addSeparator()
        m.addAction("Cargar archivo de subtítulos…", self._load_subs)

    def _load_subs(self):
        f, _ = QFileDialog.getOpenFileName(self, "Subtítulos", str(Path(self.state.path or Path.home()).parent),
                                           "Subtítulos (*.srt *.ass *.ssa *.vtt *.sub);;Todos (*)")
        if f:
            self.p.command("sub-add", f, "select")
