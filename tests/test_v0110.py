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
