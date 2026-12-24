"""Versión 0.16.0: grabaciones .g64 de Genetec (services/genetec.py), con archivos hechos según la descripción de VLC."""
import json
import subprocess
from datetime import datetime, timezone

import genetec_falso as falso
import pytest
from test_v0134_fallos import qtbot_app, wait, win  # noqa: F401

from visorpericial import media, tools
from visorpericial.hashing import sha256
from visorpericial.services import dvr, genetec

FF, FP = tools.find_tool("ffmpeg"), tools.find_tool("ffprobe")


def _pictures(tmp_path, codec="libx264", extra=(), seconds=4, rate=15):
    """Un vídeo de cámara y sus imágenes, con tiempos algo irregulares como los de verdad."""
    ext = "h265" if "265" in codec else "h264"
    raw = tmp_path / f"v.{ext}"
    more = ["-x265-params", "keyint=15:log-level=error:repeat-headers=1"] if "265" in codec else ["-g", "15"]
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=640x360:r={rate}:d={seconds}", "-c:v", codec, "-bf", "0",
                    *more, *extra, "-bsf:v", "dump_extra=freq=keyframe", "-f", "hevc" if ext == "h265" else ext, str(raw)], check=True)
    r = subprocess.run([FP, "-v", "error", "-show_entries", "packet=pos,size,flags", "-of", "json", str(raw)], capture_output=True)
    d, out = raw.read_bytes(), []
    for i, p in enumerate(json.loads(r.stdout)["packets"]):
        at = int(p["pos"])
        out.append((falso.nals(d[at:at + int(p["size"])]), i / rate + (.004 if i % 5 == 2 else 0), "K" in p["flags"]))
    return str(raw), out


def _md5(f):
    r = subprocess.run([FF, "-v", "error", "-i", str(f), "-map", "0:v:0", "-fps_mode", "passthrough", "-f", "framemd5", "-"],
                       capture_output=True, check=True)
    return [ln.split(b",")[-1].strip() for ln in r.stdout.splitlines() if not ln.startswith(b"#")]


def _times(f, kind="v"):
    r = subprocess.run([FP, "-v", "error", "-select_streams", kind, "-show_entries", "packet=pts_time", "-of", "csv=p=0", str(f)],
                       capture_output=True)
    return [float(x.strip(b",")) for x in r.stdout.split()]


@pytest.mark.parametrize("codec,extension", [("libx264", False), ("libx265", True)])
def test_every_picture_with_its_time(tmp_path, codec, extension):
    raw, pics = _pictures(tmp_path, codec)
    g = falso.write(tmp_path / "a.g64", pics, "265" in codec, audio=[bytes([i % 256]) * 160 for i in range(150)], jitter=.03,
                    extension=extension)
    before = sha256(str(g))
    f = dvr.inspect(str(g), None)
    assert f.kind == "genetec" and f.codec == ("hevc" if "265" in codec else "h264")
    assert f.start.replace(microsecond=0) == datetime(2022, 12, 24, 0, 11, 40, tzinfo=timezone.utc)
    r = dvr.convert(str(g), tmp_path / "b.mkv", f)
    assert _md5(r.outputs[0]) == _md5(raw)
    # los tiempos son los de la cámara, no los de recepción (que llevan 30 ms de retraso en una de cada tres)
    got = _times(r.outputs[0])
    assert max(abs(a - b[1]) for a, b in zip(got, pics, strict=True)) <= .00051
    assert "tiempo que le puso la cámara" in r.notes and "24/12/2022 00:11:40.797" in r.notes and "Faltan" not in r.notes
    snd = _times(r.outputs[0], "a")
    assert len(snd) == 150 and abs(snd[0] - .5) < .002
    s = next(x for x in media.probe(r.outputs[0])["streams"] if x["codec_type"] == "audio")
    assert s["codec_name"] == "pcm_mulaw" and s["sample_rate"] == "8000"
    assert sha256(str(g)) == before


def test_lost_packets_damage_and_truncation(tmp_path):
    _raw, pics = _pictures(tmp_path)
    g = falso.write(tmp_path / "a.g64", pics)
    d = bytearray(g.read_bytes())
    # una zona machacada en medio y el final cortado
    m = len(d) // 2
    d[m:m + 3000] = b"\x55" * 3000
    h = tmp_path / "b.g64"
    h.write_bytes(d[:int(len(d) * .9)])
    f = dvr.inspect(str(h), None)
    r = dvr.convert(str(h), tmp_path / "b.mkv", f)
    n = len(_times(r.outputs[0]))
    assert len(pics) * .8 < n < len(pics) and "Faltan" in r.notes and "no se han podido interpretar" in r.notes
    # después del daño los tiempos siguen siendo los suyos
    want = [t for _u, t, _k in pics]
    assert all(min(abs(t - w) for w in want) < .001 for t in _times(r.outputs[0]))


def test_several_recordings_in_one_file(tmp_path):
    raw, pics = _pictures(tmp_path)
    one = falso.write(tmp_path / "a.g64", pics).read_bytes()
    x = tmp_path / "varias.g64x"
    x.write_bytes(b"cabecera desconocida" * 20 + one + b"\0" * 100 + one)
    f = dvr.inspect(str(x), None)
    assert f.kind == "genetec"
    r = dvr.convert(str(x), tmp_path / "v.mkv", f)
    assert len(r.outputs) == 2 and _md5(r.outputs[0]) == _md5(r.outputs[1]) == _md5(raw)


def test_what_cannot_be_read_is_explained(tmp_path):
    import os
    for name, data in (("a.g64x", b"PK\3\4" + os.urandom(200000)), ("b.g64", falso.header() + os.urandom(200000))):
        f = tmp_path / name
        f.write_bytes(data)
        got = dvr.inspect(str(f), None)
        assert got.kind == "cerrado" and "Genetec Video Player" in got.advice
    # cifrado: la estructura se entiende, pero la imagen no sale y no se guarda nada
    _raw, pics = _pictures(tmp_path)
    fake = [([bytes([u[0]]) + os.urandom(len(u) - 1) for u in units], t, k) for units, t, k in pics]
    g = falso.write(tmp_path / "c.g64", fake)
    f = dvr.inspect(str(g), None)
    with pytest.raises(RuntimeError):
        dvr.convert(str(g), tmp_path / "c.mkv", f)
    assert not (tmp_path / "c.mkv").exists()


def test_window(win, tmp_path, monkeypatch):  # noqa: F811
    from PySide6.QtWidgets import QDialog
    from visorpericial.dialogs import dvr_dialog
    _raw, pics = _pictures(tmp_path)
    g = falso.write(tmp_path / "cam.g64", pics)
    said = []

    def yes(dlg):
        said.append(dlg.label.text())
        return QDialog.Accepted
    monkeypatch.setattr(dvr_dialog.DvrDialog, "exec", yes)
    win.show()
    win.open_file(str(g), new_tab=False)
    assert wait(lambda: str(win.state.path).endswith("cam_legible.mkv") and len(win.state.index) == len(pics), 30)
    assert "Genetec Security Center" in said[0] and "24/12/2022 a las 00:11:40" in said[0]
