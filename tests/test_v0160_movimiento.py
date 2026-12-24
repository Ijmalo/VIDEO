"""Versión 0.16.0: buscar los momentos con movimiento (services/motion.py)."""
import subprocess

import pytest
from test_v0134_fallos import qtbot_app, wait, win  # noqa: F401

from visorpericial import tools
from visorpericial.services import motion

FF = tools.find_tool("ffmpeg")


@pytest.fixture(scope="module")
def cam(tmp_path_factory):
    """Cámara fija con ruido. Una figura pequeña cruza de 10 a 14 s, un coche a los 24 s y a los 32 s cambia la luz."""
    f = tmp_path_factory.mktemp("cam") / "cam.mp4"
    subprocess.run([
        FF, "-v", "error", "-y", "-f", "lavfi", "-i", 
        "nullsrc=s=640x360:r=10:d=1,geq=lum='110+40*sin(X/30)+30*cos(Y/22)':cb=128:cr=128", "-f", "lavfi", "-i",
        "color=black:s=10x24:r=10:d=40", "-f", "lavfi", "-i", "color=white:s=90x40:r=10:d=40", "-filter_complex",
        "[0]trim=end_frame=1,loop=-1:1,setpts=N/10/TB,trim=duration=40,format=yuv420p[f];"
        "[f][1]overlay=enable='between(t,10,14)':x='100+(t-10)*50':y=200[a];"
        "[a][2]overlay=enable='between(t,24,25)':x='(t-24)*600':y=280,"
        "eq=brightness='if(gt(t,32),0.08,0)':eval=frame,noise=alls=8:allf=t",
        "-c:v", "libx264", "-preset", "veryfast", "-g", "20", "-crf", "28", str(f)], check=True)
    return f


def _hits(spans, t):
    return any(a <= t <= b for a, b in spans)


def test_finds_what_moves_and_nothing_else(cam):
    act = motion.analyze(str(cam), 40.0)
    assert 199 <= len(act.ts) <= 201 and not act.shaky
    s = act.spans(motion.LEVELS["alta"])
    assert _hits(s, 12) and _hits(s, 24.5) and len(s) == 2, s
    assert s[0][0] == pytest.approx(10, abs=.7) and s[0][1] == pytest.approx(14, abs=1.5)
    assert [_hits(act.spans(motion.LEVELS["baja"]), t) for t in (12, 24.5)] == [False, True]


def test_only_in_a_zone(cam):
    s = motion.analyze(str(cam), 40.0, zone=(320, 100, 0, 260)).spans(motion.LEVELS["alta"])
    assert not _hits(s, 12) and _hits(s, 24.5)


def test_fast_search_reads_only_key_frames(cam):
    act = motion.analyze(str(cam), 40.0, fast=True)
    s = act.spans(motion.LEVELS["alta"])
    assert _hits(s, 13) and not _hits(s, 5) and not _hits(s, 20)


def test_moving_camera_is_said(tmp_path):
    f = tmp_path / "m.mp4"
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "mandelbrot=s=320x180:r=10", "-t", "6", str(f)], check=True)
    act = motion.analyze(str(f), 6.0)
    assert act.shaky and "la cámara se mueve" in act.notes[0]


def test_spans_join_and_drop():
    a = motion.Activity([i / 5 for i in range(100)], [0.0] * 100, 5.0)
    for i in (10, 11, 12, 20, 60):
        a.vs[i] = 5
    s = a.spans(1.0, join=2.0, shortest=0.3)
    assert s == [(pytest.approx(1.8), pytest.approx(4.2))]


def test_window(win, cam, monkeypatch):  # noqa: F811
    from PySide6.QtWidgets import QDialog
    from visorpericial.dialogs.motion_dialog import MotionOptions
    monkeypatch.setattr(MotionOptions, "exec", lambda self: QDialog.Accepted)
    win.open_file(str(cam), new_tab=False)
    assert wait(lambda: len(win.state.index) >= 400)
    win.find_motion()
    assert wait(lambda: getattr(win, "_motion_dlg", None) is not None, 30)
    d = win._motion_dlg
    assert d.list.count() == 2 and sum(1 for e in win.events if e[2] == "motion") == 2
    d._go(d.list.item(1))
    assert wait(lambda: 23 < win.current_time() < 25)
    d.level.setCurrentIndex(d.level.findData("baja"))
    assert d.list.count() == 1 and sum(1 for e in win.events if e[2] == "motion") == 1
    d._markers()
    d._markers()  # dos veces: no se repiten
    assert [m.name for m in win.marker_store.for_path(str(cam))] == ["Movimiento 1"]
    d._segments()
    assert len(win.segments) == 1 and win.segments[0][0] == pytest.approx(238, abs=4)
    assert win.case.entries()[-1]["accion"] == "Búsqueda de movimiento"
    d.close()
