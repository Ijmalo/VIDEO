"""F6 · Herramientas periciales y expedientes (parte de la ventana principal).

Mediciones guardadas con sensibilidad, comparador original/ajustada, histograma, preajustes e historial de
ajustes con copia selectiva, gestor de casos con sesión guardada, plantilla de datos impresos y manifiesto
de derivados. Se separa de mainwindow.py solo para mantenerlo legible: todo usa el estado de la ventana."""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDockWidget, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout)

from .services import aspect
from .ui import video_keys
from .ui.feedback import toast

# Grupos de ajustes de imagen que se pueden copiar por separado (clave del grupo, texto, claves de _get_adjust)
ADJ_GROUPS = [
    ("eq", "Brillo, contraste, gamma y saturación", ("brightness", "contrast", "gamma", "saturation")),
    ("sharpen", "Nitidez", ("sharpen",)),
    ("levels", "Niveles (negro y blanco)", ("black", "white")),
    ("curve", "Curva", ("curve",)),
    ("histeq", "Ecualizar histograma", ("histeq",)),
    ("gray", "Escala de grises", ("gray",)),
    ("deint", "Desentrelazar", ("deint",)),
]
IMAGE_KEYS = tuple(k for _g, _t, ks in ADJ_GROUPS for k in ks)
NEUTRAL = {"brightness": 0, "contrast": 0, "gamma": 0, "saturation": 0, "sharpen": 0, "black": 0, "white": 100,
           "curve": 0, "histeq": False, "gray": False, "deint": False}
# Preajustes de partida: solo cambian la vista (como cualquier ajuste) y se pueden retocar después
ADJ_PRESETS = [
    ("matricula", "Matrícula (contraste y nitidez, en grises)",
     {"contrast": 30, "sharpen": 10, "black": 5, "white": 95, "gray": True}),
    ("semaforo", "Semáforo (luces sin quemar, color reforzado)",
     {"brightness": -15, "contrast": 5, "gamma": -10, "saturation": 35}),
    ("oscura", "Zona oscura (levantar sombras)",
     {"brightness": 10, "gamma": 40, "white": 85}),
]
CASE_COLORS = ["#22c55e", "#3b82f6", "#f59e0b", "#ec4899", "#8b5cf6", "#14b8a6", "#ef4444", "#84cc16"]
SESSION_FILE = "sesion.json"
SESSION_SCHEMA = 1


def case_colour(root) -> str:
    h = hashlib.sha1(str(Path(str(root)).resolve()).encode()).digest()
    return CASE_COLORS[h[0] % len(CASE_COLORS)]


class CopyAdjustDialog(QDialog):
    """Elegir qué ajustes se copian (nunca se copian todos sin decirlo)."""

    def __init__(self, parent, current: dict):
        super().__init__(parent)
        self.setWindowTitle("Copiar ajustes elegidos")
        self.current = current
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Marque los ajustes que quiere copiar. Al pegarlos en otro archivo solo cambian esos."))
        self.checks = {}
        for g, text, keys in ADJ_GROUPS:
            c = QCheckBox(text)
            c.setChecked(any(current.get(k, NEUTRAL[k]) != NEUTRAL[k] for k in keys))
            self.checks[g] = c
            lay.addWidget(c)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.go)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.result_values: dict | None = None

    def go(self):
        keys = [k for g, _t, ks in ADJ_GROUPS if self.checks[g].isChecked() for k in ks]
        self.result_values = {k: self.current.get(k, NEUTRAL[k]) for k in keys}
        self.accept()


class F6Mixin:
    # ================================================================== mediciones guardadas
    def _build_nudge_row(self, lay):
        """Ajuste fino: mover los puntos A y B un fotograma."""
        row = QHBoxLayout()
        self.nudge_btns = {"a": [], "b": []}
        for key in ("a", "b"):
            for d in (-1, 1):
                b = QPushButton(f"{key.upper()}{d:+d}")
                b.setToolTip(f"Mover el punto {key.upper()} un fotograma {'atrás' if d < 0 else 'adelante'}")
                b.clicked.connect(lambda _=False, k=key, d=d: self.nudge_measure(k, d))
                b.setFocusPolicy(Qt.TabFocus)
                b.setEnabled(False)  # hasta que se marque el punto
                self.nudge_btns[key].append(b)
                row.addWidget(b)
        lay.addLayout(row)

    def _build_measure_extras(self, lay):
        """Lista de mediciones guardadas (en el panel Medir)."""
        # etiquetas fijas encima de cada campo (U10): el texto de ayuda dentro del campo se cortaba en un panel
        # estrecho y desaparecía al escribir
        from PySide6.QtWidgets import QLabel
        lab = QLabel("Nombre de la medición (opcional):")
        lay.addWidget(lab)
        self.meas_name = QLineEdit()
        self.meas_name.setPlaceholderText("p. ej. «Paso por el cruce»")
        lab.setBuddy(self.meas_name)
        lay.addWidget(self.meas_name)
        lab = QLabel("Procedencia de la distancia:")
        lay.addWidget(lab)
        self.meas_src = QLineEdit()
        self.meas_src.setPlaceholderText("Plano, cinta, calibración…")
        self.meas_src.setToolTip("Plano, cinta, calibración… Una línea en píxeles no da metros por sí sola.")
        lab.setBuddy(self.meas_src)
        lay.addWidget(self.meas_src)
        row = QHBoxLayout()
        sv = QPushButton("Guardar medición")
        sv.clicked.connect(self.save_measure)
        se = QPushButton("Sensibilidad…")
        se.setToolTip("Cómo cambia el resultado si A o B se movieran ±1 o más fotogramas (no es una incertidumbre "
                      "formal)")
        se.clicked.connect(self.measure_sensitivity)
        row.addWidget(sv)
        row.addWidget(se)
        lay.addLayout(row)
        self.meas_list = QListWidget()
        self.meas_list.setMaximumHeight(130)
        video_keys.install(self.meas_list)
        self.meas_list.setToolTip("Mediciones guardadas de este archivo. Doble clic: volver a cargarla.")
        self.meas_list.itemDoubleClicked.connect(self._load_measure)
        lay.addWidget(self.meas_list)
        row = QHBoxLayout()
        ld = QPushButton("Cargar")
        ld.clicked.connect(lambda: self.meas_list.currentItem() and self._load_measure(self.meas_list.currentItem()))
        rm = QPushButton("Quitar")
        rm.clicked.connect(self._remove_measure)
        row.addWidget(ld)
        row.addWidget(rm)
        row.addStretch(1)
        lay.addLayout(row)

    def _reload_measures(self):
        from .services.measurements import MeasureStore
        self.measure_store = MeasureStore(self.case.root)
        if self.measure_store.problem:
            QTimer.singleShot(0, lambda m=self.measure_store.problem: toast(self, "Mediciones", m, level="warn"))
        self._refresh_meas_list()

    # ================================================================== lo marcado en cada archivo (0.14.1)
    def _reload_work(self):
        """Almacén del caso activo. Lo que hay en pantalla se conserva al cambiar de caso, salvo que el nuevo ya
        tenga algo guardado de este mismo archivo: entonces manda lo suyo."""
        from .library.work_store import WorkStore, is_empty
        self.work_store = WorkStore(self.case.root)
        if self.work_store.problem:
            QTimer.singleShot(0, lambda m=self.work_store.problem: toast(self, "Tramos y mediciones", m, level="warn"))
        w = self.work_store.get(self.state.path) if self.state.path else None
        if w and not is_empty(w):
            self._work_path = None
            self._work_apply()

    def _work_data(self) -> dict:
        idx = self.state.index

        def mark(f):
            return [f, idx.times[f]] if f is not None and 0 <= f < len(idx) else None
        segs = [[mark(x), mark(y)] for x, y in self.segments]
        measured = self.meas["a"] is not None or self.meas["b"] is not None or self.dist.value() > 0
        return {"in": mark(self.in_f), "out": mark(self.out_f), "segments": [s for s in segs if all(s)],
                "a": mark(self.meas["a"]), "b": mark(self.meas["b"]),
                "dist": self.dist.value(), "aspect": self.aspect,
                "src": self.meas_src.text().strip() if measured else ""}

    def keep_work(self):
        """Guarda el tramo, los segmentos y la medición del archivo que se ve. Mientras no se haya leído lo que
        hubiera guardado (falta el índice) no se escribe nada, para no pisarlo."""
        if not self.state.path or getattr(self, "_work_path", None) != self.state.path or not len(self.state.index):
            return
        if not self.work_store.put(self.state.path, self.state.file_sig, self._work_data(), self.privacy_mode()):
            self.statusBar().showMessage(self.work_store.last_error, 8000)

    def _work_apply(self):
        """Recupera lo marcado en este archivo en cuanto hay índice de fotogramas. Una sola vez por apertura."""
        path, idx = self.state.path, self.state.index
        if not path or self.state.is_image or not len(idx) or getattr(self, "_work_path", None) == path:
            return
        self._work_path = path
        from .library.work_store import is_empty
        w = self.work_store.get(path)
        if not w or is_empty(w):
            return
        if w.get("sig") != self.state.file_sig:
            toast(self, "Tramos y mediciones", "El archivo ha cambiado desde que se marcaron: no se recuperan.",
                  level="warn")
            return

        def frame(m):
            if not m:
                return None
            f, t = int(m[0]), float(m[1])
            return f if 0 <= f < len(idx) and abs(idx.times[f] - t) < 1e-6 else idx.frame_at(t)
        try:
            in_f, out_f = frame(w.get("in")), frame(w.get("out"))
            segs = [(frame(x), frame(y)) for x, y in w.get("segments") or []]
            meas = {"a": frame(w.get("a")), "b": frame(w.get("b"))}
            dist, src = float(w.get("dist") or 0.0), str(w.get("src") or "")
            asp = str(w.get("aspect") or "")
        except (TypeError, ValueError, IndexError):
            toast(self, "Tramos y mediciones", "Lo guardado de este archivo no se puede leer.", level="warn")
            return
        self.in_f, self.out_f, self.segments, self.meas = in_f, out_f, segs, meas
        self._refresh_segments()
        self._update_range()
        self.dist.setValue(dist)
        self.set_aspect(asp if asp == aspect.SQUARE or aspect.parse(asp) else "")
        self.meas_src.setText(src)
        self._update_measure()
        what = [t for t, on in (("tramo", in_f is not None or out_f is not None), ("segmentos", segs),
                                ("medición", meas["a"] is not None or meas["b"] is not None or dist), ("proporción", self.aspect)) if on]
        self.statusBar().showMessage(f"Recuperado lo marcado en este archivo: {', '.join(what)}", 6000)

    def _refresh_meas_list(self):
        if not hasattr(self, "meas_list") or not hasattr(self, "measure_store"):
            return
        from .services.measurements import check_saved
        self.meas_list.clear()
        if not self.state.path or self.state.is_image:
            return
        times = list(self.state.index.times) if self.state.index is not None else []
        for m in self.measure_store.for_path(self.state.path):
            dt = abs(m.tb - m.ta)
            kmh = 3.6 * m.dist_m / dt if m.dist_m and dt > 0 else None
            it = QListWidgetItem(f"{m.name}: A {m.a} · B {m.b} · Δt {dt:.6f} s"
                                 + (f" · {kmh:.2f} km/h" if kmh is not None else ""))
            it.setData(Qt.UserRole, m.id)
            it.setForeground(QColor(m.color))
            tip = [f"Distancia: {m.dist_m:.2f} m" + (f" ({m.dist_source})" if m.dist_source else "")]
            if m.notes:
                tip.append(m.notes)
            chk = check_saved(m, times, self.state.sha256)
            if chk["estado"] in ("huella", "tiempos"):
                tip.append("⚠ " + chk["motivo"].capitalize())
                it.setText("⚠ " + it.text())
            if not m.exact_index:
                tip.append("Índice provisional al guardarla")
            it.setToolTip("\n".join(tip))
            self.meas_list.addItem(it)

    def nudge_measure(self, key: str, d: int):
        idx = self.state.index
        f = self.meas.get(key)
        if f is None or not len(idx):
            return
        self.meas[key] = max(0, min(len(idx) - 1, f + d))
        self.goto_frame(self.meas[key])
        self._update_measure()

    def measure_warnings(self) -> list[str]:
        from .services.measurements import evaluate
        a, b = self.meas.get("a"), self.meas.get("b")
        idx = self.state.index
        if a is None or b is None or not len(idx):
            return []
        an = self.state.analysis
        r = evaluate(list(idx.times), a, b, self.dist.value(), an.near_dup if an else None,
                     bool(getattr(idx, "exact", False)))
        return r.get("avisos", []) if r.get("ok") else []

    def save_measure(self):
        from .services.measurements import Measurement
        v = self._measure_values()
        if not v or v["a"] == v["b"]:
            QMessageBox.information(self, "Medición", "Marque A y B en fotogramas distintos antes de guardar.")
            return
        idx = self.state.index
        m = Measurement(path=self.state.path, a=v["a"], b=v["b"], ta=round(v["ta"], 6), tb=round(v["tb"], 6),
                        dist_m=float(v["dist"] or 0.0), name=self.meas_name.text().strip(),
                        dist_source=self.meas_src.text().strip(), sha256=self.state.sha256,
                        exact_index=bool(getattr(idx, "exact", False)))
        if self.measure_store.problem:
            QMessageBox.warning(self, "Medición", self.measure_store.problem)
            return
        try:
            self.measure_store.add(m)
        except OSError as e:
            QMessageBox.warning(self, "Medición", f"No se pudo guardar en la carpeta del caso: {e}")
            return
        self.meas_name.clear()
        self._refresh_meas_list()
        toast(self, "Medición guardada", m.name)

    def _load_measure(self, item):
        from .services.measurements import check_saved
        m = self.measure_store.get(item.data(Qt.UserRole))
        if m is None:
            return
        times = list(self.state.index.times)
        chk = check_saved(m, times, self.state.sha256)
        st = chk["estado"]
        saved = (f"Guardada: A fotograma {m.a} ({m.ta:.6f} s) · B fotograma {m.b} ({m.tb:.6f} s) · "
                 f"Δt {abs(m.tb - m.ta):.6f} s · {m.dist_m:.2f} m")
        if st == "indice":
            QMessageBox.information(self, "Medición", "El índice de fotogramas aún no cubre esta medición.")
            return
        if st == "huella":
            # otro contenido: solo revisión de lo guardado; no se aplica al archivo abierto
            QMessageBox.warning(self, "Medición", "El archivo abierto no tiene el mismo contenido (SHA-256) que "
                                "cuando se guardó la medición, así que no se aplica.\n\n" + saved)
            return
        if st == "tiempos":
            box = QMessageBox(QMessageBox.Warning, "Medición",
                              "Los tiempos de los fotogramas guardados ya no coinciden (índice distinto: p. ej. "
                              "provisional frente a exacto). La medición guardada no se recalcula.\n\n" + saved +
                              f"\nAhora: A {chk['ta_ahora']:.6f} s ({chk['da'] * 1000:+.3f} ms) · "
                              f"B {chk['tb_ahora']:.6f} s ({chk['db'] * 1000:+.3f} ms)", parent=self)
            by_t = box.addButton("Revisar en los tiempos guardados", QMessageBox.AcceptRole)
            by_f = box.addButton("Revisar en los fotogramas guardados", QMessageBox.ActionRole)
            box.addButton(QMessageBox.Cancel)
            box.exec()
            if box.clickedButton() is by_t:
                import bisect
                near = [max(0, min(len(times) - 1, bisect.bisect_left(times, t - 1e-6))) for t in (m.ta, m.tb)]
                self.meas = {"a": near[0], "b": near[1]}
            elif box.clickedButton() is by_f:
                self.meas = {"a": m.a, "b": m.b}
            else:
                return
            self.statusBar().showMessage("Medición cargada para REVISIÓN: es una medición nueva hasta que se "
                                         "guarde; la guardada no cambia.", 8000)
        else:
            self.meas = {"a": m.a, "b": m.b}
            if st == "sin_huella":
                self.statusBar().showMessage("Medición cargada; aún no se puede comprobar la huella del archivo.",
                                             6000)
        self.dist.setValue(m.dist_m)
        self.meas_src.setText(m.dist_source)
        self.goto_frame(self.meas["a"])
        self._update_measure()

    def _remove_measure(self):
        it = self.meas_list.currentItem()
        if it is None:
            return
        if QMessageBox.question(self, "Medición", f"¿Quitar «{it.text().split(':')[0]}» de las mediciones "
                                                  "guardadas? (El registro de custodia no cambia.)") != QMessageBox.Yes:
            return
        self.measure_store.remove(it.data(Qt.UserRole))
        self._refresh_meas_list()

    def measure_sensitivity(self):
        from .dialogs.f6_dialogs import SensitivityDialog
        v = self._measure_values()
        if not v or v["a"] == v["b"]:
            QMessageBox.information(self, "Sensibilidad", "Marque A y B en fotogramas distintos.")
            return
        dlg = SensitivityDialog(self, list(self.state.index.times), v["a"], v["b"], float(v["dist"] or 0.0),
                                Path(self.state.path).name)
        dlg.exec()
        self._last_sensitivity = dlg.result()

    # ================================================================== comparador
    def compare_original(self):
        if not self.state.path:
            return
        if not self.state.is_image and getattr(self, "_cmp_wait", 0) == 0:
            self.p.pause = True
        if not self.state.is_image and not self._settled():
            self._cmp_wait = getattr(self, "_cmp_wait", 0) + 1
            if self._cmp_wait > 75:
                self._cmp_wait = 0
                QMessageBox.information(self, "Comparar", "El vídeo aún no ha llegado al fotograma. Inténtelo otra vez.")
                return
            QTimer.singleShot(40, self.compare_original)
            return
        self._cmp_wait = 0
        chain = self.view_filter_chain() if self.state.is_image else self.view_filter_chain(full=True, rotate=False)
        if not chain:
            toast(self, "Comparar", "No hay ajustes de imagen: las dos vistas serán iguales.")
        sel = self._annotate_selection()
        if sel is None:
            return
        from .services.capture import capture
        from . import operations as ops
        work = Path(self.tmp) / f"comparar_{sel.session}"

        def done(cap):
            from .dialogs.f6_dialogs import CompareDialog
            title = Path(sel.src).name + (f" · fotograma {sel.ordinal}" if sel.kind == "video" else "")
            dlg = CompareDialog(self, cap.raw, cap.corrected, title, sel.rotation)
            self._compare_dlg = dlg
            dlg.show()

        self.tasks.start("Preparando la comparación", ops.in_mode(
            lambda progress=None, cancelled=None: capture(sel, work, progress, cancelled), "pericial"),
            on_done=done, on_fail=lambda msg: QMessageBox.critical(self, "Comparar", msg))

    # ================================================================== histograma
    def _build_histogram_dock(self):
        from .dialogs.f6_dialogs import HistogramPanel
        dock = QDockWidget("Histograma", self)
        dock.setObjectName("histogram_dock")
        dock.setFeatures(QDockWidget.DockWidgetClosable | QDockWidget.DockWidgetMovable
                         | QDockWidget.DockWidgetFloatable)
        self.histogram = HistogramPanel(self)
        dock.setWidget(self.histogram)
        self.addDockWidget(Qt.RightDockWidgetArea, dock)
        dock.hide()
        self.histogram_dock = dock

    # ================================================================== preajustes e historial
    def _build_adjust_extras(self, lay):
        row = QHBoxLayout()
        self.preset_box = QComboBox()
        self.preset_box.addItem("Preajuste…", None)
        for key, text, _v in ADJ_PRESETS:
            self.preset_box.addItem(text, key)
        self.preset_box.setFocusPolicy(Qt.TabFocus)
        self.preset_box.activated.connect(lambda i: self.apply_adjust_preset(self.preset_box.itemData(i)))
        row.addWidget(self.preset_box, 1)
        lay.addLayout(row)
        row = QHBoxLayout()
        row.setSpacing(4)
        self.adj_undo_btn = QPushButton("Deshacer")
        self.adj_undo_btn.setToolTip("Deshacer el último cambio de ajustes de este archivo (Ctrl+Alt+Z)")
        self.adj_undo_btn.clicked.connect(self.adjust_undo)
        self.adj_redo_btn = QPushButton("Rehacer")
        self.adj_redo_btn.setToolTip("Rehacer (Ctrl+Alt+Mayús+Z)")
        self.adj_redo_btn.clicked.connect(self.adjust_redo)
        cp = QPushButton("Copiar…")
        cp.setToolTip("Copiar solo los ajustes que elija")
        cp.clicked.connect(self.copy_adjust)
        self.adj_paste_btn = QPushButton("Pegar")
        self.adj_paste_btn.setToolTip("Pegar los ajustes copiados (solo esos)")
        self.adj_paste_btn.clicked.connect(self.paste_adjust)
        self.adj_paste_btn.setEnabled(False)
        for b in (self.adj_undo_btn, self.adj_redo_btn, cp, self.adj_paste_btn):
            b.setFocusPolicy(Qt.TabFocus)
            row.addWidget(b)
        lay.addLayout(row)
        self._adj_hist = {"path": None, "items": [], "pos": -1}
        self._adj_clip: dict | None = None
        self._adj_timer2 = QTimer(self)
        self._adj_timer2.setSingleShot(True)
        self._adj_timer2.setInterval(450)
        self._adj_timer2.timeout.connect(self._adj_snapshot)
        self._adj_buttons()

    def _image_adjust(self) -> dict:
        cur = self._get_adjust()
        return {k: cur.get(k, NEUTRAL[k]) for k in IMAGE_KEYS}

    def _adj_note(self):
        if hasattr(self, "_adj_timer2"):
            self._adj_timer2.start()

    def _adj_snapshot(self):
        h = self._adj_hist
        snap = self._image_adjust()
        if h["path"] != self.state.path:  # historial propio de cada archivo
            h.update(path=self.state.path, items=[snap], pos=0)
        elif h["items"] and h["items"][h["pos"]] == snap:
            pass
        else:
            del h["items"][h["pos"] + 1:]
            h["items"].append(snap)
            if len(h["items"]) > 100:
                h["items"].pop(0)
            h["pos"] = len(h["items"]) - 1
            if hasattr(self, "push_undo"):  # también con Ctrl+Z (deshacer general de la ventana)
                path = self.state.path

                def same(fn):
                    def run():
                        if self.state.path != path:
                            self.statusBar().showMessage("Ese ajuste era de otro archivo: ábralo para deshacerlo", 4000)
                            return False
                        fn()
                    return run
                self.push_undo("Ajustes de imagen", same(self.adjust_undo), same(self.adjust_redo))
        self._adj_buttons()

    def _adj_buttons(self):
        h = self._adj_hist
        same = h["path"] == self.state.path
        self.adj_undo_btn.setEnabled(same and h["pos"] > 0)
        self.adj_redo_btn.setEnabled(same and h["pos"] < len(h["items"]) - 1)

    def _apply_image_adjust(self, vals: dict):
        cur = self._get_adjust()
        cur.update(vals)
        self._set_adjust(cur)

    def adjust_undo(self):
        self._adj_timer2.stop()
        self._adj_snapshot()
        h = self._adj_hist
        if h["path"] == self.state.path and h["pos"] > 0:
            h["pos"] -= 1
            self._apply_image_adjust(h["items"][h["pos"]])
        self._adj_buttons()

    def adjust_redo(self):
        h = self._adj_hist
        if h["path"] == self.state.path and h["pos"] < len(h["items"]) - 1:
            h["pos"] += 1
            self._apply_image_adjust(h["items"][h["pos"]])
        self._adj_buttons()

    def apply_adjust_preset(self, key):
        self.preset_box.setCurrentIndex(0)
        p = next((v for k, _t, v in ADJ_PRESETS if k == key), None)
        if p is None or not self.state.path:
            return
        self._adj_timer2.stop()
        self._adj_snapshot()
        vals = dict(NEUTRAL)
        vals.update(p)
        self._apply_image_adjust(vals)
        self._adj_snapshot()
        toast(self, "Preajuste aplicado", next(t for k, t, _v in ADJ_PRESETS if k == key)
              + ". Solo cambia la vista; se puede deshacer.")

    def copy_adjust(self):
        dlg = CopyAdjustDialog(self, self._image_adjust())
        if dlg.exec() and dlg.result_values:
            self._adj_clip = dlg.result_values
            self.adj_paste_btn.setEnabled(True)
            toast(self, "Ajustes copiados", ", ".join(t for g, t, ks in ADJ_GROUPS if ks[0] in self._adj_clip))
        elif dlg.result() and not dlg.result_values:
            toast(self, "Copiar ajustes", "No se eligió ningún ajuste.")

    def paste_adjust(self):
        if not self._adj_clip or not self.state.path:
            return
        self._adj_timer2.stop()
        self._adj_snapshot()
        self._apply_image_adjust(dict(self._adj_clip))
        self._adj_snapshot()

    # ================================================================== casos y sesión
    def known_cases(self) -> list[str]:
        r = self.settings.value("cases/known", [])
        if isinstance(r, str):
            r = [r]
        out = [str(x) for x in (r or [])]
        cur = str(self.case.root)
        if cur not in out:
            out.insert(0, cur)
        return out

    def _remember_case(self, root: str):
        if self.privacy_mode():
            return
        lst = [c for c in self.known_cases() if os.path.abspath(c) != os.path.abspath(root)]
        lst.insert(0, str(root))
        self.settings.setValue("cases/known", lst[:40])

    def forget_case(self, root: str):
        """Quita el caso de la lista (la carpeta y sus archivos no se tocan)."""
        lst = [c for c in self.known_cases() if os.path.abspath(c) != os.path.abspath(root)]
        self.settings.setValue("cases/known", lst)

    def case_manager(self):
        from .dialogs.f6_dialogs import CaseManagerDialog
        CaseManagerDialog(self).exec()

    def session_data(self) -> dict:
        if getattr(self, "_cur_doc", -1) >= 0:
            try:
                self._save_doc()
            except Exception:
                pass
        docs = []
        for d in getattr(self, "docs", []):
            p = d.get("path")
            if not p:
                continue
            st, ui = d.get("state") or {}, d.get("ui") or {}
            docs.append({"path": p, "sig": st.get("file_sig"), "t": ui.get("t"), "adj": ui.get("adj"),
                         "zoom": ui.get("zoom"), "rot": ui.get("rot"), "explore": bool(d.get("explore"))})
        t = None
        try:
            if self.state.path and not self.state.is_image:
                t = float(self._target_time())
        except Exception:
            t = None
        return {"schema": SESSION_SCHEMA, "guardada": datetime.now().astimezone().isoformat(timespec="seconds"),
                "pestañas": docs, "actual": self.state.path, "t": t,
                "sig": self.state.file_sig if self.state.path else None,
                "nota": "Sesión de trabajo del visor. Solo indica qué estaba abierto; no altera ningún original."}

    def save_session(self):
        """Guarda la sesión en la carpeta del caso (pestañas y posición). Nunca en modo privacidad y nunca en
        un caso que no sea el activo."""
        if self.privacy_mode() or not getattr(self, "case", None) or not getattr(self, "docs", None):
            return
        try:
            root = Path(self.case.root)
            if not root.is_dir():
                return
            data = self.session_data()
            tmp = root / f".{SESSION_FILE}.{os.getpid()}.tmp"
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, root / SESSION_FILE)
        except Exception:
            pass

    def offer_session_restore(self) -> bool:
        p = Path(self.case.root) / SESSION_FILE
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if d.get("schema") != SESSION_SCHEMA:
                return False
        except Exception:
            return False
        tabs = [x for x in d.get("pestañas", []) if x.get("path")]
        present = [x for x in tabs if Path(x["path"]).is_file()]
        if not present:
            return False
        open_now = {dd.get("path") for dd in getattr(self, "docs", [])}
        if all(x["path"] in open_now for x in present):
            return False
        missing = len(tabs) - len(present)
        if QMessageBox.question(self, "Continuar sesión",
                                f"Este caso tiene una sesión guardada ({d.get('guardada', '?')}) con "
                                f"{len(present)} archivo(s) abiertos" + (f" ({missing} ya no están disponibles)"
                                                                          if missing else "")
                                + ".\n\n¿Volver a abrirlos?") != QMessageBox.Yes:
            return False
        from .hashing import file_sig
        changed = []
        for x in present:
            if x.get("sig") and file_sig(x["path"]) != x["sig"]:
                changed.append(Path(x["path"]).name)
        self._open_in_tabs([x["path"] for x in present])
        # Ajustes y posición de cada pestaña: se aplican al volver a ella (perezoso) y solo si el archivo
        # sigue siendo el mismo (firma rápida igual); si cambió, se abre limpio.
        by_path = {str(Path(x["path"]).resolve()): x for x in present if Path(x["path"]).name not in changed}
        for i, dd in enumerate(self.docs):
            x = by_path.get(dd.get("path"))
            if x and i != self._cur_doc and not dd.get("state"):
                dd["ui"] = {"adj": x.get("adj"), "t": x.get("t")}
        cur = d.get("actual")
        if cur and Path(cur).is_file():
            same = not d.get("sig") or file_sig(cur) == d.get("sig")
            self.open_file(cur, new_tab=True)
            x = by_path.get(str(Path(cur).resolve()))
            if same and x:
                if x.get("adj"):
                    self._set_adjust(x["adj"])
                if d.get("t") is not None and not self.state.is_image:
                    self._goto_file_time(cur, float(d["t"]))
        if changed:
            QMessageBox.warning(self, "Continuar sesión", "Estos archivos han cambiado desde que se guardó la sesión; "
                                                          "se abren desde el principio:\n\n" + "\n".join(changed[:20]))
        return True

    # ================================================================== plantilla y manifiesto
    def stamp_template(self):
        from .dialogs.f6_dialogs import StampTemplateDialog
        StampTemplateDialog(self).exec()

    def build_manifest(self):
        from .services import manifest
        from .dialogs.save import ask_file
        default = Path(self.case.root) / "manifiesto_derivados.json"
        out = ask_file(self, default, "Guardar manifiesto de derivados")
        if not out:
            return
        try:
            data = manifest.build(self.case, Path(out))
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "Manifiesto", f"No se pudo crear el manifiesto: {e}")
            return
        from .hashing import sha256
        self.case.log("Manifiesto de derivados", detalles={
            "derivados": len(data["derivados"]), "sustituidas": len(data["versiones_sustituidas"]),
            "sin_huella": len(data["sin_huella"]), "registro_danado": data["registro_danado"]},
            salidas=[{"archivo": str(out), "sha256": sha256(str(out))}])
        warn = []
        if not data["derivados"]:
            warn.append("no hay derivados registrados")
        if data["sin_huella"]:
            warn.append(f"{len(data['sin_huella'])} salida(s) sin huella no incluidas")
        if data["registro_danado"]:
            warn.append("el registro tiene líneas dañadas")
        toast(self, "Manifiesto creado", f"{len(data['derivados'])} derivado(s) · {Path(out).name}"
              + ("\n⚠ " + "; ".join(warn) if warn else ""), level="warn" if warn else "ok")
        self._last_manifest = str(out)

    def verify_manifest(self, path: str | None = None):
        from .services import manifest
        from .dialogs.f6_dialogs import show_manifest_result
        from .dialogs.ops_dialogs import run_with_progress
        if not path:
            from PySide6.QtWidgets import QFileDialog
            path, _ = QFileDialog.getOpenFileName(self, "Manifiesto a verificar", str(self.case.root),
                                                  "Manifiesto (*.json)")
        if not path:
            return
        root = None
        try:
            if manifest.case_root_of(Path(path)) is None:
                from PySide6.QtWidgets import QFileDialog
                root = QFileDialog.getExistingDirectory(self, "Localice la carpeta del caso del manifiesto",
                                                        str(Path(path).parent))
                if not root:
                    return
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "Manifiesto", f"No se pudo leer el manifiesto: {e}")
            return

        def done(res):
            self._last_manifest_check = res
            self.case.log("Verificación de manifiesto", detalles={
                "manifiesto": str(path), "total": res["total"], "coinciden": len(res["coinciden"]),
                "cambiados": res["cambiados"], "faltan": res["faltan"], "avisos": res.get("avisos"),
                "carpeta_del_caso": res.get("caso_raiz")})
            show_manifest_result(self, res)

        run_with_progress(self, "Verificando el manifiesto",
                          lambda progress=None, cancelled=None: manifest.verify(Path(path), progress, cancelled,
                                                                               Path(root) if root else None),
                          on_done=done)

    # ================================================================== indicador del caso
    def _case_lbl_text(self) -> str:
        root = Path(str(self.case.root))
        col = case_colour(root)
        name = root.name if self.privacy_mode() else str(root)
        return f"<span style='color:{col}'>●</span> Caso: <b>{name}</b>"

