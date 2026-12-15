"""Versión 0.8.8: gestos del trackpad (pellizcar, dos dedos, doble toque)."""
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QNativeGestureEvent, QPointingDevice, QWheelEvent
from PySide6.QtWidgets import QApplication

try:
    from visorpericial import player
except (ImportError, OSError):  # sin libmpv (p. ej. el servidor de pruebas)
    pytest.skip("libmpv no disponible", allow_module_level=True)


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _wheel(pixel=QPoint(0, 0), angle=QPoint(0, 0), phase=Qt.NoScrollPhase, mods=Qt.NoModifier):
    return QWheelEvent(QPointF(100, 100), QPointF(100, 100), pixel, angle, Qt.NoButton, mods, phase, False)


def _gesture(kind, value):
    dev = QPointingDevice.primaryPointingDevice()
    return QNativeGestureEvent(kind, dev, 2, QPointF(100, 100), QPointF(100, 100), QPointF(100, 100),
                               value, QPointF(0, 0))


@pytest.fixture
def view(app):
    w = player.MpvWidget()
    w.resize(640, 360)
    w._video_aspect = lambda: 16 / 9
    yield w
    try:
        w.player.terminate()
    except Exception:
        pass


def test_touchpad_detection(app):
    assert player.is_touchpad_wheel(_wheel(pixel=QPoint(3, 0), angle=QPoint(9, 0), phase=Qt.ScrollUpdate))
    assert not player.is_touchpad_wheel(_wheel(angle=QPoint(0, 120)))


def test_pinch_zooms_and_smart_zoom(app, view):
    QApplication.sendEvent(view, _gesture(Qt.ZoomNativeGesture, 1.0))  # escala x2
    assert view.zoom_factor() == pytest.approx(2.0)
    QApplication.sendEvent(view, _gesture(Qt.SmartZoomNativeGesture, 1.0))
    assert view.zoom_factor() == 1.0
    QApplication.sendEvent(view, _gesture(Qt.SmartZoomNativeGesture, 1.0))
    assert view.zoom_factor() == pytest.approx(2.0)


def test_two_fingers_pan_when_zoomed(app, view):
    view.set_zoom(1.0)
    before = list(view._pan)
    QApplication.sendEvent(view, _wheel(pixel=QPoint(40, -20), angle=QPoint(120, -60), phase=Qt.ScrollUpdate))
    assert view._pan[0] > before[0] and view._pan[1] < before[1]
    assert view.zoom_factor() == pytest.approx(2.0)  # dos dedos no cambia el zoom


def test_horizontal_swipe_steps_frames(app, view):
    got = []
    view.swipeStep.connect(got.append)
    QApplication.sendEvent(view, _wheel(pixel=QPoint(-1, 0), phase=Qt.ScrollBegin))
    for _ in range(4):  # 4 x -40 px = 160 px a la izquierda -> 2 fotogramas siguientes
        QApplication.sendEvent(view, _wheel(pixel=QPoint(-40, 0), angle=QPoint(-120, 0), phase=Qt.ScrollUpdate))
    assert got == [1, 1]
    QApplication.sendEvent(view, _wheel(pixel=QPoint(-200, 0), phase=Qt.ScrollMomentum))  # inercia: nada
    assert got == [1, 1]
    QApplication.sendEvent(view, _wheel(pixel=QPoint(0, 0), phase=Qt.ScrollEnd))  # nuevo gesto: empieza de cero
    QApplication.sendEvent(view, _wheel(pixel=QPoint(70, 0), angle=QPoint(120, 0), phase=Qt.ScrollUpdate))
    assert got == [1, 1, -1]
    assert view.zoom_factor() == 1.0


def test_mouse_wheel_still_zooms(app, view):
    QApplication.sendEvent(view, _wheel(angle=QPoint(0, 120)))
    assert view.zoom_factor() > 1.0


def test_timeline_pinch(app):
    from visorpericial.timeline import Timeline
    t = Timeline()
    t.resize(800, 60)
    t.duration, t.view0, t.view1 = 100.0, 0.0, 100.0
    QApplication.sendEvent(t, _gesture(Qt.ZoomNativeGesture, 1.0))
    assert t.view1 - t.view0 == pytest.approx(50.0)
