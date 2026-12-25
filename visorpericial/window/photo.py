"""Modo foto: pasar de una a otra, tamaño real, resolución completa y lugar de la toma. Parte de la ventana
principal (ver mainwindow.py)."""
from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMessageBox

from .. import geo, media, operations as ops


class PhotoMixin:
    # ================================================================== modo foto / vídeo
    def _apply_mode(self):
        """La interfaz cambia según lo abierto: foto (sin línea de tiempo ni reproducción, con sus
        herramientas) o vídeo."""
        img = bool(self.state.path) and self.state.is_image
        self.timeline.setVisible(not img)
        self.transport.setVisible(not img)
        if self.isVisible():
            QTimer.singleShot(0, self._fit_to_screen)  # bienvenida, foto y vídeo no miden lo mismo
        self.photo_bar.setVisible(img)
        per = self.tools_mode()  # Editar y Pericial
        for a in self._video_tb:
            a.setVisible(per and not img)
        for a in self._photo_tb:
            a.setVisible(per and img)
        QTimer.singleShot(0, self._fit_toolbar)
        for i in (2, 3):  # Tramo y Medir solo tienen sentido en vídeo
            self.tabs.setTabVisible(i, not img)
        if img and self.tabs.currentIndex() in (2, 3):
            self.tabs.setCurrentIndex(1)
        if img:
            self._photo_bar_update()  # contador al abrir (no esperar a la primera señal del reproductor)
        self.deint.setVisible(not img)
        self.aspect_row.setVisible(not img)
        self.aspect_lbl.setVisible(not img and bool(self.aspect_lbl.text()))
        self.auto_video_btn.setVisible(not img)
        for wdg in (self.ana_title, self.verdict_lbl):
            wdg.setVisible(not img)
        if img:
            self.ana_bar.hide()
        self._menu_state()  # Editar vídeo: solo con un vídeo abierto (V06)

    def _photo_folder(self) -> list[str]:
        if not self.state.path:
            return []
        folder = Path(self.state.path).parent
        # la fecha de la carpeta cambia al añadir o quitar archivos: así las fotos nuevas aparecen (0.13.4)
        try:
            key = (str(folder), folder.stat().st_mtime_ns)
        except OSError:
            key = (str(folder), 0)
        if getattr(self, "_photo_dir", None) != key:
            try:
                files = [str(f) for f in folder.iterdir() if f.is_file() and media.is_image(str(f))
                         and not f.name.startswith(".")]
            except OSError:
                files = []
            files.sort(key=lambda f: [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", Path(f).name)])
            self._photo_dir, self._photo_files = key, files
        return self._photo_files

    def photo_go(self, i: int):
        if self._nav_source() == "lista":
            self.file_edge(i != 0)
            return
        files = self._photo_folder()
        if files:
            self.open_file(files[i], new_tab=False)

    def photo_step(self, d: int) -> bool:
        # con lista, ← → recorren la lista activa (también los vídeos si el filtro es «Todos»)
        if self._nav_source() == "lista":
            return self.file_step(d)
        files = self._photo_folder()
        if not files:
            return False
        try:
            i = files.index(self.state.path)
        except ValueError:
            i = 0
        j = i + d
        if 0 <= j < len(files):
            self.open_file(files[j], new_tab=False)
            return True
        self.statusBar().showMessage("No hay más fotos en esta carpeta", 2500)
        return False

    def _photo_bar_update(self):
        if not self.state.is_image:
            return
        # la misma cuenta que la lista de archivos («3 de 11»): antes se contaban solo las fotos de la
        # carpeta y no coincidía con la lista
        # El contador cuenta la MISMA colección por la que van las flechas (U06): la lista (fotos y vídeos,
        # con su filtro) si la foto está en ella; si no, las fotos de su carpeta.
        src = self._nav_source()
        if src == "lista":
            pos = self.files.position_of(self.state.path)
            if pos:
                self.photo_pos.setText(f"Archivo {pos[0]} de {pos[1]}")
                self.photo_pos.setToolTip("Posición en la lista de archivos (fotos y vídeos, con el filtro actual).\n"
                                          "← → y los botones ‹ › de la barra superior recorren esta lista.")
            else:
                self.photo_pos.setText("Fuera del filtro")
                self.photo_pos.setToolTip("Esta foto está en la lista, pero el filtro actual la oculta.")
        else:
            files = self._photo_folder()
            pos = (files.index(self.state.path) + 1, len(files)) if self.state.path in files else None
            self.photo_pos.setText(f"Foto {pos[0]} de {pos[1]}" if pos else "—")
            self.photo_pos.setToolTip("Posición entre las fotos de su carpeta (no está en la lista de archivos).\n"
                                      "← → y los botones ‹ › de la barra superior recorren esas fotos.")
        vs = self.state.view_full or self.view._video_size()
        if vs:
            self.photo_size.setText(f"{vs[0]}×{vs[1]} · {vs[0] * vs[1] / 1e6:.1f} MP")
            self.photo_size.setToolTip(f"{vs[0]} × {vs[1]} píxeles, {vs[0] * vs[1] / 1e6:.1f} megapíxeles"
                                       + (" (la vista está reducida; exportaciones, ficha y huella usan el "
                                          "original)" if self.state.view_full else ""))
        self.photo_zoom.setText(self._photo_scale_text())

    def _fit_scale(self) -> float | None:
        """Píxeles de pantalla por píxel de la foto cuando se ve ajustada a la ventana."""
        vs = self.view._video_size()
        if not vs:
            return None
        w, h = vs
        if self.rot.currentData() in (90, 270):
            w, h = h, w
        W, H = self.view.width(), self.view.height()
        if not W or not H:
            return None
        fit = min(W / w, H / h)
        return fit * self.view.devicePixelRatioF()

    def _view_ratio(self) -> float:
        """Píxeles de la vista por píxel del original (1 si la vista no está reducida)."""
        vs = self.view._video_size()
        full = self.state.view_full
        if vs and full and full[0]:
            return vs[0] / full[0]
        return 1.0

    def _photo_scale_text(self) -> str:
        """Escala respecto al ORIGINAL (U07): con una vista reducida, 100 % de la vista no es 100 % del original."""
        f = self._fit_scale()
        if not f:
            return "—"
        ratio = self._view_ratio()
        pct = f * self.view.zoom_factor() * ratio * 100
        tip = "Escala actual: píxeles de pantalla por cada 100 píxeles del original."
        if ratio < 0.999:
            tip += (f"\nLa vista es una copia reducida ({ratio * 100:.0f} % del original): no muestra más detalle "
                    "que esa copia. Ver › «Ver la foto a resolución completa» carga el original.")
        self.photo_zoom.setToolTip(tip)
        return ("Ajustada · " if self.view.zoom_factor() == 1 else "") + f"{pct:.0f} %" + \
            (" ·R" if ratio < 0.999 else "")

    def photo_actual_size(self):
        """1:1 = un píxel del original en un píxel de la pantalla, también por debajo del ajuste a la ventana
        (fotos pequeñas). Con una vista reducida se ofrece cargar el original."""
        import math
        f = self._fit_scale()
        if not f:
            return
        from PySide6.QtCore import QPointF
        ratio = self._view_ratio()
        if ratio < 0.999:
            # 1 px de la vista reducida = 1 px de pantalla es lo más que se puede sin cargar el original
            self.view.set_zoom(math.log2(1 / f), QPointF(self.view.width() / 2, self.view.height() / 2),
                               allow_below_fit=True)
            box = QMessageBox(QMessageBox.Question, "Tamaño real",
                              f"La foto se ve con una copia reducida al {ratio * 100:.0f} % para ir fluido. "
                              "Para ver de verdad un píxel del original por píxel de pantalla hay que cargar el "
                              "original a resolución completa (puede tardar y usar mucha memoria).", parent=self)
            load = box.addButton("Cargar a resolución completa", QMessageBox.AcceptRole)
            box.addButton("Seguir con la vista reducida", QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() is load:
                self.load_full_resolution(then_actual=True)
            return
        self.view.set_zoom(math.log2(1 / f), QPointF(self.view.width() / 2, self.view.height() / 2),
                           allow_below_fit=True)
        QTimer.singleShot(50, self._photo_bar_update)

    def _full_res_menu(self):
        if not self.state.is_image:
            self.statusBar().showMessage("Solo para fotos", 3000)
        elif not self.state.view_full:
            self.statusBar().showMessage("Esta foto ya se ve a resolución completa", 3000)
        else:
            self.load_full_resolution()

    def load_full_resolution(self, then_actual: bool = False):
        """Carga en el visor el original a resolución completa (en segundo plano)."""
        if not self.state.is_image or not self.state.view_full:
            return
        src = self.state.path

        def done(path, src=src):
            if self.state.path != src:
                Path(path).unlink(missing_ok=True)
                return
            self.state.view_path = path
            self.state.view_full = None
            self._loadfile(path)
            if then_actual:
                QTimer.singleShot(300, self.photo_actual_size)
            QTimer.singleShot(300, self._photo_bar_update)
        self.tasks.start("Cargando la foto a resolución completa",
                         lambda progress=None, cancelled=None: ops.full_res_view(src, self.tmp),
                         on_done=done, on_fail=lambda m: QMessageBox.warning(self, "Resolución completa", m))

    def photo_rotate(self, deg: int):
        i = (self.rot.currentIndex() + (1 if deg > 0 else -1)) % self.rot.count()
        self.rot.setCurrentIndex(i)
        QTimer.singleShot(50, self._photo_bar_update)

    # ================================================================== lugar de la toma
    def _show_gps(self):
        g = self.state.gps
        if not g:
            self.gps_lbl.hide()
            return
        self.gps_lbl.setText(f"📍 <b>{geo.decimal(g)}</b><br><span style='font-size:90%'>{geo.dms_text(g)}</span>"
                             + (f"<br>Altitud {g['alt']:.0f} m" if g.get("alt") is not None else "")
                             + (f" · Dirección {g['direction']:.0f}° ({geo.compass(g['direction'])})"
                                if g.get("direction") is not None else "")
                             + f"<br><a href='{geo.osm_url(g)}'>Ver en OpenStreetMap</a> · "
                               f"<a href='{geo.google_url(g)}'>Google Maps</a>")
        self.gps_lbl.show()

    def open_map(self):
        g = self.state.gps
        if not g:
            QMessageBox.information(self, "Ubicación", "Este archivo no tiene datos de ubicación (GPS).")
            return
        QDesktopServices.openUrl(QUrl(geo.osm_url(g)))
