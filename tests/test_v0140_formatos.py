"""0.14.0: grabaciones de videovigilancia, color de los vídeos HDR y más formatos de foto y vídeo.

Los archivos de grabador se fabrican aquí con la misma estructura de bloques que los reales (comprobada con
grabaciones de verdad, que no se pueden incluir en el repositorio)."""
from __future__ import annotations

import os
import shutil
import struct
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

FF = shutil.which("ffmpeg")
needs_ff = pytest.mark.skipif(not FF, reason="sin ffmpeg")
START = datetime(2026, 3, 14, 15, 9, 26)


def _ff(*args):
    subprocess.run([FF, "-v", "error", "-y", *map(str, args)], check=True)


def _raw(tmp_path, codec="h264", secs=4, rate=10):
    """Vídeo sin contenedor (un fotograma clave por segundo) y sus fotogramas por separado: (bytes, es_clave)."""
    out = tmp_path / f"crudo.{codec}"
    enc = (["-c:v", "libx265", "-x265-params", f"keyint={rate}:min-keyint={rate}:scenecut=0:bframes=0:log-level=none"]
           if codec == "hevc" else ["-c:v", "libx264", "-g", rate, "-sc_threshold", "0", "-bf", "0"])
    _ff("-f", "lavfi", "-i", f"testsrc2=size=320x240:rate={rate}:duration={secs}", "-pix_fmt", "yuv420p", *enc,
        "-f", codec, out)
    r = subprocess.run([shutil.which("ffprobe"), "-v", "error", "-show_entries", "packet=pos,size,flags", "-of",
                        "csv=p=0", str(out)], check=True, capture_output=True, text=True)
    data, frames = out.read_bytes(), []
    for ln in r.stdout.split():
        size, pos, flags = ln.split(",")[:3]
        frames.append((data[int(pos):int(pos) + int(size)], "K" in flags))
    assert len(frames) == secs * rate
    return out, frames


def _packed(t: datetime) -> int:
    return (t.year - 2000) << 26 | t.month << 22 | t.day << 17 | t.hour << 12 | t.minute << 6 | t.second


def _xm(frames, rate=10, variant="a", audio=True, clock_rate=None, garbage_at=None, pause_at=None) -> bytes:
    key, inter, aud = (0xFC, 0xFD, 0xFA) if variant == "a" else (0xFD, 0xFC, 0xF0)
    out = b""
    for i, (data, is_key) in enumerate(frames):
        when = START + timedelta(seconds=int(i / (clock_rate or rate)) + (60 if pause_at and i >= pause_at else 0))
        if is_key:
            out += b"\0\0\1" + bytes([key, 2, rate, 320 // 8, 240 // 8]) + struct.pack("<II", _packed(when), len(data))
        else:
            out += b"\0\0\1" + bytes([inter]) + struct.pack("<I", len(data))
        out += data
        if audio:
            n = 8000 // rate
            out += b"\0\0\1" + bytes([aud, 0x0E, 0x02]) + struct.pack("<H", n) + b"\xd5" * n
        if garbage_at == i:
            out += os.urandom(100_000).replace(b"\0\0\1", b"\1\1\1")
    return out


def _frames_md5(path, *pre):
    r = subprocess.run([FF, "-v", "error", *pre, "-i", str(path), "-map", "0:v:0", "-fps_mode", "passthrough", "-f",
                        "framemd5", "-"], check=True, capture_output=True, text=True)
    return [ln.split(",")[-1].strip() for ln in r.stdout.splitlines() if not ln.startswith("#")]


def _inspect(path):
    from visorpericial import media
    from visorpericial.services import dvr
    try:
        info = media.probe(str(path))
    except Exception:  # noqa: BLE001
        info = {}
    return dvr.inspect(str(path), info)


# ---------------------------------------------------------------- grabadores
@needs_ff
@pytest.mark.parametrize("codec,variant", [("h264", "a"), ("hevc", "a"), ("h264", "b")])
def test_xm_recording_becomes_an_identical_copy(tmp_path, codec, variant):
    from visorpericial import media
    from visorpericial.services import dvr
    raw, frames = _raw(tmp_path, codec)
    src = tmp_path / "camara1.h264"
    src.write_bytes(_xm(frames, variant=variant))
    before = src.read_bytes()
    f = _inspect(src)
    assert f and f.kind == "xm" and f.codec == codec and f.start == START and f.fps == 10
    assert (f.details["ancho"], f.details["alto"]) == (320, 240)
    out = tmp_path / "copia.mkv"
    res = dvr.convert(str(src), out, f)
    assert _frames_md5(out) == _frames_md5(raw)  # la misma imagen, fotograma a fotograma
    info = media.probe(str(out))
    kinds = {s["codec_type"]: s["codec_name"] for s in info["streams"]}
    assert kinds == {"video": codec, "audio": "pcm_alaw"}
    assert abs(float(info["format"]["duration"]) - 4) < 0.2
    assert src.read_bytes() == before
    assert "14/03/2026 15:09:26" in res.notes and "10 fps" in res.notes and "salto" not in res.notes
    assert str(out) in res.command and "<vídeo extraído de camara1.h264>" in res.command


@needs_ff
def test_copy_says_its_times_are_rebuilt(tmp_path):
    from visorpericial import media
    from visorpericial.services import dvr
    _, frames = _raw(tmp_path)
    src, out = tmp_path / "c.264", tmp_path / "c.mkv"
    src.write_bytes(_xm(frames))
    dvr.convert(str(src), out, _inspect(src))
    info = media.probe(str(out))
    assert not media.is_raw_stream(info) and media.times_rebuilt(info)
    a = media.analyze_frames(str(out), info)
    assert a.raw_stream and a.count == 40
    assert "reconstruido" in a.verdict()[1]


@needs_ff
def test_xm_damage_pauses_and_wrong_rate_are_reported(tmp_path):
    from visorpericial.services import dvr
    raw, frames = _raw(tmp_path, secs=12)
    want = _frames_md5(raw)

    def run(name, **kw):
        src, out = tmp_path / f"{name}.264", tmp_path / f"{name}.mkv"
        src.write_bytes(_xm(frames, **kw))
        res = dvr.convert(str(src), out, _inspect(src))
        assert _frames_md5(out) == want
        return res.notes
    assert "bytes del archivo no se han podido interpretar" in run("roto", garbage_at=15)
    assert "1 salto" in run("pausa", pause_at=60)
    assert "5.000 fps de media" in run("lento", clock_rate=5)  # declara 10, su reloj dice 5


@needs_ff
def test_unreadable_picture_is_not_delivered(tmp_path):
    """Envoltorio conocido con el vídeo cifrado: mejor ninguna copia que una con basura."""
    from visorpericial.services import dvr
    _, frames = _raw(tmp_path)
    bad = [(d[:60] + os.urandom(len(d) - 60).replace(b"\0\0", b"\1\1") if len(d) > 60 else d, k) for d, k in frames]
    src, out = tmp_path / "c.264", tmp_path / "c.mkv"
    src.write_bytes(_xm(bad))
    f = _inspect(src)
    assert f and f.kind == "xm"
    with pytest.raises(RuntimeError, match="ilegible|cifrado"):
        dvr.convert(str(src), out, f)
    assert not out.exists() and sorted(p.name for p in tmp_path.glob("*.mkv")) == []


@needs_ff
def test_conversion_can_be_cancelled(tmp_path):
    from visorpericial.services import dvr
    _, frames = _raw(tmp_path)
    src, out = tmp_path / "c.264", tmp_path / "c.mkv"
    src.write_bytes(_xm(frames * 8))
    with pytest.raises(RuntimeError, match="[Cc]ancel"):
        dvr.convert(str(src), out, _inspect(src), cancelled=lambda: True)
    assert not list(tmp_path.glob("*.mkv"))


@needs_ff
def test_standard_video_inside_unknown_wrapper(tmp_path):
    from visorpericial.services import dvr
    raw, _ = _raw(tmp_path)
    src, out = tmp_path / "grabacion.ave", tmp_path / "g.mkv"
    src.write_bytes(b"MARCARARA" + bytes(range(1, 200)) * 30_000 + raw.read_bytes())
    f = _inspect(src)
    assert f and f.kind == "flujo" and f.codec == "h264" and f.readable
    res = dvr.convert(str(src), out, f, fps=10)
    assert _frames_md5(out) == _frames_md5(raw)
    assert "supuesto 10 fps" in res.notes


@pytest.mark.parametrize("head,brand", [(b"4HKH", "Hikvision"), (b"DHAV", "Dahua"), (b"QQQQ", "")])
def test_closed_formats_are_explained(tmp_path, head, brand):
    from visorpericial.services import dvr
    p = tmp_path / "x.dat"
    p.write_bytes(head + b"\x55\xaa\x33" * 4000)
    f = dvr.inspect(str(p), {})
    assert not f.readable and brand in f.brand and "archivo original" in f.advice
    with pytest.raises(RuntimeError):
        dvr.convert(str(p), tmp_path / "o.mkv", f)


@needs_ff
@pytest.mark.parametrize("ext,args", [
    (".mp4", []), (".mkv", []), (".avi", ["-c:v", "mpeg4"]), (".mpg", ["-c:v", "mpeg2video"]), (".ts", []),
    (".h264", []), (".m4v", [])])
def test_normal_videos_are_left_alone(tmp_path, ext, args):
    p = tmp_path / f"v{ext}"
    _ff("-f", "lavfi", "-i", "testsrc2=size=160x120:rate=25:duration=1", "-pix_fmt", "yuv420p", *args, p)
    assert _inspect(p) is None


@needs_ff
def test_audio_only_and_tiny_files_are_left_alone(tmp_path):
    p = tmp_path / "a.wav"
    _ff("-f", "lavfi", "-i", "sine=duration=1", p)
    assert _inspect(p) is None
    (tmp_path / "vacio.mp4").write_bytes(b"")
    assert _inspect(tmp_path / "vacio.mp4") is None


# ---------------------------------------------------------------- HDR
def _hdr_clip(tmp_path, trc):
    """Un rojo normal grabado en HLG o en PQ, con el blanco de referencia en 203 cd/m² (norma BT.2408)."""
    from visorpericial import operations as ops
    if not (ops.has_filter("zscale") and ops.has_encoder("libx265")):
        pytest.skip("este FFmpeg no trae zscale")
    p = tmp_path / f"{trc}.mp4"
    _ff("-f", "lavfi", "-i", "color=0xc03030:size=160x120:rate=10:duration=1", "-vf",
        "format=gbrp,setparams=colorspace=gbr:color_primaries=bt709:color_trc=bt709:range=pc,"
        f"zscale=t=linear:npl=203,format=gbrpf32le,zscale=p=bt2020:t={trc}:m=bt2020nc:r=tv:npl=203,format=yuv420p10le",
        "-c:v", "libx265", "-x265-params", "log-level=none", "-color_primaries", "bt2020", "-color_trc", trc,
        "-colorspace", "bt2020nc", p)
    return p


@needs_ff
@pytest.mark.parametrize("trc", ["arib-std-b67", "smpte2084"])
def test_hdr_frame_keeps_its_colour(tmp_path, trc):
    from PIL import Image

    from visorpericial import operations as ops
    src = _hdr_clip(tmp_path, trc)
    assert ops.is_hdr(str(src))
    res = ops.export_frame(str(src), tmp_path / "f.png", 0.5, 0.1)
    r, g, b = Image.open(res.outputs[0]).convert("RGB").getpixel((80, 60))
    assert abs(r - 0xC0) < 22 and abs(g - 0x30) < 22 and abs(b - 0x30) < 22, (r, g, b)
    assert "HDR" in res.notes


@needs_ff
def test_hdr_video_copies(tmp_path):
    from visorpericial import media, operations as ops
    src = _hdr_clip(tmp_path, "smpte2084")
    names = list(ops.ENCODE_PRESETS)
    h264 = next(k for k in names if "libx264" in ops.ENCODE_PRESETS[k]["v"] and "yuv420p" in ops.ENCODE_PRESETS[k]["v"])
    res = ops.encode(str(src), tmp_path / f"a{ops.ENCODE_PRESETS[h264]['ext']}", h264)
    vs = media.main_video_stream(media.probe(res.outputs[0]))
    assert vs.get("color_transfer") == "bt709" and "HDR" in res.notes


@needs_ff
def test_normal_video_colour_is_not_touched(tmp_path):
    from visorpericial import operations as ops
    p = tmp_path / "n.mp4"
    _ff("-f", "lavfi", "-i", "testsrc2=size=160x120:rate=10:duration=1", "-pix_fmt", "yuv420p", p)
    assert ops.hdr_filters(str(p)) == [] and ops.hdr_note(str(p)) == ""
    assert "HDR" not in (ops.export_frame(str(p), tmp_path / "n.png", 0.5, 0.1).notes or "")


# ---------------------------------------------------------------- extensiones y fotos
def test_new_extensions_are_in_every_list():
    from visorpericial import media, operations as ops
    from visorpericial.dialogs import tools_dialogs
    for e in (".mod", ".tod", ".insv", ".lrv", ".360", ".3g2", ".m2v", ".ifv"):
        assert e in media.VIDEO_EXTS and e in ops.VIDEO_EXTS and f"*{e} " in tools_dialogs.VIDEO_FILES.replace(")", " )")
        assert not media.is_image("x" + e)
    for e in (".heics", ".jxr", ".dcm", ".insp", ".fff", ".mef", ".gpr"):
        assert media.is_image("X" + e.upper())
    assert not media.VIDEO_EXTS & media.IMAGE_EXTS


def test_jpeg_xr_photo(tmp_path):
    ic = pytest.importorskip("imagecodecs")
    np = pytest.importorskip("numpy")
    from visorpericial import operations as ops
    a = np.zeros((40, 60, 3), "uint8")
    a[:, :30], a[:, 30:] = (200, 40, 40), (40, 40, 200)
    p = tmp_path / "captura.jxr"
    p.write_bytes(ic.jpegxr_encode(a, level=1.0))
    with ops.open_image(str(p)) as im:
        im = im.convert("RGB")
        assert im.size == (60, 40)
        assert all(abs(x - y) < 6 for x, y in zip(im.getpixel((5, 5)) + im.getpixel((50, 5)), (200, 40, 40, 40, 40, 200)))


def test_dicom_photo_shows_no_patient_data_in_notes(tmp_path):
    pydicom = pytest.importorskip("pydicom")
    np = pytest.importorskip("numpy")
    from pydicom.dataset import FileDataset, FileMetaDataset
    from pydicom.uid import ExplicitVRLittleEndian, SecondaryCaptureImageStorage, generate_uid

    from visorpericial import operations as ops
    meta = FileMetaDataset()
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    meta.MediaStorageSOPClassUID = SecondaryCaptureImageStorage
    meta.MediaStorageSOPInstanceUID = generate_uid()
    ds = FileDataset(None, {}, file_meta=meta, preamble=b"\0" * 128)
    ds.SOPClassUID, ds.SOPInstanceUID = meta.MediaStorageSOPClassUID, meta.MediaStorageSOPInstanceUID
    ds.PatientName = "Apellido^Nombre"
    ds.Rows, ds.Columns, ds.SamplesPerPixel, ds.PhotometricInterpretation = 32, 48, 1, "MONOCHROME2"
    ds.BitsAllocated, ds.BitsStored, ds.HighBit, ds.PixelRepresentation = 16, 12, 11, 0
    ds.PixelData = np.tile(np.linspace(0, 4095, 48).astype("<u2"), (32, 1)).tobytes()
    p = tmp_path / "radiografia.dcm"
    ds.save_as(p, enforce_file_format=True) if int(pydicom.__version__[0]) >= 3 else ds.save_as(p)
    with ops.open_image(str(p)) as im:
        assert im.size == (48, 32)
        lum = im.convert("L")
        assert lum.getpixel((0, 5)) < 20 and lum.getpixel((47, 5)) > 235
    ops.image_to_temp_png(str(p), tmp_path)
    assert "Apellido" not in ops.view_note(str(p))


def test_raw_that_libraw_cannot_read_shows_its_preview(tmp_path):
    pytest.importorskip("rawpy")
    from PIL import Image

    from visorpericial import operations as ops
    jpg = tmp_path / "p.jpg"
    Image.new("RGB", (800, 600), (20, 160, 60)).save(jpg)
    raw = tmp_path / "camara_nueva.arw"
    raw.write_bytes(b"II*\0" + b"\x11" * 5000 + jpg.read_bytes() + b"\x22" * 5000)
    with ops.open_image(str(raw)) as im:
        assert im.size == (800, 600)
    ops.image_to_temp_png(str(raw), tmp_path)
    assert "previa" in ops.view_note(str(raw))
    (tmp_path / "sin_nada.arw").write_bytes(b"II*\0" + b"\x11" * 5000)
    with pytest.raises(Exception):
        ops.open_image(str(tmp_path / "sin_nada.arw"))


# ---------------------------------------------------------------- lo que las fotos llevan dentro
def _motion(tmp_path, name="PXL_1.jpg"):
    from PIL import Image
    vid, jpg = tmp_path / "v.mp4", tmp_path / name
    _ff("-f", "lavfi", "-i", "testsrc2=size=160x120:rate=10:duration=1", "-pix_fmt", "yuv420p", vid)
    Image.new("RGB", (200, 100), (120, 80, 40)).save(jpg, "JPEG")
    jpg.write_bytes(jpg.read_bytes() + b"MotionPhoto_Data" + vid.read_bytes() + b"SEFHSEFT")
    return jpg, vid


@needs_ff
def test_motion_photo_video_is_extracted_identical(tmp_path):
    from visorpericial.services import embedded
    jpg, vid = _motion(tmp_path)
    before = jpg.read_bytes()
    c = embedded.inspect(str(jpg))
    assert c and c.video and c.images == 1 and not c.live
    res = embedded.extract(str(jpg), tmp_path / "fotos", c)
    assert [Path(o).name for o in res.outputs] == ["PXL_1_video.mp4"]
    assert Path(res.outputs[0]).read_bytes() == vid.read_bytes() and jpg.read_bytes() == before


def test_live_photo_and_plain_photo(tmp_path):
    from PIL import Image

    from visorpericial.services import embedded
    p = tmp_path / "IMG_0001.jpg"
    Image.new("RGB", (50, 50)).save(p)
    assert not embedded.inspect(str(p))
    (tmp_path / "IMG_0001.MOV").write_bytes(b"x")
    assert Path(embedded.inspect(str(p)).live).name.lower() == "img_0001.mov"


def test_several_images_in_one_file(tmp_path):
    from PIL import Image

    from visorpericial.services import embedded
    p = tmp_path / "paginas.tif"
    pages = [Image.new("RGB", (40, 30), c) for c in ((255, 0, 0), (0, 255, 0), (0, 0, 255))]
    pages[0].save(p, save_all=True, append_images=pages[1:])
    c = embedded.inspect(str(p))
    assert c.images == 3
    res = embedded.extract(str(p), tmp_path / "f", c)
    assert [Image.open(o).getpixel((1, 1)) for o in res.outputs] == [(255, 0, 0), (0, 255, 0), (0, 0, 255)]
    with pytest.raises(RuntimeError, match="cancel"):
        embedded.extract(str(p), tmp_path / "g", c, cancelled=lambda: True)
    assert not list((tmp_path / "g").iterdir())


# ---------------------------------------------------------------- en la ventana
def test_dialog_text_is_not_cut():
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from visorpericial.dialogs.dvr_dialog import DvrDialog
    from visorpericial.services.dvr import Found, _closed
    QApplication.instance() or QApplication([])
    for f in (Found("xm", "Xiongmai (XMeye)", "h264", start=START), Found("flujo", "", "hevc"), _closed(b"4HKH")):
        d = DvrDialog("/x/grabacion.264", f)
        d.show()
        assert d.label.height() >= d.label.heightForWidth(d.label.width())
        d.close()


@pytest.fixture()
def win(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import locale

    from PySide6.QtWidgets import QApplication, QMessageBox
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    said = []
    for k in ("information", "warning", "critical"):
        monkeypatch.setattr(QMessageBox, k, staticmethod(lambda *a, **kw: said.append(a[2]) or QMessageBox.Ok))
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **kw: QMessageBox.Yes))
    QApplication.instance() or QApplication([])
    locale.setlocale(locale.LC_NUMERIC, "C")
    try:
        from visorpericial.mainwindow import MainWindow
        w = MainWindow(None)
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no se puede crear la ventana aquí: {e}")
    w.said = said
    w.resize(1300, 800)
    w.show()
    yield w
    w.close()


def wait(cond, secs=20.0):
    from PySide6.QtWidgets import QApplication
    end = time.monotonic() + secs
    while time.monotonic() < end:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return bool(cond())


def _answer(monkeypatch, yes: bool):
    from PySide6.QtWidgets import QDialog

    from visorpericial.dialogs.dvr_dialog import DvrDialog
    shown = []
    monkeypatch.setattr(DvrDialog, "exec", lambda self: (shown.append(self.label.text()),
                                                         QDialog.Accepted if yes else QDialog.Rejected)[1])
    return shown


@needs_ff
def test_window_offers_and_opens_the_readable_copy(win, tmp_path, monkeypatch):
    _, frames = _raw(tmp_path)
    src = tmp_path / "camara.h264"
    src.write_bytes(_xm(frames))
    shown = _answer(monkeypatch, True)
    win.open_file(str(src))
    assert wait(lambda: str(win.state.path).endswith("camara_legible.mkv")), win.said
    assert len(shown) == 1 and "14/03/2026 a las 15:09:26" in shown[0]
    assert wait(lambda: win.state.info and win.state.info.get("streams"))
    log = "".join(p.read_text(encoding="utf-8", errors="replace") for p in Path(win.case.root).rglob("*")
                  if p.is_file() and p.suffix in (".jsonl", ".log", ".csv", ".json", ".txt"))
    assert "Copia legible de grabación de videovigilancia" in log and "Xiongmai" in log


@needs_ff
def test_window_asks_once_and_menu_asks_again(win, tmp_path, monkeypatch):
    _, frames = _raw(tmp_path, secs=2)
    src, other = tmp_path / "camara.h264", tmp_path / "n.mp4"
    src.write_bytes(_xm(frames))
    _ff("-f", "lavfi", "-i", "testsrc2=size=160x120:rate=10:duration=1", "-pix_fmt", "yuv420p", other)
    shown = _answer(monkeypatch, False)
    win.open_file(str(src))
    assert wait(lambda: len(shown) == 1)
    assert win.state.path == str(src) and "no se puede ver" in win.verdict_lbl.text()
    win.open_file(str(other))
    assert wait(lambda: (win.state.info or {}).get("streams"))
    assert "no se puede ver" not in win.verdict_lbl.text()
    win.ask_dvr()  # vídeo normal: no hace falta copia
    assert wait(lambda: any("no hace falta" in s for s in win.said))
    win.open_file(str(src))
    assert wait(lambda: "no se puede ver" in win.verdict_lbl.text())
    assert len(shown) == 1
    win.ask_dvr()
    assert wait(lambda: len(shown) == 2)


@needs_ff
def test_window_extracts_the_video_of_a_motion_photo(win, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    jpg, vid = _motion(tmp_path)
    texts = []

    def press(self):
        texts.append(self.text())
        self._pressed = next(b for b in self.buttons() if b.text() == "Extraer")
        return 0
    monkeypatch.setattr(QMessageBox, "exec", press)
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda self: self._pressed)
    win.open_file(str(jpg))
    assert wait(lambda: "con vídeo" in win.file_meta.text()), win.file_meta.text()
    win.photo_contents()
    assert wait(lambda: str(win.state.path).endswith("PXL_1_video.mp4")), win.said
    assert Path(win.state.path).read_bytes() == vid.read_bytes() and "Foto en movimiento" in texts[0]


def test_window_says_when_a_photo_has_nothing_inside(win, tmp_path):
    from PIL import Image
    p = tmp_path / "normal.jpg"
    Image.new("RGB", (80, 60)).save(p)
    win.open_file(str(p))
    assert wait(lambda: win.state.is_image)
    win.photo_contents()
    assert wait(lambda: any("no lleva dentro" in s for s in win.said))
