"""Visor de vídeo: libmpv dibujando dentro de un QOpenGLWidget (API de render de mpv).
Incluye zoom con la rueda hacia el puntero, desplazamiento arrastrando y zoom a una
zona seleccionada (Mayús + arrastrar)."""
from __future__ import annotations

import math

from PySide6.QtCore import QPoint, QPointF, QRect, Qt, Signal
from PySide6.QtGui import QColor, QOpenGLContext, QPainter, QPen
from PySide6.QtOpenGLWidgets import QOpenGLWidget

from .paths import setup_libmpv

setup_libmpv()
import mpv  # noqa: E402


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


class MpvWidget(QOpenGLWidget):
    _updateRequested = Signal()
    zoomChanged = Signal(float)
    cursorVideoPos = Signal(object)  # (x, y) en píxeles del vídeo o None
    fileDropped = Signal(str)

    def __init__(self, parent=None, hwdec: str = "auto-safe"):
        super().__init__(parent)
        self.setMinimumSize(320, 180)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAcceptDrops(True)
        import os
        debug = bool(os.environ.get("VISOR_DEBUG"))
        self.player = mpv.MPV(
            log_handler=(lambda lvl, comp, msg: print(f"[mpv {lvl}] {comp}: {msg.rstrip()}")) if debug else None,
            vo="libmpv", keep_open="always", idle="yes", hr_seek="yes", hr_seek_framedrop="no",
            image_display_duration="inf", osc="no", input_default_bindings="no", input_vo_keyboard="no",
            hwdec=hwdec, video_sync="audio", audio_display="no", loglevel="v" if debug else "warn",
            demuxer_max_back_bytes="200MiB", cache="yes", sub_auto="no", ytdl="no",
            screenshot_format="png", keepaspect="yes", video_unscaled="no",
        )
        self._ctx = None
        self._zoom = 0.0  # log2
        self._pan = [0.0, 0.0]
        self._drag_start: QPoint | None = None
        self._drag_pan = None
        self._rubber: QRect | None = None
        self._updateRequested.connect(self._on_mpv_update, Qt.QueuedConnection)

    # ------------------------------------------------------------------ OpenGL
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

    def paintGL(self):
        if self._ctx is None:
            return
        r = self.devicePixelRatioF()
        w, h = int(self.width() * r), int(self.height() * r)
        self._clear_gl_errors()
        self._ctx.render(flip_y=True, block_for_target_time=False, opengl_fbo={"w": w, "h": h, "fbo": self.defaultFramebufferObject()})
        if self._rubber is not None:
            p = QPainter(self)
            p.setPen(QPen(QColor(255, 200, 0), 2, Qt.DashLine))
            p.setBrush(QColor(255, 200, 0, 40))
            p.drawRect(self._rubber.normalized())
            p.end()

    def shutdown(self):
        try:
            self.makeCurrent()
            if self._ctx:
                self._ctx.free()
                self._ctx = None
            self.doneCurrent()
        except Exception:
            pass
        try:
            self.player.terminate()
        except Exception:
            pass

    # ------------------------------------------------------------------ geometría del vídeo
    def _video_aspect(self) -> float | None:
        try:
            p = self.player.video_out_params or self.player.video_params
            if p and p.get("dw") and p.get("dh"):
                return p["dw"] / p["dh"]
        except Exception:
            pass
        return None

    def _video_size(self) -> tuple[int, int] | None:
        try:
            p = self.player.video_params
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

    def widget_to_video(self, pt: QPointF):
        r = self._scaled_rect()
        vs = self._video_size()
        if not r or not vs:
            return None
        x, y, sw, sh = r
        u, v = (pt.x() - x) / sw, (pt.y() - y) / sh
        if 0 <= u <= 1 and 0 <= v <= 1:
            return int(u * vs[0]), int(v * vs[1])
        return None

    def _apply_view(self):
        try:
            self.player.video_zoom = self._zoom
            self.player.video_pan_x = self._pan[0]
            self.player.video_pan_y = self._pan[1]
        except Exception:
            pass
        self.zoomChanged.emit(2 ** self._zoom)

    def set_zoom(self, zoom_log2: float, anchor: QPointF | None = None):
        zoom_log2 = max(0.0, min(6.0, zoom_log2))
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
    def wheelEvent(self, e):
        steps = e.angleDelta().y() / 120.0
        if steps:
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
        self.reset_view()

    # ------------------------------------------------------------------ arrastrar archivos
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        urls = e.mimeData().urls()
        if urls:
            self.fileDropped.emit(urls[0].toLocalFile())
