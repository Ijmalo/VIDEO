"""Auditoría de rendimiento de la 0.11.0 (18-12-2026). Integridad (P0) y comportamiento de la interfaz con muchos
archivos. Las mediciones de tiempo van aparte (scripts/bench); aquí solo hay límites holgados o recuentos."""
from __future__ import annotations

import os
import shutil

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
    real = os.replace

    def spy(a, b):
        if str(b) == str(dest):
            seen.append(_tags(a))  # lo que llega al destino, en el instante de publicarlo
        return real(a, b)
    monkeypatch.setattr(ops.os, "replace", spy)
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
    real_rep = os.replace

    def picky(p):
        if p.name.startswith(".vp_ff_") and "b" == getattr(picky, "cur", ""):
            raise RuntimeError("fallo provocado en b")
        return real_av(p)

    def spy(a, b):
        if Path(b).parent.name.startswith("salida") and not Path(b).name.startswith("."):
            published.append((Path(b).name, _tags(a)))
        return real_rep(a, b)
    from pathlib import Path
    real_remux = ops.remux

    def remux(src, out, **k):
        picky.cur = Path(src).stem
        return real_remux(src, out, **k)
    monkeypatch.setattr(ops, "_sanitize_av", picky)
    monkeypatch.setattr(ops, "remux", remux)
    monkeypatch.setattr(ops.os, "replace", spy)
    (done, errors), out_dir = _run_batch(monkeypatch, tmp_path, BatchRemuxDialog, files, True)
    assert [Path(f).stem for f, _r in done] == ["a", "c"]
    assert len(errors) == 1 and errors[0].startswith("b.mp4") and "Limpieza de metadatos" in errors[0]
    assert sorted(p.name for p in out_dir.iterdir()) == ["a.mp4", "c.mp4"]
    assert [n for n, _t in published] == ["a.mp4", "c.mp4"]
    assert all("title" not in t and "location" not in t for _n, t in published)
    assert all(r.sanitized for _f, r in done)
