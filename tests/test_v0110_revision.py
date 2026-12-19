"""Revisión de la 0.11.0 (18-12-2026): incidencias R01–R08. Cada prueba falla en ddd20b4 y pasa después.
Solo material sintético en carpetas temporales."""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest
from PIL import Image

from conftest import ff

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="sin FFmpeg")


def _tags(path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format_tags:stream_tags", "-of", "json",
                          str(path)], capture_output=True, text=True, check=True).stdout
    d = json.loads(out)
    tags = dict((d.get("format") or {}).get("tags") or {})
    for st in d.get("streams") or []:
        tags.update(st.get("tags") or {})
    return {k.lower(): v for k, v in tags.items()}


@pytest.fixture()
def dirty_mp4(tmp_path):
    p = tmp_path / "entrada.mp4"
    ff("-f", "lavfi", "-i", "testsrc2=d=1:r=25:s=160x120", "-c:v", "libx264", "-pix_fmt", "yuv420p",
       "-metadata", "title=CONFIDENCIAL", "-metadata", "location=+40.4168-003.7038/", str(p))
    assert {"title", "location"} <= set(_tags(p))
    return p


def _run_batch(monkeypatch, tmp_path, dialog_cls, files, sanitize):
    from PySide6.QtWidgets import QApplication, QWidget
    from visorpericial import operations as ops
    from visorpericial.custody import CaseFolder
    from visorpericial.dialogs import ops_dialogs, tools_dialogs
    QApplication.instance() or QApplication([])
    out_dir = tmp_path / ("salida_" + dialog_cls.__name__)
    out_dir.mkdir()
    monkeypatch.setattr(ops, "SANITIZE", sanitize)
    monkeypatch.setattr(tools_dialogs, "ask_dir", lambda *a, **k: out_dir)
    got = {}

    def sync(parent, title, fn, *a, on_done=None, **k):
        got["res"] = ops_dialogs._hashing(fn)(*a, **k)
        on_done(got["res"])
    monkeypatch.setattr(tools_dialogs, "run_with_progress", sync)
    monkeypatch.setattr(tools_dialogs, "_log_many", lambda *a, **k: got.setdefault("log", []).append(a))
    host = QWidget()
    d = dialog_cls(CaseFolder(tmp_path / "caso"), [str(f) for f in files], host)
    d.setParent(None)
    d.parent = lambda: host
    d.go()
    return got["res"], out_dir


# R01 · P0: los lotes de vídeo conservaban título y GPS con «Limpiar metadatos»
@pytest.mark.parametrize("which", ["remux", "encode"])
def test_r01_batch_video_is_sanitized(monkeypatch, tmp_path, dirty_mp4, which):
    from visorpericial.dialogs.tools_dialogs import BatchEncodeDialog, BatchRemuxDialog
    before = dirty_mp4.read_bytes()
    cls = BatchRemuxDialog if which == "remux" else BatchEncodeDialog
    (done, errors), out_dir = _run_batch(monkeypatch, tmp_path, cls, [dirty_mp4], True)
    assert not errors and len(done) == 1
    f, r = done[0]
    out = r.outputs[0]
    t = _tags(out)
    assert "title" not in t and not any(k.startswith("location") for k in t)
    assert r.sanitized
    from visorpericial.hashing import sha256
    assert r.hashes[out] == sha256(out)  # huella de la copia ya limpia
    assert dirty_mp4.read_bytes() == before  # original intacto


def test_r01_batch_control_without_sanitize(monkeypatch, tmp_path, dirty_mp4):
    from visorpericial.dialogs.tools_dialogs import BatchRemuxDialog
    (done, errors), _ = _run_batch(monkeypatch, tmp_path, BatchRemuxDialog, [dirty_mp4], False)
    assert "title" in _tags(done[0][1].outputs[0]) and not done[0][1].sanitized


def test_r01_failed_sanitize_is_not_delivered(monkeypatch, tmp_path, dirty_mp4):
    from visorpericial import operations as ops
    from visorpericial.dialogs.tools_dialogs import BatchRemuxDialog
    monkeypatch.setattr(ops, "av_identifying_tags", lambda p: {"formato:title": "x"}, raising=False)
    (done, errors), out_dir = _run_batch(monkeypatch, tmp_path, BatchRemuxDialog, [dirty_mp4], True)
    assert not done and errors and "metadatos" in errors[0]
    assert not [p for p in out_dir.iterdir() if p.suffix == ".mp4"]


# R02 · P0: la limpieza usaba un temporal de nombre fijo y podía borrar un archivo ajeno
def test_r02_sanitize_never_removes_foreign_file(tmp_path, dirty_mp4):
    from visorpericial import operations as ops
    out = tmp_path / "vid.mp4"
    shutil.copy(dirty_mp4, out)
    foreign = tmp_path / ".vid.limpio.mp4"
    shutil.copy(dirty_mp4, foreign)
    fb = foreign.read_bytes()
    ops.sanitize_output(str(out))
    assert foreign.exists() and foreign.read_bytes() == fb
    assert "title" not in _tags(out)
    assert sorted(p.name for p in tmp_path.iterdir() if p.name.startswith(".vid")) == [".vid.limpio.mp4"]


def test_r02_ffmpeg_failure_leaves_everything(tmp_path, dirty_mp4, monkeypatch):
    from visorpericial import operations as ops
    out = tmp_path / "vid.mp4"
    shutil.copy(dirty_mp4, out)
    ob = out.read_bytes()

    def boom(*a, **k):
        raise RuntimeError("ffmpeg falló")
    monkeypatch.setattr(ops, "run_ffmpeg", boom)
    with pytest.raises(RuntimeError):
        ops.sanitize_output(str(out))
    assert out.read_bytes() == ob
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(["entrada.mp4", "vid.mp4"])


# R03 · P1: el JPG de marcas cambiaba (limpieza) después de escribir su ficha y su huella
from test_f4 import editor  # noqa: E402,F401


@pytest.mark.parametrize("fmt", ["JPG", "PNG", "TIFF"])
@pytest.mark.parametrize("sanitize", [True, False])
def test_r03_marks_export_hash_matches_sidecar(editor, monkeypatch, fmt, sanitize):  # noqa: F811
    if sanitize and not shutil.which("exiftool"):
        pytest.skip("sin ExifTool")
    from visorpericial import operations as ops
    from visorpericial.annotations.model import Mark
    from visorpericial.dialogs.annotate_dialog import ExportDialog
    from visorpericial.dialogs.ops_dialogs import _hashing
    from visorpericial.hashing import sha256
    ed, app, tmp, host = editor
    monkeypatch.setattr(ops, "SANITIZE", sanitize)
    ed.doc.marks = [Mark("arrow", [[.1, .1], [.4, .4]])]
    o = dict(ExportDialog(ed).options(), content="todo", protected=False, stamp=False, area="completa",
             profile="personalizado", fmt=fmt, quality=90)
    out = tmp / f"marcas.{fmt.lower()}"
    res = _hashing(ed._export_job(o, out))()
    final = sha256(str(out))
    side = (tmp / (out.name + ".txt")).read_text(encoding="utf-8")
    assert f"SHA-256 imagen: {final}" in side
    assert res.published.sha256 == final == res.hashes[str(out)]
    assert res.sanitized == sanitize


def test_r03_failed_sanitize_keeps_previous_file(editor, monkeypatch):  # noqa: F811
    from visorpericial import operations as ops
    from visorpericial.dialogs.annotate_dialog import ExportDialog
    ed, app, tmp, host = editor
    out = tmp / "marcas.jpg"
    out.write_bytes(b"anterior")
    monkeypatch.setattr(ops, "SANITIZE", True)

    def boom(p):
        raise RuntimeError("exiftool falló")
    monkeypatch.setattr(ops, "_sanitize_image", boom)
    o = dict(ExportDialog(ed).options(), content="todo", protected=False, stamp=False, area="completa",
             profile="personalizado", fmt="JPG", quality=90)
    with pytest.raises(RuntimeError):
        ed._export_job(o, out)()
    assert out.read_bytes() == b"anterior" and not (tmp / "marcas.jpg.txt").exists()


# R04 · P1: la hoja no puede dar por buena una huella antigua si el contenido cambió conservando tamaño y fecha
def _swap_keep_sig(p, color):
    import os
    st = os.stat(p)
    Image.new("RGB", (90, 60), color).save(p, "BMP")
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert os.stat(p).st_size == st.st_size


@pytest.mark.parametrize("when", ["antes", "durante"])
def test_r04_sheet_never_uses_stale_hash(win, monkeypatch, when):
    import hashlib
    from test_v0110_auditoria import _sheet_from_list
    w, app, tmp = win
    folder = tmp / "fotos"
    folder.mkdir()
    p = folder / "roja.bmp"
    Image.new("RGB", (90, 60), (255, 0, 0)).save(p, "BMP")
    old = hashlib.sha256(p.read_bytes()).hexdigest()
    monkeypatch.setattr(w, "sha_of", lambda path: old)  # caché válida para la versión roja
    if when == "antes":
        _swap_keep_sig(p, (0, 0, 255))
        got = _sheet_from_list(w, app, tmp, monkeypatch, [p])
        e = got["det"]["entradas"][0]
        assert e["sha256"] == hashlib.sha256(p.read_bytes()).hexdigest() != old
        assert e["identidad_verificada"] is True and "no corresponde" in e["motivo"]
    else:
        got = _sheet_from_list(w, app, tmp, monkeypatch, [p], lambda: _swap_keep_sig(p, (0, 0, 255)))
        e = got["det"]["entradas"][0]
        assert e["sha256"] is None and e["identidad_verificada"] is False


from test_v0110_auditoria import win  # noqa: E402,F401


# R05 · P1: si falla la publicación de una página, no queda ninguna página suelta
@pytest.mark.parametrize("fmt,ext", [("PNG", ".png"), ("JPEG", ".jpg")])
def test_r05_failed_page_publish_rolls_back(tmp_path, monkeypatch, fmt, ext):
    import os
    from visorpericial.services import contact_sheet as CS
    src = tmp_path / "f.png"
    Image.new("RGB", (90, 60), "red").save(src)
    out = tmp_path / f"batch{ext}"
    prev = tmp_path / f"otra{ext}"
    prev.write_bytes(b"ajeno")
    real = os.replace
    calls = []

    def flaky(a, b):
        if str(b).endswith(f"_p2{ext}"):
            raise OSError("disco lleno")
        calls.append(b)
        return real(a, b)
    monkeypatch.setattr(CS.os, "replace", flaky)
    with pytest.raises(OSError):
        CS.build([CS.Sample(str(src), None, "f")] * 600, out, cols=3, fmt=fmt, thumb_w=120)
    left = sorted(p.name for p in tmp_path.iterdir())
    assert left == sorted(["f.png", prev.name]) and prev.read_bytes() == b"ajeno"
    assert calls  # la primera página llegó a publicarse y se retiró


def test_r05_single_page_failure_restores_previous(tmp_path, monkeypatch):
    import os
    from visorpericial.services import contact_sheet as CS
    src = tmp_path / "f.png"
    Image.new("RGB", (90, 60), "red").save(src)
    out = tmp_path / "hoja.png"
    out.write_bytes(b"anterior")
    real = os.replace

    def flaky(a, b):
        if str(a).startswith(str(tmp_path / ".vp_")) and Path(b) == out and not str(a).startswith(
                str(tmp_path / ".vp_bk")):
            raise OSError("fallo al publicar")
        return real(a, b)
    from pathlib import Path
    monkeypatch.setattr(CS.os, "replace", flaky)
    with pytest.raises(OSError):
        CS.build([CS.Sample(str(src), None, "f")] * 3, out, cols=3, fmt="PNG", thumb_w=120)
    assert out.read_bytes() == b"anterior"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["f.png", "hoja.png"]


def test_r05_cancel_during_identification_logs_unverified(win, monkeypatch):
    from visorpericial import hashing
    from test_v0110_auditoria import _sheet_from_list
    w, app, tmp = win
    folder = tmp / "fotos"
    folder.mkdir()
    p = folder / "a.png"
    Image.new("RGB", (90, 60), "red").save(p)
    real = hashing.sha256_stable
    n = {"k": 0}

    def once_then_cancel(path, progress=None, cancelled=None):
        n["k"] += 1
        if n["k"] > 1:
            raise RuntimeError("Operación cancelada")
        return real(path)
    monkeypatch.setattr(hashing, "sha256_stable", once_then_cancel)
    got = _sheet_from_list(w, app, tmp, monkeypatch, [p])
    e = got["det"]["entradas"][0]
    assert e["identidad_verificada"] is False and "cancelada" in e["motivo"]


# R06 · P1: el verificador no acepta el color de una elipse posterior fuera de su forma
def test_r06_overlap_must_respect_ellipse(tmp_path):
    from PIL import ImageDraw
    from visorpericial.services.export_bundle import verify_cover
    p = tmp_path / "test.png"
    im = Image.new("RGB", (100, 100), "black")
    ImageDraw.Draw(im).ellipse((20, 20, 79, 79), fill="white")
    m = Image.new("L", (60, 60), 0)
    ImageDraw.Draw(m).ellipse((0, 0, 59, 59), fill=255)
    assert m.getpixel((1, 1)) == 0
    im.putpixel((21, 21), (255, 255, 255))
    im.save(p)
    bad = verify_cover(str(p), [(0, 0, 100, 100), (20, 20, 80, 80)],
                       [(0, 0, 0), (255, 255, 255)], shapes=[None, m])
    assert 0 in bad
    # control: sin la alteración, la misma composición pasa
    im.putpixel((21, 21), (0, 0, 0))
    im.save(p)
    assert verify_cover(str(p), [(0, 0, 100, 100), (20, 20, 80, 80)],
                        [(0, 0, 0), (255, 255, 255)], shapes=[None, m]) == []


# R08 · P1: con el modo privacidad, ninguna ayuda de pestaña, lista o marcador muestra la ruta
def test_r08_privacy_hides_paths_in_tabs_and_list(win):
    from PySide6.QtCore import Qt
    from test_v0110_auditoria import _photo, _pump
    w, app, tmp = win
    folder = tmp / "CONFIDENCIAL"
    folder.mkdir()
    a, b = _photo(folder, "a.png"), _photo(folder, "b.png")
    w.set_ui_mode("pericial", quiet=True)
    w.open_file(str(a))
    _pump(app)
    w.files.add_paths([str(a), str(b)], manual=True)
    import time
    t0 = time.time()
    while w.files.model.rowCount() < 2 and time.time() - t0 < 10:
        _pump(app, 5)
    assert w.files.model.rowCount() >= 2

    def tips():
        out = [w.doc_tabs.tabToolTip(i) for i in range(w.doc_tabs.count())]
        m = w.files.model
        out += [str(m.data(m.index(r, c), Qt.ToolTipRole) or "") for r in range(m.rowCount())
                for c in range(m.columnCount())]
        return out
    assert any("CONFIDENCIAL" in t for t in tips())  # control: sin privacidad se ve la ruta
    w.set_privacy_mode(True)
    _pump(app, 5)
    assert not any("CONFIDENCIAL" in t for t in tips())
    w.open_file(str(b), new_tab=True) if "new_tab" in w.open_file.__code__.co_varnames else w.open_file(str(b))
    _pump(app)
    assert w.doc_tabs.count() >= 1 and not any("CONFIDENCIAL" in t for t in tips())
    assert any("a.png" in t or "b.png" in t for t in tips())
    w.set_privacy_mode(False)
    _pump(app, 5)
    assert any("CONFIDENCIAL" in t for t in tips())


# R07 · P1: la ventana cabe y, además, ningún control de la barra de vídeo ni del panel queda cortado o solapado
@pytest.mark.parametrize("screen", [(911, 512), (1093, 614), (1366, 768)])  # 1366×768 al 150, 125 y 100 %
def test_r07_transport_never_cut_with_both_panels(win, media_dir, monkeypatch, screen):
    from PySide6.QtCore import QRect
    from PySide6.QtWidgets import QAbstractButton, QLabel, QToolButton
    from test_v0110_auditoria import _pump, _video
    w, app, tmp = win
    sw, sh = screen
    monkeypatch.setattr(w, "_avail", lambda: (QRect(0, 0, sw, sh), sw - 4, sh - 4))
    w.resize(sw - 4, sh - 4)
    _video(w, app, media_dir)
    w.set_jog_visible(True)
    _pump(app, 10)
    w.set_files_visible(True)
    _pump(app, 10)
    w.panel_act.setChecked(True)
    _pump(app, 40)
    # lo que se avisa como oculto es lo que está oculto de verdad
    for k, dock in (("left", w.files_dock), ("right", w.dock)):
        assert (k in w._auto_hidden) == (not dock.isVisible())
    t = w.transport
    assert t.width() >= t.minimumSizeHint().width()
    rects = []
    for b in t.findChildren(QAbstractButton) + t.findChildren(QLabel):
        if not b.isVisibleTo(t):
            continue
        assert b.width() >= min(b.minimumSizeHint().width(), b.maximumWidth()), b.toolTip()
        if isinstance(b, QToolButton):
            r = b.rect().translated(b.mapTo(t, b.rect().topLeft()))
            assert t.rect().contains(r), b.toolTip()
            rects.append((b.toolTip(), r))
    for i, (na, a) in enumerate(rects):
        for nb, b in rects[i + 1:]:
            assert not a.intersects(b), (na, nb)
    if w.files_dock.isVisible():
        for b in (w.files.open_dir_btn, w.files.add_btn):
            assert b.width() >= b.sizeHint().width()  # en icono si no cabe el texto, nunca «Abr…eta»
