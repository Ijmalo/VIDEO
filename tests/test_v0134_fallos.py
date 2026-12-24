"""0.13.4: fallos de la revisión de la 0.13.3 (nueve fallos, interfaz y sospechas confirmadas)."""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest

FF = shutil.which("ffmpeg")
needs_ff = pytest.mark.skipif(not FF, reason="sin ffmpeg")


# ---------------------------------------------------------------- sin ventana
@pytest.mark.parametrize("t,want", [
    (59.9996, "00:01:00.000"), (3599.9997, "01:00:00.000"), (59.9994, "00:00:59.999"), (0.0, "00:00:00.000"),
    (3661.25, "01:01:01.250"), (-1.5, "-00:00:01.500")])
def test_time_never_shows_sixty_seconds(t, want):
    from visorpericial.media import human_time
    assert human_time(t) == want


def test_time_without_milliseconds_is_not_rounded_up():
    from visorpericial.media import human_time
    assert human_time(59.9996, ms=False) == "00:00:59"
    assert human_time(3661.9, ms=False) == "01:01:01"


def test_strip_metadata_keeps_previous_copy_if_it_fails(tmp_path, monkeypatch):
    from visorpericial import operations as ops, tools
    src, out = tmp_path / "a.jpg", tmp_path / "copia.jpg"
    src.write_bytes(b"original")
    out.write_bytes(b"copia anterior")
    monkeypatch.setattr(tools, "find_exiftool", lambda: ["exiftool"])

    def boom(*_a, **_k):
        raise RuntimeError("fallo provocado")
    monkeypatch.setattr(tools, "run", boom)
    with pytest.raises(RuntimeError):
        ops.strip_metadata(str(src), out)
    assert out.read_bytes() == b"copia anterior"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.jpg", "copia.jpg"]  # sin restos


def test_strip_metadata_replaces_previous_copy(tmp_path, monkeypatch):
    from visorpericial import operations as ops, tools
    src, out = tmp_path / "a.jpg", tmp_path / "copia.jpg"
    src.write_bytes(b"original")
    out.write_bytes(b"copia anterior")
    monkeypatch.setattr(tools, "find_exiftool", lambda: ["exiftool"])
    monkeypatch.setattr(tools, "run", lambda cmd, **_k: Path(cmd[cmd.index("-o") + 1]).write_bytes(b"limpia"))
    res = ops.strip_metadata(str(src), out)
    assert out.read_bytes() == b"limpia" and res.outputs == [str(out)] and src.read_bytes() == b"original"
    assert str(out) in res.command  # en el registro consta el destino, no el temporal


# ---------------------------------------------------------------- con ventana
@pytest.fixture()
def win(qtbot_app, tmp_path, monkeypatch):
    w = qtbot_app(tmp_path, monkeypatch)
    yield w
    w.close()


@pytest.fixture()
def qtbot_app():
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QMessageBox

    def make(tmp_path, monkeypatch, initial=None):
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
        for k in ("information", "warning", "critical"):
            monkeypatch.setattr(QMessageBox, k, staticmethod(lambda *a, **kw: QMessageBox.Ok))
        monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **kw: QMessageBox.Yes))
        import locale
        QApplication.instance() or QApplication([])
        locale.setlocale(locale.LC_NUMERIC, "C")
        try:
            from visorpericial.mainwindow import MainWindow
            w = MainWindow(initial)
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"no se puede crear la ventana aquí: {e}")
        w.resize(1300, 800)
        w.show()
        return w
    return make


def wait(cond, secs=15.0):
    from PySide6.QtWidgets import QApplication
    end = time.monotonic() + secs
    while time.monotonic() < end:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return bool(cond())


def pump(secs):
    wait(lambda: False, secs)


def _key(w, k, mod=None):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    w.keyPressEvent(QKeyEvent(QEvent.KeyPress, k, mod or Qt.NoModifier))


def _clip(path, dur=2, color="testsrc2"):
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", f"{color}=size=160x120:rate=10:duration={dur}",
                    "-pix_fmt", "yuv420p", str(path)], check=True)
    return str(path)


def _photo(path):
    from PIL import Image
    Image.new("RGB", (80, 60), (10, 90, 160)).save(path)
    return str(path)


def test_page_keys_are_not_taken_by_scene_menu(win):
    from PySide6.QtGui import QAction, QKeySequence
    taken = {a.shortcut().toString(QKeySequence.PortableText): a.text() for a in win.findChildren(QAction)}
    assert "PgDown" not in taken and "PgUp" not in taken
    assert taken["Alt+PgDown"].startswith("Cambio de escena")


def test_next_file_available_with_photo(win, tmp_path):
    from PySide6.QtGui import QAction
    win.open_file(_photo(tmp_path / "a.png"))
    acts = [a for a in win.findChildren(QAction) if a.text() in ("Archivo siguiente de la lista",
                                                                 "Archivo anterior de la lista")]
    assert len(acts) == 2 and all(a.isEnabled() for a in acts)


def test_new_photos_in_folder_appear(win, tmp_path):
    d = tmp_path / "fotos"
    d.mkdir()
    a = _photo(d / "a.png")
    win.open_file(a)
    assert [Path(f).name for f in win._photo_folder()] == ["a.png"]
    time.sleep(0.05)
    _photo(d / "b.png")
    os.utime(d)
    assert [Path(f).name for f in win._photo_folder()] == ["a.png", "b.png"]


@needs_ff
def test_range_and_measure_keys_do_nothing_in_view_mode(win, tmp_path, monkeypatch):
    from PySide6.QtCore import Qt
    win.set_ui_mode("ver", quiet=True)
    win.open_file(_clip(tmp_path / "v.mp4"))
    assert wait(lambda: len(win.state.index) > 0)
    asked = []
    monkeypatch.setattr(win, "request_analysis", lambda **k: asked.append(1))
    for k in (Qt.Key_I, Qt.Key_O, Qt.Key_A, Qt.Key_B):
        _key(win, k)
    assert win.in_f is None and win.out_f is None and win.meas == {"a": None, "b": None} and not asked
    assert "Editar y Pericial" in win.statusBar().currentMessage()
    win.set_ui_mode("editar", quiet=True)
    _key(win, Qt.Key_I)
    assert win.in_f is not None


@needs_ff
def test_verify_without_previous_hash_calculates_it(win, tmp_path):
    from visorpericial.ui import feedback
    win.set_ui_mode("editar", quiet=True)
    win.open_file(_clip(tmp_path / "v.mp4"))
    assert not win.state.sha256
    n = len(feedback.history())
    win.verify_hash()
    assert wait(lambda: bool(win.state.sha256))
    assert any("Huella calculada" in str(h) for h in feedback.history()[n:])


@needs_ff
def test_tab_reloads_after_comparison(win, tmp_path):
    a, b = _clip(tmp_path / "a.mp4"), _clip(tmp_path / "b.mp4")
    win.open_file(a, new_tab=True)
    win.open_file(b, new_tab=True)
    old, i = win.view, win._cur_doc
    win.compare_file = a  # comparación en marcha en esta pestaña
    win._switch_doc(1 - i)
    assert old.loaded_path is None  # al volver se carga de nuevo
    win._switch_doc(i)
    assert win.view.loaded_path == win.state.view_path


def test_shader_state_belongs_to_each_player(win, monkeypatch):
    """Con el mismo ajuste en dos pestañas, el segundo reproductor también recibe su sombreador."""
    class P:
        def __init__(self):
            self.cmds = []

        def command_async(self, *a):
            self.cmds.append(a)

    class V:
        software_gl = False

        def __init__(self):
            self.player = P()

        def refresh_magnifier(self):
            pass
    real_view, real_p = win.view, win.p
    try:
        win.lv_black.setValue(10)
        got = []
        for _ in range(2):
            win.view = V()
            win.p = win.view.player
            win._apply_filters_now2()
            got.append([c for c in win.p.cmds if c[:3] == ("change-list", "glsl-shaders", "append")])
        assert len(got[0]) == len(got[1]) == 1
    finally:
        win.view, win.p = real_view, real_p


def test_missing_recent_does_not_block_start(qtbot_app, tmp_path, monkeypatch):
    """Una unidad de red que no contesta no para la ventana; al saberse que falta, se quita."""
    w = qtbot_app(tmp_path, monkeypatch)
    try:
        assert wait(lambda: not getattr(w, "_recent_checking", False))
        lost = str(tmp_path / "red" / "video.mp4")
        w.settings.setValue("recent", [lost])
        gate, seen = threading.Event(), []
        real = os.path.isfile

        def slow(p):
            if str(p) == lost:
                seen.append(threading.current_thread() is threading.main_thread())
                gate.wait(10)
            return real(p)
        monkeypatch.setattr(os.path, "isfile", slow)
        t = time.monotonic()
        w._refresh_welcome()
        assert time.monotonic() - t < 2 and w.recent_box.count() == 1
        gate.set()
        assert wait(lambda: lost in w._recent_gone)
        assert seen == [False] or not any(seen)
    finally:
        w.close()


def test_system_open_request_reaches_window(win, tmp_path):
    """El evento del Finder («Abrir con») abre el archivo, también si llegó antes de haber ventana."""
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QFileOpenEvent
    from visorpericial.ui.application import VisorApplication
    p = _photo(tmp_path / "finder.png")
    ev = QFileOpenEvent(QUrl.fromLocalFile(p))

    class Fake:  # solo puede haber una QApplication por proceso: se prueba su lógica
        _open_fn, _pending = None, []
    fake = Fake()
    assert VisorApplication.event(fake, ev) is True
    got = []
    VisorApplication.set_open_handler(fake, got.extend)
    assert [Path(x) for x in got] == [Path(p)]
    win.open_from_system(got)
    assert wait(lambda: win.state.path and Path(win.state.path).name == "finder.png")


def test_several_files_from_command_line(qtbot_app, tmp_path, monkeypatch):
    files = [_photo(tmp_path / n) for n in ("1.png", "2.png")]
    w = qtbot_app(tmp_path, monkeypatch, files)
    try:
        assert wait(lambda: len(w.files.model.entries) == 2)
    finally:
        w.close()


def test_drop_after_failed_open_still_works(win, monkeypatch):
    calls = []

    def opener(paths, siblings=None):
        calls.append(paths)
        if len(calls) == 1:
            raise RuntimeError("fallo provocado")
    monkeypatch.setattr(win, "_open_many", opener)
    win._drop_buf = ["a"]
    with pytest.raises(RuntimeError):
        win._drop_flush()
    win._drop_one("b")
    assert wait(lambda: len(calls) == 2) and calls[1] == ["b"]


@pytest.mark.parametrize("width", [1000, 1280])
@pytest.mark.parametrize("mode", ["editar", "pericial"])
def test_toolbar_fits_in_narrow_windows(win, mode, width):
    win.set_ui_mode(mode, quiet=True)
    win.resize(width, 700)
    pump(0.5)
    if win.width() > width:
        pytest.skip("la ventana no admite ese ancho aquí")
    tb = win.toolbar
    assert tb.sizeHint().width() <= tb.width()
    assert not [a for a in tb.actions() if a.isVisible() and tb.widgetForAction(a).isHidden()]


def test_toolbar_text_returns_when_there_is_room(win):
    from PySide6.QtCore import Qt
    win.set_ui_mode("pericial", quiet=True)
    win.resize(1000, 700)
    pump(0.3)  # en un equipo cargado la barra puede tardar más en ajustarse: se espera a que lo haga
    assert wait(lambda: win.batch_btn.toolButtonStyle() == Qt.ToolButtonIconOnly)
    win.resize(1700, 700)
    pump(0.3)
    if win.width() < 1600:
        pytest.skip("pantalla pequeña")
    assert wait(lambda: win.batch_btn.toolButtonStyle() == Qt.ToolButtonTextBesideIcon)


def test_icons_follow_the_theme(win, tmp_path):
    from visorpericial.ui import theme

    def dark(ic):  # ¿trazo oscuro?
        img = ic.pixmap(16, 16).toImage()
        px = [img.pixelColor(x, y) for x in range(img.width()) for y in range(img.height())]
        px = [c.lightness() for c in px if c.alpha() > 200]
        return sum(px) / len(px) < 128
    win.open_file(_photo(tmp_path / "a.png"))
    try:
        win.set_theme("claro")
        icons = [win.files.open_dir_btn.icon(), win.files.add_btn.icon(), win.avisos_btn.icon(),
                 win.doc_tabs.tabIcon(0), win.a_cut.icon()]
        assert all(dark(i) for i in icons)
        win.set_theme("oscuro")
        assert not dark(win.files.open_dir_btn.icon()) and not dark(win.doc_tabs.tabIcon(0))
    finally:
        win.set_theme("oscuro")
    assert theme.current_theme() == "oscuro"


def test_side_panel_content_fits_its_minimum_width(win):
    from PySide6.QtWidgets import QStyle
    win.set_ui_mode("pericial", quiet=True)
    pump(0.3)
    need = max(p.minimumSizeHint().width() for p in win._side_pages)
    assert need + min(10, win.style().pixelMetric(QStyle.PM_ScrollBarExtent)) <= win.dock.minimumWidth()


@needs_ff
def test_stamping_exported_frame_is_not_done_in_the_interface(win, tmp_path, monkeypatch):
    from visorpericial import operations as ops
    win.set_ui_mode("pericial", quiet=True)
    win.open_file(_clip(tmp_path / "v.mp4"))
    assert wait(lambda: len(win.state.index) > 0 and win.state.sha256)
    assert wait(lambda: win.state.analysis is not None)
    where = []
    real = ops.stamp_image

    def spy(*a, **k):
        where.append(threading.current_thread() is threading.main_thread())
        return real(*a, **k)
    monkeypatch.setattr(ops, "stamp_image", spy)
    folder = tmp_path / "salida"
    folder.mkdir()
    win._frame_export_prefs[win.state.path] = {
        "fmt": next(iter(ops.IMAGE_FORMATS)), "annotate": True, "st_keys": ["fotograma", "tiempo"],
        "st_pos": "abajo", "st_text": "", "enhanced": False, "folder": str(folder)}
    win.goto_frame(5)
    win.export_frame_again()
    assert wait(lambda: any(e["accion"] == "Exportación de fotograma" for e in win.case.entries()))
    assert where == [False]
    e = next(e for e in win.case.entries() if e["accion"] == "Exportación de fotograma")
    stamped = [s for s in e["salidas"] if s["archivo"].endswith("_con_datos.png")]
    assert len(stamped) == 1 and stamped[0]["sha256"] and Path(stamped[0]["archivo"]).is_file()
