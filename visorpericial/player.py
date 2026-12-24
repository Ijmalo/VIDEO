"""Visor de vídeo: libmpv dibujando dentro de un QOpenGLWidget (API de render de mpv).
Incluye zoom con la rueda hacia el puntero, desplazamiento arrastrando y zoom a una
zona seleccionada (Mayús + arrastrar). En portátiles, gestos del trackpad: pellizcar para ampliar,
dos dedos en vertical para ampliar (como la rueda), en horizontal para pasar fotogramas
(o fotos), y doble toque con dos dedos (Mac) para ampliar / ver todo."""
from __future__ import annotations

import math
import time

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QOpenGLContext, QPainter, QPen
from PySide6.QtOpenGLWidgets import QOpenGLWidget

from .paths import setup_libmpv
from .ui import theme

setup_libmpv()
import mpv  # noqa: E402


SWIPE_PX = 60  # píxeles de desplazamiento con dos dedos por cada fotograma


def _get_proc_address(_ctx, name):
    glctx = QOpenGLContext.currentContext()
    if glctx is None:
        return 0
    addr = glctx.getProcAddress(name.decode("utf-8") if isinstance(name, bytes) else name)
    try:
        return int(addr) if addr else 0
    except TypeError:
        import shiboken6
        return shiboken6.getCppPointer(addr)[0] if addr else 0


_proc_fn = mpv.MpvGlGetProcAddressFn(_get_proc_address)


class Player(mpv.MPV):
    """mpv sin esperas en la ventana (0.16.1).

    Preguntar o cambiar algo en mpv espera a que su hilo lo atienda, y mientras abre un archivo o salta no atiende: la
    ventana se quedaba parada un par de décimas en cada apertura. mpv avisa por su cuenta de lo que se consulta a menudo
    (LIVE) y aquí se contesta con lo último avisado, sin esperar, mientras salta o reproduce. Mientras abre un archivo, lo que
    depende de él todavía no se sabe (None), y lo que se cambia (SOFT) se manda sin esperar respuesta.

    En pausa se pregunta como siempre: el fotograma que se exporta o se mide es exactamente el que tiene mpv.

    `_live` solo lo escriben los avisos: mpv no repite un valor que ya envió, y tocarlo aquí lo dejaría mal para siempre."""
    LIVE = ("time-pos", "pause", "duration", "eof-reached", "path", "demuxer-start-time", "hwdec-current", "video-out-params",
            "video-params")
    SOFT = {"pause", "volume", "mute", "speed", "video-aspect-override", "vf", "deinterlace", "hr-seek-framedrop",
            "demuxer-max-back-bytes", "video-zoom", "video-pan-x", "video-pan-y", "video-rotate"}
    KEPT = {"video-aspect-override", "vf"}  # solo los cambia el programa: si no varían, no se mandan otra vez
    OPENING = 5.0  # segundos: si un archivo tarda más en abrirse, se vuelve a preguntar a mpv
    SEEKING = 0.6
    SETTLE = 0.1   # tras abrir, saltar o cambiar la pausa se pregunta: el aviso puede estar de camino

    def __init__(self, *a, **k):
        super().__setattr__("_live", None)
        super().__init__(*a, **k)
        self._opening = self._seeking = self._direct = 0.0  # hasta cuándo dura cada situación
        self._loaded = False
        self._sent: dict = {}
        self._soft: dict = {}
        self._live = {}
        self.register_event_callback(self._note_event)
        for name in self.LIVE:
            self.observe_property(name, self._note)

    def _note(self, name, value):
        self._live[name] = value  # hilo de mpv: solo se guarda

    def _note_event(self, ev):
        kind = ev.event_id.value
        if kind == mpv.MpvEventID.START_FILE:
            self._loaded = False
        elif kind == mpv.MpvEventID.FILE_LOADED:
            self._loaded = True
        elif kind == mpv.MpvEventID.PLAYBACK_RESTART:
            self._direct = time.monotonic() + self.SETTLE
            self._seeking = 0.0
            if self._loaded:  # si no, es de un salto en el archivo anterior
                self._opening = 0.0

    def opening(self) -> bool:
        return time.monotonic() < self._opening

    def loadfile(self, *a, **k):
        self._loaded = False
        self._soft.clear()
        self._opening = time.monotonic() + self.OPENING
        super().loadfile(*a, **k)

    def _get_property(self, name, *a, **k):
        live = self._live
        if live:
            now = time.monotonic()
            if now < self._opening:
                key = name.removeprefix("options/")
                if key in self._soft:
                    return self._soft[key]
                if name in live:
                    self.check_core_alive()
                    return live[name] if name == "pause" else None
            elif name in live and (now < self._seeking or (now >= self._direct and live.get("pause") is False)):
                self.check_core_alive()
                return live[name]
        return super()._get_property(name, *a, **k)

    def _set_property(self, name, value):
        if self._live is None:
            return super()._set_property(name, value)
        key = name.removeprefix("options/")
        if key in self.KEPT and self._sent.get(key) == value:
            return None
        if key in self.SOFT and self.opening():
            self.command_async("set", key, mpv._mpv_coax_proptype(value).decode())
            self._soft[key] = value
        else:
            super()._set_property(name, value)
        if key in self.KEPT:
            self._sent[key] = value
        self._direct = time.monotonic() + self.SETTLE
        return None

    def command_async(self, name, *args, **k):
        if name == "set" and args and args[0] in self.KEPT:
            self._sent[args[0]] = args[1]
        elif name == "seek":
            self._seeking = time.monotonic() + self.SEEKING
        return super().command_async(name, *args, **k)


class MpvWidget(QOpenGLWidget):
    _updateRequested = Signal()
    zoomChanged = Signal(float)
    cursorVideoPos = Signal(object)  # (x, y) en píxeles del vídeo o None
    fileDropped = Signal(str)
    magnifierChanged = Signal(bool)
    _frameGrabbed = Signal(object)
    _smallGrabbed = Signal(object, object)
    seekSettled = Signal()  # mpv terminó un salto y ya muestra el fotograma
    pauseChanged = Signal()  # reproducir ⇄ pausa (por cualquier vía: tecla, lanzadera, final del vídeo)
    swipeStep = Signal(int)  # trackpad: deslizar dos dedos en horizontal sin zoom (+1 siguiente, -1 anterior)

    def __init__(self, parent=None, hwdec: str = "auto-safe"):
        super().__init__(parent)
        self.setMinimumSize(240, 90)  # 0.11: cabe en portátiles al 150 % (U01)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self._blank = False
        self.setAcceptDrops(True)
        import os
        debug = bool(os.environ.get("VISOR_DEBUG"))
        self.player = Player(
            log_handler=(lambda lvl, comp, msg: print(f"[mpv {lvl}] {comp}: {msg.rstrip()}")) if debug else None,
            vo="libmpv", keep_open="always", idle="yes", hr_seek="yes", hr_seek_framedrop="yes",
            image_display_duration="inf", osc="no", input_default_bindings="no", input_vo_keyboard="no",
            # en vídeos con grupos abiertos (H.265 de algunas cámaras, MPEG-2) el salto a los fotogramas justo
            # anteriores a un clave se pasaba de largo y enseñaba el clave (0.15.2)
            hr_seek_demuxer_offset=0.25,
            hwdec=hwdec, video_sync="audio", audio_display="no", loglevel="v" if debug else "warn",
            demuxer_max_back_bytes="200MiB", cache="yes", sub_auto="no", ytdl="no",
            screenshot_format="png", keepaspect="yes", video_unscaled="no",
        )
        self.player.register_event_callback(self._on_mpv_event)
        # Geometría del vídeo recibida por aviso de mpv (no se pregunta a mpv en cada movimiento del ratón ni en
        # cada pintado: eran tres consultas síncronas por píxel; auditoría 0.11.1, R-02)
        self._geo: dict = {}
        for prop in ("video-params", "video-out-params", "video-rotate"):
            try:
                self.player.observe_property(prop, self._on_geo)
            except Exception:
                pass
        try:
            self.player.observe_property("pause", self._on_pause)
        except Exception:
            pass
        self._ctx = None
        self._zoom = 0.0  # log2
        self._pan = [0.0, 0.0]
        self._drag_start: QPoint | None = None
        self._drag_pan = None
        self._rubber: QRect | None = None
        self._swipe_acc = 0.0
        self._scrub_img = None
        self._updateRequested.connect(self._on_mpv_update, Qt.QueuedConnection)
        # Lupa: copia del fotograma a resolución original (screenshot-raw) para ver píxeles reales.
        self._mag_on = False
        self._mag_px = 8          # píxeles de pantalla por píxel del vídeo
        self._mag_img: QImage | None = None
        self._mag_key = None
        self._mag_pending = False
        self._mag_pos: QPointF | None = None
        self._frameGrabbed.connect(self._on_frame_grabbed, Qt.QueuedConnection)
        self._smallGrabbed.connect(lambda done, img: done(img), Qt.QueuedConnection)
        self._mag_timer = QTimer(self)
        self._mag_timer.setInterval(150)
        self._mag_timer.timeout.connect(self._mag_tick)

    # ------------------------------------------------------------------ OpenGL
    def _on_mpv_event(self, ev):
        # Se llama desde el hilo de eventos de mpv: solo emitir (conexión en cola al hilo de la interfaz).
        try:
            restart = ev.event_id.value == mpv.MpvEventID.PLAYBACK_RESTART
        except Exception:
            return
        if restart:
            self.seekSettled.emit()

    @staticmethod
    def _clear_gl_errors():
        """Vacía errores GL pendientes que deja Qt, para que mpv no los confunda con los suyos."""
        ctx = QOpenGLContext.currentContext()
        if ctx is None:
            return
        f = ctx.functions()
        for _ in range(16):
            if f.glGetError() == 0:
                break

    def initializeGL(self):
        self._clear_gl_errors()
        try:
            renderer = str(QOpenGLContext.currentContext().functions().glGetString(0x1F01) or "")
        except Exception:
            renderer = ""
        self.gl_renderer = renderer
        self.software_gl = any(k in renderer.lower() for k in ("llvmpipe", "softpipe", "software", "swiftshader", "gdi generic"))
        if any(k in renderer.lower() for k in ("llvmpipe", "softpipe", "software", "swiftshader", "gdi generic")):
            # Con renderizado por software (sin GPU) se usa el modo simple de mpv, que es estable.
            try:
                self.player["gpu-dumb-mode"] = "yes"
            except Exception:
                pass
        self._ctx = mpv.MpvRenderContext(self.player, "opengl",
                                         opengl_init_params={"get_proc_address": _proc_fn})
        self._ctx.update_cb = self._updateRequested.emit

    def _on_mpv_update(self):
        if self._ctx is not None:
            self._ctx.update()
        self.update()

    def set_blank(self, on: bool):
        """Visor en negro: el archivo no se puede ver y no debe quedar la imagen del anterior (0.14.1)."""
        if on != self._blank:
            self._blank = on
            self.update()

    def paintGL(self):
        if self._ctx is None:
            return
        if self._blank:
            p = QPainter(self)
            p.fillRect(self.rect(), Qt.black)
            p.end()
            return
        r = self.devicePixelRatioF()
        w, h = int(self.width() * r), int(self.height() * r)
        self._clear_gl_errors()
        self._ctx.render(flip_y=True, block_for_target_time=False, opengl_fbo={"w": w, "h": h, "fbo": self.defaultFramebufferObject()})
        if self._scrub_img is not None:
            self._paint_scrub()
        if self._rubber is not None:
            p = QPainter(self)
            p.setPen(QPen(QColor(255, 200, 0), 2, Qt.DashLine))
            p.setBrush(QColor(255, 200, 0, 40))
            p.drawRect(self._rubber.normalized())
            p.end()
        if self._mag_on and self._mag_pos is not None and self._mag_img is not None:
            self._paint_magnifier()
        if self._zoom > 1.58:  # más de 3×: minimapa con la parte que se ve
            self._paint_minimap()

    def _paint_minimap(self):
        vf = self.visible_fraction()
        ar = self._video_aspect()
        if not vf or not ar:
            return
        mw = 120.0
        mh = mw / ar
        if mh > 90:
            mh, mw = 90.0, 90.0 * ar
        x0, y0 = 12.0, self.height() - mh - 12.0
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(255, 255, 255, 140), 1))
        p.setBrush(QColor(0, 0, 0, 140))
        p.drawRoundedRect(QRectF(x0, y0, mw, mh), 3, 3)
        u0, v0, u1, v1 = vf
        p.setPen(QPen(QColor(255, 204, 0), 1.5))
        p.setBrush(QColor(255, 204, 0, 50))
        p.drawRect(QRectF(x0 + u0 * mw, y0 + v0 * mh, max(2.0, (u1 - u0) * mw), max(2.0, (v1 - v0) * mh)))
        p.end()

    # ------------------------------------------------------------------ arrastre
    def set_scrub_image(self, img):
        """Miniatura que se muestra encima mientras se arrastra (None la quita)."""
        if img is self._scrub_img:
            return
        self._scrub_img = img
        self.update()

    def scrub_image(self):
        return self._scrub_img

    def _paint_scrub(self):
        r = self._scaled_rect()
        if not r:
            return
        x, y, w, h = r
        try:
            rot = int(self._prop("video-rotate") or 0) % 360
        except Exception:
            rot = 0
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.fillRect(QRectF(x, y, w, h), QColor(0, 0, 0))
        if rot in (90, 270):
            p.translate(x + w / 2, y + h / 2)
            p.rotate(rot)
            p.drawImage(QRectF(-h / 2, -w / 2, h, w), self._scrub_img)
        else:
            if rot == 180:
                p.translate(x + w / 2, y + h / 2)
                p.rotate(180)
                p.translate(-(x + w / 2), -(y + h / 2))
            p.drawImage(QRectF(x, y, w, h), self._scrub_img)
        p.end()

    # ------------------------------------------------------------------ lupa
    def magnifier_on(self) -> bool:
        return self._mag_on

    def set_magnifier(self, on: bool):
        if on == self._mag_on:
            return
        self._mag_on = on
        if on:
            self._mag_key = None
            self._mag_timer.start()
            self._mag_tick()
        else:
            self._mag_timer.stop()
            self._mag_img = None
        self.setCursor(Qt.CrossCursor if on else Qt.ArrowCursor)
        self.magnifierChanged.emit(on)
        self.update()

    def set_magnifier_power(self, px: int):
        self._mag_px = max(2, min(32, int(px)))
        self.update()

    def magnifier_power(self) -> int:
        return self._mag_px

    def refresh_magnifier(self):
        self._mag_key = None

    def _mag_tick(self):
        if not self._mag_on or self._mag_pending:
            return
        try:
            key = (self.player.time_pos, self.player.pause, self.player.path)
            playing = not self.player.pause
        except Exception:
            return
        if key == self._mag_key and not playing:
            return
        self._mag_key = key
        self._mag_pending = True
        try:
            self.player.command_async("screenshot-raw", "video",
                                      callback=lambda err, res: self._frameGrabbed.emit((err, res)))
        except Exception:
            self._mag_pending = False

    def _on_frame_grabbed(self, payload):
        self._mag_pending = False
        err, res = payload
        if err or not res or res.get("format") != "bgr0":
            return
        w, h, stride = int(res["w"]), int(res["h"]), int(res["stride"])
        self._mag_img = QImage(res["data"], w, h, stride, QImage.Format_RGB32).copy()
        self.update()

    def grab_small(self, done, side: int = 320):
        """Pide el fotograma visible reducido, sin esperar: `done(imagen)` se llama después en la ventana (None si no se
        pudo). La copia entera (33 MB en 4K) y la reducción se hacen en el hilo de mpv (0.16.1)."""
        def got(err, res):
            img = None
            if not err and res and res.get("format") == "bgr0":
                img = QImage(res["data"], int(res["w"]), int(res["h"]), int(res["stride"]), QImage.Format_RGB32).scaled(
                    side, side, Qt.KeepAspectRatio, Qt.FastTransformation).convertToFormat(QImage.Format_RGB888)
            try:
                self._smallGrabbed.emit(done, img)
            except RuntimeError:
                pass  # el visor ya se cerró
        self.player.command_async("screenshot-raw", "video", callback=got)

    def grab_current_frame(self) -> QImage | None:
        """Copia del fotograma visible a resolución original (con los filtros activos)."""
        try:
            res = self.player.command("screenshot-raw", "video")
        except Exception:
            return None
        if not res or res.get("format") != "bgr0":
            return None
        return QImage(res["data"], int(res["w"]), int(res["h"]), int(res["stride"]), QImage.Format_RGB32).copy()

    def _paint_magnifier(self):
        img = self._mag_img
        r = self._scaled_rect()
        if not r:
            return
        x, y, sw, sh = r
        pos = self._mag_pos
        u, v = (pos.x() - x) / sw, (pos.y() - y) / sh
        if not (0 <= u <= 1 and 0 <= v <= 1):
            return
        size = 240
        n = max(3, size // self._mag_px)  # píxeles del vídeo que caben en la lupa
        iw, ih = img.width(), img.height()
        vs = self._video_size()
        if vs:  # la captura girada puede traer columnas de relleno: se usa el tamaño real
            ew, eh = (vs[1], vs[0]) if self._rotation() in (90, 270) else vs
            iw, ih = min(iw, ew), min(ih, eh)
        cx, cy = min(iw - 1, int(u * iw)), min(ih - 1, int(v * ih))
        src = QRect(cx - n // 2, cy - n // 2, n, n)
        box = n * self._mag_px
        # cerca de los bordes solo se dibuja la parte que existe, sin estirarla: el recuadro central
        # sigue marcando exactamente el píxel bajo el puntero
        vis = src.intersected(QRect(0, 0, iw, ih))
        # Se coloca arriba a la derecha del puntero, o al otro lado si no cabe.
        bx = pos.x() + 24 if pos.x() + 24 + box < self.width() else pos.x() - 24 - box
        by = pos.y() - 24 - box if pos.y() - 24 - box > 0 else pos.y() + 24
        target = QRectF(bx, by, box, box)
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform, False)
        p.fillRect(target, QColor(0, 0, 0))
        if not vis.isEmpty():
            cell0 = self._mag_px
            p.drawImage(QRectF(bx + (vis.x() - src.x()) * cell0, by + (vis.y() - src.y()) * cell0,
                               vis.width() * cell0, vis.height() * cell0), img, QRectF(vis))
        cell = self._mag_px
        mid = QRectF(bx + (n // 2) * cell, by + (n // 2) * cell, cell, cell)
        if cell >= 6:
            p.setPen(QPen(QColor(255, 255, 255, 50), 1))
            for i in range(1, n):
                p.drawLine(QPointF(bx + i * cell, by), QPointF(bx + i * cell, by + box))
                p.drawLine(QPointF(bx, by + i * cell), QPointF(bx + box, by + i * cell))
        p.setBrush(Qt.NoBrush)
        # Bordes en negro y blanco para que se vean sobre cualquier color.
        for color, wdt in ((QColor(0, 0, 0), 3), (QColor(255, 255, 255), 1)):
            p.setPen(QPen(color, wdt))
            p.drawRect(mid)
            p.drawRect(target)
        if 0 <= cx < img.width() and 0 <= cy < img.height():
            c = img.pixelColor(cx, cy)
            sp = self.widget_to_video(pos) or (cx, cy)  # coordenadas del fotograma original
            label = f" x {sp[0]}  y {sp[1]}   RGB {c.red()},{c.green()},{c.blue()}   ×{cell} "
            f = QFont(self.font())
            f.setPixelSize(max(10, theme.FONT_S - 1))  # en píxeles (F-04)
            p.setFont(f)
            fm = p.fontMetrics()
            lr = QRectF(bx, by + box, max(box, fm.horizontalAdvance(label) + 4), fm.height() + 4)
            if lr.bottom() > self.height():
                lr.moveBottom(by)
            p.fillRect(lr, QColor(0, 0, 0, 200))
            p.setPen(QColor(255, 255, 255))
            p.drawText(lr, Qt.AlignVCenter | Qt.AlignLeft, label)
        p.end()

    def leaveEvent(self, e):
        if self._mag_on:
            self._mag_pos = None
            self.update()
        super().leaveEvent(e)

    def shutdown(self):
        self._mag_timer.stop()
        try:
            self.makeCurrent()
            if self._ctx:
                self._ctx.free()
                self._ctx = None
            self.doneCurrent()
        except Exception:
            pass
        # Una orden a un reproductor ya cerrado no da un error: cierra el programa de golpe. Desde aquí no hace nada.
        object.__setattr__(self.player, "command_async", lambda *a, **k: None)
        try:
            self.player.terminate()
        except Exception:
            pass

    # ------------------------------------------------------------------ geometría del vídeo
    def _on_pause(self, _name, _value):
        try:
            self.pauseChanged.emit()  # hilo de mpv: la conexión es en cola
        except RuntimeError:
            pass  # el visor ya se cerró

    def _on_geo(self, name, value):
        self._geo[name] = value  # hilo de mpv: solo se guarda

    def _prop(self, name: str):
        """Propiedad de geometría: la última avisada por mpv; si aún no llegó, se pregunta."""
        v = self._geo.get(name)
        if v is not None:
            return v
        return self.player[name]

    def _video_aspect(self) -> float | None:
        try:
            p = self._prop("video-out-params") or self._prop("video-params")
            if p and p.get("dw") and p.get("dh"):
                return p["dw"] / p["dh"]
        except Exception:
            pass
        return None

    def _video_size(self) -> tuple[int, int] | None:
        try:
            p = self._prop("video-params")
            if p and p.get("w"):
                return int(p["w"]), int(p["h"])
        except Exception:
            pass
        return None

    def _scaled_rect(self):
        """Rectángulo (x, y, w, h) del vídeo escalado en coordenadas del widget."""
        ar = self._video_aspect()
        if not ar:
            return None
        W, H = self.width(), self.height()
        if W / H > ar:
            bh, bw = H, H * ar
        else:
            bw, bh = W, W / ar
        s = 2 ** self._zoom
        sw, sh = bw * s, bh * s
        x = W / 2 - sw / 2 + self._pan[0] * sw
        y = H / 2 - sh / 2 + self._pan[1] * sh
        return x, y, sw, sh

    def _rotation(self) -> int:
        """Giro total con el que se ve el vídeo (metadatos + giro de la vista), en grados."""
        try:
            return int((self._prop("video-params") or {}).get("rotate") or 0) % 360
        except Exception:
            return 0

    def _to_source(self, u: float, v: float) -> tuple[float, float]:
        """Fracciones (u, v) de la imagen tal como se ve -> fracciones del fotograma original."""
        r = self._rotation()
        if r == 90:
            return v, 1.0 - u
        if r == 180:
            return 1.0 - u, 1.0 - v
        if r == 270:
            return 1.0 - v, u
        return u, v

    def widget_to_video(self, pt: QPointF):
        """Píxel del fotograma ORIGINAL bajo el punto (también con el vídeo girado)."""
        r = self._scaled_rect()
        vs = self._video_size()
        if not r or not vs:
            return None
        x, y, sw, sh = r
        u, v = (pt.x() - x) / sw, (pt.y() - y) / sh
        if 0 <= u <= 1 and 0 <= v <= 1:
            a, b = self._to_source(u, v)
            return min(vs[0] - 1, int(a * vs[0])), min(vs[1] - 1, int(b * vs[1]))
        return None

    def visible_fraction(self) -> tuple[float, float, float, float] | None:
        """Parte visible de la imagen tal como se ve (ya girada): u0, v0, u1, v1 entre 0 y 1; None sin zoom."""
        r = self._scaled_rect()
        if not r or self._zoom <= 0:
            return None
        x, y, sw, sh = r
        u0, v0 = max(0.0, -x / sw), max(0.0, -y / sh)
        u1, v1 = min(1.0, (self.width() - x) / sw), min(1.0, (self.height() - y) / sh)
        if u1 <= u0 or v1 <= v0 or (u1 - u0 > 0.999 and v1 - v0 > 0.999):
            return None
        return u0, v0, u1, v1

    def visible_video_rect(self) -> tuple[int, int, int, int] | None:
        """Zona del vídeo (ancho, alto, x, y en píxeles) que se ve ahora en pantalla, o None sin zoom."""
        r = self._scaled_rect()
        vs = self._video_size()
        if not r or not vs or self._zoom <= 0:
            return None
        x, y, sw, sh = r
        u0, v0 = max(0.0, -x / sw), max(0.0, -y / sh)
        u1, v1 = min(1.0, (self.width() - x) / sw), min(1.0, (self.height() - y) / sh)
        if u1 <= u0 or v1 <= v0:
            return None
        # esquinas de la zona visible pasadas al fotograma original (si está girado, se giran también)
        pa, pb = self._to_source(u0, v0), self._to_source(u1, v1)
        a0, a1 = sorted((pa[0], pb[0]))
        b0, b1 = sorted((pa[1], pb[1]))
        X, Y = int(a0 * vs[0]) // 2 * 2, int(b0 * vs[1]) // 2 * 2
        W, H = int((a1 - a0) * vs[0]) // 2 * 2, int((b1 - b0) * vs[1]) // 2 * 2
        return W, H, X, Y

    def _clamp_pan(self):
        """Con la imagen ampliada, siempre queda dentro del visor al menos un 20 % de ella: antes se podía
        arrastrar del todo fuera y quedaba la pantalla en negro (auditoría 0.11.1, U-03)."""
        if self._zoom <= 0:
            return
        r = self._scaled_rect()
        if not r:
            return
        x, y, sw, sh = r
        W, H = self.width(), self.height()
        for i, (pos, size, full) in enumerate(((x, sw, W), (y, sh, H))):
            need = 0.2 * min(size, full)
            new = min(max(pos, need - size), full - need)
            if abs(new - pos) > 0.01:
                self._pan[i] = (new - full / 2 + size / 2) / size

    def _apply_view(self):
        self._clamp_pan()
        try:
            self.player.video_zoom = self._zoom
            self.player.video_pan_x = self._pan[0]
            self.player.video_pan_y = self._pan[1]
        except Exception:
            pass
        self.zoomChanged.emit(2 ** self._zoom)

    def set_zoom(self, zoom_log2: float, anchor: QPointF | None = None, allow_below_fit: bool = False):
        # Por debajo del ajuste solo cuando se pide (p. ej. 1:1 de una foto más pequeña que la ventana: antes
        # se quedaba en «Ajustada · 888 %», auditoría 0.10.1, U07).
        lo = -6.0 if allow_below_fit or self._zoom < 0 else 0.0
        zoom_log2 = max(lo, min(6.0, zoom_log2))
        if zoom_log2 > 0 and self._zoom < 0:
            zoom_log2 = max(zoom_log2, 0.0)
        r = self._scaled_rect()
        if r and anchor is not None:
            x, y, sw, sh = r
            u, v = (anchor.x() - x) / sw, (anchor.y() - y) / sh
            k = 2 ** (zoom_log2 - self._zoom)
            nsw, nsh = sw * k, sh * k
            W, H = self.width(), self.height()
            self._pan = [(anchor.x() - W / 2) / nsw + 0.5 - u, (anchor.y() - H / 2) / nsh + 0.5 - v]
        self._zoom = zoom_log2
        if abs(self._zoom) < 1e-3:
            self._zoom = 0.0
            self._pan = [0.0, 0.0]
        self._apply_view()

    def zoom_factor(self) -> float:
        return 2 ** self._zoom

    def zoom_in(self):
        self.set_zoom(self._zoom + 0.5, QPointF(self.width() / 2, self.height() / 2))

    def zoom_out(self):
        self.set_zoom(self._zoom - 0.5, QPointF(self.width() / 2, self.height() / 2))

    def reset_view(self):
        self._zoom = 0.0
        self._pan = [0.0, 0.0]
        self._apply_view()

    def zoom_to_rect(self, rect: QRect):
        r = self._scaled_rect()
        if not r or rect.width() < 8 or rect.height() < 8:
            return
        x, y, sw, sh = r
        k = min(self.width() / rect.width(), self.height() / rect.height())
        newz = min(6.0, self._zoom + math.log2(k))
        cu = (rect.center().x() - x) / sw
        cv = (rect.center().y() - y) / sh
        self._zoom = newz
        self._pan = [0.5 - cu, 0.5 - cv]
        self._apply_view()

    # ------------------------------------------------------------------ ratón
    def event(self, e):
        if e.type() == QEvent.NativeGesture and self._native_gesture(e):
            return True
        return super().event(e)

    def _native_gesture(self, e) -> bool:
        """Gestos del trackpad del Mac (Qt los entrega como gestos nativos)."""
        t = e.gestureType()
        if t == Qt.ZoomNativeGesture:  # pellizcar
            k = 1.0 + e.value()
            if k > 0:
                self.set_zoom(self._zoom + math.log2(k), e.position())
            e.accept()
            return True
        if t == Qt.SmartZoomNativeGesture:  # doble toque con dos dedos
            if self._zoom > 0:
                self.reset_view()
            else:
                self.set_zoom(1.0, e.position())
            e.accept()
            return True
        return False

    def _swipe(self, e, dx: float):
        """Deslizar en horizontal (dos dedos o rueda lateral): pasa fotogramas o fotos."""
        if e.phase() == Qt.ScrollMomentum:
            return  # la inercia del Mac no pasa fotogramas: solo lo que mueven los dedos
        self._swipe_acc += dx
        while abs(self._swipe_acc) >= SWIPE_PX:
            n = -1 if self._swipe_acc > 0 else 1  # dedos hacia la izquierda = siguiente
            self._swipe_acc += SWIPE_PX * n
            self.swipeStep.emit(n)

    def wheelEvent(self, e):
        """Rueda del ratón o dos dedos en vertical: ampliar hacia el puntero (siempre, también con ratones
        que macOS trata como trackpad, p. ej. el Magic Mouse). En horizontal: fotograma siguiente / anterior.
        La imagen ampliada se mueve arrastrando."""
        ad, pd = e.angleDelta(), e.pixelDelta()
        steps = ad.y() / 120.0
        if e.phase() in (Qt.ScrollBegin, Qt.ScrollEnd):
            self._swipe_acc = 0.0  # cada gesto empieza a contar de cero
        if not (self._mag_on and e.modifiers() & Qt.AltModifier):
            dx = pd.x() if not pd.isNull() else ad.x() / 2.0
            dy = pd.y() if not pd.isNull() else ad.y() / 2.0
            if abs(dx) > abs(dy):
                self._swipe(e, dx)
            elif steps and e.phase() != Qt.ScrollMomentum:
                # la inercia del trackpad (después de levantar los dedos) no amplía: ampliaba sin querer en los
                # MacBook (auditoría 0.11.1, U-03)
                self.set_zoom(self._zoom + 0.25 * steps, e.position())
            e.accept()
            return
        if self._mag_on and e.modifiers() & Qt.AltModifier:
            # Con Alt, Qt puede entregar la rueda como horizontal. Se acumula hasta una muesca entera (120): un
            # roce del trackpad ya no salta de ×8 a ×32
            d = e.angleDelta().y() or e.angleDelta().x()
            if e.phase() == Qt.ScrollMomentum:
                d = 0
            self._mag_acc = getattr(self, "_mag_acc", 0) + d
            while abs(self._mag_acc) >= 120:
                up = self._mag_acc > 0
                self._mag_acc -= 120 if up else -120
                self.set_magnifier_power(self._mag_px * (2 if up else 0.5))
        elif steps:
            self.set_zoom(self._zoom + 0.25 * steps, e.position())
        e.accept()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag_start = e.position().toPoint()
            if e.modifiers() & Qt.ShiftModifier:
                self._rubber = QRect(self._drag_start, self._drag_start)
            else:
                self._drag_pan = list(self._pan)
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        self.cursorVideoPos.emit(self.widget_to_video(e.position()))
        if self._mag_on:
            self._mag_pos = e.position()
            self.update()
        if self._drag_start is not None:
            if self._rubber is not None:
                self._rubber = QRect(self._drag_start, e.position().toPoint())
                self.update()
            elif self._drag_pan is not None and self._zoom != 0:
                r = self._scaled_rect()
                if r:
                    d = e.position().toPoint() - self._drag_start
                    self._pan = [self._drag_pan[0] + d.x() / r[2], self._drag_pan[1] + d.y() / r[3]]
                    self._apply_view()
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._rubber is not None:
            rect = self._rubber.normalized()
            self._rubber = None
            self.zoom_to_rect(rect)
            self.update()
        self._drag_start = None
        self._drag_pan = None
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.reset_view()

    # ------------------------------------------------------------------ arrastrar archivos
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        for u in e.mimeData().urls():  # todos: la ventana abre cada uno en su pestaña
            self.fileDropped.emit(u.toLocalFile())
