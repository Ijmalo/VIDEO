"""Revisión de 8425432 (auditoría de rendimiento 0.11.0, 18-12-2026). Cómo se publica cada salida de FFmpeg:
temporal obligatorio y privado (1), atribución de cada elemento de un lote a los bytes que se procesaron y se
entregaron (2) y huella antes de publicar sin pisar archivos que aparezcan mientras tanto (3)."""
from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path

import pytest

from conftest import ff
from test_v0110_revision import _run_batch, _tags
from test_v0110_auditoria import win  # noqa: F401  (fixture)

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="sin FFmpeg")


def _clip(path: Path, src="testsrc2", gps=True) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = ["-metadata", "title=CONFIDENCIAL", "-metadata", "location=+40.4168-003.7038/"] if gps else []
    ff("-f", "lavfi", "-i", f"{src}=d=1:r=25:s=160x120", "-c:v", "libx264", "-pix_fmt", "yuv420p", *meta, str(path))
    return path


@pytest.fixture()
def dirty(tmp_path):
    return _clip(tmp_path / "origen" / "entrada.mp4")


def _dirty_files(folder: Path) -> list[str]:
    """Archivos de la carpeta de entrega (incluidos los ocultos) que conservan título o GPS."""
    out = []
    for p in folder.rglob("*"):
        if p.is_file() and p.stat().st_size:
            try:
                t = _tags(p)
            except Exception:  # noqa: BLE001 - no es multimedia o está a medio escribir
                continue
            if "title" in t or any(k.startswith("location") for k in t):
                out.append(p.name)
    return out


def _sha(p) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


# 1 · un «%» literal en el nombre o en la carpeta no es una secuencia: también usa temporal y se limpia antes
@pytest.mark.parametrize("name", ["100%.mp4", "Caso 50%/salida.mp4"])
@pytest.mark.parametrize("existing", [False, True])
def test_1_percent_paths_keep_destination_when_sanitize_fails(tmp_path, dirty, monkeypatch, name, existing):
    from visorpericial import operations as ops
    from visorpericial.dialogs.ops_dialogs import _hashing
    deliver = tmp_path / "entrega"
    dest = deliver / name
    dest.parent.mkdir(parents=True)
    if existing:
        dest.write_bytes(b"entrega anterior")
    monkeypatch.setattr(ops, "SANITIZE", True)

    def boom(p):
        raise RuntimeError("fallo provocado")
    monkeypatch.setattr(ops, "_sanitize_av", boom)
    with pytest.raises(RuntimeError, match="Limpieza de metadatos"):
        _hashing(ops.remux)(str(dirty), dest)
    assert (dest.read_bytes() == b"entrega anterior") if existing else not dest.exists()
    left = sorted(p.relative_to(deliver).as_posix() for p in deliver.rglob("*") if p.is_file())
    assert left == ([name] if existing else [])


@pytest.mark.parametrize("name", ["100%.mp4", "Caso 50%/salida.mp4"])
@pytest.mark.parametrize("existing", [False, True])
def test_1_percent_paths_published_clean(tmp_path, dirty, monkeypatch, name, existing):
    from visorpericial import operations as ops
    from visorpericial.dialogs.ops_dialogs import _hashing
    deliver = tmp_path / "entrega"
    dest = deliver / name
    dest.parent.mkdir(parents=True)
    if existing:
        dest.write_bytes(b"entrega anterior")
    monkeypatch.setattr(ops, "SANITIZE", True)
    res = _hashing(ops.remux)(str(dirty), dest)
    t = _tags(dest)
    assert "title" not in t and not any(k.startswith("location") for k in t)
    assert res.sanitized and res.hashes[str(dest)] == _sha(dest)
    assert sorted(p.name for p in dest.parent.iterdir()) == [dest.name]


@pytest.mark.parametrize("name", ["100%.mp4", "Caso 50%/salida.mp4"])
def test_1_percent_paths_cancel_keeps_destination(tmp_path, dirty, name):
    from visorpericial import operations as ops
    dest = tmp_path / "entrega" / name
    dest.parent.mkdir(parents=True)
    dest.write_bytes(b"entrega anterior")
    with pytest.raises(RuntimeError, match="cancelada"):
        ops.remux(str(dirty), dest, cancelled=lambda: True)
    assert dest.read_bytes() == b"entrega anterior"
    assert sorted(p.name for p in dest.parent.iterdir()) == [dest.name]


@pytest.mark.parametrize("existing", [False, True])
def test_1_no_temp_means_no_ffmpeg(tmp_path, dirty, monkeypatch, existing):
    """Si no se puede reservar el temporal, no se ejecuta FFmpeg sobre el destino final."""
    import tempfile
    from visorpericial import operations as ops
    dest = tmp_path / "entrega" / "copia.mp4"
    dest.parent.mkdir()
    if existing:
        dest.write_bytes(b"entrega anterior")
    monkeypatch.setattr(ops, "SANITIZE", True)

    def no_space(*a, **k):
        raise OSError(28, "No queda espacio")
    monkeypatch.setattr(tempfile, "mkstemp", no_space)
    monkeypatch.setattr(tempfile, "mkdtemp", no_space)
    launched = []
    real_popen = ops.tools.popen
    monkeypatch.setattr(ops.tools, "popen", lambda cmd, **k: launched.append(cmd) or real_popen(cmd, **k))
    from visorpericial.dialogs.ops_dialogs import _hashing
    with pytest.raises(RuntimeError, match="temporal"):
        _hashing(ops.remux)(str(dirty), dest)
    assert launched == []
    assert (dest.read_bytes() == b"entrega anterior") if existing else not dest.exists()


def test_1_unclean_bytes_never_in_delivery_folder(tmp_path, dirty, monkeypatch):
    """La copia sin limpiar se escribe y se limpia fuera de la carpeta de entrega (puede estar sincronizada)."""
    from visorpericial import operations as ops
    from visorpericial.dialogs.ops_dialogs import _hashing
    deliver = tmp_path / "entrega"
    deliver.mkdir()
    dest = deliver / "copia.mp4"
    monkeypatch.setattr(ops, "SANITIZE", True)
    seen = []
    real = ops._clean_in_place

    def spy(tmp):
        seen.append((Path(tmp).parent, _dirty_files(deliver)))
        return real(tmp)
    monkeypatch.setattr(ops, "_clean_in_place", spy)
    _hashing(ops.remux)(str(dirty), dest)
    assert seen
    for parent, dirty_there in seen:
        assert deliver not in (parent, *parent.parents)
        assert dirty_there == []
    assert _dirty_files(tmp_path / "entrega") == []


def test_1_image_sequence_still_works(tmp_path, dirty):
    from visorpericial import operations as ops
    out = tmp_path / "50% fotogramas"
    out.mkdir()
    ops.run_ffmpeg(["-i", str(dirty), "-frames:v", "3", str(out / "f_%06d.png")])
    assert sorted(p.name for p in out.iterdir()) == ["f_000001.png", "f_000002.png", "f_000003.png"]


def test_1_output_kinds():
    from visorpericial import operations as ops
    k = ops._ff_output_kind
    assert k(["-i", "a", "-f", "null", "-"])[0] == "pipe"
    assert k(["-i", "a", "pipe:1"])[0] == "pipe"
    assert k(["-i", "a", os.devnull])[0] == "null"
    assert k(["-i", "a", "/x/f_%06d.png"])[0] == "sequence"
    assert k(["-i", "a", "/x/100%.mp4"])[0] == "file"
    assert k(["-i", "a", "/Caso 50%/salida.mp4"])[0] == "file"
    assert k(["-i", "a", "/x/informe%d.mp4"])[0] == "file"  # el muxer MP4 no numera: es un nombre literal


# 2 · cada elemento de un lote se atribuye a los bytes que se procesaron y a los que se entregaron
def _hook_ffmpeg(monkeypatch, when_input, action):
    """Ejecuta `action()` justo antes de lanzar el FFmpeg principal cuyo origen es `when_input`."""
    from visorpericial import operations as ops
    real = ops.tools.popen
    fired = []

    def popen(cmd, **k):
        if not fired and str(when_input) in cmd:
            fired.append(1)
            action()
        return real(cmd, **k)
    monkeypatch.setattr(ops.tools, "popen", popen)
    return fired


@pytest.mark.parametrize("which", ["remux", "encode"])
def test_2_source_swapped_before_ffmpeg_reads_it(monkeypatch, tmp_path, which):
    from visorpericial.dialogs.tools_dialogs import BatchEncodeDialog, BatchRemuxDialog
    src = _clip(tmp_path / "origen" / "a.mp4", gps=False)
    other = _clip(tmp_path / "otro" / "a.mp4", src="smptebars", gps=False)
    h0 = _sha(src)
    fired = _hook_ffmpeg(monkeypatch, src, lambda: os.replace(other, src))
    cls = BatchRemuxDialog if which == "remux" else BatchEncodeDialog
    (done, errors), out_dir = _run_batch(monkeypatch, tmp_path, cls, [src], False)
    assert fired and _sha(src) != h0
    # o no se publica, o no se atribuye a la versión que ya no es la procesada
    assert done == [] and len(errors) == 1 and "original cambió" in errors[0]
    assert list(out_dir.iterdir()) == []


@pytest.mark.parametrize("which", ["remux", "encode"])
@pytest.mark.parametrize("how", ["replace", "in_place"])
def test_2_output_swapped_while_next_item_runs(monkeypatch, tmp_path, which, how):
    """La salida de «a» se sustituye (mismo tamaño y fecha) mientras se procesa «b»: no se registra como
    limpia ni con la huella del archivo nuevo, y no se borra."""
    from visorpericial.dialogs.tools_dialogs import BatchEncodeDialog, BatchRemuxDialog
    a = _clip(tmp_path / "origen" / "a.mp4")
    b = _clip(tmp_path / "origen" / "b.mp4", src="smptebars")
    state = {}

    def swap():
        out = next(p for p in (tmp_path).glob("salida_*/a*.mp4"))
        st = out.stat()
        data = bytearray(out.read_bytes())
        data[len(data) // 2] ^= 0xFF  # mismo tamaño, contenido distinto
        if how == "replace":
            fake = out.with_name(".ajeno")
            fake.write_bytes(bytes(data))
            os.replace(fake, out)
        else:
            with open(out, "r+b") as f:
                f.write(bytes(data))
        os.utime(out, ns=(st.st_atime_ns, st.st_mtime_ns))  # misma fecha
        state["out"], state["sha"] = out, _sha(out)
    _hook_ffmpeg(monkeypatch, b, swap)
    cls = BatchRemuxDialog if which == "remux" else BatchEncodeDialog
    (done, errors), out_dir = _run_batch(monkeypatch, tmp_path, cls, [a, b], True)
    out = state["out"]
    assert out.exists() and _sha(out) == state["sha"]  # no se borra
    ra = next(r for f, r in done if Path(f).name == "a.mp4") if any(Path(f).name == "a.mp4" for f, r in done) else None
    if ra is not None:
        assert not ra.sanitized
        assert (ra.hashes or {}).get(str(out)) != state["sha"]
    assert any(e.startswith("a.mp4") and "modific" in e for e in errors)
    rb = next(r for f, r in done if Path(f).name == "b.mp4")
    assert rb.sanitized and rb.hashes[rb.outputs[0]] == _sha(rb.outputs[0])


def test_2_log_uses_recorded_hashes(monkeypatch, tmp_path):
    """El registro usa las huellas tomadas al publicar; no vuelve a leer las salidas."""
    from visorpericial import jobs, operations as ops
    from visorpericial.dialogs import tools_dialogs
    out = tmp_path / "copia.mp4"
    out.write_bytes(b"x")
    res = ops.Result([str(out)], ["ffmpeg"])
    res.hashes = {}
    res.unverified = [str(out)]
    res.src_hashes = {"orig.mp4": "abc"}
    monkeypatch.setattr(tools_dialogs, "sha256", lambda p: pytest.fail(f"se volvió a leer {p}"))
    logged = {}

    class Case:
        def log(self, action, **k):
            logged.update(k)
    monkeypatch.setattr(jobs, "start", lambda fn, on_done=None, **k: on_done(fn()))
    tools_dialogs._log_many(Case(), "Prueba", res, ["orig.mp4"])
    assert logged["entrada_sha256"] == "abc"
    assert logged["salidas"][0]["sha256"] is None and "sin verificar" in logged["salidas"][0]["estado"]


# 3 · la huella se toma antes de publicar, y lo que aparece en el destino mientras tanto no se pisa
@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("sanitize", [False, True])
def test_3_hash_failure_keeps_previous_destination(tmp_path, dirty, monkeypatch, existing, sanitize):
    from visorpericial import operations as ops
    from visorpericial.dialogs.ops_dialogs import _hashing
    dest = tmp_path / "entrega" / "copia.mp4"
    dest.parent.mkdir()
    if existing:
        dest.write_bytes(b"entrega anterior")
    monkeypatch.setattr(ops, "SANITIZE", sanitize)

    def boom(*a, **k):
        raise OSError(5, "Error de lectura provocado")
    monkeypatch.setattr(hashlib, "sha256", boom)
    with pytest.raises(Exception):
        _hashing(ops.remux)(str(dirty), dest)
    assert (dest.read_bytes() == b"entrega anterior") if existing else not dest.exists()
    assert sorted(p.name for p in dest.parent.iterdir()) == (["copia.mp4"] if existing else [])


def _hook_publish(monkeypatch, dest, action):
    """Ejecuta `action()` en el último instante antes de publicar `dest` (la comprobación de destino)."""
    from visorpericial.services import guard
    real = guard.check_dest
    fired = []

    def hook(d, *a, **k):
        if Path(str(d)) == Path(dest) and not fired:
            fired.append(1)
            action()
        return real(d, *a, **k)
    monkeypatch.setattr(guard, "check_dest", hook)
    return fired


@pytest.mark.parametrize("no_link", [False, True])
@pytest.mark.parametrize("sanitize", [False, True])
def test_3_foreign_file_at_new_destination_is_not_overwritten(tmp_path, dirty, monkeypatch, no_link, sanitize):
    from visorpericial import operations as ops
    from visorpericial.dialogs.ops_dialogs import _hashing
    dest = tmp_path / "entrega" / "copia.mp4"
    dest.parent.mkdir()
    monkeypatch.setattr(ops, "SANITIZE", sanitize)
    if no_link:  # volúmenes sin enlaces duros (FAT, exFAT, algunos de red)
        def nolink(*a, **k):
            raise OSError(1, "Operación no permitida")
        monkeypatch.setattr(ops.os, "link", nolink)
    fired = _hook_publish(monkeypatch, dest, lambda: dest.write_bytes(b"archivo ajeno"))
    with pytest.raises(RuntimeError, match="no se ha sobrescrito"):
        _hashing(ops.remux)(str(dirty), dest)
    assert fired and dest.read_bytes() == b"archivo ajeno"
    assert sorted(p.name for p in dest.parent.iterdir()) == ["copia.mp4"]


def test_3_existing_destination_changed_is_not_replaced(tmp_path, dirty, monkeypatch):
    from visorpericial import operations as ops
    from visorpericial.dialogs.ops_dialogs import _hashing
    dest = tmp_path / "entrega" / "copia.mp4"
    dest.parent.mkdir()
    dest.write_bytes(b"entrega anterior")

    def change():
        tmp = dest.with_name(".otro")
        tmp.write_bytes(b"version de otro trabajo")
        os.replace(tmp, dest)
    _hook_publish(monkeypatch, dest, change)
    with pytest.raises(RuntimeError, match="cambió"):
        _hashing(ops.remux)(str(dirty), dest)
    assert dest.read_bytes() == b"version de otro trabajo"
    assert sorted(p.name for p in dest.parent.iterdir()) == ["copia.mp4"]


@pytest.mark.parametrize("existing", [False, True])
def test_3_two_jobs_same_destination(tmp_path, monkeypatch, existing):
    """Dos trabajos al mismo destino: gana el primero que publica, el otro falla y nada queda mal atribuido."""
    from visorpericial import operations as ops
    from visorpericial.dialogs.ops_dialogs import _hashing
    a = _clip(tmp_path / "origen" / "a.mp4", gps=False)
    b = _clip(tmp_path / "origen" / "b.mp4", src="smptebars", gps=False)
    dest = tmp_path / "entrega" / "copia.mp4"
    dest.parent.mkdir()
    if existing:
        dest.write_bytes(b"entrega anterior")
    other = {}

    def run_b():
        other["res"] = _hashing(ops.remux)(str(b), dest)
    _hook_publish(monkeypatch, dest, run_b)
    with pytest.raises(RuntimeError):
        _hashing(ops.remux)(str(a), dest)
    rb = other["res"]
    assert rb.hashes[str(dest)] == _sha(dest)
    assert sorted(p.name for p in dest.parent.iterdir()) == ["copia.mp4"]


@pytest.mark.skipif(not shutil.which("exiftool"), reason="sin ExifTool")
def test_1_frame_sequence_cleaned_outside_delivery(tmp_path, dirty, monkeypatch):
    """Los fotogramas de un tramo también se limpian fuera de la entrega y se publican con su huella."""
    from visorpericial import operations as ops
    from visorpericial.dialogs.ops_dialogs import _hashing
    deliver = tmp_path / "entrega 50%"
    deliver.mkdir()
    monkeypatch.setattr(ops, "SANITIZE", True)
    parents = []
    real = ops._clean_in_place
    monkeypatch.setattr(ops, "_clean_in_place", lambda p: parents.append(Path(p).parent) or real(p))
    real_dir = ops._sanitize_dir  # 0.12.0: una sola llamada a ExifTool para toda la secuencia (R-04)
    monkeypatch.setattr(ops, "_sanitize_dir", lambda d, e: parents.append(Path(d)) or real_dir(d, e))
    monkeypatch.setattr(ops, "sanitize_result", lambda r: pytest.fail("limpieza después de publicar"))
    res = _hashing(ops.export_sequence)(str(dirty), deliver, "img", ".jpg", 0.0, 0.1, 0, 0.04, count=3)
    assert len(res.outputs) == 3 and res.sanitized
    assert parents and all(deliver not in (p, *p.parents) for p in parents)
    assert all(res.hashes[o] == _sha(o) for o in res.outputs)
    assert sorted(p.name for p in deliver.iterdir()) == sorted(Path(o).name for o in res.outputs)


# 5 · diagnóstico: memoria actual (o marcada como pico), primera imagen del archivo recién abierto y 2 primeros s.
# Sin pantalla no se pinta nada: el reproductor se simula (qué archivo tiene cargado y sus contadores)
def _fake_player(monkeypatch, loaded: str):
    from visorpericial.services import diag
    vals = {"path": loaded, "width": 160, "frame-drop-count": 3, "decoder-frame-drop-count": 1}
    monkeypatch.setattr(diag, "_prop", lambda p, n: vals.get(n))
    return vals


def test_5_diag_memory_label_and_first_seconds(win, tmp_path, monkeypatch):
    import json
    from visorpericial.services import diag
    w, app, tmp = win
    d = w.diag
    d.folder = tmp_path / "diag"
    d.set_enabled(True)
    d.on_load("/caso/a.mp4", w.view)
    w.view.loaded_path = "/caso/a.mp4"
    vals = _fake_player(monkeypatch, "/caso/a.mp4")
    d._swapped(w.view)
    assert d._t0 is None and d._last[:2] == (3, 1)  # referencia: la primera imagen, no el primer tic
    vals["frame-drop-count"] = 5
    monkeypatch.setattr(type(w.p), "pause", property(lambda s: False), raising=False)
    monkeypatch.setattr(type(w.p), "idle_active", property(lambda s: False), raising=False)
    monkeypatch.setattr(diag, "memory_mib", lambda: (123.4, "pico"))
    d._tick()
    d.set_enabled(False)
    lines = [json.loads(x) for f in (tmp_path / "diag").iterdir() for x in f.read_text().splitlines()]
    first = [x for x in lines if x["evento"] == "primera_imagen"]
    rep = [x for x in lines if x["evento"] == "reproduccion"]
    assert len(first) == 1 and len(rep) == 1
    assert rep[0]["descartes_salida"] == 2 and rep[0]["memoria_pico_mib"] == 123.4 and "memoria_mib" not in rep[0]
    assert "/caso" not in json.dumps(lines)


def test_5_diag_first_frame_ignores_other_file(win, tmp_path, monkeypatch):
    w, app, tmp = win
    d = w.diag
    d.folder = tmp_path / "diag"
    d.set_enabled(True)
    d.on_load("/caso/b.mp4", w.view)
    w.view.loaded_path = "/caso/b.mp4"
    _fake_player(monkeypatch, "/caso/a.mp4")  # aún se ve el archivo anterior
    d._swapped(w.view)
    d.set_enabled(False)
    assert d._t0 is not None and d._last is None
