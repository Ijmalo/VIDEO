"""Auditoría de la versión 0.15.2: exactitud de fotogramas en todos los formatos, copias sin recodificar y fotos.

Los vídeos de prueba llevan su número de fotograma dibujado (dos franjas grises), así se comprueba QUÉ fotograma sale
y no solo cuántos."""
import subprocess
from pathlib import Path

import numpy as np
import pytest

from visorpericial import media
from visorpericial import operations as ops
from visorpericial import tools

FF = tools.find_tool("ffmpeg")
N = 100
VID = (f"color=black:s=320x180:r=25:d={N / 25},format=yuv420p,geq="
       "lum='if(lt(X,160),24+mod(N,16)*13,24+floor(N/16)*13)':cb=128:cr=128")
AUD = f"aevalsrc='if(between(t,3,3.2),sin(2*PI*1000*t),0)':d={N / 25}:s=48000"
X264 = ["-c:v", "libx264", "-g", "25", "-bf", "2", "-sc_threshold", "0", "-qp", "10", "-c:a", "aac"]
MPEG2 = ["-c:v", "mpeg2video", "-g", "12", "-bf", "2", "-q:v", "1", "-c:a", "mp2"]
X265 = ["-c:v", "libx265", "-x265-params", "keyint=25:min-keyint=25:log-level=error", "-crf", "8", "-c:a", "aac"]
SOURCES = {
    "a.mp4": X264, "a.mkv": X264, "a.ts": X264, "a.mts": [*X264, "-f", "mpegts", "-mpegts_m2ts_mode", "1"],
    "a.mpg": MPEG2, "a.vob": [*MPEG2, "-f", "vob"], "b.avi": [*X264[:-1], "libmp3lame"], "a.flv": X264,
    "abierto.mp4": X265, "abierto.ts": X265}


@pytest.fixture(scope="module")
def src(tmp_path_factory):
    d = tmp_path_factory.mktemp("v0152")
    procs = [subprocess.Popen([FF, "-v", "error", "-y", "-f", "lavfi", "-i", VID, "-f", "lavfi", "-i", AUD, *c,
                               str(d / n)]) for n, c in SOURCES.items()]
    assert [p.wait() for p in procs] == [0] * len(procs)
    return d


def frames(path) -> list[int]:
    """Número dibujado en cada fotograma del vídeo (o de la imagen)."""
    raw = subprocess.run([FF, "-v", "error", "-i", str(path), "-map", "0:v:0", "-vf", "scale=16:9,format=gray",
                          "-fps_mode", "passthrough", "-f", "rawvideo", "-"], capture_output=True).stdout
    a = np.frombuffer(raw, "uint8").reshape(-1, 9, 16).astype(float) * 219 / 255 - 8
    return [int(round(x[2:7, 10:14].mean() / 13)) * 16 + int(round(x[2:7, 2:6].mean() / 13)) for x in a]


def beep(path) -> float:
    """Segundo en que empieza el pitido."""
    raw = subprocess.run([FF, "-v", "error", "-i", str(path), "-map", "0:a:0", "-af", "aresample=async=1:first_pts=0",
                          "-ac", "1", "-ar", "48000", "-f", "f32le", "-"], capture_output=True).stdout
    a = np.abs(np.frombuffer(raw, "float32"))
    assert a.size and a.max() > 0.3, "no suena"
    return float(np.argmax(a > 0.3)) / 48000


def index(path):
    return media.packet_index(str(path), media.probe(str(path)))


# ------------------------------------------------------------------ el fotograma que se pide es el que sale
@pytest.mark.parametrize("name", list(SOURCES))
def test_exported_frame_is_the_one_asked(src, tmp_path, name):
    """En TS, MTS, MPG y VOB salía el del siguiente fotograma clave; en AVI con fotogramas B, dos antes."""
    f, idx = src / name, index(src / name)
    assert len(idx) == N
    for i in (0, 1, 24, 49, 60, N - 1):
        out = tmp_path / f"{i}.png"
        ops.export_frame(str(f), out, idx.times[i], idx.seek_gap(i), ordinal=i)
        assert frames(out) == [i], f"{name}: se pidió el {i}"
    r = ops.export_sequence(str(f), tmp_path, "s", ".png", idx.times[45], idx.times[54], 45, idx.seek_gap(45), count=10)
    assert [frames(p)[0] for p in r.outputs] == list(range(45, 55))


@pytest.mark.parametrize("name", list(SOURCES))
def test_quick_index_matches_full_analysis(src, name):
    """El índice rápido y el análisis completo cuentan los mismos fotogramas, en los mismos tiempos."""
    info = media.probe(str(src / name))
    quick, full = media.packet_index(str(src / name), info), media.analyze_frames(str(src / name), info)
    assert quick.times == pytest.approx(full.times, abs=1e-4)
    assert quick.keyframes == full.keyframes


def test_key_before_without_index(tmp_path):
    """Sin índice leído, se busca el fotograma clave en los paquetes de alrededor (0 = desde el principio)."""
    f = str(tmp_path / "largo.ts")
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=160x90:r=10:d=30", "-c:v", "libx264", "-g",
                    "40", "-sc_threshold", "0", f], check=True)
    info, idx = media.probe(f), index(f)
    media._KEYS.clear()
    assert media.key_before(f, info, idx.times[250]) == pytest.approx(idx.times[240], abs=1e-4)
    assert media.key_before(f, info, idx.times[30]) == 0.0


# ------------------------------------------------------------------ tramos
@pytest.mark.parametrize("audio", ["preset", "copy"])
@pytest.mark.parametrize("name", ["a.mp4", "a.ts", "a.mpg", "a.mkv", "b.avi"])
def test_encoded_range_is_exact_and_in_sync(src, tmp_path, name, audio):
    idx, out = index(src / name), tmp_path / "o.mkv"
    preset = next(k for k in ops.ENCODE_PRESETS if k.startswith("H.264 alta"))
    ops.encode(str(src / name), out, preset, idx.times[60], idx.times[90] + idx.duration_of(90), audio=audio)
    assert frames(out) == list(range(60, 91))
    st = {s["codec_type"]: s for s in media.probe(str(out))["streams"]}
    assert float(st["video"]["start_time"]) < 0.1, "no debe empezar con segundos de solo sonido"
    assert 1.1 < float(media.probe(str(out))["format"]["duration"]) < 1.45
    assert beep(out) == pytest.approx(3 - 60 / 25, abs=0.05)


def test_gif_and_contact_sheet_from_ts(src, tmp_path):
    from visorpericial.services import contact_sheet
    f, idx = str(src / "a.ts"), index(src / "a.ts")
    ops.make_gif(f, tmp_path / "g.gif", idx.times[60], idx.times[80], fps=25, width=320)
    assert frames(tmp_path / "g.gif")[0] == 60
    contact_sheet._thumb(contact_sheet.Sample(f, idx.times[60], "60"), 320).save(tmp_path / "m.png")
    assert frames(tmp_path / "m.png") == [60]


@pytest.mark.parametrize("name", ["a.mp4", "a.mkv", "a.ts", "a.flv"])
def test_lossless_cut_starts_at_the_keyframe(src, tmp_path, name):
    """En MKV empezaba un grupo de fotogramas antes."""
    idx, out = index(src / name), tmp_path / ("c" + Path(name).suffix)
    r = ops.cut_lossless(str(src / name), out, idx.times[50], idx.times[80] + idx.duration_of(80), expected_frames=31)
    assert frames(out)[:31] == list(range(50, 81))
    assert "Atención" not in r.notes


def smart(f, out, a, b):
    info, idx = media.probe(str(f)), index(f)
    vs = media.main_video_stream(info)
    k, k2 = next(i for i in range(a, len(idx)) if idx.is_key(i)), idx.prev_key(b)
    return ops.smart_cut(str(f), out, idx.times[a], k - a, idx.times[k], idx.times[b] + idx.duration_of(b),
                         vs["codec_name"], vs["pix_fmt"], t_tail=idx.times[k2], n_tail=b - k2 + 1,
                         video_index=vs["index"], n_copy=k2 - k)


@pytest.mark.parametrize("name", ["a.mp4", "a.mkv", "a.ts", "abierto.mp4", "abierto.ts"])
def test_smart_cut_has_exactly_the_frames_asked(src, tmp_path, name):
    """Incluye grupos abiertos (H.265): antes faltaban fotogramas o se repetían junto a los claves."""
    out = tmp_path / "s.mkv"
    smart(src / name, out, 10, 80)
    assert frames(out) == list(range(10, 81))
    assert beep(out) == pytest.approx(3 - 10 / 25, abs=0.2)


def test_smart_cut_without_anything_to_copy(src, tmp_path):
    out = tmp_path / "s.mkv"
    r = smart(src / "abierto.mp4", out, 60, 80)
    assert frames(out) == list(range(60, 81))
    assert "ningún trozo" in r.notes


def test_smart_cut_refuses_instead_of_giving_wrong_frames(src, tmp_path, monkeypatch):
    """Si la comprobación no cuadra no se guarda nada y se dice qué hacer."""
    monkeypatch.setattr(media, "packet_index", lambda *a: media.FrameIndex(times=[0.0]))
    with pytest.raises(RuntimeError, match="Recodificar"):
        f = str(src / "a.mp4")
        ops.smart_cut(f, tmp_path / "s.mp4", 0.4, 15, 1.0, 3.0, "h264", "yuv420p", n_copy=50)
    assert not list(tmp_path.iterdir())


# ------------------------------------------------------------------ copias sin recodificar
@pytest.mark.parametrize("name,ext", [("b.avi", ".mkv"), ("a.mpg", ".mkv"), ("a.mpg", ".mp4"), ("a.mkv", ".avi"),
                                      ("a.mp4", ".ts")])
def test_remux_keeps_every_frame_and_its_time(src, tmp_path, name, ext):
    out = tmp_path / ("r" + ext)
    ops.remux(str(src / name), out)
    assert frames(out) == list(range(N))
    if ext != ".avi":
        assert index(out).deltas() == pytest.approx([0.04] * (N - 1), abs=0.002)


def test_remux_with_subtitles_and_unsupported_tracks(src, tmp_path):
    srt = tmp_path / "s.srt"
    srt.write_text("1\n00:00:01,000 --> 00:00:02,000\nHola\n", encoding="utf-8")
    con = tmp_path / "con.mp4"
    subprocess.run([FF, "-v", "error", "-y", "-i", str(src / "a.mp4"), "-i", str(srt), "-map", "0", "-map", "1", "-c",
                    "copy", "-c:s", "mov_text", str(con)], check=True)
    mkv = ops.remux(str(con), tmp_path / "x.mkv")
    assert [s["codec_type"] for s in media.probe(mkv.outputs[0])["streams"]] == ["video", "audio", "subtitle"]
    avi = ops.remux(str(con), tmp_path / "x.avi")
    assert len(avi.dropped) == 1 and "no admite" in avi.notes
    from visorpericial.dialogs.ops_dialogs import sanitize_details
    assert sanitize_details(avi, {"a": 1})["pistas_no_copiadas"] == avi.dropped


def test_timecode_track_does_not_block_copies(src, tmp_path):
    """La pista de código de tiempo (GoPro, cámaras profesionales) impedía toda copia sin recodificar."""
    tc = tmp_path / "tc.mov"
    subprocess.run([FF, "-v", "error", "-y", "-i", str(src / "a.mp4"), "-c", "copy", "-timecode", "10:00:00:00",
                    str(tc)], check=True)
    assert any(s["codec_type"] == "data" for s in media.probe(str(tc))["streams"])
    for ext in (".mp4", ".mkv"):
        assert frames(ops.remux(str(tc), tmp_path / ("y" + ext)).outputs[0]) == list(range(N))


def test_unreadable_copies_are_not_delivered(src, tmp_path):
    mj = tmp_path / "m.avi"
    subprocess.run([FF, "-v", "error", "-y", "-i", str(src / "a.mp4"), "-t", "1", "-c:v", "mjpeg", "-an", str(mj)],
                   check=True)
    with pytest.raises(RuntimeError, match="no admite"):
        ops.remux(str(mj), tmp_path / "m.ts")
    ops.remux(str(src / "abierto.mp4"), tmp_path / "h.mkv")
    with pytest.raises(RuntimeError, match="no admite"):  # H.265 de MKV a AVI: se escribía y no se veía nada
        ops.remux(str(tmp_path / "h.mkv"), tmp_path / "h.avi")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["h.mkv", "m.avi"]


def test_errors_are_explained():
    msg = ops.explain_error(["[mp4] Could not find tag for codec prores in stream #0", "x"], Path("a.mp4"))
    assert msg.startswith("El formato MP4 no admite «prores»") and "Could not find tag" in msg
    assert ops.short_error(msg).startswith("El formato MP4")
    assert ops.short_error("FFmpeg devolvió un error:\nuno\ndos") == "dos"


def test_truncated_mp4_is_explained(src, tmp_path):
    """Un MP4 cortado a medias se presentaba como «formato no reconocido»."""
    from visorpericial.services import dvr
    f = tmp_path / "cortado.mp4"
    f.write_bytes((src / "a.mp4").read_bytes()[:20000])
    found = dvr._closed(f.read_bytes()[:64])
    assert not found.readable and found.details["incompleto"] and "tarjeta" in found.advice
    assert "incompleto" not in dvr._closed(b"cualquier otra cosa").details


# ------------------------------------------------------------------ audio
def test_replacing_audio_keeps_the_whole_video(src, tmp_path):
    """Un audio más corto recortaba el vídeo."""
    wav = tmp_path / "c.wav"
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=500:d=1", str(wav)], check=True)
    r = ops.replace_audio(str(src / "a.mp4"), str(wav), tmp_path / "o.mp4", "replace")
    assert frames(tmp_path / "o.mp4") == list(range(N)) and "termina antes" in r.notes


def test_normalizing_silence_is_explained(src, tmp_path):
    f = tmp_path / "mudo.mp4"
    subprocess.run([FF, "-v", "error", "-y", "-i", str(src / "a.mp4"), "-c:v", "copy", "-af", "volume=0", str(f)],
                   check=True)
    with pytest.raises(RuntimeError, match="silencio"):
        ops.normalize_audio(str(f), tmp_path / "n.mp4")


# ------------------------------------------------------------------ fotos
def photo(path, orientation=None, mode="RGB", size=(60, 40)):
    """Roja arriba a la izquierda y azul el resto, con la orientación indicada."""
    from PIL import Image
    im = Image.new("RGB", size, "blue")
    im.paste("red", (0, 0, size[0] // 2, size[1] // 2))
    ex = Image.Exif()
    if orientation:
        ex[0x0112] = orientation
    im.convert(mode).save(path, exif=ex)
    return str(path)


def corner(path):
    """(tamaño, esquina roja) tal como se ve la foto."""
    from PIL import ImageOps
    im = ImageOps.exif_transpose(ops.open_image(str(path))).convert("RGB")
    w, h = im.size
    pts = {"ai": (3, 3), "ad": (w - 4, 3), "bi": (3, h - 4), "bd": (w - 4, h - 4)}
    return im.size, [k for k, p in pts.items() if im.getpixel(p)[0] > 150]


@pytest.mark.parametrize("ext", [".jpg", ".png", ".tiff", ".webp", ".bmp"])
@pytest.mark.parametrize("clean", [False, True])
def test_vertical_photo_stays_upright(tmp_path, ext, clean):
    """Al limpiar los metadatos o pasar a BMP, las fotos en vertical salían tumbadas."""
    f = photo(tmp_path / "v.jpg", 6)
    want = corner(f)
    assert want == ((40, 60), ["ad"])
    out = tmp_path / ("o" + ext)
    with ops.custody(clean):
        r = ops.convert_photo(f, out, 95, not clean)
    assert corner(out) == want
    assert r.sanitized is clean


def test_photo_modes_keep_their_tones(tmp_path):
    from PIL import Image
    g16 = tmp_path / "g.tif"
    Image.fromarray(np.full((20, 20), 30000, "uint16")).save(g16)
    ops.convert_photo(str(g16), tmp_path / "g.jpg")
    assert abs(Image.open(tmp_path / "g.jpg").convert("L").getpixel((5, 5)) - 30000 / 257) < 3  # salía blanca
    alfa = tmp_path / "a.png"
    Image.new("RGBA", (20, 20), (0, 0, 0, 0)).save(alfa)
    ops.convert_photo(str(alfa), tmp_path / "a.jpg")
    assert Image.open(tmp_path / "a.jpg").getpixel((5, 5)) == pytest.approx((255, 255, 255), abs=3)


def test_images_to_video_with_mixed_photos(tmp_path):
    files = [photo(tmp_path / "1.jpg"), photo(tmp_path / "2.jpg", 6), photo(tmp_path / "3.png", size=(90, 60))]
    preset = next(k for k in ops.ENCODE_PRESETS if k.startswith("H.264 alta"))
    r = ops.images_to_video(files, tmp_path / "o.mp4", 5, preset)
    vs = media.main_video_stream(media.probe(str(tmp_path / "o.mp4")))
    assert (vs["width"], vs["height"]) == (60, 40) and int(vs["nb_frames"]) == 3
    assert "2 imagen(es) de otro tamaño" in r.notes


# ------------------------------------------------------------------ el visor
def test_viewer_time_base(tmp_path, monkeypatch):
    """En MKV con sonido que empieza antes que la imagen, mpv y FFmpeg cuentan desde puntos distintos: sin
    corregirlo se veía el fotograma siguiente al indicado."""
    pytest.importorskip("PySide6")
    try:
        from visorpericial.mainwindow import MainWindow
    except OSError:
        pytest.skip("sin libmpv")

    class S:
        pass
    w = S()
    w._bases, w.view, w.state, w.p = {}, S(), S(), S()
    w.view.loaded_path = w.p.path = "a.mkv"
    w.state.is_image = False
    w.state.info = {"format": {"start_time": "-0.021"}, "streams": [{"codec_type": "video", "index": 0}]}
    w.p.demuxer_start_time, w.p.time_pos = 0.0, 0.04
    w._time_base = lambda: MainWindow._time_base(w)
    assert w._time_base() == pytest.approx(-0.021)
    assert MainWindow._time(w) == pytest.approx(0.061)
    w._bases.clear()
    w.p.path = "otro.mkv"  # todavía no ha cargado el archivo nuevo: no se guarda nada
    assert w._time_base() == 0.0 and not w._bases
