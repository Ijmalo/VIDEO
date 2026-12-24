"""Versión 0.16.3: registro de errores y aviso cuando una exportación deja de avanzar."""
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from test_v0134_fallos import qtbot_app, win  # noqa: F401

from visorpericial import jobs, tools
from visorpericial import operations as ops
from visorpericial.services import errlog


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    monkeypatch.setenv("VISOR_CONFIG", str(tmp_path / "config"))
    errlog._LAST.clear()
    yield tmp_path / "config" / "errores"
    errlog.listen(None)
    errlog.closed()


def until(cond, seconds=8.0):
    """Deja trabajar a la ventana hasta que se cumpla la condición."""
    from PySide6.QtWidgets import QApplication
    app, end = QApplication.instance() or QApplication([]), time.monotonic() + seconds
    until.app = app
    while not cond():
        assert time.monotonic() < end, "no ha ocurrido a tiempo"
        app.processEvents()
        time.sleep(0.005)


def pause(seconds):
    end = time.monotonic() + seconds
    until(lambda: time.monotonic() > end, seconds + 5)


def run_job(fn, cancel=False):
    until(lambda: True)
    job, end = jobs.Job(fn), []
    job.done.connect(lambda r: end.append(r))
    job.failed.connect(lambda e: end.append(e))
    job.start()
    if cancel:
        job.cancel()
    until(lambda: bool(end), 20)
    job.wait()
    return job


@pytest.mark.parametrize("text,want", [
    (r"No existe 'C:\Casos\Juan Pérez\vídeo 1.mp4' en el disco", "No existe '….mp4' en el disco"),
    ("[Errno 2] No such file or directory: '/Users/ana/Casos/x y/z.avi'", "[Errno 2] No such file or directory: '….avi'"),
    (r"C:\Casos\Juan Pérez\a.mp4: Invalid data found", "….mp4: Invalid data found"),
    ("/home/ana/v.mkv: no", "….mkv: no"),
    (r"\\servidor\casos\Ana\x.mov: no", "….mov: no"),
    ("Preparando la cámara B (Ana y Juan, cruce.MP4)", "Preparando la cámara B (….MP4)"),
    ("No se pudo leer accidente_Ana.jpg", "No se pudo leer ….jpg"),
    ("Input #0, mov, from '/a/b.mp4':\n  Metadata:\n    location        : +40.41-003.70/\n    title           : Ana\n"
     "  Duration: 00:00:03.00\n  Stream #0:0: Video: h264\nError opening output file",
     "Input #0, mov, from '….mp4':\n  Metadata:\n  Stream #0:0: Video: h264\n"
     "Error opening output file"),
    ("operations.py:12 run", "operations.py:12 run"),
    ("25/1 fps, 1/2 y 16:9", "25/1 fps, 1/2 y 16:9"),
    ("Error while opening encoder", "Error while opening encoder")])
def test_paths_are_hidden(text, want):
    assert errlog.hide_paths(text) == want


def test_error_is_written_with_version_and_without_paths(tmp_path):
    from visorpericial import APP_VERSION
    try:
        open(tmp_path / "Juan Pérez" / "secreto.mp4")
    except OSError as e:
        assert errlog.note("Prueba", e)
        assert not errlog.note("Prueba", e), "los repetidos seguidos no se escriben"
    txt = errlog.read()
    assert "Prueba" in txt and APP_VERSION in txt and "FileNotFoundError" in txt and "test_v0163_registro.py" in txt
    assert "Juan" not in txt and "secreto" not in txt and str(tmp_path) not in txt
    errlog.clear()
    assert errlog.read() == ""


def test_log_does_not_grow_without_limit(monkeypatch, folder):
    monkeypatch.setattr(errlog, "LIMIT", 2000)
    for i in range(60):
        errlog.note(f"Error {i}", text="x" * 100)
    assert sum(f.stat().st_size for f in folder.glob("*.log")) < 6000
    assert "Error 59" in errlog.read()


def test_failing_to_write_is_harmless(monkeypatch):
    monkeypatch.setattr(errlog, "log_path", lambda: Path(os.devnull) / "x" / "y.log")
    assert errlog.note("Prueba", ValueError("a")) is False
    assert errlog.read() == ""


def test_unexpected_errors_are_caught(monkeypatch):
    monkeypatch.setattr(sys, "excepthook", lambda *a: None)
    monkeypatch.setattr(threading, "excepthook", lambda a: None)
    told = []
    errlog.listen(lambda: told.append(1))
    errlog.install()

    def boom():
        raise KeyError("en un hilo")
    th = threading.Thread(target=boom)
    th.start()
    th.join()
    try:
        raise ZeroDivisionError("en la ventana")
    except ZeroDivisionError as e:
        sys.excepthook(type(e), e, e.__traceback__)
    sys.excepthook(KeyboardInterrupt, KeyboardInterrupt(), None)
    txt = errlog.read()
    assert "en un hilo" in txt and "en la ventana" in txt and "Keyboard" not in txt and len(told) == 2


def test_sudden_close_is_noted_next_time(folder):
    """Un cierre de golpe no deja más rastro que la señal que se pone al abrir."""
    code = ("from visorpericial.services import errlog; import os; errlog.install(); "
            "errlog.doing('Recortando'); os._exit(3)")
    subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).parent.parent)
    assert len(list(folder.glob("abierto_*"))) == 1
    errlog._open_mark()
    txt = errlog.read()
    assert "se cerró de golpe" in txt and "Recortando" in txt
    assert [f.name for f in folder.glob("abierto_*")] == [f"abierto_{os.getpid()}.txt"]
    errlog.closed()
    assert not list(folder.glob("abierto_*"))
    errlog._open_mark()
    errlog.closed()
    assert errlog.read() == txt, "tras un cierre normal no se anota nada"


def test_last_thing_done_is_the_task_the_user_saw(monkeypatch):
    """Salía el nombre interno de un trabajo de fondo («_warm_up»)."""
    from visorpericial.ui import feedback
    said = []
    monkeypatch.setattr(errlog, "doing", said.append)
    run_job(lambda progress=None, cancelled=None: None)
    bar, end = feedback.TaskBar(), []
    bar.start("Recodificando", lambda progress=None, cancelled=None: 1, on_done=end.append)
    until(lambda: bool(end))
    assert said == ["Recodificando"]


def test_running_program_is_not_taken_for_a_crash(folder):
    """Con dos ventanas abiertas, la segunda no acusa a la primera."""
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        folder.mkdir(parents=True)
        (folder / f"abierto_{p.pid}.txt").write_text("hoy\n", encoding="utf-8")
        errlog._open_mark()
        assert errlog.read() == "" and (folder / f"abierto_{p.pid}.txt").exists()
    finally:
        p.kill()
        p.wait()


def test_failed_task_is_noted_and_cancelled_is_not():
    def bad(progress=None, cancelled=None):
        raise RuntimeError("no se pudo con 'C:\\Casos\\Ana\\v.mp4'")

    def slow(progress=None, cancelled=None):
        while not cancelled():
            time.sleep(0.01)
        raise RuntimeError("Operación cancelada")
    run_job(bad)
    run_job(slow, cancel=True)
    txt = errlog.read()
    assert "no se pudo con" in txt and "Ana" not in txt and "cancelada" not in txt


# ------------------------------------------------------------------ exportación que no avanza
def _stuck(tmp_path) -> str:
    """Un «FFmpeg» que informa cada poco pero siempre de lo mismo, como hacía el codificador AAC de FFmpeg 9.1."""
    f = tmp_path / "atascado.py"
    f.write_text("import sys, time\nfor i in range(600):\n"
                 "    print('frame=10\\nout_time_us=400000\\nprogress=continue', flush=True)\n    time.sleep(0.05)\n")
    return str(f)


@pytest.fixture()
def stuck(tmp_path, monkeypatch):
    script, real = _stuck(tmp_path), subprocess.Popen
    monkeypatch.setattr(tools, "popen", lambda cmd, **kw: tools._track(p := real(
        [sys.executable, script], stdin=subprocess.DEVNULL, **kw)) or p)
    return lambda progress=None, cancelled=None: ops.run_ffmpeg(
        ["-i", "x.mp4", str(tmp_path / "salida.mp4")], 10.0, progress, cancelled)


def test_stalled_export_is_told_once_and_can_be_cancelled(stuck, tmp_path, monkeypatch):
    from visorpericial.ui import feedback
    told = []
    monkeypatch.setattr(feedback, "toast", lambda parent, title, text="", **k: told.append((title, text)))
    monkeypatch.setattr(feedback.TaskBar, "STALL", 0.6)
    until(lambda: True)
    bar = feedback.TaskBar()
    bar.watch.setInterval(100)
    fails = []
    job = bar.start("Recodificando", stuck, on_fail=fails.append)
    assert bar.watch.isActive()
    until(lambda: bool(told))
    assert "sin avanzar desde hace" in bar.label.text() and "Recodificando" in told[0][0]
    pause(0.5)
    assert len(told) == 1 and job.isRunning(), "se avisa una vez y no se detiene sola"
    job.cancel()
    until(lambda: bool(fails))
    job.wait()
    assert not bar.watch.isActive() and not bar.tasks and job.stalled() == 0
    assert not (tmp_path / "salida.mp4").exists() and "Recodificando" in errlog.read()


def test_export_that_advances_is_not_stalled():
    seen = []

    def work(progress=None, cancelled=None):
        cmd = ["-f", "lavfi", "-i", "testsrc2=s=64x48:r=25:d=40,realtime=speed=20", "-f", "null", "-"]
        return ops.run_ffmpeg(cmd, 40.0, lambda v: seen.append(next(iter(jobs._RUNNING)).stalled()),
                              cancelled)
    job = run_job(work)
    assert seen and max(seen[:-1]) < 1.5 and job.stalled() == 0


# ------------------------------------------------------------------ la ventana
def test_window_has_the_log_and_tells_unexpected_errors(win, tmp_path, monkeypatch):  # noqa: F811
    from visorpericial.dialogs import errlog_dialog, save
    from visorpericial.ui import feedback
    d = errlog_dialog.ErrorLogDialog()
    assert d.text.toPlainText() == errlog_dialog.EMPTY and not d.copy_btn.isEnabled()
    errlog.note("Prueba", ValueError("algo"))
    d.reload()
    assert "algo" in d.text.toPlainText() and d.save_btn.isEnabled()
    monkeypatch.setattr(save, "ask_file", lambda *a, **k: tmp_path / "r.txt")
    d.save()
    assert "algo" in (tmp_path / "r.txt").read_text(encoding="utf-8")
    monkeypatch.setattr(errlog_dialog.QMessageBox, "question", lambda *a, **k: errlog_dialog.QMessageBox.Yes)
    d.clear()
    assert d.text.toPlainText() == errlog_dialog.EMPTY

    texts = [a.text() for m in win.menuBar().actions() for a in m.menu().actions()]
    assert "Registro de errores…" in texts
    n = len(feedback.history())
    errlog._unexpected("Prueba", ValueError("uno"))
    errlog._unexpected("Prueba", ValueError("dos"))
    until(lambda: len(feedback.history()) > n)
    pause(0.1)
    assert len([h for h in feedback.history()[n:] if "Registro de errores" in h["texto"]]) == 1
    win.close()
    assert errlog._LISTENER is None
