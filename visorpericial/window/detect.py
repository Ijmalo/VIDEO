"""Buscar en el vídeo: silencios, imagen negra o congelada, cambios de escena; comparar dos archivos y medir. Parte
de la ventana principal (ver mainwindow.py)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QFileDialog, QInputDialog, QLabel, QMessageBox

from .. import media, operations as ops
from ..dialogs.ops_dialogs import run_with_progress
from ..media import human_time
from ..ui import theme
from ..ui.feedback import toast
from .common import VIDEO_FILTER


class DetectMixin:
    # ================================================================== silencios, negro y congelado
    EVENT_KINDS = {"silence": ("Silencio", "#f59e0b"), "black": ("Imagen negra", "#64748b"),
                   "freeze": ("Imagen congelada", "#ef4444"), "motion": ("Movimiento", "#22a559")}

    def _dur(self) -> float | None:
        return media.fnum((self.state.info or {}).get("format", {}).get("duration"))

    def detect_events(self, kind: str):
        if not self.state.path or self.state.is_image:
            return
        if kind == "silence" and not any(s.get("codec_type") == "audio"
                                         for s in (self.state.info or {}).get("streams", [])):
            QMessageBox.information(self, "Detectar silencios", "Este archivo no tiene audio.")
            return
        label, color = self.EVENT_KINDS[kind]
        path = self.state.path

        def done(evs):
            if path != self.state.path:
                return
            self.events = [e for e in self.events if e[2] != kind] + [(a, b, kind) for a, b in evs]
            self.events.sort()
            self.timeline.set_events([(a, b, self.EVENT_KINDS[k][1]) for a, b, k in self.events])
            self.case.log(f"Detección: {label.lower()}", entrada=path, entrada_sha256=self.state.sha256,
                          detalles={"tramos": [[round(a, 3), round(b, 3)] for a, b in evs[:1000]]})
            total = sum(b - a for a, b in evs)
            toast(self, f"{label}: {len(evs)} tramo(s)",
                  f"{total:.1f} s en total. Marcados en la línea de tiempo · Analizar › Lista de eventos detectados."
                  if evs else "No se ha encontrado ninguno.")

        run_with_progress(self, f"Detectando {label.lower()}", ops.detect_events, path, kind,
                          duration=self._dur(), on_done=done)

    def show_events(self):
        if not self.events:
            QMessageBox.information(self, "Eventos", "Todavía no hay eventos detectados. Use Analizar › "
                                                     "Buscar momentos con movimiento, o Detectar imagen negra, imagen "
                                                     "congelada o silencios.")
            return
        from PySide6.QtWidgets import QListWidget, QListWidgetItem, QVBoxLayout
        dlg = QDialog(self)
        dlg.setAttribute(Qt.WA_DeleteOnClose)
        dlg.setWindowTitle("Eventos detectados")
        dlg.resize(460, 420)
        lay = QVBoxLayout(dlg)
        lst = QListWidget()
        for a, b, k in self.events:
            it = QListWidgetItem(f"{self.EVENT_KINDS[k][0]}:  {human_time(a)} – {human_time(b)}  ({b - a:.2f} s)")
            it.setData(Qt.UserRole, a)
            lst.addItem(it)
        lst.itemDoubleClicked.connect(lambda it: self.seek_abs(it.data(Qt.UserRole)))
        lay.addWidget(QLabel("Doble clic para ir al inicio del tramo:"))
        lay.addWidget(lst)
        dlg.show()

    # ================================================================== escenas
    def detect_scenes(self):
        if not self._need_video():
            return
        thr, ok = QInputDialog.getDouble(self, "Detectar cambios de escena",
                                         "Sensibilidad (0,1 = muy sensible · 0,5 = solo cortes claros):", 0.3, 0.05,
                                         0.9, 2)
        if not ok:
            return
        dur = media.fnum((self.state.info or {}).get("format", {}).get("duration"))
        path = self.state.path

        def done(times):
            if path != self.state.path:
                return
            self.scenes = times
            self.timeline.set_scenes(times)
            self.case.log("Detección de cambios de escena", entrada=path, entrada_sha256=self.state.sha256,
                          detalles={"umbral": thr, "cambios": len(times), "tiempos": [round(t, 6) for t in times[:500]]})
            toast(self, f"{len(times)} cambios de escena",
                  "Marcados en violeta en la línea de tiempo. Alt + Re Pág / Av Pág para saltar entre ellos.")

        run_with_progress(self, "Detectando cambios de escena", ops.detect_scenes, path, thr, duration=dur,
                          on_done=done)

    def goto_scene(self, d: int):
        if not self.scenes:
            if self.state.path and not self.state.is_image:
                self.statusBar().showMessage("No hay cambios de escena: búsquelos con Analizar › Detectar cambios de "
                                             "escena", 4000)
            return
        t = self._time() or 0.0
        if d > 0:
            nxt = [s for s in self.scenes if s > t + 0.001]
            if nxt:
                self.p.pause = True
                self.seek_abs(nxt[0])
        else:
            prv = [s for s in self.scenes if s < t - 0.001]
            if prv:
                self.p.pause = True
                self.seek_abs(prv[-1])

    # ================================================================== comparar
    def compare_with(self):
        if not self._need_video():
            return
        f, _ = QFileDialog.getOpenFileName(self, "Vídeo para comparar", str(Path(self.state.path).parent),
                                           VIDEO_FILTER)
        if not f:
            return
        mode, ok = QInputDialog.getItem(self, "Comparar", "Modo:", [
            "Lado a lado", "Diferencia (resalta lo que cambia entre los dos)", "Superpuestos al 50 %"], 0, False)
        if not ok:
            return
        ref = "[vid2][vid1]scale2ref=w=oh*mdar:h=ih[v2][v1]" if mode == "Lado a lado" else "[vid2][vid1]scale2ref[v2][v1]"
        if mode == "Lado a lado":
            vgraph = f"{ref};[v1][v2]hstack[vo]"
        elif mode.startswith("Diferencia"):
            vgraph = f"{ref};[v1]format=yuv444p[a];[v2]format=yuv444p[b];[a][b]blend=all_mode=difference[vo]"
        else:
            vgraph = f"{ref};[v1]format=yuv444p[a];[v2]format=yuv444p[b];[a][b]blend=all_mode=normal:all_opacity=0.5[vo]"
        has_audio = any(s.get("codec_type") == "audio" for s in (self.state.info or {}).get("streams", []))
        graph = vgraph + (";[aid1]anull[ao]" if has_audio else "")
        t = self._time() or 0.0
        self.compare_file = f
        self._apply_aspect()
        try:
            self.p["lavfi-complex"] = graph
            self._loadfile(self.state.view_path, external_files=f, start=str(t))
            self.p.pause = True
        except Exception as e:  # noqa: BLE001
            self.compare_file = None
            self._apply_aspect()
            QMessageBox.warning(self, "Comparar", f"No se pudo comparar: {e}")
            return
        self.case.log("Comparación visual", entrada=self.state.path, entrada_sha256=self.state.sha256,
                      detalles={"comparado_con": f, "modo": mode})
        toast(self, "Comparando", f"{Path(self.state.path).name}  ↔  {Path(f).name}\nComparar › Terminar comparación "
                                  "para volver.", timeout_ms=9000)

    def end_compare(self):
        if not self.compare_file:
            return
        t = self._time() or 0.0
        self.compare_file = None
        self._apply_aspect()
        self.p["lavfi-complex"] = ""
        self._loadfile(self.state.view_path, start=str(t))
        self.p.pause = True

    # ================================================================== medir
    def show_measure(self):
        """Pestaña «Medir» del panel derecho, desde el menú o buscando «velocidad»."""
        self.panel_act.setChecked(True)
        self.tabs.setCurrentIndex(3)
        self.statusBar().showMessage("Pulse A en el primer fotograma y B en el segundo; para la velocidad, escriba "
                                     "además la distancia", 6000)

    def mark_measure(self, key: str):
        if not len(self.state.index) or self.state.is_image:
            return
        self.meas[key] = self.current_frame()
        self.request_analysis(quiet=True)  # la medición se valida con el índice exacto (se conserva el punto)
        self.tabs.setCurrentIndex(3)
        self._update_measure()

    def clear_measure(self):
        self.meas = {"a": None, "b": None}
        if hasattr(self, "meas_rows"):
            self._update_measure()

    def _measure_values(self) -> dict | None:
        """A y B se conservan tal como se marcaron (A puede ser posterior a B); el intervalo y la
        velocidad se calculan con el valor absoluto y se indica el sentido."""
        a, b = self.meas["a"], self.meas["b"]
        idx = self.state.index
        if a is None or b is None or not len(idx) or not (0 <= a < len(idx)) or not (0 <= b < len(idx)):
            return None
        lo, hi = sorted((a, b))
        dt = idx.times[hi] - idx.times[lo]
        n = hi - lo
        vs = media.main_video_stream(self.state.info or {}) or {}
        fps = media.parse_rate(vs.get("r_frame_rate"))
        an = self.state.analysis
        distinct = None
        if an and hi < len(an.near_dup):
            distinct = sum(1 for i in range(lo + 1, hi + 1) if not an.near_dup[i])
        d = self.dist.value()
        return {"a": a, "b": b, "ta": idx.times[a], "tb": idx.times[b], "frames": n, "dt": dt,
                "sentido": "B posterior a A" if b > a else ("B anterior a A" if b < a else "mismo fotograma"),
                "dt_nominal": n / fps if fps else None, "fps": fps, "distinct": distinct, "dist": d,
                "ms": d / dt if d and dt > 0 else None}

    def _update_measure(self, *_):
        idx = self.state.index
        for k, val in self.meas_rows.items():
            f = self.meas[k]
            for b in self.nudge_btns[k]:
                b.setEnabled(f is not None)
            val.setText(f"{f} · {human_time(idx.times[f])}" if f is not None and len(idx) and f < len(idx) else "—")
        self.timeline.set_measure([idx.times[f] if f is not None and f < len(idx) else None
                                   for f in (self.meas["a"], self.meas["b"])] if len(idx) else [])
        v = self._measure_values()
        if not v:
            self.meas_out.setText("Marque el punto A y el punto B (teclas A y B) en los fotogramas que quiera medir.")
            self.speed_out.setText("—")
            return
        if v["a"] == v["b"]:
            self.meas_out.setText("A y B están en el mismo fotograma: no hay intervalo que medir.")
            self.speed_out.setText("—")
            return
        lines = [f"<b>{v['frames']}</b> intervalos de fotograma · <b>{v['dt']:.6f} s</b> de intervalo PTS "
                 f"({v['sentido']})"]
        if v["dt_nominal"] is not None:
            diff = v["dt_nominal"] - v["dt"]
            warn = abs(diff) > max(0.0005, 0.01 * v["dt"])
            col = theme.colors()["warn"] if warn else theme.colors()["muted"]
            lines.append(f"<span style='color:{col}'>Con {v['fps']:.3f} fps declarados serían {v['dt_nominal']:.6f} s "
                         f"({diff:+.6f} s)</span>")
        if v["distinct"] is not None:
            lines.append(f"{v['distinct']} fotogramas distintos (sin contar repetidos)")
        wcol = theme.colors()["warn"]
        lines += [f"<span style='color:{wcol}'>⚠ {w}</span>" for w in self.measure_warnings()]
        self.meas_out.setText("<br>".join(lines))
        if v["ms"]:
            self.speed_out.setText(f"≈ {v['ms'] * 3.6:.1f} km/h  ·  {v['ms']:.2f} m/s\n(media, según los tiempos "
                                   "del archivo)")
        else:
            self.speed_out.setText("Indique la distancia para calcular la velocidad")

    def _measure_text(self) -> str:
        v = self._measure_values()
        if not v:
            return ""
        t = (f"Archivo: {self.state.path}\nSHA-256: {self.state.sha256}\n"
             f"Punto A: fotograma {v['a']} ({v['ta']:.6f} s)\nPunto B: fotograma {v['b']} ({v['tb']:.6f} s)\n"
             f"Sentido: {v['sentido']}\n"
             f"Intervalos: {v['frames']}\nIntervalo PTS (tiempos de presentación del archivo): {v['dt']:.6f} s\n"
             "Nota: el intervalo PTS equivale al tiempo real de la escena solo si el reloj de la cámara y la "
             "grabación son fieles.\n")
        if v["dt_nominal"] is not None:
            t += f"Tiempo con fps declarados ({v['fps']:.3f}): {v['dt_nominal']:.6f} s\n"
        if v["distinct"] is not None:
            t += f"Fotogramas distintos: {v['distinct']}\n"
        if v["ms"]:
            t += (f"Distancia: {v['dist']:.2f} m\nVelocidad media: {v['ms']:.2f} m/s ≈ {v['ms'] * 3.6:.1f} km/h "
                  "(distancia / intervalo PTS)\n")
        return t

    def log_measure(self):
        v = self._measure_values()
        if not v:
            return
        if not self.state.sha256:
            QMessageBox.information(self, "Medición", "Espere a que termine de calcularse la huella SHA-256 del "
                                                      "archivo: la medición se registra siempre con ella.")
            return
        self.case.log("Medición entre fotogramas", entrada=self.state.path, entrada_sha256=self.state.sha256,
                      detalles={k: (round(x, 6) if isinstance(x, float) else x) for k, x in v.items()})
        toast(self, "Medición añadida al registro", self._measure_text().splitlines()[-1])
