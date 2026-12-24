"""Versión 0.16.3: copias sin recodificar de AVI con fotogramas B. AVI no guarda en qué momento se ve cada fotograma: al
cortar se perdía el último pedido (entraba otro posterior en su lugar, y el recuento cuadraba) y en MP4 o MKV la copia
llevaba los fotogramas con el tiempo de otro."""
import subprocess

import pytest

from test_v0152_auditoria import AUD, FF, MPEG2, N, VID, X264, beep, frames, index
from visorpericial import media, tools
from visorpericial import operations as ops

MP3 = ["-c:a", "libmp3lame"]
SOURCES = {
    "normal.avi": [*X264[:-1], "libmp3lame"],
    "abierto.avi": ["-c:v", "libx264", "-g", "25", "-bf", "4", "-qp", "10", "-x264-params",
                    "b-pyramid=normal:open-gop=1", *MP3],
    "largo.avi": ["-c:v", "libx264", "-g", "250", "-bf", "3", "-qp", "10", *MP3],
    "asp.avi": ["-c:v", "mpeg4", "-bf", "2", "-g", "25", "-q:v", "1", *MP3],
    "mpeg2.avi": MPEG2}


@pytest.fixture(scope="module")
def src(tmp_path_factory):
    d = tmp_path_factory.mktemp("v0163")
    procs = [subprocess.Popen([FF, "-v", "error", "-y", "-f", "lavfi", "-i", VID, "-f", "lavfi", "-i", AUD, *c,
                               str(d / n)]) for n, c in SOURCES.items()]
    assert [p.wait() for p in procs] == [0] * len(procs)
    return d


def shown(path) -> list[float]:
    """Momento en que se ve cada fotograma, en el orden en que salen al decodificar."""
    r = subprocess.run([tools.ffprobe(), "-v", "error", "-select_streams", "v:0", "-show_entries", "frame=pts_time",
                        "-of", "csv=p=0", str(path)], capture_output=True, text=True).stdout
    return [float(x.strip(",")) for x in r.split() if x.strip(",") not in ("", "N/A")]


def in_order(path, count: int = N) -> bool:
    """Los `count` primeros se ven seguidos y los que vengan de más, después (entre estos puede faltar alguno)."""
    t = shown(path)
    return len(t) > 1 and all(0.03 < b - a < (0.05 if i < count - 1 else 1) for i, (a, b) in enumerate(zip(t, t[1:])))


@pytest.mark.parametrize("name", list(SOURCES))
def test_avi_cut_keeps_every_frame(src, tmp_path, name):
    f, idx = src / name, index(src / name)
    a = idx.keyframes[1]
    for n, b in enumerate(range(a + 20, a + 26)):
        out = tmp_path / f"{b}{('.mkv', '.mp4', '.ts')[n % 3]}"
        r = ops.cut_lossless(str(f), out, idx.times[a], idx.times[b] + idx.duration_of(b), expected_frames=b - a + 1)
        got = frames(out)
        assert got[:b - a + 1] == list(range(a, b + 1)), f"{name}, hasta el {b}"
        assert len(got) <= b - a + 3 and "Atención" not in r.notes and in_order(out, b - a + 1)
    out = tmp_path / "s.avi"
    ops.cut_lossless(str(f), out, idx.times[a], idx.times[a + 20] + idx.duration_of(a + 20), expected_frames=21)
    assert frames(out)[:21] == list(range(a, a + 21))


@pytest.mark.parametrize("name", list(SOURCES))
def test_avi_copy_shows_frames_in_order_and_in_sync(src, tmp_path, name):
    for ext in (".mp4", ".mkv"):
        out = tmp_path / f"c{ext}"
        r = ops.remux(str(src / name), out)
        assert frames(out) == list(range(N)) and in_order(out) and not r.notes
        assert abs(beep(out) - shown(out)[0] - 3.0) < 0.07
    ops.apply_av_offset(str(src / name), tmp_path / "d.mkv", 0.0)
    assert in_order(tmp_path / "d.mkv")


def test_long_cut_with_open_groups(tmp_path):
    """Con grupos abiertos casi todos los fotogramas de un corte necesitan corrección: son muchos."""
    f = tmp_path / "x.avi"
    subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", "mandelbrot=s=64x48:r=25,trim=duration=30",
                    *SOURCES["abierto.avi"][:-2], str(f)], check=True)
    idx, out = index(f), tmp_path / "x.mp4"
    r = ops.cut_lossless(str(f), out, idx.times[idx.keyframes[1]], idx.times[-1] + 0.04)
    assert not r.notes and in_order(out, len(idx) - idx.keyframes[1] - 5) and len(shown(out)) > 700


def test_avi_cut_from_the_start_and_to_the_end(src, tmp_path):
    f, idx = src / "normal.avi", index(src / "normal.avi")
    for a, b in ((0, 33), (75, N - 1), (0, N - 1)):
        out = tmp_path / f"{a}.mp4"
        ops.cut_lossless(str(f), out, idx.times[a], idx.times[b] + idx.duration_of(b), expected_frames=b - a + 1)
        assert frames(out)[:b - a + 1] == list(range(a, b + 1)) and in_order(out, b - a + 1)


@pytest.mark.parametrize("name", ["normal.avi", "largo.avi"])
def test_avi_smart_cut_is_exact(src, tmp_path, name):
    f, idx = src / name, index(src / name)
    k, k2 = idx.keyframes[1], idx.keyframes[2]
    a, b, out = k - 7, k2 + 5, tmp_path / "s.mkv"
    ops.smart_cut(str(f), out, idx.times[a], k - a, idx.times[k], idx.times[b] + idx.duration_of(b), "h264", "yuv420p",
                  t_tail=idx.times[k2], n_tail=b - k2 + 1, n_copy=k2 - k)
    assert frames(out) == list(range(a, b + 1)) and in_order(out)


def test_unknown_order_is_said(src, tmp_path, monkeypatch):
    """Si no se puede saber el orden, la copia se hace, pero se avisa."""
    monkeypatch.setattr(ops, "_show_order", lambda *a, **k: ("", None))
    r = ops.remux(str(src / "normal.avi"), tmp_path / "x.mkv")
    assert "otro orden" in r.notes
    idx = index(src / "normal.avi")
    r = ops.cut_lossless(str(src / "normal.avi"), tmp_path / "y.mkv", idx.times[25], idx.times[45] + 0.04,
                         expected_frames=21)
    assert "otro orden" in r.notes and set(range(25, 46)) <= set(frames(tmp_path / "y.mkv"))


def test_other_formats_are_not_read_twice(src, tmp_path, monkeypatch):
    """La lectura previa es solo para AVI con fotogramas B."""
    monkeypatch.setattr(ops, "_copied_packets", lambda *a, **k: pytest.fail("lectura de más"))
    f = tmp_path / "m.mp4"
    subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", VID, "-an", *X264[:-2], str(f)], check=True)
    ops.remux(str(f), tmp_path / "m.mkv")
    assert not media._avi_reordered(media.probe(str(f)), media.main_video_stream(media.probe(str(f))))
