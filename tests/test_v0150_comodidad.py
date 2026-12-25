"""0.15.0: proporción de la imagen, ir a un tiempo, paneles, menús, registro legible y detalles de comodidad."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from test_v0134_fallos import FF, _clip, _photo, needs_ff, pump, qtbot_app, wait, win  # noqa: F401
from test_v0141_uso import _needs_picture
from visorpericial.services import aspect, log_view


# ---------------------------------------------------------------- proporción: cálculo
def _info(w=704, h=576, sar="16:11", rotation=None):
    vs = {"codec_type": "video", "index": 0, "width": w, "height": h, "sample_aspect_ratio": sar}
    if rotation is not None:
        vs["side_data_list"] = [{"rotation": rotation}]
    return {"streams": [vs], "format": {}}


@pytest.mark.parametrize("text,want", [
    ("4:3", "4:3"), ("640x480", "640:480"), ("1,85", "37:20"), ("2.35:1", "47:20"), ("16/9", "16:9"),
    ("", None), ("0:3", None), ("hola", None), ("100:1", None), ("4:", None)])
def test_ratio_typed_by_hand(text, want):
    assert aspect.parse(text) == want


@pytest.mark.parametrize("info,choice,want", [
    (_info(), "", (1024, 576)),               # lo que declara el archivo
    (_info(sar="1:1"), "", None),             # píxeles cuadrados: nada que corregir
    (_info(sar=None), "", None),
    (_info(sar="0:1"), "", None),             # «0:1» = no lo dice
    (_info(sar="0:1"), "4:3", (768, 576)),
    (_info(), aspect.SQUARE, None),
    (_info(720, 576, "0:1"), "3:2", (864, 576)),
    (_info(352, 288, "0:1"), "1:1", (352, 352)),   # se amplía el otro lado: nunca se pierden píxeles
    (_info(rotation=-90), "", (576, 1024)),   # girado: el lado largo es el vertical
    (_info(1280, 720, "1:1"), "16:9", None)])
def test_corrected_size(info, choice, want):
    assert aspect.target(info, choice) == want


def test_reencoding_declares_only_what_the_user_chose():
    assert aspect.sar(_info(), "") == ""  # la del archivo ya la conserva FFmpeg
    assert aspect.sar(_info(sar="0:1"), "4:3") == "12/11"


def test_player_gets_the_ratio_before_rotation():
    assert aspect.mpv_value(_info(), "") == "-1"
    assert float(aspect.mpv_value(_info(), "4:3")) == pytest.approx(4 / 3, abs=1e-5)
    assert float(aspect.mpv_value(_info(rotation=90), "3:4")) == pytest.approx(4 / 3, abs=1e-5)


# ---------------------------------------------------------------- proporción: archivos
def _camera(path, dur=1):
    """Un círculo grabado con píxeles 16:11, como lo guarda una cámara."""
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"color=black:size=1024x576:rate=10:duration={dur},format=gray,"
                    "geq=lum='if(lt(hypot(X-512,Y-288),200),255,0)',scale=704:576,setsar=16/11",
                    "-pix_fmt", "yuv420p", str(path)], check=True)
    return str(path)


def _roundness(path) -> float:
    """Ancho entre alto de la mancha blanca: 1 = un círculo."""
    from PIL import Image
    x0, y0, x1, y1 = Image.open(path).convert("L").point(lambda v: 255 if v > 128 else 0).getbbox()
    return (x1 - x0) / (y1 - y0)


def _open(w, path):
    w.open_file(path)
    assert wait(lambda: w.state.path == str(Path(path).resolve()) and len(w.state.index) > 0 and w.state.info)


@needs_ff
def test_exported_frame_keeps_the_original_and_adds_a_corrected_copy(win, tmp_path):  # noqa: F811
    from PIL import Image

    from visorpericial import operations as ops
    win.set_ui_mode("editar", quiet=True)
    _open(win, _camera(tmp_path / "cam.mp4"))
    _needs_picture(win)
    folder = tmp_path / "salida"
    folder.mkdir()
    win._frame_export_prefs[win.state.path] = {
        "fmt": next(iter(ops.IMAGE_FORMATS)), "annotate": True, "st_keys": ["fotograma"], "st_pos": "abajo",
        "st_text": "", "enhanced": False, "folder": str(folder)}
    win.export_frame_again()
    assert wait(lambda: any(e["accion"] == "Exportación de fotograma" for e in win.case.entries()))
    fixed = next(folder.glob("*_proporcion.png"))
    raw = next(p for p in folder.glob("*.png") if "_proporcion" not in p.name and "_con_datos" not in p.name)
    assert Image.open(raw).size == (704, 576) and _roundness(raw) < 0.75
    assert Image.open(fixed).size == (1024, 576) and _roundness(fixed) == pytest.approx(1, abs=0.02)
    assert Image.open(next(folder.glob("*_con_datos.png"))).width >= 1024  # los datos, en la que se ve bien
    e = next(e for e in win.case.entries() if e["accion"] == "Exportación de fotograma")
    assert "704×576 a 1024×576" in e["detalles"]["proporcion"]
    assert all(s["sha256"] for s in e["salidas"])
    assert "1024×576" in Path(str(fixed) + ".txt").read_text(encoding="utf-8")


@needs_ff
def test_square_pixels_export_no_extra_copy(win, tmp_path):  # noqa: F811
    from visorpericial.dialogs.tools_dialogs import ExportFrameDialog
    d = ExportFrameDialog(3, win)
    assert not d.aspect.isChecked() and d.aspect.isHidden()
    d = ExportFrameDialog(3, win, size=(1024, 576))
    assert d.aspect.isChecked() and not d.aspect.isHidden() and "1024 × 576" in d.aspect.text()


@needs_ff
@pytest.mark.parametrize("mode", ["limpias", "datos", "ambas"])
def test_exported_sequence_has_corrected_copies(win, tmp_path, monkeypatch, mode):  # noqa: F811
    from PIL import Image

    from visorpericial.window import export_image
    from visorpericial.dialogs.tools_dialogs import FramesExportDialog
    win.set_ui_mode("editar", quiet=True)
    _open(win, _camera(tmp_path / "cam.mp4"))
    monkeypatch.setattr(export_image, "ask_dir", lambda *a, **k: tmp_path / "out")
    (tmp_path / "out").mkdir()

    def choose(dlg):
        dlg.output.setCurrentIndex(dlg.output.findData(mode))
        return True
    monkeypatch.setattr(FramesExportDialog, "exec", choose)
    win.export_sequence()
    assert wait(lambda: any(e["accion"] == "Exportación de fotogramas" for e in win.case.entries()), 40)
    sizes = {}
    for p in (tmp_path / "out").rglob("*.png"):
        sizes.setdefault(p.parent.name, set()).add(Image.open(p).size[0])
    fixed = [k for k in sizes if k == "proporcion_corregida"]
    assert bool(fixed) == (mode != "datos")
    if fixed:
        assert sizes.pop("proporcion_corregida") == {1024}
    widths = set().union(*sizes.values())
    assert (704 in widths) == (mode != "datos")  # las originales no faltan si se piden
    if mode != "limpias":
        assert max(widths) >= 1024
    assert not list((tmp_path / "out").glob(".*en_curso"))


@needs_ff
def test_contact_sheet_thumbnail_is_not_squashed(tmp_path):
    from visorpericial.services.contact_sheet import Sample, _thumb
    v = _camera(tmp_path / "cam.mp4")
    im = _thumb(Sample(v, 0.0, "cam"), 320)
    assert im.size == (320, 180)
    im = _thumb(Sample(v, 0.0, "cam", None, "12/11"), 320)
    assert im.size == (320, 240)


@needs_ff
def test_annotation_editor_gets_the_corrected_image(tmp_path):
    from PIL import Image

    from visorpericial import operations as ops
    from visorpericial.media import probe
    v = _camera(tmp_path / "cam.mp4")
    size = aspect.target(probe(v))
    ops.export_frame(v, tmp_path / "a.png", 0.0, 0.05, 0, aspect.filters(size))
    assert Image.open(tmp_path / "a.png").size == size == (1024, 576)


def test_reencoding_filter_comes_before_cropping(tmp_path):
    from visorpericial import operations as ops
    vf = ops.build_filters(ops.Processing(sar="12/11", crop=(0, 0, 100, 100)), tmp_path)
    text = str(vf)
    assert "setsar=12/11" in text and text.index("setsar") < text.index("crop")


@needs_ff
def test_chosen_ratio_is_kept_for_each_video(win, tmp_path):  # noqa: F811
    win.set_ui_mode("editar", quiet=True)
    a, b = _clip(tmp_path / "a.mp4"), _clip(tmp_path / "b.mp4", color="testsrc")
    _open(win, a)
    pump(0.3)
    win.choose_aspect("16:9")
    assert win.aspect_box.currentData() == "16:9" and "213×120" in win.aspect_lbl.text()
    assert float(win.p["video-aspect-override"]) == pytest.approx(16 / 9, abs=1e-3)
    win.open_file(b, new_tab=False)
    assert wait(lambda: win.state.path == str(Path(b).resolve()) and len(win.state.index) > 0)
    assert win.aspect == "" and win.aspect_box.currentData() == ""
    win.open_file(a, new_tab=False)
    assert wait(lambda: win.state.path == str(Path(a).resolve()) and win.aspect == "16:9")
    win.reset_adjust()
    assert win.aspect == ""


@needs_ff
def test_ratio_is_only_for_videos(win, tmp_path):  # noqa: F811
    win.set_ui_mode("editar", quiet=True)
    win.open_file(_photo(tmp_path / "f.png"))
    assert wait(lambda: win.state.is_image)
    pump(0.3)
    assert win.aspect_row.isHidden() and win.aspect_lbl.isHidden()
    win.choose_aspect("4:3")
    assert win.aspect == ""


# ---------------------------------------------------------------- ir a un tiempo
@pytest.mark.parametrize("text,want", [
    ("12:35", 755), ("1:02:03,5", 3723.5), ("00:12:35.250", 755.25), ("75", 75), ("12m35s", 755), ("1 h 5 min", 3900),
    ("35 s", 35), ("0,04", 0.04), ("", None), ("12:75", None), ("1:60:00", None), ("abc", None), ("-3", None),
    ("1:2:3:4", None)])
def test_time_as_people_write_it(text, want):
    pytest.importorskip("PySide6")
    from visorpericial.dialogs.goto_dialog import parse_time
    got = parse_time(text)
    assert got == (None if want is None else pytest.approx(want))


@needs_ff
def test_go_to_time_shows_the_frame_before_going(win, tmp_path):  # noqa: F811
    from visorpericial.dialogs.goto_dialog import GotoTimeDialog
    _open(win, _clip(tmp_path / "v.mp4"))  # 2 s a 10 por segundo
    d = GotoTimeDialog(win.state, 0.0, win)
    d.edit.setText("0:01,25")
    assert "fotograma 12" in d.out.text() and d.ok.isEnabled()
    d.edit.setText("5:00")
    assert "termina en" in d.out.text() and not d.ok.isEnabled()
    d.accept()
    assert d.value is None and d.result() == 0  # fuera del vídeo no se cierra
    d.edit.setText("1")
    d.accept()
    assert d.result() == 1 and d.value == 1
    gone = []
    win.goto_frame = gone.append
    win.goto_time(1.25)
    assert gone == [12]


# ---------------------------------------------------------------- paneles
def test_one_key_hides_and_restores_both_panels(win):  # noqa: F811
    win.set_ui_mode("pericial", quiet=True)
    pump(0.3)
    win.files_dock.show()
    win.dock.show()
    before = {k: win.settings.value(k) for k in ("ui/pericial/left",)}
    win.toggle_panels()
    pump(0.3)
    assert win.files_dock.isHidden() and win.dock.isHidden()
    win.toggle_panels()
    pump(0.3)
    assert not win.dock.isHidden()
    assert before == {k: win.settings.value(k) for k in before}  # es pasajero: no cambia la preferencia
    win.toggle_panels()
    win.set_ui_mode("editar", quiet=True)  # al cambiar de modo, los paneles de ese modo
    pump(0.3)
    assert not win.dock.isHidden()
    win.set_ui_mode("ver", quiet=True)
    win.files_dock.hide()
    win.toggle_panels()
    assert win.dock.isHidden()  # en Ver no hay panel derecho


def test_shortcuts_are_not_repeated(win):  # noqa: F811
    from collections import Counter

    from PySide6.QtCore import Qt
    from PySide6.QtGui import QAction, QKeySequence
    win.set_ui_mode("pericial", quiet=True)
    seen = Counter(s.toString(QKeySequence.PortableText) for a in set(win.findChildren(QAction))
                   if a.shortcutContext() != Qt.WidgetShortcut for s in a.shortcuts() if not s.isEmpty())
    assert [k for k, n in seen.items() if n > 1] == []
    assert seen["H"] == 1 and seen["Ctrl+Shift+G"] == 1


# ---------------------------------------------------------------- menús
def _tops(w):
    return [a.text().replace("&", "") for a in w.menuBar().actions() if a.isVisible()]


def _menu(w, name):
    return next(a.menu() for a in w.menuBar().actions() if a.isVisible() and a.text().replace("&", "") == name)


@needs_ff
def test_menus_by_mode_and_file(win, tmp_path):  # noqa: F811
    assert "Analizar" not in _tops(win) and "Exportar" not in _tops(win)  # se empieza en Ver
    win.set_ui_mode("pericial", quiet=True)
    assert _tops(win) == ["Archivo", "Edición", "Ver", "Reproducir", "Analizar", "Comparar", "Editar vídeo", "Exportar",
                          "Audio", "Caso", "Ayuda"]
    keys = [a.text().split("&")[1][0].lower() for a in win.menuBar().actions() if a.isVisible()]
    assert len(set(keys)) == len(keys)  # cada menú con su letra de Alt
    _open(win, _clip(tmp_path / "v.mp4"))
    assert "Fotograma actual…" in [a.text() for a in _menu(win, "Exportar").actions()]
    win.open_file(_photo(tmp_path / "f.png"))
    assert wait(lambda: win.state.is_image)
    pump(0.3)
    assert "Editar vídeo" not in _tops(win) and _tops(win).count("Exportar") == 1
    assert "Tal como se ve (ajustes y giro)…" in [a.text() for a in _menu(win, "Exportar").actions()]
    win.set_ui_mode("ver", quiet=True)
    assert _tops(win) == ["Archivo", "Edición", "Ver", "Reproducir", "Audio", "Ayuda"]
    assert win.analyze_act.isVisible()  # Ctrl+Mayús+A sigue pasando a Pericial desde Ver
    win.set_ui_mode("editar", quiet=True)
    assert win.a_cut.isVisible()  # esconder el menú no esconde lo que comparte con el botón


def test_finder_answers_to_velocidad(win):  # noqa: F811
    from visorpericial.dialogs.f7_dialogs import CommandPalette
    win.set_ui_mode("pericial", quiet=True)
    p = CommandPalette(win)
    p.edit.setText("velocidad")
    found = [p.list.item(i).text() for i in range(p.list.count())]
    assert any("Medir velocidad" in t for t in found)
    win.show_measure()
    assert win.tabs.currentIndex() == 3


def test_clean_metadata_is_a_setting_at_the_end(win):  # noqa: F811
    for b in (win.edit_btn, win.exp_btn, win.photo_btn, win.batch_btn):
        acts = b.menu().actions()
        assert acts[-1] is win.sanitize_act and acts[-2].isSeparator() and not acts[0].isCheckable()


# ---------------------------------------------------------------- tramo, medir, lista, avisos
@needs_ff
def test_range_buttons_need_a_range(win, tmp_path):  # noqa: F811
    win.set_ui_mode("editar", quiet=True)
    _open(win, _clip(tmp_path / "v.mp4"))
    assert not any(b.isEnabled() for b in win._range_btns + win._seg_btns)
    assert "Marque antes" in win._range_btns[0].toolTip()
    win.in_f, win.out_f = 2, 8
    win._update_range()
    assert all(b.isEnabled() for b in win._range_btns) and "Marque antes" not in win._range_btns[0].toolTip()
    win.add_segment()
    assert not any(b.isEnabled() for b in win._range_btns) and all(b.isEnabled() for b in win._seg_btns)


@needs_ff
def test_nudge_buttons_need_their_point(win, tmp_path):  # noqa: F811
    win.set_ui_mode("pericial", quiet=True)
    _open(win, _clip(tmp_path / "v.mp4"))
    win.meas["a"] = 3
    win._update_measure()
    assert all(b.isEnabled() for b in win.nudge_btns["a"]) and not any(b.isEnabled() for b in win.nudge_btns["b"])


@needs_ff
def test_file_list_gives_the_room_to_the_name(win, tmp_path):  # noqa: F811
    names = [f"camara_entrada_principal_2026-12-01_{h}-00.mp4" for h in (10, 11)]
    src = Path(_clip(tmp_path / "v.mp4"))
    for n in names:
        (tmp_path / n).write_bytes(src.read_bytes())
    win.files.add_paths([str(tmp_path / n) for n in names], manual=True)
    win.files.set_view("detalles")
    pump(0.3)
    t = win.files.table
    assert t.isColumnHidden(1)  # el tipo lo dice el icono
    assert t.columnWidth(0) >= t.viewport().width() - 1
    win.files.set_view("compacta")
    assert all(t.isColumnHidden(c) for c in range(1, 6))


def test_problem_notices_are_read_whole(win):  # noqa: F811
    from visorpericial.dialogs.notices_dialog import NoticesDialog
    from visorpericial.ui import feedback
    text = "Se descartó el ajuste porque ahora se está viendo otro archivo. Vuelva a pedirlo en su pestaña, por favor."
    t = feedback.toast(win, "Ajuste automático", text, level="warn")
    assert t.label.text().endswith(text) and t.label.wordWrap()
    t = feedback.toast(win, "Problema", "palabra " * 400, level="alert")
    assert t.label.text().endswith("…") and t.height() < 110  # sin tapar la imagen
    feedback.toast(win, "Nombre <raro>", "a & b\nsegunda línea", folder="/tmp")
    shown = NoticesDialog(win).text.toPlainText()
    assert text in shown and "Nombre <raro>" in shown and "segunda línea" in shown and "Mostrar en carpeta" in shown


# ---------------------------------------------------------------- registro de custodia
SHA = "ab12" * 16
WIN = r"C:\Casos\Atropello\camara 1.mp4"


def _case(tmp_path):
    from visorpericial.custody import CaseFolder
    c = CaseFolder(tmp_path / "caso")
    c.log("Archivo abierto (solo lectura)", entrada=WIN, entrada_sha256=SHA, detalles={"md5": "cd" * 16})
    c.log("Exportación de fotograma", entrada=WIN, entrada_sha256=SHA,
          salidas=[{"archivo": r"C:\Casos\f_000308.png", "sha256": SHA}], comando=["ffmpeg", "-i", WIN],
          detalles={"fotograma": 308, "clave_desconocida": {"x": [1, 2.5], "ok": True}})
    c.log("Medición entre fotogramas", entrada=WIN, detalles={"frames": 25, "dt": 1.0, "ms": 12.5})
    c.log("Verificación de integridad", entrada=WIN, detalles={"coincide": False, "sha256_al_abrir": SHA})
    with open(c.log_path, "a", encoding="utf-8") as f:
        f.write('{"fecha": rota\n')
    return c


def test_log_summary_is_readable(tmp_path):
    pytest.importorskip("PySide6")
    rows = log_view.summary(_case(tmp_path).entries())
    assert [r["n"] for r in rows] == [1, 2, 3, 4, 5, 6]
    assert rows[1]["archivo"] == "camara 1.mp4" and rows[1]["resultado"] == "Huella anotada"  # sin rutas
    assert rows[2]["resultado"] == "f_000308.png"
    assert rows[3]["resultado"] == "25 intervalos, 1.000 s, 45.0 km/h de media"
    assert "NO COINCIDE" in rows[4]["resultado"]
    assert rows[5]["danada"] and "dañado" in rows[5]["resultado"]
    assert rows[0]["fecha"][2] == "/" and "T" not in rows[0]["fecha"]


def test_log_annex_loses_nothing(tmp_path):
    pytest.importorskip("PySide6")
    entries = _case(tmp_path).entries()
    const = log_view.constant_keys(entries)
    assert {"usuario", "equipo", "software"} <= const
    head = dict(log_view.common(entries))
    for e in entries:
        text = "\n".join(f"{k}: {v}" for k, v in log_view.annex(e, const))
        for k in ("fecha", "entrada", "entrada_sha256", "comando"):
            if e.get(k):
                assert str(e[k]) in text
        for s in e.get("salidas", []):
            assert s["archivo"] in text and s["sha256"] in text
        for k, v in e.get("detalles", {}).items():
            assert log_view.value(v) in text
        for k in log_view.COMMON:
            if e.get(k):
                assert e[k] in (head[log_view.LABELS[k]] if k in const else text)
    odd = dict(log_view.annex(entries[2]))
    assert odd["Clave desconocida"] == "X: 1, 2.5; Ok: Sí"  # sin llaves ni comillas de programador


def test_log_survives_any_entry():
    for e in ({}, {"accion": None, "detalles": "texto"}, {"detalles": {"tramos": []}, "salidas": []},
              {"entrada": "/a/b.mp4 | /c/d.mp4", "salidas": [{"archivo": None}]}, {"fecha": "ayer"},
              {"detalles": {"dt": None, "coincide": None, "cambiados": 3, "manifiesto": 1, "total": 2}}):
        assert log_view.summary([e])[0]["resultado"]
        assert isinstance(log_view.annex(e), list)
        assert log_view.pdf_body([e], "caso")


def test_log_window_and_pdf(win, tmp_path, monkeypatch):  # noqa: F811
    from visorpericial.dialogs import save
    from visorpericial.dialogs.ops_dialogs import LogDialog
    c = _case(tmp_path)
    d = LogDialog(c, win)
    assert d.table.columnCount() == 5 and d.table.rowCount() == 6
    assert not d.warn.isHidden() and "DAÑADO" in d.warn.text()
    d.table.setCurrentCell(2, 0)
    assert SHA in d.detail.toPlainText() and WIN in d.detail.toPlainText()  # se copia entera, sin cortes dentro
    out = tmp_path / "r.pdf"
    monkeypatch.setattr(save, "save_dialog", lambda *a, **k: str(out))
    d.export_pdf()
    assert out.read_bytes().startswith(b"%PDF") and out.stat().st_size > 5000
    body = log_view.pdf_body(c.entries(), c.root, c.integrity_note())
    assert body.index("Resumen") < body.index("Anexo") and "DAÑADO" in body and "near_duplicates" not in body
