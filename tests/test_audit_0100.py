"""Auditoría de la 0.10.0: cada prueba reproduce un hallazgo y fallaba antes del arreglo."""
from __future__ import annotations

import json
import os

import pytest
from PIL import Image

import test_f4
from visorpericial.annotations.commands import snapshot
from visorpericial.annotations.model import Mark

editor = test_f4.editor  # fixture del editor
_export = test_f4._export


# ---------------------------------------------------------------- 01 · destinos protegidos
def test_01_contact_sheet_refuses_source_as_destination(tmp_path):
    from visorpericial.services.contact_sheet import Sample, build
    p = tmp_path / "original.png"
    Image.new("RGB", (90, 60), "blue").save(p)
    before = p.read_bytes()
    with pytest.raises((ValueError, RuntimeError)):
        build([Sample(str(p), None, p.name)], p)
    assert p.read_bytes() == before


def test_01_guard_aliases_and_known_originals(tmp_path):
    from visorpericial.services import guard
    o = tmp_path / "o.png"
    Image.new("RGB", (4, 4)).save(o)
    hard = tmp_path / "duro.png"
    os.link(o, hard)
    sym = tmp_path / "simbolico.png"
    sym.symlink_to(o)
    for d in (o, hard, sym, tmp_path / "." / "o.png"):
        with pytest.raises(ValueError):
            guard.check_dest(d, [str(o)], include_known=False)
    other = tmp_path / "otra_de_la_lista.jpg"
    Image.new("RGB", (4, 4)).save(other)
    fn = lambda: [str(other)]  # noqa: E731
    guard.add_provider(fn)
    try:
        with pytest.raises(ValueError):  # otra foto abierta o de la lista, no la de la operación
            guard.check_dest(other, [str(o)])
    finally:
        guard.remove_provider(fn)
    guard.check_dest(tmp_path / "nuevo.png", [str(o)])  # un destino nuevo sí


# ---------------------------------------------------------------- 02 · huella completa del origen
def test_02_replaced_photo_same_stat_is_rejected(tmp_path):
    from visorpericial.hashing import file_sig, sha256
    from visorpericial.services.capture import Selection, capture
    p = tmp_path / "a.bmp"
    Image.new("RGB", (1400, 900), "red").save(p)
    st = p.stat()
    s = str(p)
    sel = Selection("photo", s, file_sig(s), sha256(s), str(tmp_path))
    with Image.open(p) as original:
        im = original.convert("RGB")
    im.putpixel((200, 200), (0, 0, 255))
    im.save(p)
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert file_sig(s) == sel.sig and sha256(s) != sel.sha
    with pytest.raises((ValueError, RuntimeError)):
        capture(sel, tmp_path / "work")


def test_02_video_same_stat_is_rejected(tmp_path):
    from visorpericial.hashing import file_sig
    from visorpericial.services.capture import SourceMismatch, verify_source
    p = tmp_path / "v.mp4"
    p.write_bytes(b"x" * 1000)
    st = p.stat()
    sig = file_sig(str(p))
    p.write_bytes(b"y" * 1000)
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
    with pytest.raises(SourceMismatch):
        verify_source(str(p), sig, "0" * 64)


def test_02_editor_export_refuses_changed_source(editor):
    ed, app, tmp, host = editor
    src = ed.sel.src
    st = os.stat(src)
    im = Image.open(src).convert("RGB")
    im.putpixel((5, 5), (1, 2, 3))
    im.save(src)
    os.utime(src, ns=(st.st_atime_ns, st.st_mtime_ns))
    ed.add_mark(Mark("rect", [[0.1, 0.1], [0.3, 0.3]]), snapshot(ed), "r")
    job = ed._export_job({"profile": "rapida", "content": "todo", "area": "completa", "fmt": "PNG", "quality": 95,
                          "stamp": False, "stamp_pos": "abajo", "protected": False}, tmp / "x.png")
    with pytest.raises(RuntimeError):
        job()
    assert not (tmp / "x.png").exists() and not (tmp / "x.png.txt").exists()


# ---------------------------------------------------------------- 04 · publicar solo lo verificado
def test_04_failed_verification_keeps_previous_destination(tmp_path):
    from visorpericial.services import export_bundle as EB
    dest = tmp_path / "salida.png"
    Image.new("RGB", (10, 10), (0, 255, 0)).save(dest)
    before = dest.read_bytes()

    def bad(_p):
        raise RuntimeError("cubierta incompleta")
    with pytest.raises(RuntimeError):
        EB.publish(Image.new("RGB", (10, 10), (255, 0, 0)), dest, verify=bad)
    assert dest.read_bytes() == before
    with pytest.raises(ZeroDivisionError):  # fallo en la ficha: tampoco queda la imagen nueva
        EB.publish(Image.new("RGB", (10, 10), (255, 0, 0)), dest, sidecar=lambda d, c: 1 / 0)
    assert dest.read_bytes() == before
    with pytest.raises(RuntimeError):  # el origen cambia en el último momento
        EB.publish(Image.new("RGB", (10, 10), (255, 0, 0)), dest,
                   before_commit=lambda: (_ for _ in ()).throw(RuntimeError("origen cambiado")))
    assert dest.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["salida.png"]  # ni temporales ni copias
    pub = EB.publish(Image.new("RGB", (10, 10), (255, 0, 0)), dest, sidecar=lambda d, c: f"SHA {d}\n")
    assert dest.read_bytes() != before and open(pub.sidecar).read().startswith("SHA ")


# ---------------------------------------------------------------- 03 · cubiertas efectivas
def test_03_ellipse_is_verified_and_hidden_mask_blocks(editor):
    ed, app, tmp, host = editor
    ell = Mark("mask", [[100 / 400, 200 / 300], [200 / 400, 240 / 300]])
    ell.style["mask_shape"] = "ellipse"
    ed.add_mark(ell, snapshot(ed), "e")
    o = {"profile": "protegido", "content": "todo", "area": "completa", "fmt": "PNG", "quality": 95,
         "stamp": False, "stamp_pos": "abajo", "protected": True}
    assert ed.protected_problem(o) is None
    _export(ed, app, tmp / "elipse.png", profile="protegido", protected=True)
    e = host.case.entries()[-1]
    assert any("elíptica" in c for c in e["detalles"]["comprobaciones"])
    # una cubierta oculta (aunque otra esté visible) impide compartir
    rect = Mark("mask", [[0.0, 0.0], [0.1, 0.1]])
    ed.add_mark(rect, snapshot(ed), "r")
    ed.toggle_attr(ell.id, "visible")
    assert "desactivada" in ed.protected_problem(o)
    with pytest.raises(RuntimeError):
        ed._export_job(o, tmp / "no.png")
    # solo pixelado: no cuenta como protección
    ed.toggle_attr(ell.id, "visible")
    for m in list(ed.doc.marks):
        m.kind = "pixelate"
    assert "cubierta" in ed.protected_problem(o)


def test_03_verify_cover_checks_ellipse_shape(tmp_path):
    from PIL import ImageDraw

    from visorpericial.services import export_bundle as EB
    img = Image.new("RGB", (40, 40), (255, 255, 255))
    shape = Image.new("L", (20, 20), 0)
    ImageDraw.Draw(shape).ellipse((0, 0, 19, 19), fill=255)
    img.paste((0, 0, 0), (10, 10, 30, 30), shape)
    p = tmp_path / "e.png"
    img.save(p)
    assert EB.verify_cover(str(p), [(10, 10, 30, 30)], [(0, 0, 0)], shapes=[shape]) == []
    img.putpixel((20, 20), (250, 250, 250))  # un píxel dentro de la elipse sin tapar
    img.save(p)
    assert EB.verify_cover(str(p), [(10, 10, 30, 30)], [(0, 0, 0)], shapes=[shape]) == [0]


# ---------------------------------------------------------------- 05 · ficha y registro dicen lo aplicado
def test_05_clean_export_declares_no_marks(editor, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    ed, app, tmp, host = editor
    ed.add_mark(Mark("mask", [[0.25, 0.66], [0.5, 0.8]]), snapshot(ed), "m")
    ed.add_mark(Mark("arrow", [[0.1, 0.1], [0.4, 0.4]]), snapshot(ed), "a")
    ed.doc.image["brightness"] = 20
    _export(ed, app, tmp / "limpia.png", profile="evidencia", content="limpia")
    e = host.case.entries()[-1]["detalles"]
    assert e["marcas"] == {} and e["ocultaciones"] == 0 and e["ajustes_editor"] == "no aplicados"
    txt = (tmp / "limpia.png.txt").read_text(encoding="utf-8")
    assert "con marcas" not in txt and "evidencia limpia" in txt
    _export(ed, app, tmp / "solo.png", content="correcciones")
    e = host.case.entries()[-1]["detalles"]
    assert e["marcas"] == {"mask": 1} and e["ocultaciones"] == 1  # la ocultación sí se conserva
    _export(ed, app, tmp / "marcas.png", content="marcas")
    e = host.case.entries()[-1]["detalles"]
    assert e["ajustes_editor"] == "no aplicados" and e["filtros_visor"] == []


# ---------------------------------------------------------------- 08 · nada identificativo al compartir
def test_08_protected_has_no_stamp_and_neutral_name(editor):
    ed, app, tmp, host = editor
    ed.add_mark(Mark("mask", [[0.25, 0.66], [0.5, 0.8]]), snapshot(ed), "m")
    ed.stamp_rows = lambda o: [("Caso", "SECRETO")]
    o = {"profile": "protegido", "content": "todo", "area": "completa", "fmt": "PNG", "quality": 95,
         "stamp": True, "stamp_pos": "abajo", "protected": True}
    with pytest.raises(RuntimeError):
        ed._export_job(o, tmp / "p.png")
    assert ed.suggested_name(o) == "imagen_protegida.png"
    from visorpericial.dialogs.annotate_dialog import ExportDialog
    dlg = ExportDialog(ed)
    dlg.profile.setCurrentIndex(dlg.profile.findData("protegido"))
    assert not dlg.stamp.isEnabled() and not dlg.options()["stamp"]
    # en los demás perfiles la vista previa lleva los datos reales y el tamaño final incluye la banda
    dlg.profile.setCurrentIndex(dlg.profile.findData("informe"))
    img, (w, h) = ed.export_preview(dlg.options())
    assert h > 300
    dlg.deleteLater()


# ---------------------------------------------------------------- 14 · deshacer tras guardar
def test_14_undo_after_saved_draft_is_dirty(editor):
    ed, app, tmp, host = editor
    ed.add_mark(Mark("mask", [[.25, .66], [.50, .81]]), snapshot(ed), "Cubrir")
    assert ed.save_draft()
    assert not ed.has_changes()
    ed.undo.undo()
    assert ed.has_changes()
    ed.undo.redo()
    assert not ed.has_changes()
    d = json.loads(ed.draft_path().read_text(encoding="utf-8"))
    assert len(d["objects"]) == 1
