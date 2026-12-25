"""Auditoría de rendimiento de la 0.11.0 (18-12-2026). Integridad (P0) y comportamiento de la interfaz con muchos
archivos. Las mediciones de tiempo van aparte (scripts/bench); aquí solo hay límites holgados o recuentos."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest
from PIL import Image

from conftest import ff
from test_v0110_revision import _tags

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="sin FFmpeg")


@pytest.fixture()
def dirty(tmp_path):
    p = tmp_path / "entrada.mp4"
    ff("-f", "lavfi", "-i", "testsrc2=d=1:r=25:s=160x120", "-c:v", "libx264", "-pix_fmt", "yuv420p",
       "-metadata", "title=CONFIDENCIAL", "-metadata", "location=+40.4168-003.7038/", str(p))
    return p


def _leftovers(folder):
    return sorted(p.name for p in folder.iterdir() if p.name.startswith(".vp_"))


# P0 · solo se publica la copia ya limpia; un fallo nunca deja la copia con GPS ni pierde el destino anterior
@pytest.mark.parametrize("existing", [False, True])
def test_p0_single_failed_sanitize_keeps_destination(tmp_path, dirty, monkeypatch, existing):
    from visorpericial import operations as ops
    from visorpericial.dialogs.ops_dialogs import _hashing
    out_dir = tmp_path / "salida"
    out_dir.mkdir()
    dest = out_dir / "copia.mp4"
    if existing:
        dest.write_bytes(b"entrega anterior")
    monkeypatch.setattr(ops, "SANITIZE", True)

    def boom(p):
        raise RuntimeError("fallo provocado")
    monkeypatch.setattr(ops, "_sanitize_av", boom)
    src_before = dirty.read_bytes()
    with pytest.raises(RuntimeError, match="Limpieza de metadatos"):
        _hashing(ops.remux)(str(dirty), dest)
    assert (dest.read_bytes() == b"entrega anterior") if existing else not dest.exists()
    assert _leftovers(out_dir) == [] and dirty.read_bytes() == src_before


@pytest.mark.parametrize("existing", [False, True])
def test_p0_single_clean_publish_and_no_second_pass(tmp_path, dirty, monkeypatch, existing):
    from visorpericial import operations as ops
    from visorpericial.dialogs.ops_dialogs import _hashing
    from visorpericial.hashing import sha256
    dest = tmp_path / "copia.mp4"
    if existing:
        dest.write_bytes(b"entrega anterior")
    monkeypatch.setattr(ops, "SANITIZE", True)
    seen = []
    real = ops._publish

    def spy(a, b, auth):
        if str(b) == str(dest):
            seen.append(_tags(a))  # lo que llega al destino, en el instante de publicarlo
        return real(a, b, auth)
    monkeypatch.setattr(ops, "_publish", spy)
    monkeypatch.setattr(ops, "sanitize_result", lambda r: pytest.fail("segunda limpieza tras publicar"))
    res = _hashing(ops.remux)(str(dirty), dest)
    assert seen and all("title" not in t and "location" not in t for t in seen)
    assert res.sanitized and res.hashes[str(dest)] == sha256(str(dest))
    assert _leftovers(tmp_path) == []


def test_p0_ffmpeg_failure_and_cancel_keep_destination(tmp_path, dirty, monkeypatch):
    from visorpericial import operations as ops
    dest = tmp_path / "copia.mp4"
    dest.write_bytes(b"entrega anterior")
    with pytest.raises(RuntimeError):
        ops.run_ffmpeg(["-i", str(tmp_path / "no_existe.mp4"), "-c", "copy", str(dest)])
    assert dest.read_bytes() == b"entrega anterior"
    with pytest.raises(RuntimeError, match="cancelada"):
        ops.remux(str(dirty), dest, cancelled=lambda: True)
    assert dest.read_bytes() == b"entrega anterior" and _leftovers(tmp_path) == []


def test_p0_batch_second_fails_first_and_third_published_clean(monkeypatch, tmp_path, dirty):
    from visorpericial import operations as ops
    from visorpericial.dialogs.tools_dialogs import BatchRemuxDialog
    from test_v0110_revision import _run_batch
    files = []
    for n in ("a", "b", "c"):
        f = tmp_path / f"{n}.mp4"
        shutil.copy(dirty, f)
        files.append(f)
    real_av = ops._sanitize_av
    published = []
    real_pub = ops._publish

    def picky(p):
        if "b" == getattr(picky, "cur", ""):
            raise RuntimeError("fallo provocado en b")
        return real_av(p)

    def spy(a, b, auth):
        if Path(b).parent.name.startswith("salida") and not Path(b).name.startswith("."):
            published.append((Path(b).name, _tags(a)))
        return real_pub(a, b, auth)
    from pathlib import Path
    real_remux = ops.remux

    def remux(src, out, **k):
        picky.cur = Path(src).stem
        return real_remux(src, out, **k)
    monkeypatch.setattr(ops, "_sanitize_av", picky)
    monkeypatch.setattr(ops, "remux", remux)
    monkeypatch.setattr(ops, "_publish", spy)
    (done, errors), out_dir = _run_batch(monkeypatch, tmp_path, BatchRemuxDialog, files, True)
    assert [Path(f).stem for f, _r in done] == ["a", "c"]
    assert len(errors) == 1 and errors[0].startswith("b.mp4") and "Limpieza de metadatos" in errors[0]
    assert sorted(p.name for p in out_dir.iterdir()) == ["a.mp4", "c.mp4"]
    assert [n for n, _t in published] == ["a.mp4", "c.mp4"]
    assert all("title" not in t and "location" not in t for _n, t in published)
    assert all(r.sanitized for _f, r in done)


# Lista: altas por tramos y bajas por rangos, sin reiniciar el modelo y con el orden natural de siempre
def _model():
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from visorpericial.library.media_list import MediaListModel
    m = MediaListModel()
    resets = []
    m.modelReset.connect(lambda: resets.append(1))
    return m, resets


def test_list_incremental_insert_keeps_natural_order(tmp_path):
    from visorpericial.library.media_list import natural_key
    m, resets = _model()
    names = [f"cam_{i}.jpg" for i in (10, 2, 33, 1, 100, 7)]
    m.add_paths([str(tmp_path / n) for n in names[:3]], manual=False)
    m.add_paths([str(tmp_path / n) for n in names[3:]])
    m.add_paths([str(tmp_path / "sub" / "cam_5.jpg"), str(tmp_path / "cam_3.jpg")])
    got = [e.path for e in m.entries]
    assert got == sorted(got, key=lambda p: (natural_key(str(Path(p).parent)), natural_key(Path(p).name)))
    assert resets == []
    m.add_paths([str(tmp_path / "cam_2.jpg")])  # repetida: no se duplica
    assert len(m.entries) == 8


def test_list_remove_ranges_without_reset(tmp_path):
    m, resets = _model()
    m.add_paths([str(tmp_path / f"f{i:03d}.jpg") for i in range(50)], manual=False)
    ids = {e.id for e in m.entries[5:15]} | {e.id for e in m.entries[30:31]} | {m.entries[49].id}
    keep = [e.path for e in m.entries if e.id not in ids]
    removed = []
    m.rowsRemoved.connect(lambda _p, a, b: removed.append((a, b)))
    assert m.remove_ids(ids) == 12
    assert [e.path for e in m.entries] == keep and resets == []
    assert removed == [(49, 49), (30, 30), (5, 14)]  # de abajo arriba, por tramos
    assert all(m.by_id(i) is None for i in ids)
    assert [m.row_of(e.id) for e in m.entries] == list(range(len(m.entries)))


def test_list_manual_then_natural_resorts(tmp_path):
    m, _ = _model()
    m.add_paths([str(tmp_path / n) for n in ("c.jpg", "a.jpg", "b.jpg")], manual=True)
    assert [e.name for e in m.entries] == ["c.jpg", "a.jpg", "b.jpg"]
    m.add_paths([str(tmp_path / "aa.jpg")], manual=False)
    assert [e.name for e in m.entries] == ["a.jpg", "aa.jpg", "b.jpg", "c.jpg"]


def test_list_scan_in_short_turns_and_stale_batches_dropped(tmp_path):
    import time
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from visorpericial.library.panel import FilesPanel
    from visorpericial.services.scheduler import Scheduler
    app = QApplication.instance() or QApplication([])
    a, b = tmp_path / "a", tmp_path / "b"
    for d, n in ((a, 1200), (b, 3)):
        d.mkdir()
        srcs = []
        for i in range(n):
            if i % 1000 == 0:  # NTFS admite como mucho 1023 enlaces duros por archivo (Windows, 0.13.3)
                srcs.append(d / f"_s{len(srcs)}.jpg")
                Image.new("RGB", (8, 8)).save(srcs[-1])
            os.link(srcs[-1], d / f"x_{i:05d}.jpg")
        for s in srcs:
            s.unlink()
    p = FilesPanel(Scheduler(), QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat))
    resets = []
    p.model.modelReset.connect(lambda: resets.append(1))
    turns = []
    real = p.model.add_paths

    def timed(*args, **kw):
        t = time.perf_counter()
        r = real(*args, **kw)
        turns.append(time.perf_counter() - t)
        return r
    p.model.add_paths = timed
    p.start_scan(str(a), False, replace=True)
    t0 = time.perf_counter()
    while (p._scans or p.batches_pending()) and time.perf_counter() - t0 < 30:
        app.processEvents()
    assert p.model.rowCount() == 1200 and len(resets) == 1  # solo el «vaciar» del principio
    assert max(turns) < 0.25  # cada turno es un lote pequeño (límite holgado: máquinas lentas)
    # cambiar de carpeta a mitad: nunca reaparecen filas de la anterior
    p.start_scan(str(a), False, replace=True)
    app.processEvents()
    p.start_scan(str(b), False, replace=True)
    t0 = time.perf_counter()
    while (p._scans or p.batches_pending()) and time.perf_counter() - t0 < 30:
        app.processEvents()
    for _ in range(20):
        app.processEvents()
    assert sorted(e.name for e in p.model.entries) == ["x_00000.jpg", "x_00001.jpg", "x_00002.jpg"]


# Forma de onda: al pasar rápido por varios vídeos se pide UNA, la del último; ninguna si se desmarca antes
@pytest.fixture()
def audio_clips(tmp_path):
    src = tmp_path / "audio.mp4"
    ff("-f", "lavfi", "-i", "testsrc2=d=1:r=25:s=160x120", "-f", "lavfi", "-i", "sine=d=1", "-shortest",
       "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(src))
    out = []
    for i in range(6):
        p = tmp_path / f"v{i}.mp4"
        shutil.copy(src, p)
        out.append(p)
    return out


@pytest.mark.parametrize("uncheck", [False, True])
def test_wave_one_request_for_last_file(win, monkeypatch, audio_clips, uncheck):
    import time
    from visorpericial.window import audio as MW
    from test_v0110_auditoria import _pump
    w, app, tmp = win
    w.set_ui_mode("pericial", quiet=True)
    calls = []

    def spy(parent, title, fn, *a, on_done=None, **k):
        if "onda" in title:
            calls.append(a[0])
    monkeypatch.setattr(MW, "run_with_progress", spy)
    w.wave_act.blockSignals(True)
    w.wave_act.setChecked(True)
    w.wave_act.blockSignals(False)
    for p in audio_clips:
        w.open_file(str(p))
        _pump(app, 4)
    if uncheck:
        w.wave_act.setChecked(False)
    t0 = time.time()
    while time.time() - t0 < 2.2:
        _pump(app, 5)
    assert calls == ([] if uncheck else [str(audio_clips[-1])])


from test_v0110_auditoria import win  # noqa: E402,F401


# Avance rápido entre archivos: no se lanza un ffprobe por cada archivo por el que solo se pasa
def test_rapid_stepping_probes_only_where_it_stops(win, monkeypatch, audio_clips):
    import time
    from test_v0110_auditoria import _pump
    w, app, tmp = win
    w.set_ui_mode("pericial", quiet=True)
    w.files.add_paths([str(p) for p in audio_clips], manual=True)
    t0 = time.time()
    while w.files.model.rowCount() < 6 and time.time() - t0 < 10:
        _pump(app, 3)
    w.open_file(str(audio_clips[0]))
    _pump(app, 30)
    seen = []
    real = w._probe_job

    def spy(path, *a, **k):
        seen.append(path)
        return real(path, *a, **k)
    monkeypatch.setattr(w, "_probe_job", spy)  # la ficha básica (ffprobe) de cada archivo abierto
    loads = [time.monotonic()]
    for _ in range(5):
        w.file_step(1)
        app.processEvents()
        time.sleep(0.01)
        loads.append(time.monotonic())
    t0 = time.time()
    while time.time() - t0 < 1.0:
        _pump(app, 5)
    assert w.state.path == str(audio_clips[-1])
    # si el equipo va tan cargado que un paso tarda más de lo que se espera (120 ms), ahí uno sí se ha detenido: cuentan
    # la ficha de ese archivo y la del siguiente (en GitHub pasó una vez, 0.16.3)
    slow = sum(b - a > 0.1 for a, b in zip(loads, loads[1:]))
    assert seen and seen[-1] == str(audio_clips[-1]) and len(seen) <= 2 + 2 * slow
    assert w.state.info  # la ficha del archivo final está


# Comprobación de destinos: más rápida y con el mismo criterio (alias, enlaces simbólicos y físicos)
def test_guard_same_protection_with_aliases(tmp_path, requiere_enlaces_simbolicos):
    from visorpericial.services import guard
    orig = tmp_path / "caso" / "original.mp4"
    orig.parent.mkdir()
    orig.write_bytes(b"x")
    alias_dir = tmp_path / "alias"
    alias_dir.symlink_to(orig.parent, target_is_directory=True)
    hard = tmp_path / "duro.mp4"
    os.link(orig, hard)
    soft = tmp_path / "blando.mp4"
    soft.symlink_to(orig)
    dangling = tmp_path / "colgante.mp4"
    dangling.symlink_to(tmp_path / "aun_no.mp4")
    many = [str(tmp_path / f"otro_{i}.mp4") for i in range(3000)]
    for dest, protected in ((orig, True), (alias_dir / "original.mp4", True), (hard, True), (soft, True),
                            (tmp_path / "caso" / ".." / "caso" / "original.mp4", True),
                            (tmp_path / "nuevo.mp4", False), (tmp_path / "caso" / "nuevo.mp4", False)):
        assert guard.is_protected(dest, [str(orig)] + many, include_known=False) is protected, dest
    # un original que es un enlace a un destino que aún no existe: escribir allí lo sustituiría
    assert guard.is_protected(tmp_path / "aun_no.mp4", [str(dangling)], include_known=False)


def test_guard_fast_with_5000_originals(tmp_path):
    import time
    from visorpericial.services import guard
    cands = []
    for i in range(5000):
        if i % 2000 == 0:  # NTFS admite como mucho 1023 enlaces duros por archivo (Windows, 0.13.3)
            src = tmp_path / f"s{i}.mp4"
            src.write_bytes(b"x")
        p = tmp_path / f"f_{i:05d}.mp4"
        os.link(src, p) if i % 2 else p.write_bytes(b"y")
        cands.append(str(p))
    for dest in (tmp_path / "salida.mp4", Path(__file__)):
        took = []
        for _ in range(3):  # la primera puede incluir la lectura del disco o el antivirus
            t = time.perf_counter()
            assert not guard.is_protected(dest, cands, include_known=False)
            took.append(time.perf_counter() - t)
        assert min(took) < 0.25  # antes ~0,3 s; ahora ~5 ms (límite holgado)


def test_about_shows_commit(win, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    w, app, tmp = win
    got = []
    monkeypatch.setattr(QMessageBox, "about", lambda parent, title, text: got.append(text))
    w.about()
    assert got and "Commit:" in got[0]
    import visorpericial
    assert visorpericial.build_commit() != ""


def test_diag_writes_no_paths(win, media_dir, tmp_path):
    import json
    from test_v0110_auditoria import _pump, _video
    w, app, tmp = win
    w.diag.folder = tmp_path / "diag"
    w.diag.set_enabled(True)
    _video(w, app, media_dir)
    w.diag._write({"evento": "prueba"})
    w.p.pause = False
    w.diag._tick()
    w.diag._tick()
    w.diag.set_enabled(False)
    lines = [json.loads(x) for f in (tmp_path / "diag").iterdir() for x in f.read_text().splitlines()]
    assert lines and lines[0]["evento"] == "inicio"
    text = json.dumps(lines)
    assert str(media_dir) not in text and "cfr" not in text


def test_players_follow_performance_profile(win):
    w, app, tmp = win
    w.set_perf_profile("economico")
    assert w._max_players() == 3
    w.set_perf_profile("alto")
    assert w._max_players() == 8
