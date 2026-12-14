"""Versión 0.8.2: ajustes en la gráfica, miniaturas para arrastrar, exportar fotos y fotos enormes."""
import pytest

from visorpericial import gpu_adjust, operations as ops, tools
from visorpericial.scrubstrip import Strip, StripCache


def test_shader_empty_without_adjustments():
    assert not gpu_adjust.shader(0, 100, "", False, 0)


def test_shader_levels_and_gray():
    src = gpu_adjust.shader(10, 90, "", True, 5)
    assert "//!HOOK MAIN" in src and "//!TEXTURE" in src and "dot(" in src
    lut = gpu_adjust.lut(10, 90, "")
    assert lut[0] == 0.0 and lut[-1] == 1.0
    assert all(b >= a for a, b in zip(lut, lut[1:]))


def test_shader_negate_curve():
    f = gpu_adjust.curve_function("negate")
    assert abs(f(0.0) - 1.0) < 1e-6 and abs(f(1.0)) < 1e-6


def test_strip_rate_choice():
    assert Strip("x", 60, 30).rate == 30 and not Strip("x", 60, 30).keyframes_only
    long = Strip("x", 3600, 25)
    assert long.keyframes_only and long.rate * 3600 <= 3000 + 1


def test_strip_build_and_lookup(media_dir):
    s = Strip(str(media_dir / "cfr.mp4"), 3.0, 25)
    s.build()
    assert s.done and len(s.times) >= 70
    img = s.image_near(1.5)
    assert img is not None and img.height() <= 288
    assert s.image_near(99) is not None  # tras el final: el último fotograma


def test_strip_cache_lru():
    c = StripCache(keep=2)
    for p in "abc":
        c.put(Strip(p, 10, 25))
    assert c.get("a") is None and c.get("b") and c.get("c")


def _photo(path, size=(400, 300)):
    from PIL import Image
    Image.new("RGB", size, (200, 100, 50)).save(path)
    return str(path)


def test_export_image_view_rotate_crop(tmp_path):
    src = _photo(tmp_path / "a.png")
    out = tmp_path / "v.png"
    ops.export_image_view(src, out, ["hue=s=0"], 90, (0.25, 0.25, 0.75, 0.75))
    from PIL import Image
    with Image.open(out) as im:
        assert im.size == (150, 200)
        r, g, b = im.convert("RGB").getpixel((5, 5))
        assert abs(r - g) < 3 and abs(g - b) < 3


@pytest.mark.skipif(not tools.find_exiftool(), reason="sin exiftool")
@pytest.mark.parametrize("only_gps", [True, False])
def test_strip_metadata(tmp_path, only_gps):
    src = _photo(tmp_path / "a.jpg")
    tools.run(tools.find_exiftool() + ["-q", "-overwrite_original", "-GPSLatitude=40.4", "-GPSLatitudeRef=N",
                                       "-GPSLongitude=3.7", "-GPSLongitudeRef=W", "-Make=Prueba", src])
    out = tmp_path / "b.jpg"
    ops.strip_metadata(src, out, only_gps)
    tags = tools.exiftool_json(str(out)) or {}
    assert not any("GPS" in k for k in tags)
    assert ("Make" in str(tags)) == only_gps
    from PIL import Image, ImageChops
    with Image.open(src) as a, Image.open(out) as b:
        assert ImageChops.difference(a, b).getbbox() is None  # imagen idéntica


def test_huge_photo_reduced_view(tmp_path):
    src = _photo(tmp_path / "grande.png", (3000, 2000))
    view, full = ops.image_view(src, tmp_path / "tmp", max_side=1000, max_pixels=10**9)
    assert full == (3000, 2000)
    from PIL import Image
    with Image.open(view) as im:
        assert max(im.size) <= 1000
    same, none = ops.image_view(src, tmp_path / "tmp")
    assert same == src and none is None
    assert ops.image_view_needs_work(src, 1000, 10**9) and not ops.image_view_needs_work(src)


def test_big_images_not_rejected(tmp_path):
    ops._allow_big_images()
    from PIL import Image
    assert Image.MAX_IMAGE_PIXELS is None or Image.MAX_IMAGE_PIXELS >= 1_000_000_000


def test_live_shader_same_code_for_any_value():
    a = gpu_adjust.live_shader("", False, gpu_adjust.live_params(saturation=-100))
    b = gpu_adjust.live_shader("", False, gpu_adjust.live_params(brightness=50, contrast=20))
    code = lambda s: s.split("//!TEXTURE VISORPARAMS")[0]  # noqa: E731
    assert code(a) == code(b) and a != b  # solo cambia la textura: mpv no recompila
    assert "VISORCDF" in gpu_adjust.live_shader("", True)
    assert gpu_adjust.is_neutral(gpu_adjust.live_params())
    assert not gpu_adjust.is_neutral(gpu_adjust.live_params(saturation=-100))


def test_hw_decode_fallback(tmp_path, media_dir):
    out = tmp_path / "o.mp4"
    ops.run_ffmpeg(["-hwaccel", "nonexistent_accel", "-i", str(media_dir / "cfr.mp4"), "-t", "0.5", str(out)])
    assert out.stat().st_size > 0


def test_hw_presets_first():
    added = ops.register_hw_presets()
    if added:
        assert list(ops.ENCODE_PRESETS)[: len(added)] == added
