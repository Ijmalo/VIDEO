"""Versión 0.17.0: la huella y el análisis de fotogramas tardan menos y dan exactamente lo mismo que antes."""
import dataclasses
import hashlib
import subprocess
import threading

import pytest
from test_v0134_fallos import qtbot_app, win  # noqa: F401

from visorpericial import hashing, media, tools

FF = tools.find_tool("ffmpeg")


def ff(*args):
    subprocess.run([FF, "-hide_banner", "-v", "error", "-y", *map(str, args)], check=True)


# ------------------------------------------------------------------ huella
@pytest.mark.parametrize("size", [0, 1, hashing.CHUNK, 2 * hashing.CHUNK, 2 * hashing.CHUNK + 1, 7 * hashing.CHUNK + 12345])
def test_hashes_are_the_standard_ones(tmp_path, size):
    f = tmp_path / "a.bin"
    data = (hashlib.sha512(b"x").digest() * (size // 64 + 1))[:size]
    f.write_bytes(data)
    seen = []
    h = hashing.file_hashes(str(f), progress=seen.append)
    assert h == {"sha256": hashlib.sha256(data).hexdigest(), "md5": hashlib.md5(data).hexdigest(),
                 "sig": hashing.file_sig(str(f))}
    assert hashing.sha256_stable(str(f)) == h["sha256"] == hashing.sha256(str(f))
    assert seen == sorted(seen) and (not size or seen[-1] == 1)


def test_hash_cancel_and_errors_leave_no_threads(tmp_path, monkeypatch):
    f = tmp_path / "a.bin"
    f.write_bytes(b"z" * (6 * hashing.CHUNK))
    n = [0]

    def stop():
        n[0] += 1
        return n[0] > 3
    assert hashing.file_hashes(str(f), cancelled=stop) is None
    n[0] = 0
    with pytest.raises(RuntimeError, match="cancelada"):
        hashing.sha256_stable(str(f), cancelled=stop)

    class Bad:
        def update(self, _b):
            raise MemoryError("sin memoria")
    monkeypatch.setattr(hashing.hashlib, "sha256", Bad)
    with pytest.raises(MemoryError):
        hashing.file_hashes(str(f))
    assert not [t for t in threading.enumerate() if t.name == "huella"]


def test_hash_notices_a_file_that_changes(tmp_path):
    f = tmp_path / "a.bin"
    f.write_bytes(b"z" * (4 * hashing.CHUNK))

    def touch(v):
        if v < 0.5:
            with open(f, "ab") as g:
                g.write(b"!")
    assert hashing.file_hashes(str(f), progress=touch)["sig"] is None
    with pytest.raises(RuntimeError, match="cambió"):
        hashing.sha256_stable(str(f), progress=touch)


# ------------------------------------------------------------------ análisis de fotogramas
def both(path, must_be_fast=True):
    """El análisis de siempre y el nuevo, campo a campo."""
    info = media.probe(str(path))
    old = media._read_frames(str(path), info, None, None, [], False)
    try:
        new = media._read_frames(str(path), info, None, None, [], True)
    except media._SumsDiffer:
        assert not must_be_fast, "no se pudo usar el camino rápido"
        new = None
    final = media.analyze_frames(str(path), info)
    assert dataclasses.asdict(final) == dataclasses.asdict(old)
    if new is not None:
        assert dataclasses.asdict(new) == dataclasses.asdict(old)
    assert old.count and all(c and c != "0" * 8 for c in old.checksums)
    return old


@pytest.mark.parametrize("fmt", sorted(media.SAME_SUM_FORMATS))
def test_same_sums_in_every_listed_format(tmp_path, fmt):
    for size in ("322x182", "321x181"):  # también con lados impares
        f = tmp_path / f"{size}.nut"
        ff("-f", "lavfi", "-i", f"testsrc2=s={size}:r=10:d=0.6,tpad=stop_mode=clone:stop_duration=0.3", "-pix_fmt", fmt,
           "-c:v", "rawvideo", "-strict", "-1", f)
        a = both(f)
        assert a.count == 9 and sum(a.exact_dup) == 3


def test_other_formats_use_the_old_way(tmp_path):
    f = tmp_path / "a.nut"
    ff("-f", "lavfi", "-i", "testsrc2=s=320x180:r=10:d=0.5", "-pix_fmt", "yuva420p", "-c:v", "rawvideo", f)
    both(f, must_be_fast=False)


SRC = ("-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=3,noise=alls=6:allf=t")
KINDS = {
    "h264_b.mp4": [*SRC, "-c:v", "libx264", "-bf", "3", "-g", "30"],
    "abierto.ts": [*SRC, "-c:v", "libx264", "-bf", "2", "-g", "12", "-x264-params", "open-gop=1"],
    "hevc.mkv": [*SRC, "-c:v", "libx265", "-x265-params", "log-level=error", "-pix_fmt", "yuv420p10le"],
    "entrelazado.mpg": [*SRC, "-c:v", "mpeg2video", "-flags", "+ildct+ilme", "-bf", "2", "-q:v", "4"],
    "xvid.avi": [*SRC, "-c:v", "mpeg4", "-bf", "2", "-q:v", "4"],
    "mjpeg.avi": [*SRC, "-c:v", "mjpeg", "-pix_fmt", "yuvj422p"],
    "suelto.h264": [*SRC, "-c:v", "libx264", "-bf", "2"],
    "vfr.mkv": [*SRC, "-vf", "select='not(eq(mod(n,7),3))'", "-fps_mode", "vfr", "-c:v", "libx264"],
}


@pytest.mark.parametrize("name", KINDS)
def test_same_analysis_as_before(tmp_path, name):
    f = tmp_path / name
    ff(*KINDS[name], f)
    both(f)


def test_damaged_files(tmp_path):
    f = tmp_path / "a.ts"
    ff(*SRC, "-c:v", "libx264", "-bf", "2", "-g", "25", f)
    data = bytearray(f.read_bytes())
    for i in range(len(data) // 3, len(data) // 3 + 4000):
        data[i] ^= 0x5A
    bad = tmp_path / "danado.ts"
    bad.write_bytes(data)
    cut = tmp_path / "cortado.ts"
    cut.write_bytes(data[:len(data) * 2 // 3 + 77])
    for x in (bad, cut):
        info = media.probe(str(x))
        old = media._read_frames(str(x), info, None, None, [], False)
        new = media.analyze_frames(str(x), info)
        # el texto de los avisos lleva a veces direcciones de memoria y el orden depende de los hilos de FFmpeg
        a, b = dataclasses.asdict(old), dataclasses.asdict(new)
        assert bool(a.pop("decode_errors")) == bool(b.pop("decode_errors"))
        assert a == b


def test_size_change_halfway(tmp_path):
    parts = []
    for i, s in enumerate(("320x180", "480x270")):
        p = tmp_path / f"{i}.ts"
        ff("-f", "lavfi", "-i", f"testsrc2=s={s}:r=25:d=1", "-c:v", "libx264", p)
        parts.append(p.read_bytes())
    f = tmp_path / "cambia.ts"
    f.write_bytes(b"".join(parts))
    both(f, must_be_fast=False)


def test_cancel_and_progress(tmp_path):
    f = tmp_path / "a.mp4"
    ff("-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=8", "-c:v", "libx264", f)
    info = media.probe(str(f))
    n = [0]

    def stop():
        n[0] += 1
        return n[0] > 40
    a = media.analyze_frames(str(f), info, cancelled=stop)
    assert a.cancelled and len(a.times) == len(a.checksums) < 200
    seen = []
    a = media.analyze_frames(str(f), info, progress=seen.append)
    assert not a.cancelled and a.count == 200 and seen[-1] == 1 and seen == sorted(seen)
    assert not [t for t in threading.enumerate() if t.name == "sumas"]


def test_analysis_gives_way_to_playback(monkeypatch):
    """El análisis ocupa ahora más procesador: va con prioridad baja para no frenar el vídeo que se está viendo."""
    from visorpericial import tools
    seen = {}

    class Fake:
        def __init__(self, cmd, **kw):
            seen.update(cmd=cmd, **kw)
    monkeypatch.setattr(tools.subprocess, "Popen", Fake)
    monkeypatch.setattr(tools, "_track", lambda _p: None)
    for win in (False, True):
        monkeypatch.setattr(tools, "IS_WIN", win)
        tools.popen(["ffmpeg", "-i", "x"], low=True)
        assert seen["cmd"][-3:] == ["ffmpeg", "-i", "x"]
        assert bool(seen["creationflags"] & tools.BELOW_NORMAL) == win
        assert win or tools.shutil.which("nice") is None or seen["cmd"][1:3] == ["-n", "10"]
        tools.popen(["ffmpeg"])
        assert seen["cmd"] == ["ffmpeg"] and not seen["creationflags"] & tools.BELOW_NORMAL
    asked = []
    monkeypatch.setattr(media.tools, "popen", lambda cmd, low=False, **kw: asked.append(low) or (_ for _ in ()).throw(OSError()))
    with pytest.raises(OSError):
        media.analyze_frames("x.mp4", {"streams": [{"codec_type": "video", "index": 0, "pix_fmt": "yuv420p"}]})
    assert asked == [True]


def test_nothing_starts_in_a_closed_window(win):  # noqa: F811
    """El trabajo de fondo del arranque espera 1,5 s: si para entonces se ha cerrado la ventana, ya no empieza."""
    from visorpericial import jobs
    before = set(jobs._RUNNING)
    win.close()
    win._start_warm_up()
    assert set(jobs._RUNNING) <= before


def test_replay_waits_for_the_jump(win, monkeypatch):  # noqa: F811
    """R: mientras mpv salta atrás, la posición y la pausa que se leen son aún las de antes. No es el final."""
    import types
    with monkeypatch.context() as m:
        p = types.SimpleNamespace(pause=True)
        m.setattr(win, "p", p)
        sought = []
        m.setattr(win, "seek_abs", lambda t, *a, **k: sought.append(t))
        m.setattr(win, "_target_time", lambda: 2.4)
        win.state.path, win.state.is_image = "x.mp4", False
        win.settings.setValue("nav/replay", 1)
        win.instant_replay()
        assert sought == [1.4] and p.pause is False
        win._seek_busy, p.pause = True, True   # aún saltando: pausa y posición anteriores
        win._check_replay(2.4)
        win._check_replay(1.4)
        win._seek_busy, p.pause = False, False
        win._check_replay(2.4)                 # ha saltado, pero la posición leída es la vieja
        assert win._replay_until == 2.4 and sought == [1.4]
        win._check_replay(1.44)
        win._check_replay(2.0)
        assert win._replay_until == 2.4 and p.pause is False
        win._check_replay(2.4)
        assert win._replay_until is None and p.pause is True and sought == [1.4, 2.4]
        p.pause = True
        win.instant_replay()
        win._seek_busy = False
        win._check_replay(1.5)
        p.pause = True                         # el usuario pausa a mitad: se queda donde ha pausado
        win._check_replay(1.6)
        assert win._replay_until is None and len(sought) == 3
        win.state.path = None
