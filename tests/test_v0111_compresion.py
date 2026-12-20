"""0.11.1: más opciones de compresión y reducción (fotos y vídeo) y letra en píxeles (Windows)."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from PIL import Image

from conftest import ff


@pytest.fixture()
def heic(tmp_path):
    import numpy as np
    import pillow_heif
    pillow_heif.register_heif_opener()
    a = (np.random.default_rng(1).random((900, 1200, 3)) * 255).astype("uint8")
    p = tmp_path / "foto.heic"
    Image.fromarray(a).save(p, quality=90)
    return p


@pytest.mark.parametrize("ext", [".jpg", ".png", ".tiff", ".webp", ".avif", ".heic", ".bmp"])
def test_photo_any_quality_and_resize(tmp_path, heic, ext):
    from visorpericial import operations as ops
    if ext == ".avif" and not ops.avif_available():
        pytest.skip("Pillow de este equipo sin AVIF (Windows ARM64); ver test_v0133_windows")
    o = ops.PhotoOptions(quality=20, resize="percent", percent=25)  # antes la calidad no bajaba de 70
    r = ops.convert_photo(str(heic), tmp_path / ("o" + ext), options=o)
    import pillow_heif
    pillow_heif.register_heif_opener()
    assert Image.open(r.outputs[0]).size == (300, 225)
    assert "Reducida" in r.notes
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".vp_")]


@pytest.mark.parametrize("mode,kw,size", [("long", {"long_side": 600}, (600, 450)),
                                          ("box", {"box": (400, 400)}, (400, 300)),
                                          ("mp", {"megapixels": 0.27}, (600, 450)),
                                          ("long", {"long_side": 5000}, (1200, 900))])  # nunca se amplía
def test_photo_resize_modes(tmp_path, heic, mode, kw, size):
    from visorpericial import operations as ops
    r = ops.convert_photo(str(heic), tmp_path / "o.jpg", options=ops.PhotoOptions(resize=mode, **kw))
    assert Image.open(r.outputs[0]).size == size


def test_photo_lower_quality_is_smaller_and_target_kb(tmp_path, heic):
    from visorpericial import operations as ops
    hi = ops.convert_photo(str(heic), tmp_path / "hi.jpg", options=ops.PhotoOptions(quality=95))
    lo = ops.convert_photo(str(heic), tmp_path / "lo.jpg", options=ops.PhotoOptions(quality=15))
    assert Path(lo.outputs[0]).stat().st_size < Path(hi.outputs[0]).stat().st_size / 2
    t = ops.convert_photo(str(heic), tmp_path / "t.jpg", options=ops.PhotoOptions(quality=95, target_kb=120))
    assert Path(t.outputs[0]).stat().st_size <= 120 * 1024 and "objetivo" in t.notes


def test_photo_png_colors_and_level(tmp_path, heic):
    from visorpericial import operations as ops
    r = ops.convert_photo(str(heic), tmp_path / "c.png", options=ops.PhotoOptions(png_colors=16, png_level=9))
    im = Image.open(r.outputs[0])
    assert len(im.convert("RGB").getcolors(1 << 16) or []) <= 16


def test_photo_dialog_quality_from_1(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from visorpericial.custody import CaseFolder
    from visorpericial.dialogs.ops_dialogs import PhotoDialog
    d = PhotoDialog(CaseFolder(tmp_path / "caso"), [])
    assert d.quality.minimum() == 1 and d.quality.maximum() == 100
    d.preset.setCurrentText("Mínimo peso")
    o = d.options()
    assert o.quality == 45 and o.resize == "long" and o.long_side == 1024
    d.quality.setValue(30)
    assert d.preset.currentText() == "Personalizado"
    from visorpericial import operations as ops
    for name in ("AVIF", "HEIC", "BMP"):
        # AVIF solo si este equipo puede guardarlo (0.13.3)
        assert (d.fmt.findText(name) >= 0) == (name != "AVIF" or ops.avif_available())


def test_video_quality_size_and_target():
    from visorpericial import operations as ops
    v = ops.ENCODE_PRESETS["H.264 alta calidad (MP4, compatible con todo)"]["v"]
    lo = ops._video_codec_args(v, "Muy baja (archivo mínimo)")
    assert lo[lo.index("-crf") + 1] == "34"
    assert ops._video_codec_args(v, "Del perfil") == v
    t = ops._video_codec_args(v, "Alta", 800)
    assert "-crf" not in t and t[t.index("-b:v") + 1] == "800k"
    ffv1 = ops.ENCODE_PRESETS["FFV1 sin pérdida, archivo (MKV)"]["v"]
    assert ops._video_codec_args(ffv1, "Muy baja (archivo mínimo)") == ffv1  # sin pérdida: no cambia
    assert ops._audio_args(["-c:a", "aac", "-b:a", "192k"], 64) == ["-c:a", "aac", "-b:a", "64k"]
    assert "320 px de ancho" in ops.SCALES and "25 %" in ops.SCALES


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="sin FFmpeg")
def test_video_target_mb_respected(tmp_path):
    from visorpericial import operations as ops
    src = tmp_path / "v.mp4"
    ff("-f", "lavfi", "-i", "testsrc2=d=4:r=25:s=640x360", "-f", "lavfi", "-i", "sine=d=4", "-c:v", "libx264",
       "-crf", "10", "-c:a", "aac", "-shortest", str(src))
    out = tmp_path / "o.mp4"
    ops.encode(str(src), out, "H.264 alta calidad (MP4, compatible con todo)", scale="50 %", duration=4.0,
               target_mb=0.3, audio_kbps=64)
    assert out.stat().st_size < 0.3 * 1024 * 1024 * 1.35
    import json
    import subprocess
    info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(out)],
                                     capture_output=True, text=True).stdout)
    assert next(s for s in info["streams"] if s["codec_type"] == "video")["width"] == 320


def test_fonts_in_pixels_not_points():
    """En Windows un punto son 1,33 px: la interfaz salía un tercio más grande que en el Mac."""
    from visorpericial.ui import theme
    css = theme.stylesheet()
    assert "pt;" not in css and f"font-size: {theme.FONT_M}px" in css
    assert theme.mono_font().pixelSize() == theme.FONT_M
