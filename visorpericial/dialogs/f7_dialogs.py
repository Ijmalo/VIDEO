"""F7: comparación multicámara sincronizada, paleta de comandos y centro de tareas."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unicodedata
import uuid
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QPushButton, QSlider, QTableWidget,
                               QTableWidgetItem, QVBoxLayout)

from .. import jobs, media
from ..services import aspect, multicam as MC

SYNC_FILE = "sincronizacion.json"


def _norm(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


# ====================================================================== multicámara
class MultiCamDialog(QDialog):
    """Dos cámaras con navegación enlazada por la referencia común o independiente. Cada una conserva sus
    tiempos nativos; si una no tiene imagen en ese instante se muestra «Sin imagen»."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Comparar cámaras sincronizadas")
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.resize(1200, 760)
        self.tmp = Path(tempfile.mkdtemp(prefix="vp_multicam_"))
        st = win.state
        from ..hashing import file_sig
        self.cams = [self._cam(st.path, st.index, st.info, win.sha_of(st.path), file_sig(st.path)), None]
        self.cams[0]["size"] = aspect.target(st.info, getattr(win, "aspect", ""))  # la proporción que se ve en el visor
        self.pairs: list[tuple[float, float]] = []
        self.sync = MC.fit([])
        # Caché de fotogramas por (cámara, generación de carga, fotograma): un fotograma de una cámara B
        # anterior nunca se confunde con el del mismo número de la nueva.
        self.gen = [0, 0]
        self._loading = False
        self.sync_note = ""
        self.cache: dict[tuple[int, int, int], str] = {}
        self.shown: list[tuple[int | None, float | None]] = [(None, None), (None, None)]
        self._busy: set = set()
        lay = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(QLabel(f"Cámara A (referencia): <b>{Path(st.path).name}</b>"))
        row.addStretch(1)
        row.addWidget(QLabel("Cámara B:"))
        self.b_combo = QComboBox()
        self.b_combo.addItem("Elija un vídeo…", None)
        for e in win.files.model.entries:
            if media.is_video(e.path) and os.path.abspath(e.path) != os.path.abspath(st.path):
                self.b_combo.addItem(Path(e.path).name, e.path)
        self.b_combo.activated.connect(lambda i: self.load_b(self.b_combo.itemData(i)))
        row.addWidget(self.b_combo, 1)
        lay.addLayout(row)
        views = QHBoxLayout()
        self.views, self.caps = [], []
        for _k in range(2):
            col = QVBoxLayout()
            v = QLabel()
            v.setAlignment(Qt.AlignCenter)
            v.setMinimumSize(360, 220)
            v.setStyleSheet("background:#111;color:#ddd")
            cap = QLabel()
            cap.setTextInteractionFlags(Qt.TextSelectableByMouse)
            cap.setWordWrap(True)
            col.addWidget(v, 1)
            col.addWidget(cap)
            views.addLayout(col, 1)
            self.views.append(v)
            self.caps.append(cap)
        lay.addLayout(views, 1)
        nav = QHBoxLayout()
        nav.addWidget(QLabel("A:"))
        self.a_slider = QSlider(Qt.Horizontal)
        self.a_slider.setRange(0, max(0, len(st.index) - 1))
        self.a_slider.setValue(max(0, min(win.current_frame(), len(st.index) - 1)))
        self.a_slider.valueChanged.connect(self._changed)
        nav.addWidget(self.a_slider, 3)
        self.linked = QCheckBox("Enlazar B con A")
        self.linked.setChecked(True)
        self.linked.toggled.connect(self._changed)
        nav.addWidget(self.linked)
        nav.addWidget(QLabel("B:"))
        self.b_slider = QSlider(Qt.Horizontal)
        self.b_slider.setEnabled(False)
        self.b_slider.valueChanged.connect(self._changed)
        nav.addWidget(self.b_slider, 3)
        lay.addLayout(nav)
        prow = QHBoxLayout()
        self.pairs_tbl = QTableWidget(0, 3)
        self.pairs_tbl.setHorizontalHeaderLabels(["Instante en A (s)", "Instante en B (s)", "Residuo (ms)"])
        self.pairs_tbl.verticalHeader().setVisible(False)
        self.pairs_tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.pairs_tbl.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.pairs_tbl.setMaximumHeight(130)
        prow.addWidget(self.pairs_tbl, 2)
        pb = QVBoxLayout()
        add = QPushButton("Añadir pareja (mismo suceso en A y B)")
        add.setToolTip("Desenlace B, lleve A y B al mismo suceso (destello, impacto, cambio de semáforo) y pulse.")
        add.clicked.connect(self.add_pair)
        rm = QPushButton("Quitar pareja")
        rm.clicked.connect(self.remove_pair)
        pb.addWidget(add)
        pb.addWidget(rm)
        pb.addStretch(1)
        prow.addLayout(pb, 1)
        lay.addLayout(prow)
        self.sync_lbl = QLabel()
        self.sync_lbl.setWordWrap(True)
        self.sync_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.sync_lbl)
        brow = QHBoxLayout()
        brow.addStretch(1)
        self.exp_btn = QPushButton("Exportar composición rotulada…")
        self.exp_btn.clicked.connect(lambda: self.export())
        close = QPushButton("Cerrar")
        close.clicked.connect(self.close)
        brow.addWidget(self.exp_btn)
        brow.addWidget(close)
        lay.addLayout(brow)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(120)
        self.timer.timeout.connect(self._render)
        self._show_sync()
        self._changed()

    # ------------------------------------------------------------------ cámaras
    @staticmethod
    def _cam(path, idx, info, sha, sig) -> dict:
        info = info or {}
        vs = media.main_video_stream(info) or {}
        st0 = media.start_time(info)
        dur = media.fnum(vs.get("duration"))
        if dur:
            dur += (media.fnum(vs.get("start_time"), st0) or st0) - st0
        else:
            dur = media.fnum(info.get("format", {}).get("duration"))
        end, reliable = MC.coverage_end(list(idx.times) if idx is not None else [], dur)
        return {"path": path, "idx": idx, "info": info, "sha": sha, "sig": sig, "stream": vs.get("index"),
                "start": st0, "end": end, "end_ok": reliable, "size": aspect.target(info)}

    def load_b(self, path: str | None, on_ready=None):
        if not path:
            return
        win = self.win
        self.gen[1] += 1
        g = self.gen[1]
        a_path, a_sha, a_sig = self.cams[0]["path"], self.cams[0]["sha"], self.cams[0]["sig"]
        self._loading = True
        self.exp_btn.setEnabled(False)

        def job(progress=None, cancelled=None):
            from ..hashing import file_sig, sha256_stable
            sig = file_sig(path)
            info = media.probe(path)
            idx = media.packet_index(path, info)
            if not len(idx):
                raise RuntimeError("No se encontraron fotogramas de vídeo en el archivo.")
            sha = sha256_stable(path, cancelled=cancelled)
            if file_sig(path) != sig:
                raise RuntimeError("El archivo cambió mientras se preparaba.")
            # La sincronización se guarda por la identidad (huella) de las dos cámaras, así que A necesita la suya.
            ash = a_sha if (a_sha and file_sig(a_path) == a_sig) else sha256_stable(a_path, cancelled=cancelled)
            return {"cam": self._cam(str(Path(path).resolve()), idx, info, sha, sig), "a_sha": ash}

        def done(res):
            if g != self.gen[1] or not self._alive():
                return  # resultado de una carga anterior: se descarta
            self._loading = False
            self.exp_btn.setEnabled(True)
            cam = res["cam"]
            if self.cams[0]["sha"] is None:
                self.cams[0]["sha"] = res["a_sha"]
            elif self.cams[0]["sha"] != res["a_sha"]:
                self.caps[0].setText("La cámara A ya no coincide con la huella con la que se abrió. "
                                     "Vuelva a abrirla antes de comparar.")
                return
            self.cams[1] = cam
            i = self.b_combo.findData(path)
            if i < 0:
                self.b_combo.addItem(Path(path).name, path)
                i = self.b_combo.count() - 1
            self.b_combo.setCurrentIndex(i)
            for key in [key for key in self.cache if key[0] == 1]:
                Path(self.cache.pop(key)).unlink(missing_ok=True)
            self.b_slider.setRange(0, len(cam["idx"]) - 1)
            self._load_sync()
            self._changed()
            if on_ready:
                on_ready()

        def fail(m):
            if g != self.gen[1] or not self._alive():
                return
            self._loading = False
            self.exp_btn.setEnabled(self.cams[1] is not None)
            self.caps[1].setText(f"No se pudo abrir: {m}")

        win.tasks.start(f"Preparando la cámara B ({Path(path).name})", job, on_done=done, on_fail=fail)

    def _alive(self) -> bool:
        try:
            self.isVisible()
            return True
        except RuntimeError:
            return False

    def _sync_key(self) -> str | None:
        """Clave por la identidad de las cámaras (huella + flujo), no por el nombre: dos archivos con el mismo
        nombre en carpetas distintas no comparten sincronización."""
        a, b = self.cams
        if not (a and b and a.get("sha") and b.get("sha")):
            return None
        return f"{a['sha']}:{a.get('stream')}|{b['sha']}:{b.get('stream')}"

    def _legacy_key(self) -> str:
        return f"{Path(self.cams[0]['path']).name}|{Path(self.cams[1]['path']).name}"

    def _load_sync(self):
        self.pairs, self.sync_note = [], ""
        key = self._sync_key()
        if key is None:
            self.sync_note = "Sincronización PROVISIONAL: falta la huella de una cámara; no se guarda ni se recupera."
            self._refit()
            return
        p = Path(self.win.case.root) / SYNC_FILE
        try:
            d = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
        except Exception as e:
            d = {}
            self.sync_note = f"No se pudo leer {SYNC_FILE} ({e}); no se modificará."
        rec = d.get(key)
        if rec is None:
            old = d.get(self._legacy_key())
            # Formato antiguo (por nombre): solo si las huellas guardadas son las de estas dos cámaras.
            if (isinstance(old, dict) and old.get("a_sha256") == self.cams[0]["sha"]
                    and old.get("b_sha256") == self.cams[1]["sha"]):
                rec = old
            elif old is not None:
                self.sync_note = ("Hay una sincronización guardada con estos nombres, pero de otros archivos "
                                  "(huellas distintas): no se aplica.")
        try:
            self.pairs = [(float(a), float(b)) for a, b in (rec or {}).get("parejas", [])]
        except (TypeError, ValueError):
            self.pairs = []
            self.sync_note = "La sincronización guardada está dañada: no se aplica."
        try:
            self._refit()
        except MC.SyncError as e:
            self.pairs = []
            self.sync_note = f"La sincronización guardada no es válida y no se aplica: {e}"
            self._refit()

    def _save_sync(self) -> bool:
        key = self._sync_key()
        if key is None:
            return False
        p = Path(self.win.case.root) / SYNC_FILE
        try:
            d = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
            if not isinstance(d, dict):
                raise ValueError("no es un objeto JSON")
        except Exception as e:
            self.sync_note = f"No se guardó la sincronización: {SYNC_FILE} está dañado ({e}) y no se pisa."
            self._show_sync()
            return False
        d[key] = {"parejas": self.pairs, "a_sha256": self.cams[0]["sha"], "b_sha256": self.cams[1]["sha"],
                  "a_flujo": self.cams[0].get("stream"), "b_flujo": self.cams[1].get("stream"),
                  "a_nombre": Path(self.cams[0]["path"]).name, "b_nombre": Path(self.cams[1]["path"]).name,
                  "guardado": datetime.now().astimezone().isoformat(timespec="seconds")}
        tmp = p.with_name(f".{SYNC_FILE}.{uuid.uuid4().hex[:8]}.tmp")
        try:
            tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, p)
        except OSError as e:
            tmp.unlink(missing_ok=True)
            self.sync_note = f"No se pudo guardar la sincronización: {e}"
            self._show_sync()
            return False
        if self.sync_note.startswith("No se"):
            self.sync_note = ""
            self._show_sync()
        return True

    # ------------------------------------------------------------------ sincronización
    def times(self, k: int) -> list[float]:
        c = self.cams[k]
        return list(c["idx"].times) if c else []

    def t_a(self) -> float | None:
        t = self.times(0)
        i = self.a_slider.value()
        return t[i] if 0 <= i < len(t) else None

    def b_frame(self) -> int | None:
        if self.cams[1] is None:
            return None
        if self.linked.isChecked():
            ta = self.t_a()
            return None if ta is None else MC.frame_at(self.times(1), MC.map_time(ta, self.sync), self.cams[1]["end"])
        return self.b_slider.value()

    def add_pair(self):
        ta = self.t_a()
        if ta is None or self.cams[1] is None:
            return
        tb = self.times(1)[self.b_slider.value()] if not self.linked.isChecked() else MC.map_time(ta, self.sync)
        self.pairs.append((round(ta, 6), round(tb, 6)))
        try:
            self._refit()
        except MC.SyncError as e:
            self.pairs.pop()
            self._refit()
            self.sync_note = f"Pareja descartada: {e}"
            self._show_sync()
            return False
        self.sync_note = ""
        self._save_sync()
        self._show_sync()
        return True

    def remove_pair(self):
        r = self.pairs_tbl.currentRow()
        if 0 <= r < len(self.pairs):
            self.pairs.pop(r)
            self._refit()
            self._save_sync()
            self._show_sync()

    def _refit(self):
        self.sync = MC.fit(self.pairs)  # SyncError si las parejas son incoherentes (lo trata quien llama)
        self.pairs_tbl.setRowCount(0)
        for (a, b), res in zip(self.pairs, self.sync["residuals"]):
            i = self.pairs_tbl.rowCount()
            self.pairs_tbl.insertRow(i)
            for c, v in enumerate((f"{a:.6f}", f"{b:.6f}", f"{res * 1000:+.2f}")):
                self.pairs_tbl.setItem(i, c, QTableWidgetItem(v))
        self._show_sync()
        self._changed()

    def _show_sync(self):
        s = self.sync
        txt = (f"Desfase de B respecto de A: <b>{s['offset']:+.6f} s</b> · deriva <b>{s['drift_ppm']:+.1f} ppm</b> "
               f"· {s['n']} pareja(s)")
        if s.get("rms") is not None:
            txt += f" · residuo medio {s['rms'] * 1000:.2f} ms"
        if self._sync_key() is None and self.cams[1] is not None:
            txt += " · <b>PROVISIONAL</b> (sin huella de una cámara)"
        b = self.cams[1]
        if b is not None and not b.get("end_ok"):
            txt += " · fin de cobertura de B <b>estimado</b>"
        txt += (f"<br><span style='color:#9099a8'>{s['nota']} t relativo = desde el inicio de cada archivo; "
                "PTS = tiempo nativo del contenedor. Índice de paquetes de la cámara B.</span>")
        if self.sync_note:
            txt += f"<br><span style='color:#d08a2a'>⚠ {self.sync_note}</span>"
        self.sync_lbl.setText(txt)

    # ------------------------------------------------------------------ vista
    def _changed(self, *_):
        self.b_slider.setEnabled(not self.linked.isChecked() and self.cams[1] is not None)
        if self.linked.isChecked() and self.cams[1] is not None:
            f = self.b_frame()
            if f is not None:
                self.b_slider.blockSignals(True)
                self.b_slider.setValue(f)
                self.b_slider.blockSignals(False)
        self.timer.start()

    def current(self) -> list[tuple[int | None, float | None]]:
        out = []
        ia = self.a_slider.value() if self.cams[0] and len(self.cams[0]["idx"]) else None
        out.append((ia, self.times(0)[ia] if ia is not None else None))
        ib = self.b_frame()
        out.append((ib, self.times(1)[ib] if ib is not None else None))
        return out

    def _render(self):
        cur = self.current()
        for k, (i, t) in enumerate(cur):
            cam = self.cams[k]
            name = Path(cam["path"]).name if cam else "—"
            if cam is None:
                self.views[k].setText("Elija la cámara B")
                self.caps[k].setText("")
                continue
            if i is None:
                self.views[k].setPixmap(QPixmap())
                self.views[k].setText("SIN IMAGEN\n(fuera de la cobertura de esta cámara)")
                self.caps[k].setText(f"{name} · sin fotograma en este instante")
                self.shown[k] = (None, None)
                continue
            self.caps[k].setText(f"{name} · fotograma {i} · " + self._tlabel(k, t)
                                 + (f" · referencia A {MC.unmap_time(t, self.sync):.6f} s (t relativo)" if k == 1 else ""))
            path = self.cache.get((k, self.gen[k], i))
            if path:
                self._set_pix(k, path)
                self.shown[k] = (i, t)
            else:
                self._extract(k, i)

    def _set_pix(self, k, path):
        pm = QPixmap(path)
        v = self.views[k]
        v.setText("")
        v.setPixmap(pm.scaled(v.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _tlabel(self, k: int, t: float) -> str:
        return f"t relativo {t:.6f} s · PTS {t + self.cams[k]['start']:.6f} s"

    def _extract(self, k: int, i: int):
        key = (k, self.gen[k], i)
        if key in self._busy:
            return
        self._busy.add(key)
        cam = self.cams[k]
        idx = cam["idx"]
        out = self.tmp / f"c{k}_g{key[1]}_{i}_{uuid.uuid4().hex[:8]}.png"

        def job(progress=None, cancelled=None):
            from .. import operations as ops
            ops.export_frame(cam["path"], out, idx.times[i], idx.seek_gap(i), cam["stream"],
                             aspect.filters(cam["size"]), skip=idx.tie_skip(i), ordinal=i)
            return str(out)

        def stale() -> bool:
            return not self._alive() or self.gen[k] != key[1] or self.cams[k] is not cam

        def done(p):
            self._busy.discard(key)
            if stale():
                Path(p).unlink(missing_ok=True)
                return  # la cámara cambió mientras se extraía: no se mezcla con la nueva
            if len(self.cache) > 80:
                for old in list(self.cache)[:20]:
                    Path(self.cache.pop(old)).unlink(missing_ok=True)
            self.cache[key] = p
            self._render()

        def fail(m):
            self._busy.discard(key)
            if stale():
                return
            self.caps[k].setText(f"No se pudo extraer el fotograma {i}: {m}")

        jobs.start(job, on_done=done, on_fail=fail)

    def ready(self) -> bool:
        cur = self.current()
        return not self._loading and all(i is None or (k, self.gen[k], i) in self.cache
                                         for k, (i, _t) in enumerate(cur) if self.cams[k])

    # ------------------------------------------------------------------ exportar
    def export(self, out: Path | None = None) -> Path | None:
        from PIL import Image
        from .save import ask_file
        from ..hashing import file_sig, sha256
        from .. import operations as ops
        if self.cams[1] is None or not self.ready():
            self.sync_lbl.setText(self.sync_lbl.text() + "<br>Espere a que se muestren las dos imágenes.")
            return None
        for k, c in enumerate(self.cams):
            if c.get("sig") is None or file_sig(c["path"]) != c["sig"]:
                self.sync_note = (f"La cámara {'AB'[k]} cambió en disco desde que se abrió: no se exporta. "
                                  "Vuelva a cargarla.")
                self._show_sync()
                return None
        cur = self.current()
        imgs, labels = [], []
        for k, (i, t) in enumerate(cur):
            cam = self.cams[k]
            name = Path(cam["path"]).name
            if i is None:
                imgs.append(None)
                labels.append([f"Cámara {'AB'[k]}: {name}", "SIN IMAGEN en este instante (fuera de cobertura)"])
            else:
                imgs.append(Image.open(self.cache[(k, self.gen[k], i)]))
                labels.append([f"Cámara {'AB'[k]}: {name}", f"Fotograma {i} · {self._tlabel(k, t)}",
                               "Imagen original (sin ajustes)" if not cam["size"] else
                               f"Sin ajustes, proporción corregida a {cam['size'][0]}×{cam['size'][1]}"])
        ta = cur[0][1]
        s = self.sync
        title = (f"COMPARACIÓN MULTICÁMARA (DERIVADA) · referencia A t relativo {ta:.6f} s · desfase B {s['offset']:+.6f} s · "
                 f"deriva {s['drift_ppm']:+.1f} ppm · {s['n']} pareja(s)")
        comp = MC.composite(imgs, labels, title)
        if out is None:
            stem = Path(self.cams[0]["path"]).stem
            out = ask_file(self, self.win.case.sub("multicamara") / f"{stem}_multicamara_{cur[0][0]}.png",
                           "Guardar composición multicámara",
                           protected=[c["path"] for c in self.cams if c])
            if not out:
                return None
        out = Path(out)
        tmp = out.with_name(f".{out.name}.tmp.png")
        comp.save(tmp)
        os.replace(tmp, out)
        h = sha256(str(out))
        self.win.case.log("Comparación multicámara", entrada=self.cams[0]["path"], entrada_sha256=self.cams[0]["sha"],
                          salidas=[{"archivo": str(out), "sha256": h}],
                          detalles={"camaras": [{"archivo": c["path"], "sha256": c["sha"],
                                                 "fotograma": cur[k][0], "t_relativo": cur[k][1],
                                                 "pts": (None if cur[k][1] is None
                                                         else round(cur[k][1] + c["start"], 6)),
                                                 "flujo": c.get("stream")}
                                                for k, c in enumerate(self.cams)],
                                    "sincronizacion": {k: v for k, v in s.items() if k != "residuals"},
                                    "parejas": self.pairs, "residuos": s["residuals"], "derivada": True,
                                    "software": ops.MODE})
        self.last_export = str(out)
        return out

    def closeEvent(self, e):
        shutil.rmtree(self.tmp, ignore_errors=True)
        super().closeEvent(e)


# ====================================================================== paleta de comandos
class CommandPalette(QDialog):
    """Buscar y ejecutar cualquier orden de los menús escribiendo parte de su nombre."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Buscar comando")
        self.resize(620, 460)
        lay = QVBoxLayout(self)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("Escriba para buscar (p. ej. «exportar», «marcador», «histograma»)…")
        self.edit.textChanged.connect(self.refresh)
        self.edit.returnPressed.connect(self.go)
        lay.addWidget(self.edit)
        self.list = QListWidget()
        self.list.itemActivated.connect(lambda _it: self.go())
        lay.addWidget(self.list, 1)
        self.actions = self.collect(win)
        self.refresh()
        self.edit.setFocus()

    @staticmethod
    def collect(win) -> list[tuple[str, object]]:
        out, seen = [], set()

        def walk(menu, path):
            for a in menu.actions():
                # lo que el modo actual oculta (Ver oculta las herramientas periciales) tampoco se ofrece aquí
                if a.isSeparator() or not a.isVisible():
                    continue
                if a.menu() is not None:
                    walk(a.menu(), path + [a.text().replace("&", "")])
                    continue
                if not a.text() or id(a) in seen:
                    continue
                seen.add(id(a))
                out.append((" › ".join(path + [a.text().replace("&", "")]), a))

        for top in win.menuBar().actions():
            if top.menu() is not None and top.isVisible():
                walk(top.menu(), [top.text().replace("&", "")])
        # también los menús de los botones de la barra superior («Editar vídeo», «Exportar», «En lote»…):
        # recortar, unir o exportar solo están ahí (auditoría 0.11.1, F-06)
        from PySide6.QtWidgets import QToolBar, QToolButton, QWidgetAction
        for tb in win.findChildren(QToolBar):
            for a in tb.actions():
                if a.isSeparator() or not a.isVisible():
                    continue
                w = tb.widgetForAction(a)
                if isinstance(w, QToolButton) and w.menu() is not None:
                    name = w.text().replace("&", "").strip() or w.toolTip()
                    walk(w.menu(), [name])
                elif not isinstance(a, QWidgetAction) and a.text() and id(a) not in seen:
                    seen.add(id(a))
                    out.append((a.text().replace("&", ""), a))
        return out

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Down, Qt.Key_Up) and self.list.count():
            r = self.list.currentRow() + (1 if e.key() == Qt.Key_Down else -1)
            self.list.setCurrentRow(max(0, min(self.list.count() - 1, r)))
            return
        super().keyPressEvent(e)

    def refresh(self, *_):
        words = _norm(self.edit.text()).split()
        self.list.clear()
        self.shown = []
        q = " ".join(words)
        found = []
        for text, a in self.actions:
            if words and not all(w in _norm(text) for w in words):
                continue
            leaf = _norm(text.split(" › ")[-1])
            found.append((0 if q and leaf.startswith(q) else 1 if all(w in leaf for w in words) else 2, text, a))
        found.sort(key=lambda x: x[0])
        for _score, text, a in found:
            sc = a.shortcut().toString()
            it = QListWidgetItem(text + (f"    ({sc})" if sc else ""))
            it.setData(Qt.UserRole, len(self.shown))
            if not a.isEnabled():
                it.setFlags(it.flags() & ~Qt.ItemIsEnabled)
            self.shown.append(a)
            self.list.addItem(it)
        if self.list.count():
            self.list.setCurrentRow(0)

    def go(self):
        it = self.list.currentItem()
        if it is None:
            return
        a = self.shown[it.data(Qt.UserRole)]
        if not a.isEnabled():
            return
        self.accept()
        QTimer.singleShot(0, a.trigger)


# ====================================================================== centro de tareas
class TaskCenterDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Centro de tareas")
        self.resize(720, 460)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("<b>En marcha</b>"))
        self.running = QTableWidget(0, 2)
        self.running.setHorizontalHeaderLabels(["Tarea", "Progreso"])
        self.running.verticalHeader().setVisible(False)
        self.running.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.running.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.running.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        lay.addWidget(self.running, 1)
        row = QHBoxLayout()
        c1 = QPushButton("Cancelar la seleccionada")
        c1.clicked.connect(self.cancel_selected)
        c2 = QPushButton("Cancelar todas")
        c2.clicked.connect(self.cancel_all)
        row.addWidget(c1)
        row.addWidget(c2)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(QLabel("<b>Terminadas en esta sesión</b> (doble clic: ver detalles)"))
        self.hist = QTableWidget(0, 3)
        self.hist.setHorizontalHeaderLabels(["Hora", "Tarea", "Resultado"])
        self.hist.verticalHeader().setVisible(False)
        self.hist.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.hist.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.hist.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.hist.cellDoubleClicked.connect(self.details)
        lay.addWidget(self.hist, 1)
        close = QPushButton("Cerrar")
        close.clicked.connect(self.accept)
        lay.addWidget(close, 0, Qt.AlignRight)
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        self.refresh()

    def refresh(self):
        tb = self.win.tasks
        self.running.setRowCount(0)
        for title, job, prog in list(tb.tasks):
            i = self.running.rowCount()
            self.running.insertRow(i)
            self.running.setItem(i, 0, QTableWidgetItem(title))
            self.running.setItem(i, 1, QTableWidgetItem(" · ".join(x for x in (f"{int(prog[0] * 100)} %",
                                                                                   tb.stall_text(job)) if x)))
        hist = list(getattr(tb, "history", []))
        if self.hist.rowCount() != len(hist):
            self.hist.setRowCount(0)
            for h in reversed(hist):
                i = self.hist.rowCount()
                self.hist.insertRow(i)
                for c, v in enumerate((h["hora"], h["titulo"], h["estado"] + (f": {h['detalle'][:80]}"
                                                                           if h.get("detalle") else ""))):
                    self.hist.setItem(i, c, QTableWidgetItem(v))

    def cancel_selected(self):
        r = self.running.currentRow()
        tasks = list(self.win.tasks.tasks)
        if 0 <= r < len(tasks):
            tasks[r][1].cancel()

    def cancel_all(self):
        for _t, job, _p in list(self.win.tasks.tasks):
            job.cancel()

    def details(self, row: int, _col: int = 0):
        from PySide6.QtWidgets import QMessageBox
        hist = list(reversed(getattr(self.win.tasks, "history", [])))
        if 0 <= row < len(hist):
            h = hist[row]
            box = QMessageBox(self)
            box.setWindowTitle(h["titulo"])
            box.setText(f"{h['estado']} a las {h['hora']}")
            if h.get("detalle"):
                box.setDetailedText(h["detalle"])
            box.exec()
