"""Auditoría de la 0.10.1 (interfaz y correcciones), comprobada sobre la 0.11.0. Cada prueba lleva el
identificador del hallazgo (A01…, U01…, V01…)."""
from __future__ import annotations

import pytest
from PIL import Image, ImageChops

from test_f4 import editor  # noqa: F401  (fixture del editor de marcas)


def _export_pair(ed, tmp, tag):
    from visorpericial.dialogs.annotate_dialog import ExportDialog
    o = ExportDialog(ed).options()
    o = dict(o, protected=True, stamp=False)
    outs = {}
    for area in ("completa", "zona"):
        p = tmp / f"{tag}_{area}.png"
        ed._export_job(dict(o, area=area), p)()
        outs[area] = p
    return outs


# A01 · P0: recortar una elipse protegida no puede destapar nada
@pytest.mark.parametrize("rot", [0, 90, 180, 270])
@pytest.mark.parametrize("crop", [
    [.5, 0, 1, 1],            # mitad derecha (el caso del informe)
    [0, 0, .5, 1],            # mitad izquierda
    [0, 0, 1, .5],            # mitad superior
    [0, .5, 1, 1],            # mitad inferior
    [.5, .5, 1, 1],           # esquina
    [.3, .3, .6, .62],        # recorte dentro de la elipse con bordes cortándola
    [.5, .2, .5025, .8],      # un píxel de ancho
])
def test_a01_protected_ellipse_crop_preserves_geometry(editor, rot, crop):  # noqa: F811
    from visorpericial.annotations.model import Mark
    ed, app, tmp, host = editor
    ed.rot = rot
    ed.doc.marks = [Mark("mask", [[.25, .25], [.75, .75]], style={"mask_shape": "ellipse", "fill": "#000000"})]
    ed.crop_frac = list(crop)
    outs = _export_pair(ed, tmp, f"r{rot}")
    zone = ed.export_map("zona").crop
    with Image.open(outs["completa"]) as full, Image.open(outs["zona"]) as part:
        ref = full.convert("RGB").crop(tuple(int(v) for v in zone))
        assert part.size == ref.size
        assert ImageChops.difference(ref, part.convert("RGB")).getbbox() is None


def test_a01_two_overlapping_ellipses_crop(editor):  # noqa: F811
    from visorpericial.annotations.model import Mark
    ed, app, tmp, host = editor
    ed.doc.marks = [Mark("mask", [[.2, .3], [.6, .9]], style={"mask_shape": "ellipse", "fill": "#000000"}),
                    Mark("mask", [[.45, .1], [.95, .7]], style={"mask_shape": "ellipse", "fill": "#202020"})]
    ed.crop_frac = [.4, .25, .8, .75]
    outs = _export_pair(ed, tmp, "solape")
    zone = ed.export_map("zona").crop
    with Image.open(outs["completa"]) as full, Image.open(outs["zona"]) as part:
        ref = full.convert("RGB").crop(tuple(int(v) for v in zone))
        assert ImageChops.difference(ref, part.convert("RGB")).getbbox() is None


def test_a01_verifier_is_independent_of_the_painter(editor, monkeypatch):  # noqa: F811
    """Si la pintura vuelve a equivocarse de forma (la elipse inscrita en la caja recortada, como en 0.10.1),
    la comprobación con la referencia geométrica lo detecta y no se entrega nada."""
    from PIL import ImageDraw
    from visorpericial.annotations import render as R
    from visorpericial.annotations.model import Mark

    def old_mask(m, mp, box):
        rw, rh = box[2] - box[0], box[3] - box[1]
        mk = Image.new("L", (rw, rh), 0)
        ImageDraw.Draw(mk).ellipse((0, 0, rw - 1, rh - 1), fill=255)
        return mk
    monkeypatch.setattr(R, "ellipse_mask", old_mask)
    ed, app, tmp, host = editor
    ed.doc.marks = [Mark("mask", [[.25, .25], [.75, .75]], style={"mask_shape": "ellipse", "fill": "#000000"})]
    ed.crop_frac = [.5, 0, 1, 1]
    from visorpericial.dialogs.annotate_dialog import ExportDialog
    o = dict(ExportDialog(ed).options(), protected=True, stamp=False, area="zona")
    out = tmp / "fallo.png"
    with pytest.raises(RuntimeError, match="comprobación"):
        ed._export_job(o, out)()
    assert not out.exists()


# ---------------------------------------------------------------- ventana principal (fixture compartida)
@pytest.fixture()
def win(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    try:
        from visorpericial.mainwindow import MainWindow
    except Exception as e:  # pragma: no cover - sin libmpv
        pytest.skip(str(e))
    w = MainWindow()
    w.resize(1280, 720)
    w.show()
    app.processEvents()
    yield w, app, tmp_path
    w.close()
    app.processEvents()
    # liberar la ventana de verdad: si no, cada prueba deja una ventana viva con sus temporizadores y
    # reproductor, y las siguientes van cada vez más lentas
    from PySide6.QtCore import QCoreApplication, QEvent
    w.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    app.processEvents()


def _pump(app, n=30):
    import time
    for _ in range(n):
        app.processEvents()
        time.sleep(0.005)


def _photo(tmp, name="foto.png", size=(320, 240), color=(30, 120, 90)):
    p = tmp / name
    Image.new("RGB", size, color).save(p)
    return p


class _FakeEditor:
    def __init__(self, sel, changes=False):
        self.sel, self._changes = sel, changes
        self.raised = self.closed = False

    def raise_(self):
        self.raised = True

    def activateWindow(self):
        pass

    def has_changes(self):
        return self._changes

    def close(self):
        self.closed = True


# A02 · P1: el editor del caso A no se reactiva desde el caso B
def test_a02_editor_of_other_case_is_not_reused(win):
    from visorpericial.services.capture import Selection
    w, app, tmp = win
    p = _photo(tmp)
    w.open_file(str(p))
    _pump(app)
    sel = Selection("photo", str(p), w.state.file_sig, None, str(w.case.root))
    fake = _FakeEditor(sel)
    w.marks_editor = fake
    assert w._release_marks_editor() is False and fake.raised  # mismo caso y archivo: se trae al frente
    other = tmp / "casoB"
    other.mkdir()
    w._set_case(str(other))
    fake2 = _FakeEditor(sel)
    w.marks_editor = fake2
    assert w._release_marks_editor() is True  # otro caso: no se reutiliza
    assert fake2.closed and not fake2.raised


def test_a02_editor_of_changed_file_is_not_reused(win):
    from visorpericial.services.capture import Selection
    w, app, tmp = win
    p = _photo(tmp)
    w.open_file(str(p))
    _pump(app)
    sel = Selection("photo", str(p), "otra-version", None, str(w.case.root))
    fake = _FakeEditor(sel)
    w.marks_editor = fake
    assert w._release_marks_editor() is True and fake.closed


# A03 · P1: una copia limpia con banda de datos no puede decir «imagen con marcas»
@pytest.mark.parametrize("content,marks,expect", [
    ("limpia", True, "copia derivada sin marcas"),
    ("todo", False, "copia derivada sin marcas"),
    ("todo", True, "imagen con marcas"),
])
def test_a03_stamp_title_follows_effective_content(editor, monkeypatch, content, marks, expect):  # noqa: F811
    from visorpericial import operations as ops
    from visorpericial.annotations.model import Mark
    from visorpericial.dialogs.annotate_dialog import ExportDialog
    ed, app, tmp, host = editor
    ed.stamp_rows = lambda o: [("Archivo", "foto.png"), ("Contenido", "imagen con marcas (derivada)")]
    ed.doc.marks = [Mark("arrow", [[.1, .1], [.4, .4]])] if marks else []
    seen = []
    real = ops.stamp_qimage  # 0.12.0: el editor sella en memoria (R-04)

    def spy(img, rows, pos, title, *a, **k):
        seen.append((rows, title))
        return real(img, rows, pos, title, *a, **k)
    monkeypatch.setattr(ops, "stamp_qimage", spy)
    o = dict(ExportDialog(ed).options(), content=content, protected=False, stamp=True, area="completa")
    ed._export_job(o, tmp / "sellada.png")()
    rows, title = seen[-1]
    assert title == "Visor Pericial · " + expect
    contenido = dict(rows)["Contenido"]
    assert ("con marcas" in contenido) == (expect == "imagen con marcas")


# A04 · P1: el servicio de manifiestos no puede sustituir un original protegido, ni llamado directamente
def test_a04_manifest_refuses_protected_original(tmp_path, requiere_enlaces_simbolicos):
    from visorpericial.custody import CaseFolder
    from visorpericial.services import guard, manifest
    case = CaseFolder(tmp_path / "caso")
    orig = _photo(tmp_path, "original.png")
    before = orig.read_bytes()
    guard.register(str(orig))
    try:
        with pytest.raises(guard.ProtectedDestination):
            manifest.build(case, orig)
        link = tmp_path / "enlace.json"
        link.symlink_to(orig)
        with pytest.raises(guard.ProtectedDestination):
            manifest.build(case, link)
    finally:
        guard._extra.discard(str(orig))
    assert orig.read_bytes() == before
    assert not list(tmp_path.glob(".*.tmp"))


def test_a04_manifest_rechecks_before_publishing(tmp_path, monkeypatch):
    """El destino pasa a estar protegido mientras se prepara: no se publica y no queda temporal."""
    from visorpericial.custody import CaseFolder
    from visorpericial.services import guard, manifest
    case = CaseFolder(tmp_path / "caso")
    out = tmp_path / "manifiesto.json"
    out.write_text("previo")
    real_entries = case.entries

    def entries():
        guard.register(str(out))  # aparece como original durante la preparación
        return real_entries()
    monkeypatch.setattr(case, "entries", entries)
    try:
        with pytest.raises(guard.ProtectedDestination):
            manifest.build(case, out)
    finally:
        guard._extra.discard(str(out))
    assert out.read_text() == "previo"
    assert not list(tmp_path.glob(".manifiesto.json.*"))


# A05 · P1: cancelar una hoja de varias páginas no deja páginas publicadas sin asiento
@pytest.mark.parametrize("fmt", ["PNG", "PDF"])
def test_a05_cancelled_sheet_publishes_nothing(tmp_path, fmt):
    from visorpericial.services import contact_sheet as CS
    src = _photo(tmp_path, "m.png", (90, 60))
    out_dir = tmp_path / "salida"
    out_dir.mkdir()
    samples = [CS.Sample(str(src), None, f"m{i}") for i in range(600)]
    calls = {"n": 0}

    def cancelled():
        calls["n"] += 1
        return calls["n"] > 350
    with pytest.raises(RuntimeError, match="cancelada"):
        CS.build(samples, out_dir / ("hoja." + fmt.lower()), cols=3, fmt=fmt, thumb_w=90, cancelled=cancelled)
    assert list(out_dir.iterdir()) == []  # ni páginas sueltas ni temporales


def test_a05_cancel_after_last_page_publishes_nothing(tmp_path):
    """La cancelación se comprueba también justo antes de publicar."""
    from visorpericial.services import contact_sheet as CS
    src = _photo(tmp_path, "m.png", (90, 60))
    out_dir = tmp_path / "salida"
    out_dir.mkdir()
    samples = [CS.Sample(str(src), None, f"m{i}") for i in range(600)]
    calls = {"n": 0}

    def cancelled():
        calls["n"] += 1
        return calls["n"] > 600  # todas las miniaturas ya hechas
    with pytest.raises(RuntimeError, match="cancelada"):
        CS.build(samples, out_dir / "hoja.png", cols=3, fmt="PNG", thumb_w=90, cancelled=cancelled)
    assert list(out_dir.iterdir()) == []


def test_a05_interrupted_publish_restores_previous_file(tmp_path, monkeypatch):
    """Interrupción entre apartar el archivo anterior y poner el nuevo (simulada): al abrir el caso,
    el anterior vuelve a su nombre; si el nuevo sí llegó, la copia anterior no se borra."""
    import os as _os
    from visorpericial.services import export_bundle as EB
    out = tmp_path / "derivado.png"
    Image.new("RGB", (10, 10), (1, 2, 3)).save(out)
    before = out.read_bytes()
    real = _os.replace
    calls = {"n": 0}

    def crash(a, b):
        calls["n"] += 1
        real(a, b)
        if calls["n"] == 1:  # tras apartar el anterior: «se va la luz»
            raise KeyboardInterrupt
    monkeypatch.setattr(EB.os, "replace", crash)
    monkeypatch.setattr(EB.Path, "unlink", lambda self, missing_ok=False: None)  # el proceso muere: nada limpia
    with pytest.raises(KeyboardInterrupt):
        EB.publish(Image.new("RGB", (10, 10), (9, 9, 9)), out)
    monkeypatch.undo()
    # el «except» intentó restaurar; para simular la muerte del proceso se vuelve a apartar a mano
    if out.exists():
        real(out, out.with_name(EB.BACKUP_PREFIX + "x__" + out.name))
    assert not out.exists()
    assert EB.recover(tmp_path) == [str(out)]
    assert out.read_bytes() == before
    # destino presente + copia anterior: no se toca nada
    bk = out.with_name(EB.BACKUP_PREFIX + "y__" + out.name)
    bk.write_bytes(b"anterior")
    assert EB.recover(tmp_path) == []
    assert bk.exists() and out.read_bytes() == before


# A06 · P1: las fuentes de una hoja hecha con la lista llevan la huella de la versión leída
def _sheet_from_list(w, app, tmp, monkeypatch, paths, mutate=None):
    from visorpericial.dialogs import f5_dialogs as F5
    w.files.add_paths([str(p) for p in paths], manual=True)
    t0 = __import__("time").time()
    while len(w.files.visible()) < len(paths) and __import__("time").time() - t0 < 10:
        _pump(app, 5)
    got = {}
    monkeypatch.setattr(F5, "ask_file", lambda *a, **k: tmp / "hoja.png")
    if mutate:
        real_build = F5.CS.build

        def build(*a, **k):
            r = real_build(*a, **k)
            mutate()
            return r
        monkeypatch.setattr(F5.CS, "build", build)
    monkeypatch.setattr(F5, "run_with_progress", lambda win, title, job, on_done=None, **k: on_done(job()))
    monkeypatch.setattr(F5, "finish", lambda win, case, ref, action, res, det: got.update(det=det, res=res))
    d = F5.ContactSheetDialog(w)
    d.src.setCurrentIndex(d.src.findData("lista"))
    d.go()
    return got


def test_a06_list_sheet_sources_have_sha(win, monkeypatch):
    import hashlib
    w, app, tmp = win
    folder = tmp / "nueva"
    folder.mkdir()
    a, b = _photo(folder, "a.png"), _photo(folder, "b.png", color=(200, 10, 10))
    got = _sheet_from_list(w, app, tmp, monkeypatch, [a, b])
    ents = {e["archivo"]: e for e in got["det"]["entradas"]}
    for p in (a, b):
        assert ents[str(p)]["sha256"] == hashlib.sha256(p.read_bytes()).hexdigest()
        assert ents[str(p)]["identidad_verificada"] is True


def test_a06_source_changed_during_sheet_is_marked_unverified(win, monkeypatch):
    import os
    w, app, tmp = win
    folder = tmp / "nueva"
    folder.mkdir()
    a = _photo(folder, "a.png")

    def mutate():
        Image.new("RGB", (50, 50), (0, 0, 0)).save(a)
        os.utime(a, ns=(1, 1))
    got = _sheet_from_list(w, app, tmp, monkeypatch, [a], mutate)
    e = got["det"]["entradas"][0]
    assert e["sha256"] is None and e["identidad_verificada"] is False
    assert "SIN VERIFICAR" in got["res"].notes


# U01 · P1: la ventana nunca es mayor que el área útil de la pantalla
def test_u01_window_always_fits_screen(win):
    """En la pantalla de pruebas (800×600 en la plataforma «offscreen»): vídeo y foto grande, los dos modos,
    abriendo los dos paneles, con la lanzadera y pidiendo un tamaño enorme. Los bordes quedan dentro y los
    botones básicos siguen accesibles."""
    import subprocess
    from visorpericial import tools
    w, app, tmp = win
    av = w.screen().availableGeometry()
    big = tmp / "grande.jpg"
    Image.new("RGB", (6000, 4000), (40, 90, 120)).save(big)
    video = tmp / "v.mp4"
    subprocess.run([tools.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=d=2:s=640x360:r=25",
                    "-c:v", "libx264", str(video)], check=True)
    seen = []

    def check(tag):
        _pump(app, 60)
        fg = w.frameGeometry()
        assert av.contains(fg), f"{tag}: ventana {fg} fuera de {av}"
        assert w.minimumSizeHint().width() <= av.width(), tag
        for b in (w.play_btn,) if not w.state.is_image else (w.photo_fs_btn,):
            assert b.isVisibleTo(w), f"{tag}: falta un botón básico"
        seen.append(tag)
    for mode in ("ver", "pericial"):
        w.set_ui_mode(mode, quiet=True)
        w.open_file(str(video))
        check(f"{mode} vídeo")
        w.set_files_visible(True)
        check(f"{mode} vídeo con panel izquierdo")
        if mode == "pericial":
            w.panel_act.setChecked(False)
            _pump(app, 5)
            w.panel_act.setChecked(True)
            check("pericial vídeo con panel derecho")
        w.set_jog_visible(True)
        check(f"{mode} lanzadera")
        w.set_jog_visible(False)
        w.open_file(str(big))
        check(f"{mode} foto grande")
        w.resize(5000, 5000)
        check(f"{mode} tamaño enorme")
    assert len(seen) == 11


def test_u01_bars_fold_instead_of_widening(win):
    w, app, tmp = win
    w.set_ui_mode("pericial", quiet=True)
    t = w.transport
    w.set_jog_visible(True)
    _pump(app, 5)
    # la barra de vídeo cabe en tres filas estrechas; la lanzadera tiene su propia fila
    assert t.minimumSizeHint().width() <= 680
    t.relayout(500)
    assert t._rows == 3
    t.relayout(3000)
    assert t._rows == 1
    assert w.photo_bar.minimumSizeHint().width() <= 720
    w.set_jog_visible(False)


# U02 · P1: el panel de propiedades cabe a 250/300/360 px sin desplazamiento horizontal
@pytest.mark.parametrize("width", [250, 300, 360])
def test_u02_props_panel_fits_without_horizontal_scroll(editor, width):  # noqa: F811
    ed, app, tmp, host = editor
    props = ed.props
    for tool in ("arrow", "curve", "text", "callout", "mask", "rect", "ellipse", "pixelate", "stamp", "ruler"):
        if tool not in __import__("visorpericial.annotations.model", fromlist=["KINDS"]).KINDS:
            continue
        ed.set_tool(tool)
        props.refresh()
        app.processEvents()
        need = props.widget().minimumSizeHint().width()
        avail = width - props.verticalScrollBar().sizeHint().width() - 2 * props.frameWidth()
        assert need <= avail, f"{tool}: el contenido pide {need} px y el panel deja {avail}"


def test_u02_swatches_are_square_and_marked(editor):  # noqa: F811
    ed, app, tmp, host = editor
    ed.set_tool("arrow")
    ed.props.refresh()
    ed.show()
    app.processEvents()
    row = ed.props.color
    for c, b in row._swatches.items():
        if b.isVisibleTo(row):
            assert (b.width(), b.height()) == (row.SIZE, row.SIZE), c
    row.set_value("#FF3B30")
    b = row._swatches["#FF3B30"]
    assert b.isChecked() and b.text() == "✓"  # elegido con algo más que el color
    assert row.hex.width() >= QFontMetricsW(row.hex)


def QFontMetricsW(edit):
    from PySide6.QtGui import QFontMetrics
    return QFontMetrics(edit.font()).horizontalAdvance("#RRGGBB")


# U04 · P1: con una foto, las pestañas Imagen y Archivo funcionan; Tramo y Medir (solo vídeo) no
def test_u04_photo_side_tabs(win):
    w, app, tmp = win
    w.set_ui_mode("pericial", quiet=True)
    w.open_file(str(_photo(tmp)))
    _pump(app)
    tabs = w.tabs
    tabs.setCurrentIndex(1)  # Archivo
    _pump(app, 5)
    tabs.setCurrentIndex(0)  # Imagen
    _pump(app, 5)
    assert tabs.currentIndex() == 0
    assert tabs.isTabEnabled(0) and tabs.isTabEnabled(1)
    assert not tabs.isTabVisible(2) and not tabs.isTabVisible(3)


# U05 · P1: los paneles no deciden la modalidad de arranque (una sola clave: ui/mode)
def test_u05_panels_do_not_change_startup_mode(tmp_path, monkeypatch):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    try:
        from visorpericial.mainwindow import MainWindow
        import mpv  # noqa: F401
    except Exception as e:  # pragma: no cover - sin libmpv
        pytest.skip(str(e))
    from visorpericial.paths import config_dir
    st = QSettings(str(config_dir() / "settings.ini"), QSettings.IniFormat)
    st.setValue("workspace/last", "analisis")  # clave antigua: ya no decide nada
    st.setValue("modality", "analisis")
    st.sync()
    w = MainWindow()
    try:
        assert w.ui_mode == "ver" and w.modality == "vista"
        w.set_files_visible(False)
        w.set_files_visible(True)
        _pump(app, 5)
        assert w.modality == "vista"  # mover paneles no lanza análisis
        assert w.settings.value("ui/mode", "ver") == "ver"
    finally:
        w.close()
    w2 = MainWindow()
    try:
        assert w2.ui_mode == "ver" and w2.modality == "vista"
    finally:
        w2.close()


# U06 · P1: el contador de la foto y las flechas recorren la MISMA colección
def test_u06_counter_and_arrows_use_the_list(win):
    import subprocess
    from visorpericial import tools
    w, app, tmp = win
    folder = tmp / "carpeta"
    folder.mkdir()
    fotos = [_photo(folder, f"f{i:02d}.png") for i in range(5)]
    video = folder / "v.mp4"
    subprocess.run([tools.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=d=1:s=160x120:r=25",
                    "-c:v", "libx264", str(video)], check=True)
    w.files.add_paths([str(fotos[2]), str(video)], manual=True)
    _pump(app, 30)
    w.open_file(str(fotos[2]))
    _pump(app, 30)
    assert w.photo_pos.text() == "Archivo 1 de 2"  # la lista, no «Foto 3 de 5» de la carpeta
    assert w.file_step(1)
    _pump(app, 30)
    assert w.state.path == str(video)  # la flecha va al siguiente de la lista, que es el vídeo


def test_u06_photo_outside_list_uses_folder(win):
    w, app, tmp = win
    folder = tmp / "carpeta"
    folder.mkdir()
    fotos = [_photo(folder, f"f{i:02d}.png") for i in range(5)]
    other = _photo(tmp, "otra.png")
    w.files.add_paths([str(other)], manual=True)
    _pump(app, 30)
    w.open_file(str(fotos[1]))
    _pump(app, 30)
    if w._nav_source() == "lista":  # al abrir se puede añadir la carpeta a la lista (preferencia)
        pytest.skip("la foto se añadió a la lista al abrirla")
    assert w.photo_pos.text() == "Foto 2 de 5"
    assert w.file_step(1)
    _pump(app, 30)
    assert w.state.path == str(fotos[2])  # y la flecha de arriba va a la siguiente foto de la carpeta


# U07 · P1: 1:1 es de verdad un píxel del original por píxel de pantalla
def test_u07_actual_size_below_fit_for_small_photo(win):
    w, app, tmp = win
    small = _photo(tmp, "peq.png", (90, 60))
    w.open_file(str(small))
    _pump(app, 60)
    w.view._video_size = lambda: (90, 60)  # el tamaño que daría mpv (en la plataforma de pruebas no pinta)
    f = w._fit_scale()
    assert f and f > 1  # la ventana amplía la foto pequeña al ajustarla
    w.photo_actual_size()
    _pump(app, 20)
    assert abs(f * w.view.zoom_factor() - 1) < 0.01  # 1 px de foto = 1 px de pantalla
    assert w._photo_scale_text() == "100 %"


def test_u07_reduced_view_scale_refers_to_original(win, monkeypatch):
    w, app, tmp = win
    p = _photo(tmp, "f.png", (400, 300))
    w.open_file(str(p))
    _pump(app, 60)
    w.view._video_size = lambda: (400, 300)
    vs = w.view._video_size()
    w.state.view_full = (vs[0] * 4, vs[1] * 4)  # como si la vista fuese una copia al 25 %
    f = w._fit_scale()
    txt = w._photo_scale_text()
    assert txt.endswith("·R") and f"{f * 25:.0f} %" in txt
    from PySide6.QtWidgets import QMessageBox
    asked = []
    monkeypatch.setattr(QMessageBox, "exec", lambda self: asked.append(self.text()) or 0)
    w.photo_actual_size()
    assert asked and "reducida" in asked[0]


# U08 · P2: pantalla completa oculta todos los paneles y al salir vuelven exactamente los que había
@pytest.mark.parametrize("left,right", [(True, True), (True, False), (False, True), (False, False)])
def test_u08_fullscreen_restores_panels(win, left, right):
    w, app, tmp = win
    w.set_ui_mode("pericial", quiet=True)
    w.open_file(str(_photo(tmp)))
    _pump(app)
    w.files_dock.setVisible(left)
    w._set_right_shown(right)
    w.left_tabs.setCurrentIndex(1 if left else 0)
    _pump(app, 5)
    before = (w.files_dock.isVisible(), w.dock.isVisible())
    w.toggle_fullscreen()
    _pump(app, 10)
    assert not any(d.isVisible() for d in w._aux_docks())
    w.toggle_fullscreen()
    _pump(app, 10)
    assert (w.files_dock.isVisible(), w.dock.isVisible()) == before
    assert w.files_btn.isChecked() == before[0] and w.panel_btn.isChecked() == before[1]
    if left:
        assert w.left_tabs.currentIndex() == 1


# U09 · P1: el modo privacidad oculta recientes y rutas en bienvenida, menús, ayudas y barra de estado
def test_u09_privacy_hides_paths(win):
    w, app, tmp = win
    secret = tmp / "SEÑUELO_privado"
    secret.mkdir()
    p = _photo(secret, "nombre_señuelo.png")
    w._remember(str(p)) if hasattr(w, "_remember") else None
    w.open_file(str(p))
    _pump(app)
    w.close_doc(0) if hasattr(w, "close_doc") else None
    _pump(app)
    w.set_privacy_mode(True)
    _pump(app, 5)
    texts = []
    from PySide6.QtWidgets import QLabel, QToolButton
    for lab in w.welcome.findChildren(QLabel) + w.welcome.findChildren(QToolButton):
        texts += [lab.text(), lab.toolTip()]
    texts += [w.case_lbl.text(), w.case_lbl.toolTip(), w.file_dir.text()]
    w._fill_recent_menu(w.recent_menu)
    texts += [a.text() + a.toolTip() for a in w.recent_menu.actions()]
    joined = "\n".join(texts)
    assert "SEÑUELO_privado" not in joined and "nombre_señuelo" not in joined
    assert str(tmp) not in joined
    w.set_privacy_mode(False)
    _pump(app, 5)
    assert str(w.case.root) in w.case_lbl.toolTip()


# ---------------------------------------------------------------- U10
def test_u10_qt_buttons_in_spanish():
    from PySide6.QtWidgets import QApplication, QDialogButtonBox
    from visorpericial.app import install_translations
    app = QApplication.instance() or QApplication([])
    assert install_translations(app)
    box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    assert box.button(QDialogButtonBox.Cancel).text().replace("&", "") == "Cancelar"


def test_u10_stamp_options_fold_when_not_used(win):
    w, app, _ = win
    from visorpericial.dialogs.tools_dialogs import ExportFrameDialog, FramesExportDialog
    d = FramesExportDialog(100, None, w)
    d.show()
    _pump(app, 5)
    assert d.mode() == "limpias" and not d.stamp_opts.isVisible()
    d.output.setCurrentIndex(next(i for i in range(d.output.count()) if d.output.itemData(i) != "limpias"))
    _pump(app, 5)
    assert d.stamp_opts.isVisible() and d.stamp_opts.isEnabled()
    d.close()
    e = ExportFrameDialog(5, w)
    e.show()
    _pump(app, 5)
    assert e.stamp_opts.isVisible()
    e.annotate.setChecked(False)
    _pump(app, 5)
    assert not e.stamp_opts.isVisible()
    e.close()


def test_u10_measure_fields_have_fixed_labels(win):
    w, app, _ = win
    from PySide6.QtWidgets import QLabel
    buddies = {lab.buddy() for lab in w.findChildren(QLabel) if lab.buddy() is not None}
    assert w.meas_name in buddies and w.meas_src in buddies


# ---------------------------------------------------------------- V01–V08 (botones, atajos y señales)
def _video(w, app, media_dir):
    import time
    w.set_ui_mode("pericial", quiet=True)
    w.open_file(str(media_dir / "cfr.mp4"))
    t = time.time()
    while time.time() - t < 15 and not len(w.state.index):
        app.processEvents()
        time.sleep(0.01)
    assert len(w.state.index) == 75
    _pump(app, 10)


def _keys(w, app, key, mod=None):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    w.activateWindow()
    w.view.setFocus() if hasattr(w.view, "setFocus") else None
    _pump(app, 3)
    QTest.keyClick(w.focusWidget() or w, key, mod if mod is not None else Qt.NoModifier)
    _pump(app, 5)


@pytest.mark.parametrize("kind", ["foto", "video"])
def test_v01_ctrl_e_and_ctrl_shift_e_work_once_for_photo_and_video(win, media_dir, monkeypatch, kind):
    from PySide6.QtCore import Qt
    w, app, tmp = win
    if kind == "foto":
        w.set_ui_mode("pericial", quiet=True)
        w.open_file(str(_photo(tmp)))
        _pump(app)
    else:
        _video(w, app, media_dir)
    calls = []
    monkeypatch.setattr(w, "export_photo_view", lambda *a, **k: calls.append("foto"))
    monkeypatch.setattr(w, "_export_frame_dialog", lambda *a, **k: calls.append("video"), raising=False)
    monkeypatch.setattr(w, "annotate", lambda *a, **k: calls.append("marcas"))
    _keys(w, app, Qt.Key_E, Qt.ControlModifier)
    assert calls == [kind]
    _keys(w, app, Qt.Key_E, Qt.ControlModifier | Qt.ShiftModifier)
    assert calls == [kind, "marcas"]


def test_v02_marker_add_only_for_video_and_m_only_mutes(win, media_dir):
    from PySide6.QtCore import Qt
    w, app, tmp = win
    w.set_ui_mode("pericial", quiet=True)
    w.open_file(str(_photo(tmp)))
    _pump(app)
    assert w.markers_panel.add_btn.text() == "Añadir (N)"
    assert not w.markers_panel.add_btn.isEnabled() and not w.add_marker_act.isEnabled()
    _video(w, app, media_dir)
    assert w.markers_panel.add_btn.isEnabled() and w.add_marker_act.isEnabled()
    n0 = len(w.marker_store.items)
    muted = w.mute_btn.isChecked()
    _keys(w, app, Qt.Key_M)
    n1 = len(w.marker_store.items)
    assert w.mute_btn.isChecked() != muted and n1 == n0


@pytest.mark.parametrize("jump,expect", [("f5", ("step", 5)), ("f25", ("step", 25)), ("ms500", ("seek", 0.5))])
def test_v03_big_jump_button_equals_keyboard(win, media_dir, monkeypatch, jump, expect):
    from PySide6.QtCore import Qt
    w, app, _ = win
    _video(w, app, media_dir)
    w.goto_frame(30)
    _pump(app, 20)
    w.settings.setValue("nav/jump", jump)
    seen = []
    monkeypatch.setattr(w, "step", lambda d: seen.append(("step", d)))
    t0 = w._target_time()
    monkeypatch.setattr(w, "seek_abs", lambda t: seen.append(("seek", round(t - t0, 3))))
    fwd = w.big_fwd_btn
    back = w.big_back_btn
    fwd.click()
    _keys(w, app, Qt.Key_Right, Qt.ShiftModifier)
    back.click()
    _keys(w, app, Qt.Key_Left, Qt.ShiftModifier)
    kind, n = expect
    assert seen == [(kind, n), (kind, n), (kind, -n), (kind, -n)]
    assert ("25 fotogramas" if jump == "f25" else "") in fwd.toolTip()


def test_v04_loop_needs_a_range(win, media_dir):
    from PySide6.QtCore import Qt
    w, app, _ = win
    _video(w, app, media_dir)
    w.loop_btn.click()
    _keys(w, app, Qt.Key_L, Qt.ControlModifier)  # 0.12.0: L es J/K/L; el bucle, Ctrl+L
    assert not w.loop_btn.isChecked() and not w.loop_btn.isEnabled()
    w.goto_frame(3)
    _pump(app, 20)
    w.mark_in()
    w.goto_frame(9)
    _pump(app, 20)
    w.mark_out()
    assert w.loop_btn.isEnabled()
    w.loop_btn.click()
    assert w.loop_btn.isChecked()
    w.clear_range()
    assert not w.loop_btn.isChecked() and not w.loop_btn.isEnabled()


def test_v05_shuttle_always_returns_to_zero_and_dial_sends_full_delta():
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from visorpericial.ui.jog import JogShuttle
    app = QApplication.instance() or QApplication([])
    j = JogShuttle()
    j.show()
    sp, st = [], []
    j.shuttle.connect(sp.append)
    j.step.connect(st.append)
    # clic en el carril (no en el asa): al soltar vuelve a cero
    s = j.slider
    QTest.mouseClick(s, Qt.LeftButton, Qt.NoModifier, QPoint(s.width() - 3, s.height() // 2))
    app.processEvents()
    assert s.value() == 0 and sp and sp[-1] == 0.0
    # teclado: Fin
    sp.clear()
    s.setFocus()
    QTest.keyClick(s, Qt.Key_End)
    app.processEvents()
    assert s.value() == 0 and sp[-1] == 0.0 and 8.0 in sp
    # pérdida de foco u ocultación con la lanzadera desplazada
    s.setValue(60)
    assert j._speed != 0
    j.hide()
    app.processEvents()
    assert s.value() == 0 and sp[-1] == 0.0
    # cambio de documento: vuelve al centro
    s.setValue(-60)
    j.reset()
    assert s.value() == 0 and j._speed == 0
    # dial: de 0 a 5 son 5 fotogramas; el cruce 23→0 es +1
    j.dial.setValue(5)
    assert sum(st) == 5
    st.clear()
    j.dial.setValue(23)
    j.dial.setValue(0)
    assert st == [-6, 1]


def test_v06_edit_video_only_with_video(win, media_dir):
    w, app, tmp = win
    assert not w.edit_btn.isEnabled()  # bienvenida
    w.set_ui_mode("pericial", quiet=True)
    w.open_file(str(_photo(tmp)))
    _pump(app)
    assert not w.edit_btn.isEnabled()
    _video(w, app, media_dir)
    assert w.edit_btn.isEnabled()
    while w.docs:
        w.close_doc(0)
        _pump(app, 5)
    assert not w.edit_btn.isEnabled()


def test_v07_transport_reachable_with_tab(win):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QToolButton
    w, app, _ = win
    btns = w.transport.findChildren(QToolButton)
    assert len(btns) >= 10
    assert all(b.focusPolicy() & Qt.TabFocus for b in btns)
    assert all(not (b.focusPolicy() & Qt.ClickFocus) for b in btns)  # el clic no roba las flechas del vídeo


def test_v08_stamped_preview_without_full_size_canvas_and_says_when_incomplete(editor, monkeypatch):  # noqa: F811
    from visorpericial import operations as ops
    from visorpericial.dialogs.annotate_dialog import ExportDialog
    ed, app, tmp, host = editor
    ed.stamp_rows = lambda o: [("Archivo", "foto.png"), ("Huella", "a" * 64)]
    o = dict(ExportDialog(ed).options(), content="todo", protected=False, stamp=True, area="completa")
    real = ops.stamp_image
    monkeypatch.setattr(ops, "stamp_image", lambda *a, **k: (_ for _ in ()).throw(AssertionError("disco")))
    q, size = ed.export_preview(o)
    assert not ed.preview_incomplete
    # el tamaño anunciado es el de la salida real
    full = tmp / "real.png"
    Image.new("RGB", (400, 300)).save(full)
    rows, title = ed.stamp_data(o)
    real(str(full), tmp / "real_s.png", rows, o["stamp_pos"], title)
    assert size == Image.open(tmp / "real_s.png").size
    # si el sello falla, se dice
    monkeypatch.setattr(ops, "stamp_qimage", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    ed._stamp_size_cache = {}
    q2, size2 = ed.export_preview(o)
    assert ed.preview_incomplete
    d = ExportDialog(ed)
    d.profile.setCurrentIndex(next(i for i in range(d.profile.count()) if d.profile.itemData(i) != "protegido"))
    d.stamp.setChecked(True)
    d._update()
    assert d.options()["stamp"] and "Vista previa incompleta" in d.size_lbl.text()
