import hashlib
import subprocess

from visorpericial import media, operations as ops
from visorpericial.hashing import file_hashes


def test_index_and_analysis_cfr(media_dir):
    p = str(media_dir / "cfr.mp4")
    info = media.probe(p)
    idx = media.packet_index(p, info)
    assert len(idx) == 75
    assert idx.keyframes[:3] == [0, 10, 20]
    a = media.analyze_frames(p, info)
    st = a.stats()
    assert st["frames"] == 75 and st["cfr"] is True
    assert abs(st["fps_from_median"] - 25) < 0.01
    assert st["gaps"] == 0
    assert a.to_index().times == idx.times
    assert a.verdict()[0] == "ok"


def test_frozen_frames_detected(media_dir):
    p = str(media_dir / "frozen.mp4")
    a = media.analyze_frames(p, media.probe(p))
    st = a.stats()
    assert st["frames"] == 75
    assert st["exact_duplicates"] >= 20  # sin pérdida: los repetidos son idénticos bit a bit
    assert st["near_duplicates"] >= 24
    assert a.verdict()[0] == "alerta"


def test_vfr_detected(media_dir):
    p = str(media_dir / "vfr.mkv")
    a = media.analyze_frames(p, media.probe(p))
    st = a.stats()
    assert st["cfr"] is False
    assert st["min_fps"] < 20 and st["max_fps"] > 25
    assert a.verdict()[0] in ("aviso", "alerta")


def _frame_md5(src, n):
    """md5 del fotograma n decodificado y convertido a RGB (referencia)."""
    out = subprocess.run(["ffmpeg", "-v", "error", "-i", src, "-map", "0:v:0", "-fps_mode", "passthrough",
                          "-pix_fmt", "rgb24", "-f", "framemd5", "-"], capture_output=True, text=True, check=True).stdout
    rows = [l.split(",") for l in out.splitlines() if l and not l.startswith("#")]
    return rows[n][-1].strip()


def _img_md5(path):
    out = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-pix_fmt", "rgb24", "-f", "framemd5", "-"],
                         capture_output=True, text=True, check=True).stdout
    return [l.split(",") for l in out.splitlines() if l and not l.startswith("#")][0][-1].strip()


def test_export_frame_is_exact(media_dir, tmp_path):
    for name in ("cfr.mp4", "vfr.mkv"):
        p = str(media_dir / name)
        info = media.probe(p)
        idx = media.packet_index(p, info)
        for n in (0, 7, 33, 50, len(idx) - 1):
            out = tmp_path / f"{name}_{n}.png"
            ops.export_frame(p, out, idx.times[n], idx.duration_of(n))
            assert _img_md5(out) == _frame_md5(p, n), (name, n)


def test_cut_lossless_and_remux(media_dir, tmp_path):
    p = str(media_dir / "cfr.mp4")
    info = media.probe(p)
    idx = media.packet_index(p, info)
    start_f, end_f = 20, 44  # 20 es clave
    out = tmp_path / "tramo.mp4"
    r = ops.cut_lossless(p, out, idx.times[start_f], idx.times[end_f] + idx.duration_of(end_f),
                         expected_frames=end_f - start_f + 1)
    ci = media.probe(str(out))
    cidx = media.packet_index(str(out), ci)
    # con fotogramas B puede incluir algún fotograma de referencia extra al final (se avisa)
    assert len(cidx) >= end_f - start_f + 1
    if len(cidx) > end_f - start_f + 1:
        assert "adicional" in r.notes
    # los fotogramas son los mismos (copia sin recodificar)
    assert _frame_md5(str(out), 0) == _frame_md5(p, start_f)
    assert _frame_md5(str(out), end_f - start_f) == _frame_md5(p, end_f)
    mkv = tmp_path / "remux.mkv"
    ops.remux(p, mkv)
    assert media.probe(str(mkv))["streams"][0]["codec_name"] == "h264"
    assert _frame_md5(str(mkv), 40) == _frame_md5(p, 40)


def test_sequence_and_encode(media_dir, tmp_path):
    p = str(media_dir / "cfr.mp4")
    idx = media.packet_index(p, media.probe(p))
    r = ops.export_sequence(p, tmp_path, "s", ".png", idx.times[5], idx.times[9], 5, idx.duration_of(5))
    assert [f.rsplit("_f", 1)[1] for f in r.outputs] == [f"{i:06d}.png" for i in range(5, 10)]
    assert _img_md5(r.outputs[2]) == _frame_md5(p, 7)
    out = tmp_path / "enc.mkv"
    ops.encode(p, out, "FFV1 sin pérdida, archivo (MKV)", eq=ops.eq_filter(10, 0, 0, 0))
    assert media.probe(str(out))["streams"][0]["codec_name"] == "ffv1"


def test_hashes(media_dir):
    p = media_dir / "cfr.mp4"
    h = file_hashes(str(p))
    assert h["sha256"] == hashlib.sha256(p.read_bytes()).hexdigest()


def test_photo_conversion_keeps_exif(tmp_path):
    from PIL import Image
    import pillow_heif
    pillow_heif.register_heif_opener()
    img = Image.new("RGB", (64, 48), (200, 30, 30))
    exif = Image.Exif()
    exif[0x010F] = "CamaraPrueba"  # Make
    exif[0x0132] = "2024:05:01 10:20:30"  # DateTime
    src = tmp_path / "foto.heic"
    img.save(src, format="HEIF", exif=exif.tobytes())
    out = tmp_path / "foto.jpg"
    ops.convert_photo(str(src), out, 95, True)
    got = Image.open(out).getexif()
    assert got.get(0x010F) == "CamaraPrueba"
    assert got.get(0x0132) == "2024:05:01 10:20:30"
    meta = ops.pillow_exif(str(src))
    assert meta.get("Make") == "CamaraPrueba"
