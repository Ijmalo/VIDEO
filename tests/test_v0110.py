"""0.11: rediseño de la interfaz en dos modos y correcciones pedidas por el usuario."""
from __future__ import annotations

import pytest
from PIL import Image

from visorpericial.annotations import geometry as G
from visorpericial.annotations import render as R
from visorpericial.annotations.model import Mark

from test_f4 import editor  # noqa: F401  (fixture del editor de marcas)


def _render(marks, w=200, h=150, base=(120, 140, 160)):
    from visorpericial.annotations.render import compose, qimage_to_pil
    img = Image.new("RGB", (w, h), base)
    mp = G.Mapping(w, h, 0, (0, 0, w, h), 1.0)
    return qimage_to_pil(compose(img, None, marks, mp, corrections=False))


def test_editor_close_button_closes(editor):
    """El botón «Cerrar» del editor no cerraba: QDialog.closeEvent llamaba a reject(), que volvía a close()."""
    from PySide6.QtCore import Qt
    ed, app, _tmp, host = editor
    ed.setAttribute(Qt.WA_DeleteOnClose, False)  # para poder comprobarlo después de cerrarse
    ed.show()
    app.processEvents()
    assert ed.isVisible()
    assert ed.close()
    app.processEvents()
    assert not ed.isVisible()
    assert host.marks_editor is None


def test_editor_escape_closes(editor):
    from PySide6.QtCore import Qt
    ed, app, _tmp, _host = editor
    ed.setAttribute(Qt.WA_DeleteOnClose, False)
    ed.show()
    app.processEvents()
    ed.reject()
    app.processEvents()
    assert not ed.isVisible()


def test_no_red_outline_on_privacy_marks(editor):
    """El editor dibujaba un recuadro rojo de trazos alrededor de toda ocultación."""
    from PySide6.QtGui import QImage, QPainter
    ed, app, _tmp, _host = editor
    ed.show()
    app.processEvents()
    ed.doc.marks.append(Mark("blur", [[0.2, 0.2], [0.6, 0.6]]))
    ed.sel_id = None
    ed._relayer(force=True)
    cv = ed.canvas
    img = QImage(cv.size(), QImage.Format_ARGB32)
    img.fill(0)
    p = QPainter(img)
    cv._paint_overlay(p)
    p.end()
    reds = sum(1 for x in range(0, img.width(), 2) for y in range(0, img.height(), 2)
               if (c := img.pixelColor(x, y)).alpha() and c.red() > 200 and c.green() < 100 and c.blue() < 100)
    assert reds == 0


def test_line_and_fill_transparent():
    base = (120, 140, 160)
    # rectángulo con línea y relleno transparentes: no cambia nada
    m = Mark("rect", [[0.2, 0.2], [0.8, 0.8]], style={"color": R.TRANSPARENT, "fill": R.TRANSPARENT})
    out = _render([m], base=base)
    assert out.getpixel((100, 75)) == base and out.getpixel((40, 30)) == base
    # solo relleno, sin línea
    m = Mark("rect", [[0.2, 0.2], [0.8, 0.8]], style={"color": R.TRANSPARENT, "fill": "#FF0000", "halo": True})
    out = _render([m], base=base)
    assert out.getpixel((100, 75))[0] > 200
    assert out.getpixel((40, 30))[0] > 200  # el borde también es relleno, sin halo negro
    # flecha con la punta rellena de otro color
    m = Mark("arrow", [[0.1, 0.5], [0.9, 0.5]], style={"color": "#00FF00", "fill": "#0000FF", "halo": False})
    out = _render([m], base=base)
    tip = out.getpixel((177, 75))
    assert tip[2] > 200 and tip[1] < 100


def test_text_fill_and_line_and_privacy_outline():
    base = (120, 140, 160)
    t = Mark("text", [[0.1, 0.1]], text="Hola", style={"color": "#FFFFFF", "bg": None, "line": "#FF0000",
                                                         "halo": False})
    out = _render([t], base=base)
    assert any(out.getpixel((x, 15))[0] > 200 and out.getpixel((x, 15))[1] < 100 for x in range(15, 60))
    # ocultación: por defecto sin línea; con «outline» se dibuja
    b = Mark("pixelate", [[0.2, 0.2], [0.8, 0.8]])
    out = _render([b], base=base)
    assert out.getpixel((40, 30)) == base
    b.style["outline"] = "#FF0000"
    out = _render([b], base=base)
    assert out.getpixel((40, 30))[0] > 200


def test_color_row_offers_transparent(editor):
    ed, app, _tmp, _host = editor
    ed.set_tool("rect")
    ed.props.refresh()
    assert ed.props.color.clear_btn.isVisibleTo(ed.props)
    ed.props.color.clear_btn.click()
    assert R.is_clear(ed.tool_style("rect")["color"])
    ed.props.fill.clear_btn.click()
    assert ed.tool_style("rect").get("fill") is None
    # una cubierta opaca nunca puede ser transparente
    ed.set_tool("mask")
    ed.props.refresh()
    assert not ed.props.fill.clear_btn.isVisibleTo(ed.props)


# ------------------------------------------------------------------ limpiar metadatos
def _ffprobe_tags(path):
    import json
    import subprocess
    from visorpericial import tools
    out = subprocess.run([tools.ffprobe(), "-v", "error", "-show_entries", "format_tags:stream_tags", "-of", "json",
                          str(path)], capture_output=True, text=True, check=True).stdout
    d = json.loads(out)
    tags = dict(d.get("format", {}).get("tags", {}))
    for st in d.get("streams", []):
        tags.update({f"s:{k}": v for k, v in (st.get("tags") or {}).items()})
    return tags


@pytest.fixture()
def dirty_files(tmp_path):
    import shutil
    import subprocess
    from visorpericial import tools
    ff = tools.ffmpeg()
    vid = tmp_path / "v.mp4"
    subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=d=1:s=160x120:r=10", "-c:v", "libx264",
                    "-metadata", "location=+40.4168-003.7038/", "-metadata", "title=Secreto",
                    "-metadata", "creation_time=2025-01-02T03:04:05Z", "-movflags", "+use_metadata_tags",
                    str(vid)], check=True)
    jpg = tmp_path / "f.jpg"
    Image.new("RGB", (64, 48), (200, 10, 10)).save(jpg, quality=90)
    exif = tools.find_exiftool()
    if not exif or not shutil.which(exif[0]) and not exif[0].endswith(".exe"):
        pytest.skip("sin ExifTool")
    subprocess.run(exif + ["-overwrite_original", "-GPSLatitude=40.4", "-GPSLatitudeRef=N", "-GPSLongitude=3.7",
                           "-GPSLongitudeRef=W", "-Make=Camara", "-Model=Modelo", "-Orientation#=6",
                           "-DateTimeOriginal=2025:01:02 03:04:05", "-XMP:Creator=Alguien", str(jpg)], check=True)
    return vid, jpg


def test_sanitize_video_and_photo(dirty_files):
    import subprocess
    from visorpericial import operations as ops, tools
    vid, jpg = dirty_files
    assert "location" in " ".join(_ffprobe_tags(vid)).lower() or "title" in _ffprobe_tags(vid)
    ops.sanitize_output(str(vid))
    tags = _ffprobe_tags(vid)
    assert not any(k.lower() in ("location", "title", "creation_time", "com.apple.quicktime.location.iso6709")
                   for k in tags), tags
    out = subprocess.run(tools.find_exiftool() + ["-a", "-G1", "-s", str(jpg)], capture_output=True,
                         text=True).stdout
    assert "GPS" in out and "Camara" in out
    ops.sanitize_output(str(jpg))
    out = subprocess.run(tools.find_exiftool() + ["-a", "-G1", "-s", str(jpg)], capture_output=True,
                         text=True).stdout
    for bad in ("GPSLatitude", "Camara", "Modelo", "DateTimeOriginal", "Alguien"):
        assert bad not in out, out
    assert "Orientation" in out  # la orientación se conserva: sin ella la foto se vería girada
    # los píxeles no cambian (ExifTool no recodifica)
    assert Image.open(jpg).getpixel((10, 10))[0] > 150


def test_sanitize_applied_before_hash(dirty_files, monkeypatch):
    from visorpericial import operations as ops
    from visorpericial.dialogs import ops_dialogs as D
    from visorpericial.hashing import sha256
    _vid, jpg = dirty_files
    monkeypatch.setattr(ops, "SANITIZE", True)
    fn = D._hashing(lambda: ops.Result([str(jpg)], ["prueba"]))
    res = fn()
    assert res.sanitized and "Metadatos eliminados" in res.notes
    assert res.hashes[str(jpg)] == sha256(str(jpg))  # la huella registrada es la de la copia ya limpia
    assert D.sanitize_details(res, {"a": 1})["metadatos"].startswith("eliminados")
    # sin la opción no se toca nada
    monkeypatch.setattr(ops, "SANITIZE", False)
    res2 = D._hashing(lambda: ops.Result([str(jpg)], ["prueba"]))()
    assert not res2.sanitized and D.sanitize_details(res2, None) is None


def test_sanitize_check_is_shared(app_qt=None):
    from PySide6.QtWidgets import QApplication
    from visorpericial import operations as ops
    from visorpericial.dialogs.ops_dialogs import SanitizeCheck, set_sanitize
    QApplication.instance() or QApplication([])
    prev = ops.SANITIZE
    try:
        a, b = SanitizeCheck(), SanitizeCheck()
        a.setChecked(True)
        assert ops.SANITIZE and b.isChecked()
        set_sanitize(False)
        assert not a.isChecked() and not b.isChecked()
    finally:
        ops.SANITIZE = prev


# ------------------------------------------------------------------ ventana: modos, paneles, pestañas
@pytest.fixture()
def win(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    try:
        from visorpericial.mainwindow import MainWindow
    except Exception as e:  # pragma: no cover - sin libmpv
        pytest.skip(str(e))
    w = MainWindow()
    w.resize(1500, 900)
    w.show()
    app.processEvents()
    yield w, app, tmp_path
    w.close()
    app.processEvents()


def _photos(tmp_path, n=3):
    out = []
    for i in range(n):
        f = tmp_path / f"foto_{i}.png"
        Image.new("RGB", (64, 48), (40 * i, 80, 120)).save(f)
        out.append(str(f))
    return out


def test_modes_show_and_hide(win):
    w, app, _tmp = win
    assert w.ui_mode == "ver"  # la primera vez se empieza en Ver
    w.set_ui_mode("ver", quiet=True)
    app.processEvents()
    assert not w.dock.isVisible()
    assert not w.case_btn.isVisibleTo(w) and not w.info_btn.isVisibleTo(w) and not w.batch_btn.isVisibleTo(w)
    assert not w.left_tabs.isTabVisible(1)  # Marcadores
    caso = [a for a in w.menuBar().actions() if a.text().replace("&", "") == "Caso"][0]
    assert not caso.isVisible()
    import visorpericial.operations as ops
    assert ops.MODE == "rapido" and w.modality == "vista"
    w.set_ui_mode("pericial", quiet=True)
    app.processEvents()
    # (los botones pueden ir al desplegable «»» de la barra en la pantalla pequeña de pruebas: se mira la acción)
    assert w.dock.isVisible() and all(a.isVisible() for a in w._pericial_tb)
    assert w.left_tabs.isTabVisible(1) and caso.isVisible()
    assert ops.MODE == "pericial" and w.modality == "analisis"
    assert w.settings.value("ui/mode") == "pericial"


def test_left_panel_hides_whole(win):
    """El botón ocultaba solo «Archivos» y dejaba «Marcadores» a la vista."""
    w, app, _tmp = win
    w.set_ui_mode("pericial", quiet=True)
    w.set_files_visible(True)
    w.show_markers()
    app.processEvents()
    assert w.files_dock.isVisible() and w.left_tabs.currentWidget() is w.markers_panel
    w.files_btn.click()
    app.processEvents()
    assert not w.files_dock.isVisible()
    assert not w.markers_panel.isVisible()
    assert w.files_dock is w.markers_dock


def test_layout_of_old_versions_is_discarded(win):
    w, _app, _tmp = win
    assert not w.restoreState(w.saveState(0), w.LAYOUT_VERSION)  # versión anterior: rechazada
    assert w.restoreState(w.saveState(w.LAYOUT_VERSION), w.LAYOUT_VERSION)


def test_status_readouts_have_fixed_width(win):
    """La barra inferior temblaba: x/y y el zoom cambiaban de ancho y movían todo lo demás."""
    w, app, _tmp = win
    a = w.video_pix.width()
    w._cursor_pos((1, 2))
    app.processEvents()
    w._cursor_pos((12345, 54321))
    app.processEvents()
    assert w.video_pix.width() == a == w.video_pix.minimumWidth() == w.video_pix.maximumWidth()
    assert w.photo_zoom.minimumWidth() == w.photo_zoom.maximumWidth()
    assert not hasattr(w, "pix_lbl") and not hasattr(w, "zoom_lbl")


def test_long_names_wrap_and_copy(win):
    from visorpericial.mainwindow import WrapLabel
    lab = WrapLabel("CleanShot_2026-12-14_at_15.45.18@2x_anotado_muy_largo.png")
    assert lab.text() == "CleanShot_2026-12-14_at_15.45.18@2x_anotado_muy_largo.png"
    assert WrapLabel.ZWSP in QLabel_text(lab)
    h = WrapLabel("a" * 64, group=8)
    assert QLabel_text(h).count(" ") == 7 and h.raw() == "a" * 64


def QLabel_text(lab):
    from PySide6.QtWidgets import QLabel
    return QLabel.text(lab)


def test_info_button_toggles(win):
    w, app, tmp = win
    w.set_ui_mode("pericial", quiet=True)
    w.open_file(_photos(tmp, 1)[0])
    app.processEvents()
    w.info_btn.click()
    app.processEvents()
    assert w._info_dlg is not None and w._info_dlg.isVisible() and w.info_btn.isChecked()
    w.info_btn.click()
    app.processEvents()
    assert not w._info_dlg.isVisible() and not w.info_btn.isChecked()
    w.show_info()
    w._info_dlg.close()  # cerrarla con su propio botón también desmarca el de la barra
    app.processEvents()
    assert not w.info_btn.isChecked()


def test_marker_button_says_n(win):
    w, _app, _tmp = win
    assert "(N)" in w.markers_panel.add_btn.text()


def test_one_player_per_tab(win):
    w, app, tmp = win
    a, b, c = _photos(tmp, 3)
    w.open_file(a)
    w.open_file(b, new_tab=True)
    app.processEvents()
    va, vb = w.docs[0]["view"], w.docs[1]["view"]
    assert va is not None and vb is not None and va is not vb
    assert w.view is vb and w.p is vb.player
    w.doc_tabs.setCurrentIndex(0)
    app.processEvents()
    assert w.view is va and w.view_stack.currentWidget() is va
    assert va.loaded_path and Path_name(va.loaded_path) == "foto_0.png"  # no se volvió a cargar: ya estaba
    calls = []
    real = va.player.loadfile
    va.player.loadfile = lambda *x, **k: (calls.append(x), real(*x, **k))
    w.doc_tabs.setCurrentIndex(1)
    w.doc_tabs.setCurrentIndex(0)
    app.processEvents()
    assert calls == []  # volver a una pestaña no recarga el archivo
    w.close_doc(1)
    app.processEvents()
    assert vb not in w._views and len(w._views) == 1


def Path_name(p):
    from pathlib import Path
    return Path(p).name


def test_player_limit_frees_least_used(win, monkeypatch):
    w, app, tmp = win
    monkeypatch.setattr(type(w), "MAX_PLAYERS", 2)
    fs = _photos(tmp, 3)
    for f in fs:
        w.open_file(f, new_tab=True)
        app.processEvents()
    assert len(w._views) == 2
    assert w.docs[0].get("view") is None  # la menos usada perdió su reproductor
    w.doc_tabs.setCurrentIndex(0)
    app.processEvents()
    assert w.docs[0].get("view") is w.view and len(w._views) == 2
