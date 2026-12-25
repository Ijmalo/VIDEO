"""Reproducción: el refresco de la ventana, los saltos, el avance por fotogramas, la velocidad y el sonido. Parte de
la ventana principal (ver mainwindow.py)."""
from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import QMessageBox

from .. import media
from ..glossary import explain, frame_type_tip
from ..media import human_time
from ..scrubstrip import Strip
from ..ui import theme
from ..ui.feedback import toast


class PlaybackMixin:
    # ================================================================== reproducción
    def _set_enabled(self, on: bool):
        for wdg in (self.info_btn, self.exp_btn, self.edit_btn, self.transport, self.timeline, self.photo_btn):
            wdg.setEnabled(on and (wdg is self.info_btn or not self.state.unreadable))
        self._menu_state()

    def _time(self) -> float | None:
        try:
            t = self.p.time_pos
        except Exception:
            return None
        return None if t is None else t - self._time_base()

    def _time_base(self) -> float:
        """Lo que hay que sumar a los tiempos del índice (contados desde el inicio del archivo, como FFmpeg) para
        tener los de mpv. Casi siempre es 0; en muchos MKV el sonido empieza un poco antes que la imagen, mpv y FFmpeg
        no cuentan desde el mismo punto y se veía el fotograma SIGUIENTE al indicado (0.15.2)."""
        path = self.view.loaded_path
        if self.state.is_image or not path:
            return 0.0
        if path not in self._bases:
            info = self.state.info
            if not info or not media.main_video_stream(info):
                return 0.0
            try:
                if self.p.path != path:
                    return 0.0
                start = self.p.demuxer_start_time
            except Exception:
                return 0.0
            if not isinstance(start, (int, float)):
                return 0.0
            base = media.start_time(info) - start
            self._bases[path] = base if 1e-4 < abs(base) < 3600 else 0.0
        return self._bases[path]

    def current_frame(self) -> int:
        t = self._target_time()
        if t is None:
            return -1
        return self.state.index.frame_at(t)

    def _tick_rate(self, paused: bool):
        """Ritmo del refresco: 50 por segundo reproduciendo (cabezal fluido, antes 20) y 8 en pausa o con la
        ventana minimizada (casi sin gasto en reposo; auditoría 0.11.1, R-02). Un salto o un cambio de pausa
        refresca al momento."""
        ms = 125 if (paused or self.isMinimized()) else 20
        if self.timer.interval() != ms:
            self.timer.setInterval(ms)

    def _tick(self):
        if getattr(self, "_closing", False):
            return
        if not self.state.path:
            self._tick_rate(True)
            return
        self._hw_n = getattr(self, "_hw_n", 0) + 1
        if self._hw_n % 20 == 1:
            self._hw_update()
        try:
            dur = self.p.duration or 0.0
            paused = self.p.pause
        except Exception:
            return
        self._tick_rate(bool(paused))
        self._reverse_tick(paused)
        if self._start_fix is not None:
            path, t0 = self._start_fix
            base = self._time_base()
            if path != self.view.loaded_path or path in self._bases:
                self._start_fix = None
                if base and paused and self._want_t is None and abs((self._time() or 0.0) - t0) < 0.3:
                    self.seek_abs(t0)
        if getattr(self, "_replay_until", None) is not None:
            self._check_replay(self._time())
        want = "play" if paused else "pause"
        if self.play_btn.property("iconName") != want:
            self.play_btn.setProperty("iconName", want)
            self.play_btn.setIcon(theme.icon(want, "#ffffff"))
        if self.timeline.duration != dur:
            self.timeline.set_duration(dur)
        if not paused:
            self._playing_intent = True
        elif getattr(self, "_playing_intent", False):
            self._playing_intent = False
            try:
                eof = bool(self.p.eof_reached)
            except Exception:
                eof = False
            if eof and not self.state.is_image:
                QTimer.singleShot(0, self._at_end)
        t = self._target_time()
        if t is None:
            return
        # En reposo (pausa, misma posición, nada nuevo) no se repinta nada: menos CPU con el vídeo parado
        sig = (t, paused, self.state.path, len(self.state.index), id(self.state.analysis), self.dup_act.isChecked(),
               self.frame_spin.hasFocus(), self.state.is_image, self.view._zoom, tuple(self.view._pan))
        if sig == getattr(self, "_tick_sig", None):
            return
        self._tick_sig = sig
        self.timeline.set_position(t)
        idx = self.state.index
        if self.state.is_image:
            self.time_chip.setText("Imagen fija")
            for wdg in (self.delta_chip, self.type_chip, self.dup_chip):
                wdg.hide()
            self._chips_on = False
            if self.frame_spin.value() != 0 or self.total_lbl.text() != "/ 0":
                self.frame_spin.blockSignals(True)
                self.frame_spin.setValue(0)
                self.frame_spin.blockSignals(False)
                self.total_lbl.setText("/ 0")
            self.hud.setText(Path(self.state.path).name)
            self.hud.adjustSize()
            self._photo_bar_update()
            return
        if not getattr(self, "_chips_on", False):
            self._chips_on = True
            self.transport.relayout()  # Δ y tipo vuelven si caben (y si el modo los muestra)
        st = media.start_time(self.state.info) if self.state.info else 0.0
        self.time_chip.setText(human_time(t))
        self.time_chip.setToolTip(f"t = {t:.6f} s · PTS {t + st:.6f}\n{self.TIME_TIP}")
        if len(idx):
            i = idx.frame_at(t)
            if self.frame_spin.maximum() != len(idx) - 1:
                self.frame_spin.setMaximum(len(idx) - 1)
            if not self.frame_spin.hasFocus():
                self.frame_spin.blockSignals(True)
                self.frame_spin.setValue(i)
                self.frame_spin.blockSignals(False)
            self.total_lbl.setText(f"/ {len(idx) - 1}" + ("" if idx.exact else " *"))
            self.total_lbl.setToolTip("" if idx.exact else "Índice provisional: el análisis completo aún no ha terminado")
            ftype = idx.types[i] if idx.types and i < len(idx.types) else ("I" if idx.is_key(i) else "")
            self.type_chip.setText(f"{ftype}{' · clave' if idx.is_key(i) else ''}" or "—")
            self.type_chip.setToolTip(frame_type_tip(ftype, idx.is_key(i)))
            d = idx.duration_of(i)
            self.delta_chip.setText(f"Δ {d * 1000:.2f} ms")
            a = self.state.analysis
            dup = a and i < len(a.near_dup) and a.near_dup[i]
            exact = bool(dup and a.exact_dup[i])
            self.dup_chip.setText("Idéntico" if exact else "Repetido")
            self.dup_chip.setToolTip(explain("Idéntico" if exact else "Repetido"))
            # Solo en pausa y si el usuario lo activa: durante la reproducción parpadearía sin parar.
            show = bool(dup) and self.dup_act.isChecked() and bool(self.p.pause)
            self.dup_chip.setVisible(show)
            self.hud.setText(self._hud_text(f"F {i}/{len(idx) - 1}  {human_time(t)}  {ftype}" + ("  ⚠" if show else ""), t))
        else:
            self.hud.setText(self._hud_text(human_time(t), t))
        self.hud.adjustSize()

    def toggle_play(self):
        if self.state.path:
            self.p.pause = not self.p.pause

    def space_pressed(self):
        """Barra espaciadora: reproducir/pausa (en foto, la siguiente)."""
        if not self.state.path:
            return
        if self.state.is_image:
            self.photo_step(1)
        else:
            self.toggle_play()

    # ================================================================== saltos sin bloqueo
    # Saltos sin bloqueo: como mucho un salto en curso en mpv y, como mucho, otro esperando
    # (el último pedido). Así arrastrar la línea de tiempo o mantener pulsada una flecha nunca
    # acumula trabajo atrasado: la imagen siempre persigue la posición más reciente.
    def _set_deint(self, on: bool):
        self.p.deinterlace = "yes" if on else "no"
        # Descartar fotogramas al buscar acelera los saltos exactos, pero el desentrelazado
        # crea fotogramas nuevos y podría hacer que se salte el fotograma pedido.
        self.p["hr-seek-framedrop"] = "no" if on else "yes"

    def seek_now(self, t: float):
        """Salto final (clic, soltar el ratón): se manda ya; mpv abandona el salto que estuviera a medias.
        Si hay miniatura se enseña al instante y se cambia por el fotograma exacto en cuanto llega."""
        self._scrub_idle.stop()
        img = self._strip_image(t)
        if img is not None:
            self.view.set_scrub_image(img)
        if self.view.scrub_image() is not None:
            self._overlay_wait = True
        self.seek_abs(t, urgent=True)

    def seek_abs(self, t: float, precise: bool = True, urgent: bool = False):
        if not self.state.path:
            return
        self._want_t = max(0.0, t)
        mode = "absolute+exact" if precise else "absolute+keyframes"
        if self._seek_busy and self._step_target is None and self._seek_inflight == (self._want_t, mode):
            self._seek_pending = None  # ya se está yendo justo ahí (p. ej. al soltar tras arrastrar)
            return
        self._seek_pending = (self._want_t, mode)
        if urgent and self._step_target is None:
            self._seek_flush()
        elif not self._seek_busy:
            self._seek_flush()

    def _seek_flush(self):
        if self._seek_pending is None:
            self._seek_busy = False
            return
        t, mode = self._seek_pending
        self._seek_pending = None
        self._seek_busy = True
        self._seek_inflight = (t, mode)
        self._seek_guard.start(600)  # por si mpv no avisa (p. ej. salto al mismo punto)
        try:
            self.p.command_async("seek", max(0.0, t + self._time_base()), mode)
        except Exception:
            self._seek_busy = False

    def _seek_timeout(self):
        if self._step_target is not None and self._seek_pending is None:
            # El paso no llegó: reintentarlo una vez y, si tampoco, ir con un salto exacto.
            if self._step_retry < 1 and self.p.pause:
                self._frame_step(self._step_target, self._step_retry + 1)
                return
            want = self._want_t
            self._seek_reset()
            if want is not None:
                self.seek_abs(want)
            return
        self._seek_settled()

    def _seek_settled(self):
        QTimer.singleShot(0, self._tick)  # posición nueva al momento aunque el refresco en pausa sea lento
        self._seek_guard.stop()
        self._step_poll.stop()
        self._step_target = None
        self._steps_pending = 0
        self._seek_busy = False
        if self._seek_pending is not None:
            self._seek_flush()
        elif self.view.scrub_image() is not None and not self._overlay_wait:
            pass  # se sigue arrastrando con miniaturas: la posición pedida es la del ratón
        else:
            self._want_t = None
            self._overlay_wait = False
            self.view.set_scrub_image(None)

    def _seek_reset(self):
        self._seek_guard.stop()
        self._step_poll.stop()
        self._step_target = None
        self._steps_pending = 0
        self._seek_busy = False
        self._seek_pending = None
        self._want_t = None
        self._overlay_wait = False
        if hasattr(self, "_scrub_idle"):
            self._scrub_idle.stop()
        self.view.set_scrub_image(None)

    def _scrub(self, t: float):
        """Arrastre: se enseña la miniatura más cercana (instantánea, sin saltos) y, cuando el ratón se
        queda quieto un momento o se suelta, mpv pone el fotograma exacto. Sin miniaturas (aún no están
        o hay ajustes de imagen activos) se va directamente al fotograma exacto."""
        img = self._strip_image(t)
        if img is None:
            if self.view.scrub_image() is not None:
                self._overlay_wait = True
            self.seek_abs(t)
            return
        self._want_t = max(0.0, t)
        self._overlay_wait = False
        self.view.set_scrub_image(img)
        self._scrub_idle.start()

    def _scrub_rest(self):
        if self._want_t is not None and self.view.scrub_image() is not None:
            self._overlay_wait = True
            self.seek_abs(self._want_t)

    def _strip_usable(self) -> bool:
        if self.state.is_image or not self.state.path:
            return False
        adjusted = (any(self.view_eq()) or self.sharpen.value() or self.lv_black.value()
                    or self.lv_white.value() != 100 or self.curve.currentIndex() or self.histeq.isChecked()
                    or self.gray.isChecked() or self.deint.isChecked())
        return not adjusted and not self.view.magnifier_on()

    def _strip_image(self, t: float):
        if not self._strip_usable():
            return None
        strip = self.strips.get(self.state.path)
        if strip is None:
            return None
        return strip.image_near(t)

    def _start_strip(self, delay_ms: int = 0):
        st = self.state
        if st.is_image or not st.path or not st.info or not media.main_video_stream(st.info):
            return
        strip = self.strips.get(st.path)
        if strip is None:
            v = media.main_video_stream(st.info)
            dur = media.fnum(st.info.get("format", {}).get("duration"), 0.0) or 0.0
            fps = media.parse_rate(v.get("avg_frame_rate")) or media.parse_rate(v.get("r_frame_rate")) or 25.0
            if dur <= 0:
                return
            strip = Strip(st.path, dur, fps)
            self.strips.put(strip)
        if strip.done or strip.failed:
            return
        self._submit_doc(strip.build, priority=self._S.OPPORTUNISTIC, name="miniaturas", delay_ms=delay_ms)

    def _target_time(self) -> float | None:
        """Posición pedida más reciente (aunque mpv aún no haya llegado) o la actual."""
        return self._want_t if self._want_t is not None else self._time()

    # ================================================================== ir a un punto y avanzar
    def goto_frame(self, i: int):
        idx = self.state.index
        if not len(idx):
            return
        i = max(0, min(i, len(idx) - 1))
        self._pause_for_step()
        self.seek_abs(idx.times[i])

    def _pause_for_step(self):
        # Durante un frame-step mpv se despausa un instante: volver a pausar ahí cancelaría el paso.
        if self._step_target is None and not self.p.pause:
            self.p.pause = True

    def goto_key(self, direction: int):
        idx = self.state.index
        if not len(idx):
            return
        i = self.current_frame()
        k = idx.prev_key(i - 1) if direction < 0 else idx.next_key(i + 1)
        if k is not None:
            self.goto_frame(k)

    def _focus_video(self):
        """Devuelve el teclado al vídeo: tras escribir en una casilla e Intro o Escape, I, O y las flechas vuelven a
        actuar sobre él (0.14.1)."""
        QTimer.singleShot(0, self.view.setFocus)  # después de que la casilla termine de atender la tecla

    def _frame_typed(self):
        if self._frame_edited:  # salir de la casilla sin haber escrito no mueve ni pausa el vídeo
            self._frame_edited = False
            self.goto_frame(self.frame_spin.value())

    TIME_TIP = "Tiempo desde el inicio del vídeo. Pulse para escribir a qué tiempo ir"

    def goto_time_dialog(self):
        """«Ir a un tiempo…» (Ctrl+Mayús+G o clic en el tiempo; 0.15.0)."""
        if not self.state.path or self.state.is_image or self.state.unreadable:
            return
        from ..dialogs.goto_dialog import GotoTimeDialog
        dlg = GotoTimeDialog(self.state, self._target_time() or 0.0, self)
        if dlg.exec() and dlg.value is not None:
            self.goto_time(dlg.value)
        self._focus_video()

    def goto_time(self, t: float):
        """Al fotograma que se ve en el segundo `t`; si aún no hay índice, al tiempo escrito."""
        if len(self.state.index):
            self.goto_frame(self.state.index.frame_at(t))
        else:
            self._pause_for_step()
            self.seek_abs(t)

    def focus_frame_box(self):
        self.frame_spin.setFocus()
        self.frame_spin.selectAll()

    def _swipe_step(self, n: int):
        """Trackpad: deslizar dos dedos en horizontal pasa fotogramas en un vídeo y fotos en modo foto."""
        if self.state.is_image:
            self.photo_step(n)
        else:
            self.step(n)

    JUMPS = [("f5", "5 fotogramas"), ("f10", "10 fotogramas"), ("f25", "25 fotogramas"), ("ms100", "100 ms"),
             ("ms500", "500 ms"), ("ms1000", "1 s"), ("ms5000", "5 s")]

    def _jump_tips(self):
        j = str(self.settings.value("nav/jump", "f10"))
        text = dict(self.JUMPS).get(j, "10 fotogramas")
        for b, word, key in ((getattr(self, "big_back_btn", None), "atrás", "←"),
                             (getattr(self, "big_fwd_btn", None), "adelante", "→")):
            if b is not None:
                b.setToolTip(f"{text} {word} (Mayús+{key}) · se cambia en Reproducir › Salto con Mayús + flecha")

    def big_jump(self, d: int):
        """Mayús + flecha y los botones ⏪ ⏩: salto configurable en fotogramas o en milisegundos
        (Reproducir › Salto con Mayús + flecha)."""
        self._jump_tips()
        j = str(self.settings.value("nav/jump", "f10"))
        if j.startswith("ms"):
            if not self.state.path or self.state.is_image:
                return
            self._pause_for_step()
            t = (self._target_time() or 0.0) + d * int(j[2:]) / 1000.0
            dur = self.p.duration or 0.0
            self.seek_abs(max(0.0, min(t, dur)) if dur else max(0.0, t))
        else:
            self.step(d * int(j[1:] or 10))

    def instant_replay(self):
        """R: vuelve N segundos atrás, reproduce a la velocidad actual y se detiene donde estaba."""
        if not self.state.path or self.state.is_image:
            return
        n = float(self.settings.value("nav/replay", 5))
        t0 = self._target_time() or 0.0
        if t0 <= 0:
            return
        self._replay_until = t0
        self._replay_wait = time.monotonic() + 5.0  # el salto atrás aún no ha llegado
        self.seek_abs(max(0.0, t0 - n))
        self.p.pause = False
        self.statusBar().showMessage(f"Repetición de los últimos {n:g} s; se detendrá en {human_time(t0)}", 3000)

    def _check_replay(self, t: float | None):
        ru = getattr(self, "_replay_until", None)
        if ru is None or t is None:
            return
        if self._replay_wait:
            # Hasta que mpv llega atrás, la posición y la pausa que se leen son las de antes del salto: la repetición se
            # daba por terminada nada más empezar y el vídeo seguía sin pararse (0.17.0).
            if (self._seek_busy or t >= ru - 0.0005) and time.monotonic() < self._replay_wait:
                return
            self._replay_wait = 0.0
        if t >= ru - 0.0005 or self.p.pause:
            self._replay_until = None
            if not self.p.pause:
                self.p.pause = True
                self.seek_abs(ru)

    def _slow_hold(self, on: bool):
        """Mantener S: cámara lenta (¼) mientras se pulsa; al soltar se recupera la velocidad y la pausa.
        No cambia la cadencia del archivo: solo la velocidad de reproducción."""
        if not self.state.path or self.state.is_image:
            return
        if on and getattr(self, "_slow_prev", None) is None:
            self._slow_prev = (float(self.p.speed or 1.0), bool(self.p.pause))
            self.p.speed = 0.25
            self.p.pause = False
        elif not on and getattr(self, "_slow_prev", None) is not None:
            sp, paused = self._slow_prev
            self._slow_prev = None
            self.p.speed = sp
            self.p.pause = paused

    def _jkl_key(self, k, repeat: bool):
        """Transporte J / K / L de los editores de vídeo (auditoría 0.11.1, U-03): L adelante y cada pulsación
        dobla la velocidad (1×, 2×, 4×, 8×); J igual hacia atrás; K pausa. Con K pulsada, J y L van fotograma a
        fotograma. El bucle del tramo pasa a {MOD}+L."""
        if not self.state.path or self.state.is_image:
            return
        if k == Qt.Key_K:
            if not repeat:
                self._k_down = True
                self._jkl = 0.0
                self._on_shuttle(0.0)
            return
        sign = 1 if k == Qt.Key_L else -1
        if getattr(self, "_k_down", False):
            self.step(sign)
            return
        if repeat:
            return
        cur = getattr(self, "_jkl", 0.0)
        try:
            playing = not self.p.pause
        except Exception:
            playing = False
        if not playing:
            cur = 0.0
        nxt = sign * 1.0 if cur * sign <= 0 else max(-8.0, min(8.0, cur * 2))
        self._jkl = nxt
        self._on_shuttle(nxt)
        toast(self, f"{'Adelante' if nxt > 0 else 'Atrás'} {abs(nxt):g}×", "J / L cambian la velocidad, K pausa.")

    def goto_event(self, kind: str, d: int):
        """Congelación (imagen repetida) o discontinuidad (salto de tiempo) siguiente / anterior."""
        a = self.state.analysis
        if not self.state.path or self.state.is_image:
            return
        if a is None:
            QMessageBox.information(self, "Analizar", "Hace falta el análisis de fotogramas (Analizar › Analizar archivo).")
            return
        i = self.current_frame()
        if kind == "freeze":
            starts = [k for k in range(len(a.near_dup)) if a.near_dup[k] and (k == 0 or not a.near_dup[k - 1])]
            starts = [max(0, k - 1) for k in starts]  # la primera imagen que se repite
        else:
            st = a.stats()
            starts = [k + 1 for k in st.get("gap_frames", [])]
        cand = [k for k in starts if (k > i if d > 0 else k < i)]
        if not cand:
            self.statusBar().showMessage("No hay más en esa dirección", 2500)
            return
        self.goto_frame(cand[0] if d > 0 else cand[-1])

    def step(self, n: int):
        if not self.state.path or self.state.is_image:
            return
        self._pause_for_step()
        if not len(self.state.index):
            try:
                self.p.command_async("frame-step" if n > 0 else "frame-back-step")
            except Exception:
                pass
            return
        idx = self.state.index
        i = self.current_frame()
        if n == 1 and i + 1 < len(idx):
            if not self._seek_busy and self._want_t is None:
                # Lo más rápido: decodificar solo el siguiente fotograma.
                self._want_t = idx.times[i + 1]
                self._seek_busy = True
                if self._frame_step(idx.times[i + 1]):
                    return
            elif self._step_target is not None and self._seek_pending is None:
                # Ya se está avanzando de uno en uno (tecla mantenida): encadenar otro paso.
                self._steps_pending += 1
                self._want_t = idx.times[i + 1]
                return
        self.goto_frame(i + n)

    def _frame_step(self, target: float, retry: int = 0) -> bool:
        self._step_target = target
        self._step_retry = retry
        self._seek_guard.start(400)  # red de seguridad si el paso no llega
        self._step_poll.start()
        try:
            self.p.command_async("frame-step")
            return True
        except Exception:
            self._seek_reset()
            return False

    def _step_check(self):
        if self._step_target is None:
            self._step_poll.stop()
            return
        t = self._time()
        if t is None or abs(t - self._step_target) >= 0.0005 or not self.p.pause:
            return  # mpv aún no ha terminado el paso (lo marca volviendo a pausa)
        idx = self.state.index
        if self._steps_pending > 0 and self._seek_pending is None:
            self._steps_pending -= 1
            j = idx.frame_at(self._step_target) + 1
            if j < len(idx):
                self._frame_step(idx.times[j])
                return
        self._seek_settled()

    # ================================================================== velocidad y sonido
    def _fill_speed_menu(self):
        self.speed_menu.clear()
        g = QActionGroup(self.speed_menu)
        for i in range(self.speed.count()):
            a = self.speed_menu.addAction(self.speed.itemText(i), lambda i=i: self.speed.setCurrentIndex(i))
            a.setCheckable(True)
            a.setChecked(i == self.speed.currentIndex())
            g.addAction(a)

    def _set_mute(self, on: bool):
        self.p.mute = on
        self.mute_btn.setProperty("iconName", "volume-x" if on else "volume-2")
        self.mute_btn.setIcon(theme.icon("volume-x" if on else "volume-2"))

    def _set_volume(self, v: int):
        self.p.volume = v
        self.settings.setValue("volume", v)
        if v > 0 and self.mute_btn.isChecked():
            self.mute_btn.setChecked(False)

    def _fill_audio_menu(self):
        self.audio_menu.clear()
        tracks = [t for t in (self.p.track_list or []) if t.get("type") == "audio"]
        if not tracks:
            self.audio_menu.addAction("Sin pistas de audio").setEnabled(False)
        for t in tracks:
            label = f"{t.get('id')}: {t.get('lang') or ''} {t.get('title') or ''} ({t.get('codec')})"
            a = self.audio_menu.addAction(label, lambda tid=t.get("id"): setattr(self.p, "aid", tid))
            a.setCheckable(True)
            a.setChecked(bool(t.get("selected")))
