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


def test_annotate_dialog(media_dir, tmp_path):
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
    _app = QApplication.instance() or QApplication([])
    assert _app is not None
    from visorpericial.dialogs.annotate_dialog import AnnotateDialog
    png = tmp_path / "f.png"
    ops.export_frame(str(media_dir / "cfr.mp4"), png, 0.0, 0.04)
    dlg = AnnotateDialog(str(png))
    for tool, a, b in (("rect", (10, 10), (60, 50)), ("arrow", (80, 80), (150, 120)),
                       ("measure", (0, 100), (30, 140))):
        it = dlg.new_shape(tool, QPointF(*a))
        dlg.update_shape(it, QPointF(*a), QPointF(*b))
        dlg.finish_shape(it)
    assert dlg.annotation_count() == 3
    assert dlg.measurements() == ["50.0 px"]
    out = dlg.save(tmp_path / "anotado.png")
    a, b = QImage(str(png)), QImage(str(out))
    assert a.size() == b.size()
    assert a.convertToFormat(QImage.Format_RGB32) != b
    dlg.undo()
    assert dlg.annotation_count() == 2
