"""0.16.1: la ventana no espera a mpv mientras abre un archivo, salta o reproduce, y lo que enseña sigue siendo exacto."""
import subprocess
import time
from pathlib import Path

import pytest
from test_v0134_fallos import qtbot_app, wait, win  # noqa: F401

from visorpericial import tools

FF = tools.ffmpeg()
pytestmark = pytest.mark.skipif(not FF, reason="sin FFmpeg")


def _clip(p: Path, sec=4, size="640x360", rate=25) -> str:
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s={size}:r={rate}:d={sec}", "-f", "lavfi", "-i",
                    f"sine=d={sec}", "-c:v", "libx264", "-g", "25", "-pix_fmt", "yuv420p", "-c:a", "aac", str(p)], check=True)
    return str(p.resolve())


def _needs_picture(win):
    """Sin tarjeta gráfica ni pantalla (servidor de pruebas) mpv no puede mostrar nada y cierra el archivo."""
    if not wait(lambda: win.view._ctx is not None, 3):
        pytest.skip("hace falta una ventana de verdad: se prueba con Xvfb y en el equipo")


def _slow(win, monkeypatch, sec=0.4):
    """Un mpv ocupado: cada pregunta directa tarda `sec`."""
    import mpv
    asked = []
    real = mpv.MPV._get_property

    def get(self, name, *a, **k):
        import threading
        if threading.current_thread() is threading.main_thread():
            asked.append(name)
            time.sleep(sec)
        return real(self, name, *a, **k)
    monkeypatch.setattr(mpv.MPV, "_get_property", get)
    return asked


def test_nothing_is_asked_to_mpv_while_it_opens_or_seeks(win, tmp_path, monkeypatch):  # noqa: F811
    a, b = _clip(tmp_path / "a.mp4"), _clip(tmp_path / "b.mp4")
    win.open_file(a, new_tab=False)
    assert wait(lambda: len(win.state.index) == 100 and not win.p.opening())
    asked = _slow(win, monkeypatch)
    win.p.loadfile(b)
    assert win.p.opening()
    for _ in range(3):
        win._tick()
        win.p.speed = 1.0
        win._apply_aspect()
    win.p._seeking = time.monotonic() + 5
    win.p._opening = 0.0
    win._want_t = 1.0
    win._tick()
    assert not asked


def test_in_pause_the_time_is_the_one_mpv_has(win, tmp_path):  # noqa: F811
    """Con el vídeo parado se pregunta a mpv: el fotograma es siempre el exacto."""
    _needs_picture(win)
    f = _clip(tmp_path / "a.mp4")
    win.open_file(f, new_tab=False)
    assert wait(lambda: len(win.state.index) == 100 and not win.p.opening())
    win.p.pause = True
    for i in (40, 7, 99, 63):
        win.goto_frame(i)
        assert wait(lambda i=i: win._want_t is None and win.current_frame() == i)
        win.p._live["time-pos"] = -5.0  # lo avisado antes no cuenta en pausa
        assert win.current_frame() == i
    win.goto_frame(10)
    assert wait(lambda: win._want_t is None)
    win.step(1)
    assert wait(lambda: win._want_t is None) and win.current_frame() == 11


def test_opening_the_same_file_again_keeps_its_data(win, tmp_path):  # noqa: F811
    """mpv no avisa de lo que no cambia: al volver a cargar el mismo archivo no puede quedar vacío."""
    _needs_picture(win)
    f = _clip(tmp_path / "a.mp4")
    win.open_file(f, new_tab=False)
    assert wait(lambda: len(win.state.index) == 100 and not win.p.opening())
    win.p.loadfile(f)
    assert wait(lambda: not win.p.opening())
    win.p.pause = False
    assert win.p.path == f and win.p.duration == pytest.approx(4, abs=.1) and win.p.video_out_params
    win.p.pause = True


def test_what_is_set_while_opening_is_read_back_and_applied(win, tmp_path):  # noqa: F811
    f = _clip(tmp_path / "a.mp4")
    win.p.loadfile(f)
    win.p.pause = True
    win.p.speed = 0.5
    win.p["video-aspect-override"] = "4:3"
    assert win.p.pause is True and win.p.speed == 0.5
    assert wait(lambda: not win.p.opening())
    assert win.p.pause is True and win.p.speed == 0.5 and float(win.p["video-aspect-override"]) == pytest.approx(4 / 3, abs=.001)


def test_histogram_does_not_wait_for_the_picture(win, tmp_path, monkeypatch):  # noqa: F811
    _needs_picture(win)
    f = _clip(tmp_path / "a.mp4")
    win.open_file(f, new_tab=False)
    assert wait(lambda: len(win.state.index) == 100)
    monkeypatch.setattr(win.view, "grab_current_frame", lambda: pytest.fail("copia la imagen esperando a mpv"))
    win.set_ui_mode("editar", quiet=True)
    win.show()
    win.tabs.setCurrentIndex(next(i for i in range(win.tabs.count()) if win.tabs.widget(i).isAncestorOf(win.levels_hist)))
    if not win.levels_hist.isVisible():
        monkeypatch.setattr(win.levels_hist, "isVisible", lambda: True)  # pantalla de pruebas pequeña: panel oculto
    win.levels_hist.refresh(True)
    assert wait(lambda: win.levels_hist.hist is not None)
    assert sum(win.levels_hist.hist["L"]) == 320 * 180


def test_hardware_status_reads_the_real_decoder(win, monkeypatch):  # noqa: F811
    """Decía siempre «Decodificación por software»: preguntaba por una opción que no existe."""
    monkeypatch.setitem(win.p._live, "hwdec-current", "d3d11va")
    win.p._seeking = time.monotonic() + 5
    assert win.hw_status()["hwdec"] == "d3d11va"


def test_measure_never_touches_the_users_settings(tmp_path, monkeypatch):
    from visorpericial import paths
    from visorpericial.services import bench
    argv = ["x", "--medir", str(tmp_path / "r.json"), "v.mp4"]
    monkeypatch.setenv("VISOR_CONFIG", "")
    monkeypatch.setenv("VISOR_MEDIR", "")
    try:
        assert bench.prepare(argv) == [str(tmp_path / "r.json"), "v.mp4"] and argv == ["x"]
        assert "visor_medir_" in str(paths.config_dir())
        assert bench.process_started() < time.time()
    finally:
        bench.ON = False
        bench.MARKS.clear()
    assert bench.prepare(["x", "v.mp4"]) is None


def test_memory_is_measured_on_this_system():
    """En Windows salía siempre 0 (identificador del proceso cortado a 32 bits) y el diagnóstico no servía."""
    from visorpericial.services.diag import memory_mib
    assert (memory_mib()[0] or 0) > 5


def test_each_icon_is_read_once(monkeypatch):
    from PySide6.QtWidgets import QApplication
    from visorpericial.ui import theme
    _app = QApplication.instance() or QApplication([])
    theme._svg.cache_clear()
    for color in ("#123456", "#654321"):
        for px in (15, 31):
            assert not theme._pixmap("check", color, px).isNull()
    assert theme._svg.cache_info().misses == 1
