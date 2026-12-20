"""Auditoría de la 0.10.0: cada prueba reproduce un hallazgo y fallaba antes del arreglo."""
from __future__ import annotations

import json
import os
from pathlib import Path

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


def test_01_guard_aliases_and_known_originals(tmp_path, requiere_enlaces_simbolicos):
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


# ---------------------------------------------------------------- 06 · marcadores con identidad incompatible
def test_06_marker_identity_mismatch_and_recovery(tmp_path):
    from visorpericial.library.markers import MarkerStore, TemporalMarker
    case = tmp_path / "caso"
    vid = case / "v.mp4"
    vid.parent.mkdir(parents=True)
    vid.write_bytes(b"x")
    st = MarkerStore(case)
    st.add(TemporalMarker(path=str(vid), t=1.0, ordinal=None, category="contacto", comment="nota del perito"))
    st.verify(str(vid), None, "sig1", False)
    # el archivo cambia antes de tener huella: no se le completa la huella nueva
    st.verify(str(vid), "nueva", "sig2", True, [0.0, 1.0])
    m = MarkerStore(case).items[0]
    assert m.mismatch and m.sha256 is None and m.ordinal is None and m.comment == "nota del perito"
    assert m.status().startswith("Identidad incompatible") and m.provisional
    # con huella: otra huella → incompatible; la huella correcta → se recupera
    st2 = MarkerStore(case)
    st2.items[0].mismatch, st2.items[0].sha256, st2.items[0].sig = None, "buena", "sig1"
    st2.verify(str(vid), "mala", "sig3", True, [0.0, 1.0])
    assert st2.items[0].mismatch and st2.items[0].ordinal is None
    st2.verify(str(vid), "buena", "sig4", True, [0.0, 1.0])
    assert st2.items[0].mismatch is None and st2.items[0].ordinal == 1


# ---------------------------------------------------------------- 07, 10, 11 · multicámara
class _Tasks:
    def __init__(self):
        self.pending = []

    def start(self, title, job, on_done=None, on_fail=None):
        self.pending.append((job, on_done, on_fail))

    def run(self, i=0):
        job, done, fail = self.pending.pop(i)
        try:
            r = job()
        except Exception as e:  # noqa: BLE001
            return fail(str(e)) if fail else None
        return done(r) if done else None


def _mc_win(tmp_path, a_path):
    from types import SimpleNamespace
    from visorpericial import media
    info = media.probe(a_path)
    idx = media.packet_index(a_path, info)
    case = tmp_path / "caso"
    case.mkdir(exist_ok=True)
    return SimpleNamespace(
        state=SimpleNamespace(path=a_path, index=idx, info=info),
        sha_of=lambda p: None, current_frame=lambda: 0, tasks=_Tasks(),
        files=SimpleNamespace(model=SimpleNamespace(entries=[])),
        case=SimpleNamespace(root=str(case), sub=lambda n: case / n, log=lambda *a, **k: None))


@pytest.fixture
def mcdlg(media_dir, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from visorpericial import jobs
    from visorpericial.dialogs.f7_dialogs import MultiCamDialog
    QApplication.instance() or QApplication([])
    started = []
    monkeypatch.setattr(jobs, "start", lambda job, on_done=None, on_fail=None: started.append((job, on_done, on_fail)))
    win = _mc_win(tmp_path, str(media_dir / "cfr.mp4"))
    from PySide6.QtWidgets import QWidget
    parent = QWidget()  # ventana mínima con lo que usa el diálogo
    for k, v in vars(win).items():
        setattr(parent, k, v)
    d = MultiCamDialog(parent)
    d._started = started
    yield d
    d.close()


def test_07_stale_b_load_and_extract_are_discarded(mcdlg, media_dir, tmp_path):
    import shutil
    d = mcdlg
    b1 = tmp_path / "b1.mp4"
    b2 = tmp_path / "b2.mkv"
    shutil.copy(media_dir / "frozen.mp4", b1)
    shutil.copy(media_dir / "vfr.mkv", b2)
    d.load_b(str(b1))
    d.load_b(str(b2))
    assert not d.exp_btn.isEnabled()  # exportar no se ofrece mientras se carga
    d.win.tasks.run(1)  # termina antes la segunda (la vigente)
    d.win.tasks.run(0)  # la primera llega tarde: se ignora
    assert Path(d.cams[1]["path"]).name == "b2.mkv" and d.exp_btn.isEnabled()
    # una extracción pedida para la cámara B anterior no entra en la caché de la nueva
    d.cams[1]["end"] = 99.0
    d._extract(1, 3)
    job, done, _f = d._started[-1]
    d.load_b(str(b1))
    d.win.tasks.run(0)
    done(job())
    assert not any(k[0] == 1 for k in d.cache)
    assert d.gen[1] == 3


def test_10_homonymous_files_do_not_share_sync(mcdlg, media_dir, tmp_path):
    import shutil
    d = mcdlg
    f1 = tmp_path / "c1" / "camara.mp4"
    f2 = tmp_path / "c2" / "camara.mp4"
    f1.parent.mkdir()
    f2.parent.mkdir()
    shutil.copy(media_dir / "frozen.mp4", f1)
    shutil.copy(media_dir / "vfr.mkv", f2)
    d.load_b(str(f1))
    d.win.tasks.run()
    d.linked.setChecked(False)
    d.a_slider.setValue(10)
    d.b_slider.setValue(5)
    assert d.add_pair()
    saved = json.loads((Path(d.win.case.root) / "sincronizacion.json").read_text(encoding="utf-8"))
    assert all("|" in k and ":" in k for k in saved)  # clave por huella y flujo
    d.load_b(str(f2))
    d.win.tasks.run()
    assert d.pairs == []  # el homónimo no hereda la sincronización
    # formato antiguo por nombre: solo si las huellas guardadas son las de estas cámaras
    p = Path(d.win.case.root) / "sincronizacion.json"
    p.write_text(json.dumps({d._legacy_key(): {"parejas": [[1.0, 2.0]], "a_sha256": "x", "b_sha256": "y"}}),
                 encoding="utf-8")
    d._load_sync()
    assert d.pairs == [] and "no se aplica" in d.sync_note
    p.write_text(json.dumps({d._legacy_key(): {"parejas": [[1.0, 2.0]], "a_sha256": d.cams[0]["sha"],
                                               "b_sha256": d.cams[1]["sha"]}}), encoding="utf-8")
    d._load_sync()
    assert d.pairs == [(1.0, 2.0)]
    # un fallo al guardar se dice
    p.write_text("{dañado", encoding="utf-8")
    assert not d._save_sync() and "No se guardó" in d.sync_note
    assert p.read_text(encoding="utf-8") == "{dañado"


def test_11_sync_rejects_impossible_and_coverage_end(mcdlg, media_dir, tmp_path):
    import shutil
    from visorpericial.services import multicam as MC
    with pytest.raises(MC.SyncError):
        MC.fit([(0.0, 2.0), (2.0, 0.0)])  # reloj hacia atrás
    with pytest.raises(MC.SyncError):
        MC.fit([(0.0, 0.0), (10.0, 12.0)])  # 20 % más rápido
    assert MC.frame_at([0.0, 0.04, 0.48], 0.70) is None  # tras un hueco final no se alarga el último
    assert MC.frame_at([0.0, 0.04, 0.48], 0.50, end=0.52) == 2
    assert MC.frame_at([0.0, 0.04, 0.48], 0.52, end=0.52) is None  # fin exclusivo
    end, ok = MC.coverage_end([0.0, 0.04, 0.08], 0.12)
    assert end == 0.12 and ok
    d = mcdlg
    b = tmp_path / "b.mp4"
    shutil.copy(media_dir / "frozen.mp4", b)
    d.load_b(str(b))
    d.win.tasks.run()
    d.linked.setChecked(False)
    d.a_slider.setValue(5)
    d.b_slider.setValue(5)
    assert d.add_pair()
    d.a_slider.setValue(40)
    d.b_slider.setValue(10)
    assert not d.add_pair() and d.sync["n"] == 1 and "descartada" in d.sync_note
    d._render()
    assert "t relativo" in d.caps[0].text() and "PTS" in d.caps[0].text()


# ---------------------------------------------------------------- 12 · hoja de contactos: pista y fuentes reales
def test_12_contact_sheet_uses_selected_stream_and_reports_sources(media_dir, tmp_path, monkeypatch):
    from visorpericial import tools
    from visorpericial.dialogs.f5_dialogs import ContactSheetDialog
    from visorpericial.services import contact_sheet as CS
    seen = []
    real = tools.run

    def spy(cmd, *a, **k):
        if "-map" in cmd:
            seen.append(cmd[cmd.index("-map") + 1])
        return real(cmd, *a, **k)
    monkeypatch.setattr(tools, "run", spy)
    v = str(media_dir / "cfr.mp4")
    res = CS.build([CS.Sample(v, 0.5, "a", 0), CS.Sample(v, 1.0, "a", 0)], tmp_path / "h.png")
    assert seen and all(m == "0:0" for m in seen)  # la pista elegida, no «0:v:0»
    assert res.sources == [{"archivo": v, "muestras": 2, "sin_imagen": 0, "pista": 0}]
    # modo lista: solo las entradas visibles; las inutilizables se anotan como omitidas
    omitted = []
    smp = ContactSheetDialog.list_samples([(v, "cfr.mp4", False, {}), (str(tmp_path / "no.mp4"), "no", False, {})],
                                          1.0, True, omitted)
    assert {s.src for s in smp} == {v} and omitted and omitted[0]["motivo"] == "no disponible"
    assert ContactSheetDialog.list_samples([(v, "cfr.mp4", False, {})], 1.0, probe=False) is None  # sin leer


def test_22_contact_sheet_pdf_is_built_page_by_page(media_dir, tmp_path, monkeypatch):
    from PIL import Image as PILImage
    from visorpericial.services import contact_sheet as CS
    calls = []
    orig = PILImage.Image.save

    def save(self, fp, format=None, **kw):
        if format == "PDF":
            calls.append(kw.get("append", False))
        return orig(self, fp, format, **kw)
    monkeypatch.setattr(PILImage.Image, "save", save)
    p = tmp_path / "f.png"
    PILImage.new("RGB", (64, 300), "red").save(p)  # vertical: se reduce, no se recorta
    res = CS.build([CS.Sample(str(p), None, "f")] * 40, tmp_path / "h.pdf", cols=3, fmt="PDF", thumb_w=200)
    assert len(calls) > 1 and calls[0] is False and all(calls[1:])  # cada página se añade al archivo
    assert (tmp_path / "h.pdf").read_bytes().count(b"/Type /Page\n") + \
        (tmp_path / "h.pdf").read_bytes().count(b"/Type /Page ") >= 2 and res.outputs


# ---------------------------------------------------------------- 13 · «Añadir marcas» con contexto
def test_13_marks_request_identity_and_expiry(monkeypatch):
    from types import MethodType, SimpleNamespace
    from PySide6.QtWidgets import QApplication, QMessageBox
    try:
        from visorpericial.mainwindow import MainWindow
    except OSError:
        pytest.skip("libmpv no disponible")
    QApplication.instance() or QApplication([])
    calls = []

    class Ed:
        def __init__(self, ordinal, changes=False):
            self.sel = SimpleNamespace(src="/v.mp4", kind="video", ordinal=ordinal, stream_index=0)
            self.changes = changes

        def raise_(self): calls.append("raise")
        def activateWindow(self): pass
        def has_changes(self): return self.changes
        def close(self): calls.append("close")
        def save_draft(self): calls.append("draft"); return True

    from PySide6.QtWidgets import QWidget
    w = QWidget()
    w.state = SimpleNamespace(path="/v.mp4", info={"streams": [{"index": 0, "codec_type": "video"}]})
    w.current_frame, w.case, w._gen = (lambda: 5), SimpleNamespace(root="/caso"), 1
    for n in ("_release_marks_editor", "_annot_token", "_annot_valid"):
        setattr(w, n, MethodType(getattr(MainWindow, n), w))
    w.marks_editor = Ed(5)
    assert not w._release_marks_editor() and calls == ["raise"]  # misma imagen: se trae al frente
    w.marks_editor = Ed(3)  # mismo archivo, OTRO fotograma, sin cambios: se cierra y se abre el nuevo
    calls.clear()
    assert w._release_marks_editor() and calls == ["close"] and w.marks_editor is None
    w.marks_editor = Ed(3, changes=True)  # con cambios: nunca se reutiliza ni se cierra sin decidir
    calls.clear()
    monkeypatch.setattr(QMessageBox, "exec", lambda self: 0)  # cancelar
    assert not w._release_marks_editor() and "close" not in calls and w.marks_editor is not None
    # la petición caduca si cambia el documento o el caso durante la espera
    w._annot_seq = 1
    w._annot_req = w._annot_token()
    assert w._annot_valid()
    w._gen = 2
    assert not w._annot_valid()


# ---------------------------------------------------------------- 15 · borradores por caso y nunca pisados
def test_15_draft_key_per_case_and_incompatible_kept(editor, monkeypatch):
    import dataclasses
    from PySide6.QtWidgets import QMessageBox
    ed = editor[0]
    other = dataclasses.replace(ed.sel, case_root=ed.sel.case_root + "_otro")
    assert other.key() != ed.sel.key() and other.key(legacy=True) == ed.sel.key(legacy=True)
    ed.add_mark(Mark("rect", [[0.1, 0.1], [0.3, 0.3]]), snapshot(ed), "r")
    assert ed.save_draft()
    p = ed.draft_path()
    raw = json.loads(p.read_text(encoding="utf-8"))
    raw["view"]["rotation"] = 90  # el borrador se hizo con otro giro de entrada
    p.write_text(json.dumps(raw), encoding="utf-8")
    assert ed.draft_problem(type(ed.doc).from_dict(raw)) == "otro giro de entrada"
    shown = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: shown.append(a[2]))
    ed._offer_draft()
    kept = [q for q in p.parent.iterdir() if "incompatible" in q.name]
    assert not p.exists() and len(kept) == 1 and json.loads(kept[0].read_text())["view"]["rotation"] == 90
    assert "otro giro" in shown[0]
    assert ed.save_draft() and len([q for q in p.parent.iterdir() if "incompatible" in q.name]) == 1
    # vídeo: otro PTS u otro desempate no se aplican
    vsel = dataclasses.replace(ed.sel, kind="video", ordinal=4, stream_index=0, pts=1.2, tie_skip=0)
    monkeypatch.setattr(ed, "sel", vsel)
    doc = type(ed.doc).from_dict(dict(raw, view={"rotation": 0}, frame=dict(
        vsel.frame_dict(), pts_seconds=1.24)))
    assert ed.draft_problem(doc) == "otro PTS"
    doc.frame = dict(vsel.frame_dict(), tie_ordinal=1)
    assert ed.draft_problem(doc) == "otro fotograma entre los de igual tiempo"
    doc.frame = vsel.frame_dict()
    assert ed.draft_problem(doc) is None


# ---------------------------------------------------------------- 16 · mediciones guardadas sin recálculo silencioso
def test_16_saved_measure_is_checked_not_recalculated():
    from visorpericial.services.measurements import Measurement, check_saved
    m = Measurement(path="/v.mp4", a=2, b=4, ta=0.08, tb=0.16, sha256="h")
    times = [0.0, 0.04, 0.08, 0.12, 0.16]
    assert check_saved(m, times, "h")["estado"] == "ok"
    assert check_saved(m, times, "otra")["estado"] == "huella"  # otro contenido: solo revisión
    moved = [0.0, 0.04, 0.0801, 0.12, 0.16]  # índice exacto con otro tiempo en A
    r = check_saved(m, moved, "h")
    assert r["estado"] == "tiempos" and abs(r["da"] - 0.0001) < 1e-9
    assert (m.ta, m.tb) == (0.08, 0.16)  # lo guardado no cambia
    assert check_saved(m, times[:3], "h")["estado"] == "indice"
    assert check_saved(m, times, None)["estado"] == "sin_huella"


# ---------------------------------------------------------------- 17 · intervalos atípicos con cadencia local
def test_17_atypical_interval_against_local_cadence():
    from visorpericial.services.measurements import evaluate, local_cadence
    times = [round(i * 0.04, 6) for i in range(30)]
    gap = times[:15] + [t + 0.2 for t in times[15:]]  # un hueco de 200 ms entre 14 y 15
    r = evaluate(gap, 14, 15)  # A y B a un solo intervalo: antes no se comparaba con nada
    assert any("atípico" in w for w in r["avisos"])
    assert not any("perdi" in w and "no prueba" not in w for w in r["avisos"])  # no inventa pérdidas
    assert abs(local_cadence(gap, 14, 15) - 0.04) < 1e-9
    assert not any("atípico" in w for w in evaluate(times, 3, 20)["avisos"])  # cadencia regular: sin aviso


# ---------------------------------------------------------------- 09 · manifiesto sin ambigüedad de raíz
def test_09_manifest_root_history_and_self_exclusion(tmp_path):
    import shutil
    from visorpericial.custody import CaseFolder
    from visorpericial.hashing import sha256
    from visorpericial.services import manifest
    case = CaseFolder(tmp_path / "caso")
    f = case.sub("fotogramas") / "f.png"
    Image.new("RGB", (8, 8), "red").save(f)
    case.log("Exportar", salidas=[{"archivo": str(f), "sha256": sha256(str(f))}])
    Image.new("RGB", (8, 8), "blue").save(f)  # se vuelve a exportar con el mismo nombre
    case.log("Exportar", salidas=[{"archivo": str(f), "sha256": sha256(str(f))}, {"archivo": str(tmp_path / "x")}])
    out_dir = tmp_path / "entregas"  # manifiesto FUERA de la carpeta del caso
    out_dir.mkdir()
    mp = out_dir / "manifiesto.json"
    case.log("Manifiesto de derivados", salidas=[{"archivo": str(mp), "sha256": "antiguo"}])
    with open(case.log_path, "a", encoding="utf-8") as fh:
        fh.write("{dañada\n")
    d = manifest.build(case, mp)
    assert d["caso_raiz"] and len(d["derivados"]) == 1  # sin el propio manifiesto y sin duplicados
    assert len(d["versiones_sustituidas"]) == 1 and d["sin_huella"] and d["registro_danado"]
    r = manifest.verify(mp)
    assert r["coinciden"] == ["fotogramas/f.png".replace("/", os.sep)] and not r["cambiados"]
    assert r["sustituidas"] == 1 and len(r["avisos"]) == 2
    # la carpeta del caso se movió: hay que indicarla
    shutil.move(str(tmp_path / "caso"), str(tmp_path / "caso_movido"))
    with pytest.raises(FileNotFoundError):
        manifest.verify(mp)
    assert manifest.verify(mp, case_root=tmp_path / "caso_movido")["coinciden"]
    # vacío: se dice
    empty = CaseFolder(tmp_path / "vacio")
    r = manifest.verify(Path(manifest.build(empty, tmp_path / "vacio" / "m.json") and tmp_path / "vacio" / "m.json"))
    assert r["total"] == 0 and "ningún derivado" in r["avisos"][0]


# ---------------------------------------------------------------- 18 · estado del caso sin herencias ni pisadas
def test_18_case_state_resets_and_preserves_unreadable(tmp_path):
    from visorpericial.library.case_state import CaseState
    from visorpericial.library.media_list import MediaEntry
    a, b = tmp_path / "a", tmp_path / "b"
    e = MediaEntry(str(tmp_path / "v.mp4"))
    e.favorite, e.status, e.note = True, "relevante", "nota del caso A"
    CaseState(a).store(e)
    CaseState(b).apply(e)  # otro caso sin clasificación: no hereda la nota
    assert (e.favorite, e.status, e.note) == (False, "sin_revisar", "")
    e.note = "x"
    b.mkdir()
    c = {"files": {os.path.abspath(e.path): {"favorite": False, "status": "revisado", "note": ""}}, "schema": 1}
    (b / "clasificacion.json").write_text(json.dumps(c), encoding="utf-8")
    CaseState(b).apply(e)
    assert e.note == "" and e.status == "revisado"  # una nota vacía guardada no deja la anterior
    for txt in ("{dañado", json.dumps({"schema": 99, "files": {}})):
        (b / "clasificacion.json").write_text(txt, encoding="utf-8")
        (b / "historial.json").write_text(txt, encoding="utf-8")
        cs = CaseState(b)
        assert len(cs.problems) == 2 and ("posterior" in cs.problems[0]) == (txt != "{dañado")
        e.favorite = True
        assert not cs.store(e) and cs.last_error
        assert not cs.visit(e.path, 1.0, private=False) and not cs.clear_history()
        assert (b / "clasificacion.json").read_text(encoding="utf-8") == txt
        assert (b / "historial.json").read_text(encoding="utf-8") == txt
    assert CaseState(tmp_path / "nuevo").problems == []  # que falte no es un problema


# ---------------------------------------------------------------- 19 · exploraciones con generación
def _panel(tmp_path):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from visorpericial.library.panel import FilesPanel
    from visorpericial.services.scheduler import Scheduler
    QApplication.instance() or QApplication([])
    return FilesPanel(Scheduler(), QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat))


def _touch(p):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x")
    return p


def test_19_stale_scan_batches_are_discarded(tmp_path):
    from visorpericial.library.media_list import scan
    a = [_touch(tmp_path / "A" / f"a{k}.mp4") for k in range(3)]
    b = [_touch(tmp_path / "B" / f"b{k}.mp4") for k in range(2)]
    panel = _panel(tmp_path)
    panel.start_scan(str(tmp_path / "A"), False, replace=True)
    old_gen, old_tok = panel._list_gen, next(iter(panel._scans))
    panel.start_scan(str(tmp_path / "B"), False, replace=True)  # el perito cambia de carpeta
    panel._add_batch([old_gen, old_tok, [str(p) for p in a]])  # lote atrasado de A
    panel._scan_done({"found": 3}, old_gen, old_tok)
    panel._add_batch([panel._list_gen, next(iter(panel._scans)), [str(p) for p in b]])
    while panel.batches_pending():  # 0.11.0: los lotes se incorporan en turnos cortos de la interfaz
        panel._drain_batches()
    assert sorted(e.name for e in panel.model.entries) == ["b0.mp4", "b1.mp4"]
    # añadir otra carpeta no cancela la exploración en curso
    n = len(panel._scans)
    panel.start_scan(str(tmp_path / "A"), False, replace=False)
    assert len(panel._scans) == n + 1
    # la cancelación se atiende dentro de una carpeta, no solo entre carpetas
    big = [_touch(tmp_path / "C" / f"c{k}.mp4") for k in range(50)]
    calls = {"n": 0}

    def cancelled():
        calls["n"] += 1
        return calls["n"] > 5
    got = []
    res = scan(str(big[0].parent), on_batch=got.extend, cancelled=cancelled, batch=1)
    assert res.get("cancelled") and len(got) < 10


# ---------------------------------------------------------------- 20 · abrir lista sin perder la actual
def test_20_invalid_list_does_not_clear_current_and_selection_follows(tmp_path):
    from visorpericial.library.media_list import MediaListModel
    f = _touch(tmp_path / "v.mp4")
    m = MediaListModel()
    m.add_paths([str(f)])
    bad = tmp_path / "mala.json"
    bad.write_text(json.dumps({"schema": 1, "entradas": [{"ruta": str(f), "marcadores": "muchos"}]}),
                   encoding="utf-8")
    with pytest.raises(ValueError):
        m.load(str(bad))
    assert [e.path for e in m.entries] == [str(f)]  # la lista actual sigue intacta
    d = tmp_path / "caso"
    g = _touch(d / "x" / "g.mp4")
    lst = d / "l.json"
    lst.write_text(json.dumps({"schema": 1, "seleccion": "/ya/no/existe/g.mp4",
                               "entradas": [{"ruta": "/ya/no/existe/g.mp4", "relativa": "x/g.mp4"}]}),
                   encoding="utf-8")
    sel, _f, _w = m.load(str(lst))
    assert sel == os.path.normpath(str(g))  # la selección se reubica igual que su entrada


# ---------------------------------------------------------------- 21 · navegación sin recorrer la lista
def test_21_neighbor_and_counter_without_full_list(tmp_path, monkeypatch):
    files = [_touch(tmp_path / f"CAM{k:03d}.mp4") for k in range(300)]
    panel = _panel(tmp_path)
    panel.add_paths([str(f) for f in files], manual=False)
    monkeypatch.setattr(type(panel.proxy), "visible_entries", lambda self: (_ for _ in ()).throw(
        AssertionError("no debe construir la lista de visibles")))
    assert panel.neighbor(str(files[150]), 1).name == "CAM151.mp4"
    assert panel.neighbor(str(files[150]), -1).name == "CAM149.mp4"
    panel.current_id = panel.model.by_path(str(files[10])).id
    panel._update_pos()
    assert panel.pos_lbl.text().startswith("11 de 300")
    # los lotes se intercalan en orden natural sin reordenar todo
    panel.model.add_paths([str(_touch(tmp_path / "CAM150b.mp4"))])
    names = [e.name for e in panel.model.entries]
    assert names.index("CAM150b.mp4") == names.index("CAM150.mp4") + 1


# ---------------------------------------------------------------- 23 · restablecer también el giro
def test_23_reset_image_restores_input_rotation_in_one_step(editor):
    ed = editor[0]
    ed.rotate(90)
    ed.doc.image = {"brillo": 10}
    n = ed.undo.count()
    ed.reset_image()
    assert ed.rot == ed.sel.rotation % 360 and ed.doc.image == {} and ed.undo.count() == n + 1
    ed.undo.undo()
    assert ed.rot == 90 and ed.doc.image == {"brillo": 10}  # una sola orden deshace ambas cosas


def test_12_second_stream_is_shown_in_contact_sheet(tmp_path):
    import subprocess
    from visorpericial import tools
    from visorpericial.services.contact_sheet import Sample, _thumb
    dual = tmp_path / "dual.mkv"
    subprocess.run([tools.ffmpeg(), "-n", "-loglevel", "error", "-f", "lavfi", "-i", "color=red:s=64x64:d=1",
                    "-f", "lavfi", "-i", "color=blue:s=64x64:d=1", "-map", "0:v", "-map", "1:v", "-c:v", "ffv1",
                    str(dual)], check=True)
    r, g, b = _thumb(Sample(str(dual), 0.5, "", 1), 64).getpixel((32, 20))
    assert b > 200 and r < 60  # la segunda pista (azul), no la primera
    r, g, b = _thumb(Sample(str(dual), 0.5, "", 0), 64).getpixel((32, 20))
    assert r > 200 and b < 60
