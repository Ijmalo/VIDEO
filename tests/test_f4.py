"""F4: editor completo. A09 (mover, color, duplicar, bloquear, ocultar, orden, deshacer, borrador),
A11/A12 (compartir protegido, máscara desactivada, evidencia limpia), A13 (datos impresos) y formas."""
from __future__ import annotations

import json
import time

import pytest
from PIL import Image

from visorpericial.annotations import geometry as G
from visorpericial.annotations import render as R
from visorpericial.annotations.commands import snapshot
from visorpericial.annotations.model import KINDS, Mark


@pytest.fixture()
def editor(tmp_path, monkeypatch):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication, QWidget
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    from visorpericial.custody import CaseFolder
    from visorpericial.dialogs.annotate_dialog import MarksEditor
    from visorpericial.services.capture import Selection, capture

    class Host(QWidget):
        def __init__(self):
            super().__init__()
            self.settings = QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat)
            self.case = CaseFolder(tmp_path / "caso")
            self.marks_editor = None
            self.resize(1200, 800)

    host = Host()
    src = tmp_path / "foto.png"
    im = Image.new("RGB", (400, 300), (120, 140, 160))
    for x in range(100, 200):  # «matrícula» con patrón
        for y in range(200, 240):
            im.putpixel((x, y), (255, 255, 255) if (x // 4 + y // 4) % 2 else (10, 10, 10))
    im.save(src)
    sel = Selection("photo", str(src), None, None, str(host.case.root), view_path=str(src))
    work = tmp_path / "work"
    cap = capture(sel, work)
    ed = MarksEditor(host, sel, cap, work)
    # el borrador va a la configuración aislada de la prueba
    monkeypatch.setattr(type(ed), "draft_path", lambda self: tmp_path / "borradores" / f"{self.sel.key()}.json")
    yield ed, app, tmp_path, host
    ed.undo.setClean()
    ed._merged_dirty = False
    ed.close()


def _wait(app, cond, t=30):
    t0 = time.time()
    while not cond() and time.time() - t0 < t:
        app.processEvents()
        time.sleep(0.01)
    assert cond()


def _export(ed, app, out, **kw):
    o = {"profile": "personalizado", "content": "todo", "area": "completa", "fmt": "PNG", "quality": 95,
         "stamp": False, "stamp_pos": "abajo", "protected": False}
    o.update(kw)
    ed._last_export = None
    ed.export_copy(o, out)
    _wait(app, lambda: ed._last_export == str(out))
    return Image.open(out).convert("RGB")


def test_a09_layers_undo_and_draft(editor):
    ed, app, tmp, host = editor
    arrow = Mark("curve_arrow", [[0.1, 0.1], [0.6, 0.5]], ctrl=[0.4, 0.05])
    text = Mark("text", [[0.5, 0.7]], text="Punto de contacto")
    ed.add_mark(arrow, snapshot(ed), "a")
    ed.add_mark(text, snapshot(ed), "t")
    ed.select(arrow.id)
    ed.nudge(5, 0)
    ed.set_style("color", "#FF3B30")
    ed.duplicate_selected()
    dup = ed.selected()
    assert dup.id != arrow.id and len(ed.doc.marks) == 3
    ed.toggle_attr(dup.id, "locked")
    ed.delete_selected()
    assert len(ed.doc.marks) == 3  # bloqueada: no se borra
    ed.toggle_attr(dup.id, "locked")
    ed.toggle_attr(dup.id, "visible")
    ed.select(text.id)
    ed.reorder(-10**6)
    assert ed.doc.marks[0].id == text.id
    geom = [m.to_dict() for m in ed.doc.marks]
    n = ed.undo.count()
    for _ in range(n):
        ed.undo.undo()
    assert ed.doc.marks == []
    for _ in range(n):
        ed.undo.redo()
    assert [m.to_dict() for m in ed.doc.marks] == geom
    # la oculta no se imprime; tiradores y guías tampoco
    out = _export(ed, app, tmp / "a09.png")
    clean = R.qimage_to_pil(R.compose(Image.open(ed.cap.corrected), None, [m for m in ed.doc.marks if m.visible],
                                      ed.export_map("completa")))
    assert out.tobytes() == clean.tobytes()
    # borrador: guardar, cerrar y reabrir → misma geometría y capas
    assert ed.save_draft()
    d = json.loads(ed.draft_path().read_text(encoding="utf-8"))
    assert [o["id"] for o in d["objects"]] == [m.id for m in ed.doc.marks]
    from visorpericial.annotations.model import MarkDoc
    assert [m.to_dict() for m in MarkDoc.from_dict(d).marks] == geom


def test_a11_protected_cover_and_a12_warnings(editor):
    ed, app, tmp, host = editor
    mask = Mark("mask", [[100 / 400, 200 / 300], [200 / 400, 240 / 300]])
    ed.add_mark(mask, snapshot(ed), "m")
    ed.add_mark(Mark("arrow", [[0.1, 0.9], [0.4, 0.7]]), snapshot(ed), "a")  # pasa por encima de la cubierta
    ed.rotate(90)
    out = _export(ed, app, tmp / "prot.png", profile="protegido", protected=True)
    mp = ed.export_map("completa")
    box = R.privacy_box(mask, mp, *out.size)
    region = out.crop(box)
    # ni un solo píxel blanco del patrón asoma, bordes incluidos
    raw = region.tobytes()
    assert not any(raw[i:i + 3] == b"\xff\xff\xff" for i in range(0, len(raw), 3))
    assert not (tmp / "prot.png.txt").exists()
    assert not Image.open(tmp / "prot.png").getexif()  # sin EXIF
    e = host.case.entries()[-1]
    assert any("cubierta" in c for c in e["detalles"]["comprobaciones"])
    # A12: con la máscara desactivada la exportación protegida no se permite
    from visorpericial.dialogs.annotate_dialog import ExportDialog
    ed.toggle_attr(mask.id, "visible")
    dlg = ExportDialog(ed)
    assert dlg.profile.currentData() != "protegido" or not dlg.ok.isEnabled()
    dlg.profile.setCurrentIndex(dlg.profile.findData("protegido"))
    assert not dlg.ok.isEnabled() and "desactivada" in dlg.warn.text()
    ed.toggle_attr(mask.id, "visible")
    dlg.profile.setCurrentIndex(dlg.profile.findData("evidencia"))
    assert "quedará visible" in dlg.warn.text()  # aviso explícito antes de una salida limpia
    dlg.deleteLater()


def test_a13_stamp_band_and_zone(editor):
    ed, app, tmp, host = editor
    ed.add_mark(Mark("rect", [[0.2, 0.2], [0.5, 0.5]]), snapshot(ed), "r")
    ed.stamp_rows = lambda o: [("Archivo", "foto.png"), ("Nota", "x" * 200)]
    out = _export(ed, app, tmp / "datos.png", stamp=True, stamp_pos="abajo")
    assert out.height > 300 and out.width == 400  # banda añadida fuera de la imagen, sin recortar
    ed.set_crop_from([0.25, 0.25], [0.75, 0.75], live=False)
    assert ed.area == "zona"
    out2 = _export(ed, app, tmp / "zona.png", area="zona")
    assert out2.size == (200, 150)
    # JPG con calidad explícita
    out3 = _export(ed, app, tmp / "c.jpg", fmt="JPG", quality=80)
    assert out3.size == (400, 300)


def test_all_kinds_render(qtbot=None):
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    base = Image.effect_noise((300, 200), 80).convert("RGB")
    mp = G.Mapping(300, 200, 0)
    for k in KINDS:
        pts = [[0.2, 0.2], [0.6, 0.7]] if k not in ("text", "stamp") else [[0.3, 0.3]]
        if k in ("polygon", "freehand", "highlighter"):
            pts = [[0.1, 0.1], [0.5, 0.2], [0.4, 0.6]]
        m = Mark(k, pts, ctrl=[0.5, 0.1] if k in ("curve", "curve_arrow") else None, text="E1")
        img = R.qimage_to_pil(R.compose(base, None, [m], mp))
        assert img.tobytes() != base.tobytes(), k
        assert R.hit(m, mp, mp.to_out(*pts[0]), 6) or k in ("text", "stamp", "callout"), k
