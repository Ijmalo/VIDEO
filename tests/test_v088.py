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


def test_pinch_zooms_and_smart_zoom(app, view):
    QApplication.sendEvent(view, _gesture(Qt.ZoomNativeGesture, 1.0))  # escala x2
    assert view.zoom_factor() == pytest.approx(2.0)
    QApplication.sendEvent(view, _gesture(Qt.SmartZoomNativeGesture, 1.0))
    assert view.zoom_factor() == 1.0
    QApplication.sendEvent(view, _gesture(Qt.SmartZoomNativeGesture, 1.0))
    assert view.zoom_factor() == pytest.approx(2.0)


def test_two_fingers_vertical_zooms(app, view):
    """0.9.0: la rueda y dos dedos en vertical amplían siempre (también ratones que macOS trata como
    trackpad, como el Magic Mouse); en 0.8.9 movían la imagen y el zoom con rueda dejaba de funcionar."""
    QApplication.sendEvent(view, _wheel(pixel=QPoint(0, 30), angle=QPoint(0, 120), phase=Qt.ScrollUpdate))
    assert view.zoom_factor() > 1.0
    z = view.zoom_factor()
    QApplication.sendEvent(view, _wheel(pixel=QPoint(0, -30), angle=QPoint(0, -120), phase=Qt.ScrollUpdate))
    assert view.zoom_factor() < z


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


def test_side_panel_visible_on_every_start(app, tmp_path, monkeypatch):
    """0.8.9.1: el panel lateral salía oculto desde el segundo arranque."""
    monkeypatch.setenv("HOME", str(tmp_path))
    from visorpericial.mainwindow import MainWindow
    for _ in range(2):
        w = MainWindow()
        w.set_ui_mode("pericial", quiet=True)  # 0.11: el panel derecho es del modo Pericial
        w.show()
        app.processEvents()
        assert w.dock.isVisible() and w.panel_act.isChecked() and w.panel_btn.isChecked()
        w.panel_btn.click()  # botón de acceso rápido: oculta
        assert not w.dock.isVisible() and not w.panel_act.isChecked()
        w.panel_act.trigger()  # menú o tecla P: muestra, y el botón lo refleja
        assert w.dock.isVisible() and w.panel_btn.isChecked()
        w.panel_btn.click()  # se cierra con el panel oculto: al volver a abrir debe salir igualmente
        w.close()
        app.processEvents()
