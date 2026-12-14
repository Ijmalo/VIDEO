"""Versión 0.8: visor de fotos de muchos formatos, ubicación GPS, fechas y lotes."""
import json
import subprocess

import pytest

from visorpericial import geo, media, operations as ops, tools


def _img(path, size=(320, 200)):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", size, (30, 90, 160))
    ImageDraw.Draw(im).rectangle([10, 10, 100, 60], fill=(250, 200, 0))
    im.save(path)
    return path


@pytest.mark.parametrize("ext", [".png", ".jpg", ".tga", ".qoi", ".bmp", ".ppm", ".pcx", ".webp", ".tiff", ".ico"])
def test_image_view_path_pillow_formats(tmp_path, ext):
    src = _img(str(tmp_path / f"foto{ext}"), (256, 160) if ext == ".ico" else (320, 200))
    assert media.is_image(src)
    view = ops.image_view_path(src, tmp_path / "tmp")
    from PIL import Image
    with Image.open(view) as im:
        assert im.size[0] > 0


def test_exr_via_ffmpeg(tmp_path):
    out = tmp_path / "f.exr"
    r = subprocess.run([tools.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc=s=160x120", "-frames:v", "1",
                        "-pix_fmt", "gbrpf32le", str(out)], capture_output=True)
    if r.returncode:
        pytest.skip("FFmpeg sin codificador EXR")
    view = ops.image_view_path(str(out), tmp_path / "tmp")
    from PIL import Image
    with Image.open(view) as im:
        assert im.size == (160, 120)


def test_exif_orientation_is_applied(tmp_path):
    from PIL import Image
    src = tmp_path / "rot.jpg"
    im = Image.new("RGB", (300, 100), (200, 0, 0))
    ex = im.getexif()
    ex[0x0112] = 6  # girar 90°
    im.save(src, exif=ex)
    assert ops.exif_orientation(str(src)) == 6
    view = ops.image_view_path(str(src), tmp_path / "tmp")
    assert view != str(src)
    with Image.open(view) as v:
        assert v.size == (100, 300)


def test_probe_says_image(tmp_path):
    _img(str(tmp_path / "sinext.png"))
    (tmp_path / "sinext.png").rename(tmp_path / "foto_sin_extension")
    info = media.probe(str(tmp_path / "foto_sin_extension"))
    assert media.probe_says_image(info)


def test_gps_photo_and_formats(tmp_path):
    if not tools.find_exiftool():
        pytest.skip("sin exiftool")
    src = _img(str(tmp_path / "gps.jpg"))
    subprocess.run(tools.find_exiftool() + ["-q", "-overwrite_original", "-GPSLatitude=40.416775", "-GPSLatitudeRef=N",
                                            "-GPSLongitude=3.70379", "-GPSLongitudeRef=W", "-GPSAltitude=657",
                                            "-GPSImgDirection=123.4", src], check=True)
    g = geo.locate(src, None, True)
    assert abs(g["lat"] - 40.416775) < 1e-6 and abs(g["lon"] + 3.70379) < 1e-6
    assert g["alt"] == pytest.approx(657)
    assert geo.dms(g["lat"], True) == "40° 25′ 00.39″ N"
    assert geo.dms(g["lon"], False).endswith("O")
    assert "openstreetmap.org" in geo.osm_url(g)
    fields = [r[1] for r in geo.rows(g)]
    assert "Dirección de la cámara" in fields and "Altitud" in fields


def test_gps_pillow_fallback(tmp_path, monkeypatch):
    if not tools.find_exiftool():
        pytest.skip("sin exiftool")
    src = _img(str(tmp_path / "gps2.jpg"))
    subprocess.run(tools.find_exiftool() + ["-q", "-overwrite_original", "-GPSLatitude=10.5", "-GPSLatitudeRef=S",
                                            "-GPSLongitude=20.25", "-GPSLongitudeRef=E", src], check=True)
    monkeypatch.setattr(geo, "exiftool_gps", lambda p: None)
    g = geo.locate(src, None, True)
    assert g["lat"] == pytest.approx(-10.5) and g["lon"] == pytest.approx(20.25)


def test_gps_video_iso6709(tmp_path):
    out = tmp_path / "v.mp4"
    subprocess.run([tools.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc=d=1:s=160x120", "-c:v", "mpeg4",
                    "-metadata", "location=+40.4168-003.7038+657.000/", "-movflags", "+use_metadata_tags", str(out)],
                   check=True)
    info = media.probe(str(out))
    g = geo.from_tags(None, info)
    assert g and g["lat"] == pytest.approx(40.4168) and g["lon"] == pytest.approx(-3.7038)
    assert geo.parse_iso6709("+40.4168-003.7038/")[:2] == (40.4168, -3.7038)


def test_no_gps(tmp_path):
    src = _img(str(tmp_path / "nogps.png"))
    assert geo.locate(src, None, True) is None
    assert geo.rows(None)[0][2] == "No consta en el archivo"


def test_fmt_date():
    from visorpericial.dialogs.info_dialog import fmt_date
    assert fmt_date("2024:05:03 17:21:09+02:00") == "03/05/2024 17:21:09 (UTC+02:00)"
    assert fmt_date("2024-05-03T15:21:09.000000Z") == "03/05/2024 15:21:09 (UTC)"


def test_batch_remux_ops(tmp_path):
    srcs = []
    for i in range(2):
        f = tmp_path / f"c{i}.mp4"
        subprocess.run([tools.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc=d=1:s=160x120", "-c:v", "mpeg4",
                        str(f)], check=True)
        srcs.append(f)
    for f in srcs:
        out = tmp_path / (f.stem + ".mkv")
        ops.remux(str(f), out)
        info = media.probe(str(out))
        assert "matroska" in info["format"]["format_name"]
    json.dumps([str(s) for s in srcs])


def test_smart_cut_exact_with_bframes(tmp_path):
    src = tmp_path / "b.mp4"
    subprocess.run([tools.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc2=d=8:s=320x240:r=30", "-c:v", "libx264",
                    "-g", "60", "-bf", "3", "-pix_fmt", "yuv420p", str(src)], check=True)
    info = media.probe(str(src))
    idx = media.packet_index(str(src), info)
    a, b = 75, 149
    k = idx.next_key(a)
    k2 = idx.prev_key(b)
    t_end = idx.times[b] + idx.duration_of(b)
    out = tmp_path / "cut.mp4"
    ops.smart_cut(str(src), out, idx.times[a], k - a, idx.times[k], t_end, "h264", "yuv420p",
                  t_tail=idx.times[k2], n_tail=b - k2 + 1)
    r = subprocess.run([tools.ffprobe(), "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                        "stream=nb_read_frames", "-of", "json", str(out)], capture_output=True, check=True)
    assert int(json.loads(r.stdout)["streams"][0]["nb_read_frames"]) == b - a + 1


def test_case_folder_unwritable_does_not_break(tmp_path):
    from visorpericial.custody import CaseFolder
    blocker = tmp_path / "no_es_carpeta"
    blocker.write_text("x")  # un archivo donde debería ir la carpeta: no se puede escribir dentro
    seen = []
    c = CaseFolder(blocker / "caso")
    c.on_error = seen.append
    c.log("Prueba", detalles={"x": 1})  # no debe lanzar
    assert c.error and len(c.pending) == 2
    ok = CaseFolder(tmp_path / "otro")
    ok.adopt(c.pending)
    acciones = [e["accion"] for e in ok.entries()]
    assert "Prueba" in acciones and ok.writable
