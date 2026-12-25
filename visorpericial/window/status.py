"""Barra de estado: caso, estado del archivo, avisos, errores y tarjeta gráfica. Parte de la ventana principal (ver
mainwindow.py)."""
from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHeaderView, QLabel, QTableWidget, QTableWidgetItem,
                               QToolButton, QVBoxLayout)

from .. import APP_AUTHOR, APP_NAME, APP_SIGNATURE, APP_VERSION, jobs, operations as ops
from ..ui import theme
from ..ui.feedback import toast


class StatusMixin:
    # ================================================================== barra de estado
    def _build_status(self):
        from ..ui.status_bar import StatusBar
        sb = StatusBar(APP_SIGNATURE, f"{APP_NAME} {APP_VERSION}\nAutor: {APP_AUTHOR}", self)
        self.setStatusBar(sb)
        sb.setSizeGripEnabled(False)
        self.case_lbl = QLabel()
        sb.addWidget(self.case_lbl, 1)
        self.hw_lbl = QLabel("")
        self.hw_lbl.setCursor(Qt.PointingHandCursor)
        self.hw_lbl.mousePressEvent = lambda _e: self.show_hw()
        # estado del archivo visible: verificación del índice (vídeo) y aviso si la vista tiene ajustes.
        # El modo ya no va aquí (está en la barra superior) ni la posición del puntero o el zoom, que
        # cambiaban de ancho con cada movimiento y hacían temblar toda la barra (ahora en la barra inferior,
        # con ancho fijo).
        self.idx_chip = QLabel("")
        self.idx_chip.setObjectName("chip")
        self.adj_chip = QLabel("")
        self.adj_chip.setObjectName("chip")
        sb.addPermanentWidget(self.idx_chip)
        sb.addPermanentWidget(self.adj_chip)
        self.watch_lbl = QLabel("")
        self.watch_lbl.setCursor(Qt.PointingHandCursor)
        self.watch_lbl.mousePressEvent = lambda _e: self.watch_folder()
        self.watch_lbl.hide()
        sb.addPermanentWidget(self.watch_lbl)
        sb.addPermanentWidget(self.tasks)
        # historial de avisos: los avisos son discretos y se retiran solos, pero ninguno se pierde
        self.avisos_btn = QToolButton()
        self.avisos_btn.setObjectName("small")
        self.avisos_btn.setIcon(theme.icon("bell", size=14))
        self.avisos_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.avisos_btn.setToolTip("Avisos de esta sesión")
        self.avisos_btn.clicked.connect(self.show_avisos)
        sb.messageChanged.connect(self._status_to_avisos)  # los mensajes de la barra también quedan anotados
        sb.addPermanentWidget(self.avisos_btn)
        self.hw_lbl.setContentsMargins(0, 0, 8, 0)  # que el texto no quede pegado al borde de la ventana
        sb.addPermanentWidget(self.hw_lbl)
        self._update_case_lbl()
        self._update_status_chips()

    def _update_status_chips(self):
        """Estado del archivo visible en palabras: verificación del índice y ajustes de la vista."""
        if not hasattr(self, "idx_chip"):
            return
        st = self.state
        if not st.path or st.is_image:
            self.idx_chip.setVisible(bool(st.path))
            self.idx_chip.setText("Foto" if st.path else "")
            self.idx_chip.setToolTip("")
        else:
            a = st.analysis
            tip = ""
            if a is not None and not a.cancelled:
                stt = a.stats()
                if a.decode_errors or a.partial:
                    txt, tip = "⚠ Incompleto", "FFmpeg encontró errores al leer el archivo: puede faltar parte."
                elif a.raw_stream:
                    txt, tip = "⏱ Tiempo reconstruido", ("Los tiempos no los grabó la cámara: los calcula el programa (flujo "
                                                             "sin contenedor o copia de un grabador).")
                elif stt.get("ties"):
                    txt, tip = "⚠ PTS ambiguo", "Hay fotogramas con el mismo tiempo de presentación."
                else:
                    txt, tip = "✓ Verificado", "Índice exacto: todos los fotogramas decodificados."
            elif st.analysis_running:
                txt, tip = "… Verificando", "Analizando todos los fotogramas."
            elif len(st.index):
                txt, tip = "Índice provisional", ("Números de fotograma según los paquetes del archivo. "
                                                  "«Analizar archivo» (Ctrl+Mayús+A) los verifica.")
            else:
                txt, tip = "Vista previa", "Aún no se ha leído el índice de fotogramas."
            self.idx_chip.setText(txt)
            self.idx_chip.setToolTip(tip)
            self.idx_chip.setVisible(True)
        adj = bool(st.path) and self._view_adjusted()
        heard = self.listening()
        self.adj_chip.setText(("Imagen y audio ajustados" if heard else "Ajustada") if adj else "Audio mejorado" if heard else
                              "Sin ajustes" if st.path else "")
        self.adj_chip.setToolTip("\n".join(x for x in (
            "La vista tiene ajustes de imagen (solo en pantalla)." if adj else "",
            f"Se oye con la mejora de la escucha: {self.listen_text()}." if heard else "") if x))
        self.adj_chip.setVisible(bool(st.path))

    def _view_adjusted(self) -> bool:
        try:
            return bool(any(self.view_eq()) or self.sharpen.value() or self.lv_black.value()
                        or self.lv_white.value() != 100 or self.curve.currentIndex() or self.histeq.isChecked()
                        or self.gray.isChecked() or self.deint.isChecked() or int(self.rot.currentData() or 0) % 360)
        except Exception:
            return False

    def set_watch_indicator(self, folder):
        if folder:
            self.watch_lbl.setText(f"👁 Vigilando {Path(folder).name}")
            self.watch_lbl.setToolTip(f"Carpeta vigilada: {folder}\nClic para ver o detener")
        self.watch_lbl.setVisible(bool(folder))

    # ================================================================== avisos y errores
    def _status_to_avisos(self, msg: str):
        if not msg:
            return
        from datetime import datetime
        from ..ui import feedback
        h = feedback._HISTORY
        if h and h[-1]["titulo"] == msg:
            return
        h.append({"hora": datetime.now().strftime("%H:%M:%S"), "nivel": "ok", "titulo": msg, "texto": "",
                  "carpeta": None})
        del h[:-300]
        self.avisos_changed()

    def avisos_changed(self):
        from ..ui.feedback import history
        btn = getattr(self, "avisos_btn", None)
        if btn is not None:
            n = len(history())
            btn.setText(str(n) if n else "")

    def show_avisos(self):
        """Los avisos de la sesión con su texto completo, el más reciente arriba (0.15.0: era un menú de una línea
        por aviso, que los cortaba)."""
        from ..dialogs.notices_dialog import NoticesDialog
        NoticesDialog(self).exec()

    def show_error_log(self):
        """Lo que ha fallado, para leerlo, copiarlo o guardarlo (0.16.3)."""
        from ..dialogs.errlog_dialog import ErrorLogDialog
        ErrorLogDialog(self).exec()

    def _tell_unexpected(self):
        now = time.monotonic()
        if getattr(self, "_closing", False) or now - self._told_unexpected < 60:
            return
        self._told_unexpected = now
        toast(self, "Ha fallado algo dentro de la aplicación",
              "Puede seguir trabajando; si algo no responde, cierre y vuelva a abrir. El detalle está en Ayuda → Registro de "
              "errores.", level="warn")

    # ================================================================== aceleración
    _HW_NAMES = {"videotoolbox": "VideoToolbox (Apple)", "d3d11va": "Direct3D 11", "dxva2": "DXVA2",
                 "nvdec": "NVIDIA NVDEC", "cuda": "NVIDIA CUDA", "vaapi": "VA-API", "vdpau": "VDPAU",
                 "qsv": "Intel Quick Sync", "vulkan": "Vulkan", "drm": "DRM", "mediacodec": "MediaCodec"}

    def hw_status(self) -> dict:
        """Qué está acelerado ahora mismo."""
        try:
            cur = str(self.p.hwdec_current or "")  # p["…"] lee la opción, que no existe: siempre decía «por software»
        except Exception:
            cur = ""
        base = cur.replace("-copy", "")
        sw_gl = bool(getattr(self.view, "software_gl", False))
        return {
            "hwdec_on": self.settings.value("hwdec", True, bool),
            "hwdec": cur if cur not in ("", "no") else "",
            "hwdec_name": self._HW_NAMES.get(base, base) + (" (copia)" if cur.endswith("-copy") else ""),
            "gl": getattr(self.view, "gl_renderer", "") or "?",
            "software_gl": sw_gl,
            "shaders": not sw_gl,
            "histeq": self.histeq.isChecked(),
        }

    def _hw_update(self):
        if self.state.is_image:
            self.hw_lbl.setText("")
            return
        h = self.hw_status()
        if h["hwdec"]:
            self.hw_lbl.setText(f"⚡ GPU · {h['hwdec_name']}")
            self.hw_lbl.setToolTip("El vídeo se decodifica en la tarjeta gráfica. Clic para ver el detalle.")
        else:
            self.hw_lbl.setText("Decodificación por software")
            self.hw_lbl.setToolTip("Este vídeo se decodifica con el procesador (formato no admitido por la "
                                   "gráfica, opción desactivada o filtro activo). Clic para ver el detalle.")

    def show_hw(self):
        h = self.hw_status()
        ok, no = "✅", "—"
        hw_txt = (f"{ok} Sí: {h['hwdec_name']}" if h["hwdec"] else
                  (f"{no} No para este archivo (el códec o la gráfica no lo admiten, o «Ecualizar histograma» "
                   f"está activo)" if self.state.path and not self.state.is_image else
                   f"{no} Sin vídeo abierto") if h["hwdec_on"] else f"{no} Desactivada en Ver › Rendimiento › Decodificación por hardware")
        rows = [
            ("Reproducción (decodificar el vídeo)", hw_txt),
            ("Dibujo en pantalla, zoom y giro", (f"{ok} Tarjeta gráfica (OpenGL: {h['gl']})" if not h["software_gl"]
                                                else f"{no} Sin aceleración: {h['gl']}")),
            ("Brillo, contraste, gamma, saturación", f"{ok} Tarjeta gráfica (instantáneo)" if not h["software_gl"]
             else f"{no} Procesador"),
            ("Niveles, curvas, grises, nitidez", f"{ok} Tarjeta gráfica (sombreador, instantáneo)" if h["shaders"]
             else f"{no} Procesador (filtros de FFmpeg)"),
            ("Ecualizar histograma", f"{ok} Tarjeta gráfica (histograma de cada fotograma)" if h["shaders"]
             else f"{no} Procesador (filtros de FFmpeg)"),
            ("Recodificar, unir, estabilizar, GIF", f"{ok} Decodificación por hardware (si falla, se repite por "
                                                    "software automáticamente)"),
            ("Miniaturas para arrastrar", f"{ok} Decodificación por hardware"),
            ("Codificar al exportar", "Buscando codificadores por hardware…"),
            ("Análisis forense, fotogramas exportados, corte inteligente, huellas",
             f"{no} Procesador a propósito (imprescindible): resultado exacto y reproducible, igual en "
             "cualquier equipo"),
        ]
        d = QDialog(self)
        d.setWindowTitle("Aceleración por hardware")
        d.resize(760, 360)
        lay = QVBoxLayout(d)
        t = QTableWidget(len(rows), 2)
        t.horizontalHeader().setVisible(False)
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QTableWidget.NoEditTriggers)
        t.setWordWrap(True)
        t.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        t.horizontalHeader().setStretchLastSection(True)
        for r, (k, v) in enumerate(rows):
            t.setItem(r, 0, QTableWidgetItem(k))
            t.setItem(r, 1, QTableWidgetItem(v))
        t.resizeRowsToContents()
        lay.addWidget(t)
        note = QLabel("Al recodificar, el perfil por hardware de este equipo aparece el primero y es el que se "
                      "elige por defecto. Los perfiles sin pérdida y de edición (FFV1, ProRes, DNxHR, todos los "
                      "fotogramas clave) usan el procesador porque la gráfica no los ofrece.")
        note.setWordWrap(True)
        lay.addWidget(note)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(d.reject)
        lay.addWidget(bb)

        def enc_done(found):
            try:
                txt = (f"{ok} Disponibles: " + "; ".join(found)) if found else \
                      f"{no} Este equipo no tiene codificadores por hardware compatibles"
                # la fila «Codificar al exportar» (antes se escribía en la 5 y se perdía «Recodificar…»; F-09)
                t.setItem(next(i for i, (k, _v) in enumerate(rows) if k == "Codificar al exportar"), 1,
                          QTableWidgetItem(txt))
                t.resizeRowsToContents()
            except RuntimeError:
                pass
        self._jobs.append(jobs.start(lambda progress=None, cancelled=None: ops.register_hw_presets(),
                                     on_done=enc_done))
        d.exec()
        d.deleteLater()
