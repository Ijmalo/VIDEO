"""Versión 0.16.0: reparar vídeos MP4 y MOV sin índice (services/repair.py) y medir fotogramas AAC (services/aac.py)."""
import struct
import subprocess
from pathlib import Path

import pytest
from test_v0134_fallos import qtbot_app, wait, win  # noqa: F401

from visorpericial import media
from visorpericial import tools
from visorpericial.services import aac, dvr, repair

FF = tools.find_tool("ffmpeg")
IN = ["-f", "lavfi", "-i", "testsrc2=d=4:s=320x180:r=25", "-f", "lavfi", "-i", "anoisesrc=d=4:a=0.2:r=48000"]
YUV = ["-pix_fmt", "yuv420p"]
SOURCES = {
    "b.mp4": ["-c:v", "libx264", "-g", "25", "-bf", "2", *YUV, "-c:a", "aac"],
    "sinb.mp4": ["-c:v", "libx264", "-g", "25", "-bf", "0", *YUV, "-c:a", "aac", "-ac", "1", "-ar", "16000"],
    "hevc.mp4": ["-c:v", "libx265", "-x265-params", "keyint=25:log-level=error", "-tag:v", "hvc1", *YUV, "-c:a", "aac"],
    "pcm.mov": ["-c:v", "libx264", "-g", "25", *YUV, "-c:a", "pcm_s16le"],
    "propio.mp4": ["-c:v", "libx264", "-x264-params", "repeat-headers=1:keyint=25", *YUV, "-c:a", "aac"],
    "entrelazado.mp4": ["-c:v", "libx264", "-x264-params", "tff=1:keyint=25", "-flags", "+ilme+ildct", *YUV, "-c:a", "aac"],
}


@pytest.fixture(scope="module")
def src(tmp_path_factory):
    d = tmp_path_factory.mktemp("sanos")
    procs = [subprocess.Popen([FF, "-v", "error", "-y", *IN, *c, str(d / n)]) for n, c in SOURCES.items()]
    assert [p.wait() for p in procs] == [0] * len(procs)
    return d


def without_index(f: Path, out: Path, part: float = 1.0) -> Path:
    """Como lo deja una cámara que se apaga: datos (o parte de ellos) y sin «moov»."""
    d = f.read_bytes()
    data = b""
    for kind, p, _a, e in repair.boxes(d, 0, len(d)):
        if kind != b"moov":
            data += d[p:p + int((e - p) * (part if kind == b"mdat" else 1))]
    out.write_bytes(data)
    return out


def md5(path, sel: str) -> list[str]:
    r = subprocess.run([FF, "-v", "error", "-i", str(path), "-map", sel, "-fps_mode", "passthrough", "-f", "framemd5",
                        "-"], capture_output=True, text=True).stdout
    return [",".join(x.split(",")[i].strip() for i in (2, 5)) for x in r.splitlines() if x and x[0] != "#"]


@pytest.mark.parametrize("name", list(SOURCES))
def test_repair_gives_back_every_frame_and_its_time(src, tmp_path, name):
    broken = without_index(src / name, tmp_path / name)
    before = broken.read_bytes()
    found = dvr.inspect(str(broken), None)
    assert found.kind == "mp4" and found.readable
    out = tmp_path / f"ok{broken.suffix}"
    res, plan = repair.repair(str(broken), out, found.details["dano"], str(src / name))
    assert md5(out, "0:v:0") == md5(src / name, "0:v:0"), "imagen o tiempos distintos"
    # el último bloque de sonido puede llevar al final el relleno del codificador: cuánto sobra solo lo decía el índice
    # perdido, y FFmpeg 9.1 lo recorta en el original
    got, want = ([x.split(",")[1] for x in md5(f, "0:a:0")] for f in (out, src / name))
    assert len(got) == len(want) > 100 and got[:-1] == want[:-1]
    assert broken.read_bytes() == before
    assert media.times_rebuilt(media.probe(str(out))) and "25.000 fps" in res.notes
    assert not any("indice.bin" in c for c in res.command)  # en el registro no quedan rutas de temporales


def test_repair_of_a_half_recorded_file(src, tmp_path):
    broken = without_index(src / "b.mp4", tmp_path / "m.mp4", 0.6)
    out = tmp_path / "ok.mp4"
    repair.repair(str(broken), out, repair.diagnose(str(broken)), str(src / "b.mp4"))
    a, b = md5(src / "b.mp4", "0:v:0"), md5(out, "0:v:0")
    assert len(b) > 40 and a[:len(b) - 3] == b[:len(b) - 3]


def test_repair_without_reference_when_the_video_describes_itself(src, tmp_path):
    broken = without_index(src / "propio.mp4", tmp_path / "m.mp4")
    d = repair.diagnose(str(broken))
    assert d.own_params and d.codec == "H.264" and d.fps == pytest.approx(25)
    out = tmp_path / "ok.mp4"
    res, plan = repair.repair(str(broken), out, d, None, 25)
    assert md5(out, "0:v:0") == md5(src / "propio.mp4", "0:v:0")
    assert not plan.audio and "no lleva sonido" in res.notes and "no fiables" in res.notes


def test_misplaced_index_keeps_the_original_times(src, tmp_path):
    """«mdat» sin cerrar (tamaño 0) pero con el índice escrito detrás: los tiempos son los de la cámara."""
    d = bytearray((src / "b.mp4").read_bytes())
    i = d.find(b"mdat")
    d[i - 4:i] = bytes(4)
    broken = tmp_path / "m.mp4"
    broken.write_bytes(d)
    dmg = repair.diagnose(str(broken))
    assert dmg.kind == "indice"
    out = tmp_path / "ok.mp4"
    _res, plan = repair.repair(str(broken), out, dmg)
    assert plan.exact_times and md5(out, "0:v:0") == md5(src / "b.mp4", "0:v:0")
    assert not media.times_rebuilt(media.probe(str(out)))


def test_wrong_reference_is_refused(src, tmp_path):
    broken = without_index(src / "hevc.mp4", tmp_path / "m.mp4")
    out = tmp_path / "ok.mp4"
    with pytest.raises(repair.NotRepairable):
        repair.repair(str(broken), out, repair.diagnose(str(broken)), str(src / "b.mp4"))
    assert not out.exists()


def test_healthy_or_foreign_files_are_left_alone(src, tmp_path):
    assert repair.diagnose(str(src / "b.mp4")) is None
    x = tmp_path / "x.mp4"
    x.write_bytes(b"esto no es un video " * 50)
    assert repair.diagnose(str(x)) is None
    assert not repair.is_reference(str(x)) and repair.is_reference(str(src / "b.mp4"))


def test_reference_is_suggested_from_the_same_folder(src, tmp_path):
    broken = without_index(src / "b.mp4", tmp_path / "GOPR0002.mp4")
    assert repair.suggest_reference(str(broken)) is None
    good = tmp_path / "GOPR0001.mp4"
    good.write_bytes((src / "b.mp4").read_bytes())
    assert repair.suggest_reference(str(broken)) == str(good)


def test_missing_frames_are_counted():
    assert repair._missing([(1, 0), (1, 4), (1, 2), (1, 6), (2, 0), (2, 2)]) == 0
    assert repair._missing([(1, 0), (1, 2), (1, 4), (1, 10), (1, 12)]) == 2


@pytest.mark.parametrize("rate,ch", [(48000, 2), (44100, 1), (32000, 2), (16000, 1), (8000, 1), (96000, 2)])
def test_aac_frame_sizes(tmp_path, rate, ch):
    """La longitud medida coincide con la que declara cada fotograma ADTS."""
    f = tmp_path / "a.aac"
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i",
                    "aevalsrc='if(lt(mod(t,0.31),0.004),0.9*random(0),0.05*sin(3000*t))':d=5", "-ar", str(rate), "-ac",
                    str(ch), "-c:a", "aac", str(f)], check=True)
    d, p, n = f.read_bytes(), 0, 0
    sizer = aac.Sizer(d[2] >> 2 & 15)
    while p + 7 < len(d):
        size, head = (d[p + 3] & 3) << 11 | d[p + 4] << 3 | d[p + 5] >> 5, 7 if d[p + 1] & 1 else 9
        assert sizer.size(d, p + head, len(d)) == size - head
        p, n = p + size, n + 1
    assert n > 30


def test_aac_rejects_other_data():
    s = aac.Sizer(3)
    assert not s.size(b"\xff" * 400, 0, 400) and not s.size(struct.pack(">100I", *range(100)), 0, 400)


def test_dialog_asks_for_a_reference(src, tmp_path):
    from PySide6.QtWidgets import QApplication
    from visorpericial.dialogs.dvr_dialog import DvrDialog
    _app = QApplication.instance() or QApplication([])
    broken = without_index(src / "b.mp4", tmp_path / "roto.mp4")
    d = DvrDialog(str(broken), dvr.inspect(str(broken), None))
    assert "incompleto" in d.label.text() and not d.ok_btn.isEnabled() and d.fps is None
    d._set_reference(str(src / "b.mp4"))
    assert d.ok_btn.isEnabled() and d.reference
    d.deleteLater()


def test_window_repairs_and_opens_the_copy(win, src, tmp_path, monkeypatch):  # noqa: F811
    """Al abrir el archivo se ofrece la reparación; la copia se abre y queda en el registro con su referencia."""
    from PySide6.QtWidgets import QDialog
    from visorpericial.dialogs.dvr_dialog import DvrDialog
    folder = tmp_path / "tarjeta"
    folder.mkdir()
    (folder / "video1.mp4").write_bytes((src / "b.mp4").read_bytes())
    broken = without_index(src / "b.mp4", folder / "video2.mp4")
    monkeypatch.setattr(DvrDialog, "exec", lambda self: QDialog.Accepted)
    win.open_file(str(broken), new_tab=False)
    assert wait(lambda: win.state.path and Path(win.state.path).name == "video2_reparado.mp4" and len(win.state.index) == 100,
                30)
    e = next(x for x in win.case.entries() if x["accion"].startswith("Reparación"))
    assert e["detalles"]["video_de_referencia"]["archivo"].endswith("video1.mp4")
    assert e["detalles"]["tiempos"] == "reconstruidos" and e["detalles"]["fotogramas_recuperados"] == 100
