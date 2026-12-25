"""La imagen en pantalla: ajustes, proporción, ampliación y lupa. Parte de la ventana principal (ver
mainwindow.py)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import QInputDialog, QMessageBox

from .. import media, operations as ops
from ..dialogs.ops_dialogs import run_with_progress
from ..operations import levels_filter
from ..services import aspect
from ..ui.feedback import toast
from .common import SPEEDS


class ImageMixin:
    # ================================================================== imagen
    def _eq_changed(self, prop: str, value: int):
        if getattr(self.view, "software_gl", False):
            try:
                self.p.command_async("set", prop, str(value))  # sin esperar: la ventana no se para
            except Exception:
                pass
            self.view.refresh_magnifier()
        else:
            self._apply_filters()

    def _apply_filters(self, *_):
        """Los cambios de los controles se agrupan: aunque el deslizador mande muchos valores
        seguidos, se aplica solo el último en cada vuelta de la interfaz (nunca se acumula retraso)."""
        if not hasattr(self, "_adj_timer"):
            self._adj_timer = QTimer(self)
            self._adj_timer.setSingleShot(True)
            self._adj_timer.setInterval(0)
            self._adj_timer.timeout.connect(self._apply_filters_now)
        self._adj_timer.start()

    def _apply_filters_now(self):
        if getattr(self, "_closing", False):
            return
        self._update_status_chips()
        self._adj_note()
        self._apply_filters_now2()

    def _apply_filters_now2(self):
        """Todos los ajustes (brillo, contraste, gamma, saturación, nitidez, niveles, curva, grises y
        ecualizar histograma) van en un sombreador de la tarjeta gráfica cuyo código no cambia al
        mover un control (los valores van en una textura): mpv reutiliza el programa compilado. Las
        órdenes a mpv son asíncronas para que la ventana nunca espere."""
        from .. import gpu_adjust
        if getattr(self.view, "software_gl", False):
            return self._apply_filters_vf()
        params = gpu_adjust.live_params(*self.view_eq(), self.lv_black.value(), self.lv_white.value(),
                                        self.gray.isChecked(), self.sharpen.value())
        curve, heq = self.curve.currentData() or "", self.histeq.isChecked()
        src = None if gpu_adjust.is_neutral(params, curve, heq) else gpu_adjust.live_shader(curve, heq, params)
        try:
            # lo aplicado se recuerda en CADA reproductor: con un solo valor para toda la ventana, una pestaña con
            # un reproductor nuevo y el mismo ajuste se quedaba sin aplicarlo (0.13.4)
            v = self.view
            if src != getattr(v, "shader_src", None):
                v.shader_src = src
                v.shader_files = getattr(v, "shader_files", [])
                self.p.command_async("change-list", "glsl-shaders", "clr", "")
                if src:
                    self._shader_n = getattr(self, "_shader_n", 0) + 1
                    f = Path(self.tmp) / f"ajustes_{self._shader_n}.glsl"
                    f.parent.mkdir(parents=True, exist_ok=True)
                    f.write_text(src, encoding="utf-8")
                    self.p.command_async("change-list", "glsl-shaders", "append", str(f))
                    v.shader_files.append(f)
                while len(v.shader_files) > 3:  # los anteriores ya no los usa este reproductor
                    v.shader_files.pop(0).unlink(missing_ok=True)
            if not getattr(v, "eq_reset", False):
                for prop in ("brightness", "contrast", "gamma", "saturation"):
                    self.p.command_async("set", prop, "0")  # el ajuste lo hace el sombreador
                v.eq_reset = True
            if getattr(self, "_vf_now", "") != "":
                self._vf_now = ""
                self.p.command_async("set", "vf", "")
        except Exception as e:  # noqa: BLE001
            self.statusBar().showMessage(f"Ajuste no disponible: {e}", 5000)
        self.view.refresh_magnifier()

    def _apply_filters_vf(self):
        """Sin tarjeta gráfica (renderizado por software) mpv no admite sombreadores: se usan filtros."""
        filters = []
        if self.histeq.isChecked():
            filters.append("lavfi=[histeq=strength=0.25]")
        if self.sharpen.value():
            filters.append(f"lavfi=[unsharp=5:5:{self.sharpen.value() / 10.0:.2f}:5:5:0]")
        if self.gray.isChecked():
            filters.append("lavfi=[hue=s=0]")
        lv = levels_filter(self.lv_black.value(), self.lv_white.value())
        if lv:
            filters.append(f"lavfi=[{lv}]")
        spec = self.curve.currentData()
        if spec:
            filters.append(f"lavfi=[{spec}]")
        try:
            self.p.vf = ",".join(filters)
        except Exception as e:  # noqa: BLE001
            self.statusBar().showMessage(f"Filtro no disponible: {e}", 5000)
        self.view.refresh_magnifier()

    def auto_adjust(self, whole_video: bool):
        """Ajuste automático de niveles: según el fotograma visible o según todo el vídeo."""
        from .. import gpu_adjust
        if not self.state.path:
            return

        def apply(vals: dict, what: str):
            self.sliders["brightness"].setValue(0)
            self.sliders["contrast"].setValue(0)
            self.sliders["gamma"].setValue(vals["gamma"])
            self.lv_white.setValue(100)  # orden: así Negro y Blanco no se empujan entre sí
            self.lv_black.setValue(vals["black"])
            self.lv_white.setValue(vals["white"])
            toast(self, "Ajuste automático", f"{what}: negro {vals['black']} %, blanco {vals['white']} %, "
                                              f"gamma {vals['gamma']:+d}. Solo en pantalla.")

        if not whole_video or self.state.is_image:
            img = self.view.grab_current_frame()
            if img is None or img.isNull():
                QMessageBox.information(self, "Ajuste automático", "No se pudo leer la imagen visible. "
                                                                   "Inténtelo de nuevo en un momento.")
                return
            from PySide6.QtGui import QImage
            g = img.scaled(480, 480, Qt.KeepAspectRatio, Qt.SmoothTransformation).convertToFormat(QImage.Format_Grayscale8)
            data = b"".join(bytes(g.constScanLine(y))[:g.width()] for y in range(g.height()))
            apply(gpu_adjust.auto_levels(gpu_adjust.luma_histogram(data)), "Según esta imagen")
            return
        src = self.state.path
        dur = media.fnum((self.state.info or {}).get("format", {}).get("duration")) or 0.0
        if dur <= 0 and len(self.state.index):
            dur = self.state.index.times[-1]

        def job(progress=None, cancelled=None):
            data = ops.sample_luma(src, dur, 40, progress, cancelled)
            if not data:
                raise RuntimeError("No se pudo leer ningún fotograma del vídeo")
            return gpu_adjust.auto_levels(gpu_adjust.luma_histogram(data))

        def done(vals):
            # si mientras tanto se cambió de pestaña o de archivo, el ajuste no es de lo que se ve: se descarta
            if self.state.path != src:
                toast(self, "Ajuste automático", "Se descartó el ajuste de todo el vídeo porque ahora se está "
                                                 "viendo otro archivo. Vuelva a pedirlo en su pestaña.", level="warn")
                return
            apply(vals, "Según todo el vídeo")

        run_with_progress(self, "Ajuste automático (todo el vídeo)", job, on_done=done)

    def reset_adjust(self):
        cur = self._get_adjust()
        self._set_adjust({k: cur[k] for k in ("speed", "audio_delay", "sub_delay", "dist", "listen") if k in cur})
        self.rot.setCurrentIndex(0)
        self.set_aspect("")
        self.view.reset_view()

    def _get_adjust(self) -> dict:
        d = {k: sl.value() for k, sl in self.sliders.items()}
        try:
            d.update(audio_delay=float(self.p.audio_delay or 0.0), sub_delay=float(self.p.sub_delay or 0.0))
        except Exception:
            pass
        d.update(speed=self.speed.currentIndex(), dist=self.dist.value())
        d.update(sharpen=self.sharpen.value(), black=self.lv_black.value(), white=self.lv_white.value(),
                 curve=self.curve.currentIndex(), histeq=self.histeq.isChecked(), gray=self.gray.isChecked(),
                 deint=self.deint.isChecked(), listen=dict(self.listen_settings()))
        return d

    def _set_adjust(self, d: dict | None):
        """Pone los controles de imagen (sin ajustes si d es None) y aplica todo de una vez."""
        d = d or {}
        ws = list(self.sliders.values()) + [self.sharpen, self.lv_black, self.lv_white, self.curve, self.histeq,
                                            self.gray, self.deint]
        for w in ws:
            w.blockSignals(True)
        try:
            for k, sl in self.sliders.items():
                sl.setValue(int(d.get(k, 0)))
            self.sharpen.setValue(int(d.get("sharpen", 0)))
            self.lv_black.setValue(int(d.get("black", 0)))
            self.lv_white.setValue(int(d.get("white", 100)))
            self.curve.setCurrentIndex(int(d.get("curve", 0)))
            self.histeq.setChecked(bool(d.get("histeq")))
            self.gray.setChecked(bool(d.get("gray")))
            self.deint.setChecked(bool(d.get("deint")))
        finally:
            for w in ws:
                w.blockSignals(False)
        # las casillas numéricas van enlazadas a los deslizadores por señales: se sincronizan aquí
        for sl in list(self.sliders.values()) + [self.sharpen, self.lv_black, self.lv_white]:
            sl._spin.blockSignals(True)
            sl._spin.setValue(sl.value())
            sl._spin.blockSignals(False)
        if getattr(self.view, "software_gl", False):
            for k, sl in self.sliders.items():
                try:
                    self.p.command_async("set", k, str(sl.value()))
                except Exception:
                    pass
        self._set_deint(self.deint.isChecked())
        # velocidad, desfases y distancia de Medir también son de cada archivo
        self.speed.setCurrentIndex(int(d.get("speed", SPEEDS.index(1.0))))
        try:
            self.p.speed = self.speed.currentData()
            self.p.audio_delay = float(d.get("audio_delay", 0.0))
            self.p.sub_delay = float(d.get("sub_delay", 0.0))
        except Exception:
            pass
        self.dist.blockSignals(True)
        self.dist.setValue(float(d.get("dist", 0.0)))
        self.dist.blockSignals(False)
        self.set_listen(d.get("listen") or {}, measure=False)
        self._apply_filters()

    def view_eq(self) -> tuple[int, int, int, int]:
        return tuple(self.sliders[k].value() for k in ("brightness", "contrast", "gamma", "saturation"))

    # ================================================================== proporción de la imagen (0.15.0)
    def choose_aspect(self, choice: str | None):
        """Elegida en el panel o en Ver › Proporción de la imagen. None = «Otra…»: se pregunta."""
        if not self.state.path or self.state.is_image or self.state.unreadable:
            self._aspect_shown()
            return
        if choice is None:
            text = self.aspect if ":" in self.aspect else ""
            while True:
                text, ok = QInputDialog.getText(self, "Proporción de la imagen",
                                                "Ancho y alto, o el resultado de dividirlos (4:3, 640:480, 1,85):",
                                                text=text)
                if not ok:
                    self._aspect_shown()
                    return
                choice = aspect.parse(text)
                if choice:
                    break
                QMessageBox.information(self, "Proporción de la imagen", f"«{text}» no es una proporción válida. "
                                                                         "Escriba, por ejemplo, 4:3 o 1,85.")
        self.set_aspect(choice)
        self.keep_work()

    def set_aspect(self, choice: str):
        """Proporción con la que se ve este vídeo. El original no cambia; se guarda con el tramo y las mediciones."""
        self.aspect = choice or ""
        self._apply_aspect()

    def _apply_aspect(self):
        """La pasa a mpv y la refleja en el panel. También al conocer la ficha del vídeo o al comparar: con dos
        imágenes a la vez, cada una va con la suya."""
        value = "-1" if self.compare_file or self.state.is_image else aspect.mpv_value(self.state.info, self.aspect)
        try:
            self.p["video-aspect-override"] = value
        except Exception:
            pass
        self._aspect_shown()

    def _aspect_shown(self):
        i = self.aspect_box.findData(self.aspect)
        if i < 0:  # una escrita a mano: se añade a la lista
            i = self.aspect_box.count() - 1
            self.aspect_box.insertItem(i, self.aspect, self.aspect)
        self.aspect_box.setCurrentIndex(i)
        text = "" if self.state.is_image else aspect.explain(self.state.info, self.aspect)
        self.aspect_lbl.setText(text)
        self.aspect_lbl.setVisible(bool(text))

    def _fill_aspect_menu(self):
        self.aspect_menu.clear()
        g = QActionGroup(self.aspect_menu)
        for i in range(self.aspect_box.count()):
            key = self.aspect_box.itemData(i)
            a = self.aspect_menu.addAction(self.aspect_box.itemText(i), lambda k=key: self.choose_aspect(k))
            if key is not None:
                a.setCheckable(True)
                a.setChecked(key == self.aspect)
                g.addAction(a)

    # ================================================================== ampliación y lupa
    def _zoom_changed(self, z: float):
        self.zoom_val.setText(f"{z * 100:.0f} %")
        if self.state.is_image:
            self.photo_zoom.setText(self._photo_scale_text())

    def _mag_changed(self, on: bool):
        for w in (self.mag_btn, self.mag_act):
            if w.isChecked() != on:
                w.blockSignals(True)
                w.setChecked(on)
                w.blockSignals(False)
        if on:
            self.statusBar().showMessage("Lupa activa: mueva el puntero sobre la imagen · Alt + rueda cambia el "
                                         "aumento · Z para quitarla", 6000)

    # ================================================================== los mismos ajustes al exportar
    def _adjust_description(self, full: bool = False) -> str:
        """Los ajustes de imagen activos, en palabras (para fichas y registro)."""
        names = {"brightness": "brillo", "contrast": "contraste", "gamma": "gamma", "saturation": "saturación"}
        parts = [f"{names[k]} {sl.value():+d}" for k, sl in self.sliders.items() if sl.value()]
        if self.sharpen.value():
            parts.append(f"nitidez {self.sharpen.value()}")
        if self.lv_black.value() > 0 or self.lv_white.value() < 100:
            parts.append(f"niveles {self.lv_black.value()}-{self.lv_white.value()}")
        if self.curve.currentData():
            parts.append(f"curva «{self.curve.currentText()}»")
        if self.histeq.isChecked():
            parts.append("ecualizar histograma")
        if self.gray.isChecked():
            parts.append("escala de grises")
        if full and self.deint.isChecked():
            parts.append("desentrelazado")
        if full and int(self.rot.currentData() or 0) % 360:
            parts.append(f"giro {int(self.rot.currentData()) % 360}°")
        return ", ".join(parts) or "ninguno"

    def view_filter_chain(self, full: bool = False, rotate: bool = True, size: tuple | None = None) -> list[str]:
        """Ajustes de imagen del visor traducidos a filtros de FFmpeg, en el mismo orden. Con `full`
        incluye además el desentrelazado y el giro manual (lo que se ve en pantalla). `size`: tamaño con la
        proporción corregida (services/aspect.py), antes del giro."""
        out = []
        if full and self.deint.isChecked():
            out.append("bwdif=mode=send_frame")
        eq = ops.eq_filter(*self.view_eq())
        if eq:
            out.append(eq)
        if self.histeq.isChecked():
            out.append("histeq=strength=0.25")
        if self.sharpen.value():
            out.append(f"unsharp=5:5:{self.sharpen.value() / 10.0:.2f}:5:5:0")
        if self.gray.isChecked():
            out.append("hue=s=0")
        lv = levels_filter(self.lv_black.value(), self.lv_white.value())
        if lv:
            out.append(lv)
        if self.curve.currentData():
            out.append(self.curve.currentData())
        out += aspect.filters(size)
        if full and rotate:
            rot = int(self.rot.currentData() or 0) % 360
            out += {90: ["transpose=clock"], 180: ["transpose=clock", "transpose=clock"],
                    270: ["transpose=cclock"]}.get(rot, [])
        return out
