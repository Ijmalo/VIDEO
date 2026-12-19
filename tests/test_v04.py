import os

import pytest

from visorpericial import media, operations as ops, tools
from visorpericial.operations import CURVES, levels_filter

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _make_dng(path):
    np = pytest.importorskip("numpy")
    tifffile = pytest.importorskip("tifffile")
    h, w = 64, 96
    yy, xx = np.mgrid[0:h, 0:w]
    img = (xx * 600 + yy * 200).astype(np.uint16)
    tags = [(50706, "B", 4, (1, 4, 0, 0)), (50708, "s", 0, "Visor Test Cam"), (33421, "H", 2, (2, 2)),
            (33422, "B", 4, (0, 1, 1, 2)),
            (50721, "2i", 9, (1, 1, 0, 1, 0, 1, 0, 1, 1, 1, 0, 1, 0, 1, 0, 1, 1, 1)),
            (50717, "I", 1, 65535), (271, "s", 0, "VisorTest"), (272, "s", 0, "Cam1")]
    tifffile.imwrite(str(path), img, photometric=32803, extratags=tags, subfiletype=0)


def test_view_filters_are_valid_ffmpeg(media_dir, tmp_path):
    assert levels_filter(0, 100) is None
    lv = levels_filter(10, 90)
    assert "rimin=0.100" in lv and "rimax=0.900" in lv
    for spec in [lv] + [c for _, c in CURVES if c]:
        out = tmp_path / "f.png"
        tools.run([tools.find_tool("ffmpeg"), "-v", "error", "-y", "-i", str(media_dir / "cfr.mp4"),
                   "-frames:v", "1", "-vf", spec, str(out)])
        assert out.stat().st_size > 0


def test_raw_photo(tmp_path):
    pytest.importorskip("rawpy")
    src = tmp_path / "foto.dng"
    _make_dng(src)
    assert media.is_image(str(src)) and src.suffix in media.PILLOW_ONLY_EXTS
    img = ops.open_image(str(src))
    assert img.size == (96, 64)
    png = ops.image_to_temp_png(str(src), tmp_path / "tmp")
    assert png.exists()
    out = tmp_path / "foto.jpg"
    r = ops.convert_photo(str(src), out)
    assert out.exists() and "LibRaw" in r.command[0]
    if tools.find_exiftool():
        meta = tools.exiftool_json(str(out))
        assert meta and any("VisorTest" in str(v) for v in meta.values())


def test_annotate_dialog(media_dir, tmp_path, monkeypatch):
    """El editor «Añadir marcas» (sustituye al anotador de la 0.4): marcas, deshacer, exportar y registro."""
    import time

    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication, QWidget
    _app = QApplication.instance() or QApplication([])
    assert _app is not None
    from visorpericial.annotations.commands import snapshot
    from visorpericial.annotations.model import Mark
    from visorpericial.custody import CaseFolder
    from visorpericial.dialogs.annotate_dialog import MarksEditor
    from visorpericial.services.capture import Selection, capture
    monkeypatch.setenv("HOME", str(tmp_path))

    class Host(QWidget):
        def __init__(self):
            super().__init__()
            self.settings = QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat)
            self.case = CaseFolder(tmp_path / "caso")
            self.marks_editor = None
            self.resize(1200, 800)

    host = Host()
    png = tmp_path / "f.png"
    ops.export_frame(str(media_dir / "cfr.mp4"), png, 0.0, 0.04)
    sel = Selection("photo", str(png), None, None, str(host.case.root), view_path=str(png))
    cap = capture(sel, tmp_path / "work")
    ed = MarksEditor(host, sel, cap, tmp_path / "work")
    for kind, pts in (("rect", [[0.1, 0.1], [0.4, 0.3]]), ("arrow", [[0.5, 0.5], [0.8, 0.7]]),
                      ("ruler", [[0.0, 0.5], [0.0, 0.5 + 40 / cap.height]])):
        ed.add_mark(Mark(kind, pts), snapshot(ed), kind)
    assert len(ed.doc.marks) == 3
    assert "40.0 px" in ed.info_for(ed.doc.marks[2])
    ed.undo.undo()
    assert len(ed.doc.marks) == 2
    ed.undo.redo()
    assert len(ed.doc.marks) == 3
    out = tmp_path / "salida.png"
    ed.export_copy({"profile": "rapida", "content": "todo", "area": "completa", "fmt": "PNG", "quality": 95,
                    "stamp": False, "stamp_pos": "abajo", "protected": False}, out)
    t0 = time.time()
    while not ed._last_export and time.time() - t0 < 30:
        _app.processEvents()
        time.sleep(0.01)
    assert ed._last_export == str(out)
    from PIL import Image
    a, b = Image.open(png).convert("RGB"), Image.open(out).convert("RGB")
    assert a.size == b.size and a.tobytes() != b.tobytes()
    assert (tmp_path / "salida.png.txt").is_file()
    e = host.case.entries()[-1]
    assert e["accion"] == "Imagen con marcas" and e["detalles"]["marcas"] == {"rect": 1, "arrow": 1, "ruler": 1}
    assert not ed.has_changes()
    ed.close()
    assert not (tmp_path / "work").exists()  # temporales propios retirados
