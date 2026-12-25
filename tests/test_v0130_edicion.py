"""0.13.0: recorte arrastrando desde los extremos, menú del botón derecho en la línea de tiempo, espacio
siempre, Ctrl+Z en el editor de marcas y en la ventana, exportar fotograma como el anterior, barra superior
que no se oculta y ayuda con buscador."""
from __future__ import annotations

import time
from pathlib import Path

import pytest

from test_v0110_auditoria import _pump, _video, win  # noqa: F401  (fixture)
from test_f4 import editor  # noqa: F401  (fixture)


def _wait(app, cond, t=30):
    t0 = time.time()
    while not cond() and time.time() - t0 < t:
        app.processEvents()
        time.sleep(0.01)
    assert cond()


def _activate(app, w):
    from PySide6.QtWidgets import QApplication
    w.raise_()
    w.activateWindow()
    _pump(app, 5)


def _mouse(wdg, kind, x, y):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication
    t = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease}[kind]
    p = QPointF(x, y)
    btn = Qt.NoButton if kind == "move" else Qt.LeftButton
    held = Qt.NoButton if kind == "release" else Qt.LeftButton
    QApplication.sendEvent(wdg, QMouseEvent(t, p, wdg.mapToGlobal(p), btn, held, Qt.NoModifier))


# ------------------------------------------------------------------ asas en los extremos
def test_edge_handles_drag_from_the_ends_makes_the_range(win, media_dir):
    w, app, _ = win
    _video(w, app, media_dir)
    w.set_ui_mode("editar", quiet=True)
    tl = w.timeline
    if not tl.duration:
        tl.set_duration(3.0)  # sin pantalla (pruebas) mpv no informa la duración
        real = tl.set_duration  # …y al leer la ficha del vídeo, más tarde, no debe volver a ponerla a cero
        tl.set_duration = lambda d, *a: real(d or 3.0, *a)
    assert tl.edge_handles and w.in_f is None and w.out_f is None
    y = int(tl.height() / 2)
    x0 = int(round(tl._x(0.0)))
    assert tl._handle_at(x0) == "in" and tl._handle_at(int(tl._x(3.0))) == "out"
    # clic sin arrastrar en el asa del principio: no marca nada
    _mouse(tl, "press", x0, y)
    _mouse(tl, "release", x0, y)
    _pump(app, 3)
    assert w.in_f is None and w.out_f is None and tl.in_t is None
    # arrastrar el asa del principio hasta 1 s: tramo de 1 s al final
    x1 = int(round(tl._x(1.0)))
    _mouse(tl, "press", x0, y)
    _mouse(tl, "move", x1, y)
    _mouse(tl, "release", x1, y)
    _pump(app, 3)
    assert w.in_f is not None and 20 <= w.in_f <= 30 and w.out_f == len(w.state.index) - 1
    w.undo_any()
    assert w.in_f is None and w.out_f is None
    w.set_ui_mode("ver", quiet=True)
    assert not tl.edge_handles


# ------------------------------------------------------------------ botón derecho en la línea de tiempo
def test_timeline_context_menu_marks_and_explains_cuts(win, media_dir):
    from PySide6.QtCore import QPoint
    w, app, _ = win
    _video(w, app, media_dir)
    w._timeline_menu(1.0, QPoint(10, 10))
    m = w._last_timeline_menu
    acts = {a.text(): a for a in m.actions() if not a.isSeparator()}
    assert m.toolTipsVisible()
    smart = next(a for t, a in acts.items() if t.startswith("Recortar sin pérdida: corte inteligente"))
    snap = next(a for t, a in acts.items() if t.startswith("Recortar sin pérdida: sin recodificar"))
    assert "fotograma clave" in smart.toolTip() and "tal cual" in snap.toolTip()
    assert not smart.isEnabled() and not snap.isEnabled()  # aún no hay tramo
    acts["Marcar el inicio del tramo aquí"].trigger()
    m.close()
    assert w.in_f == w.state.index.frame_at(1.0)
    w._timeline_menu(2.0, QPoint(10, 10))
    m = w._last_timeline_menu
    acts = {a.text(): a for a in m.actions() if not a.isSeparator()}
    acts["Marcar el final del tramo aquí"].trigger()
    m.close()
    assert w.out_f == w.state.index.frame_at(2.0)
    w._timeline_menu(2.0, QPoint(10, 10))
    m = w._last_timeline_menu
    acts = {a.text(): a for a in m.actions() if not a.isSeparator()}
    assert all(acts[t].isEnabled() for t in acts if t.startswith("Recortar sin pérdida"))
    assert any("como el anterior" in t for t in acts) and any("marcador" in t for t in acts)
    m.close()


@pytest.mark.parametrize("mode", ["smart", "snap"])
def test_quick_cut_from_menu_without_options_window(win, media_dir, tmp_path, monkeypatch, mode):
    from visorpericial.dialogs import ops_dialogs
    w, app, _ = win
    _video(w, app, media_dir)
    out = tmp_path / f"corte_{mode}.mp4"
    monkeypatch.setattr(ops_dialogs, "ask_file", lambda *a, **k: out)
    w.in_f, w.out_f = 15, 40  # GOP 10: 15 no es clave
    w._update_range()
    w.quick_cut(mode)
    _wait(app, lambda: out.exists() and out.stat().st_size > 0 and not w.tasks.tasks, 60)
    from test_v05 import _frames
    n = _frames(out)[3]
    # corte inteligente: exacto (antes salían 2 fotogramas de más); sin recodificar: desde el clave 10, con los
    # fotogramas de referencia que necesitan los B del final (queda anotado en el registro)
    assert n == 26 if mode == "smart" else 31 <= n <= 33


def test_cut_dialog_modes_have_tooltips(win, media_dir):
    from PySide6.QtCore import Qt
    from visorpericial.dialogs.ops_dialogs import CutDialog
    w, app, _ = win
    _video(w, app, media_dir)
    d = CutDialog(w.state, w.case, 15, 40, w)
    tips = [d.mode.itemData(i, Qt.ToolTipRole) for i in range(d.mode.count())]
    assert tips[0] and "fotograma clave" in tips[0]
    assert any(t and "recodifican" in t for t in tips)
    assert CutDialog.smart_possible(w.state, 15) and CutDialog.smart_possible(w.state, 10)
    d.deleteLater()


# ------------------------------------------------------------------ espacio
def test_space_plays_with_focus_in_file_list_but_not_in_text(win, media_dir, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    w, app, _ = win
    _video(w, app, media_dir)
    calls = []
    monkeypatch.setattr(w, "toggle_play", lambda: calls.append(1))
    w.set_ui_mode("pericial", quiet=True)
    w.set_files_visible(True)
    _activate(app, w)
    view = w.files.table
    view.setFocus()
    _pump(app, 3)
    QTest.keyClick(view, Qt.Key_Space)
    _pump(app, 3)
    assert calls == [1]
    w.files.search.setFocus()
    _pump(app, 3)
    QTest.keyClick(w.files.search, Qt.Key_Space)
    _pump(app, 3)
    assert calls == [1] and w.files.search.text() == " "
    w.files.search.clear()


# ------------------------------------------------------------------ Ctrl+Z
def test_undo_filter_reaches_window_unless_text_has_its_own(monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QLineEdit, QVBoxLayout, QWidget
    from visorpericial.ui import undo_keys
    app = QApplication.instance() or QApplication([])
    w = QWidget()
    le = QLineEdit(w)
    QVBoxLayout(w).addWidget(le)
    calls = []
    undo_keys.install(w, lambda: calls.append("u"), lambda: calls.append("r"))
    w.show()
    _activate(app, w)
    le.setFocus()
    _pump(app, 3)
    QTest.keyClick(le, Qt.Key_Z, Qt.ControlModifier)
    assert calls == ["u"]  # campo vacío: nada que deshacer en él → la ventana
    QTest.keyClicks(le, "abc")
    QTest.keyClick(le, Qt.Key_Z, Qt.ControlModifier)
    assert calls == ["u"] and le.text() == ""  # el campo deshace lo escrito
    QTest.keyClick(le, Qt.Key_Z, Qt.ControlModifier | Qt.ShiftModifier)
    assert le.text() == "abc"
    le.clearFocus()
    w.setFocus()
    QTest.keyClick(w, Qt.Key_Z, Qt.ControlModifier | Qt.ShiftModifier)
    assert calls[-1] == "r"
    w.close()


def test_marks_editor_ctrl_z_undoes_marks(editor):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from visorpericial.annotations.commands import snapshot
    from visorpericial.annotations.model import Mark
    ed, app = editor[0], editor[1]
    ed.show()
    _activate(app, ed)
    before = snapshot(ed)
    ed.add_mark(Mark(kind="arrow", pts=[[0.1, 0.1], [0.5, 0.5]]), before, "Flecha")
    assert len(ed.doc.marks) == 1
    ed.canvas.setFocus()
    _pump(app, 3)
    QTest.keyClick(ed.canvas, Qt.Key_Z, Qt.ControlModifier)
    assert len(ed.doc.marks) == 0
    QTest.keyClick(ed.canvas, Qt.Key_Z, Qt.ControlModifier | Qt.ShiftModifier)
    assert len(ed.doc.marks) == 1
    ed.undo.setClean()
    ed._merged_dirty = False
    ed.close()


def test_main_undo_with_focus_in_empty_text_field_undoes_markers(win, media_dir):
    w, app, _ = win
    _video(w, app, media_dir)
    w.goto_frame(10)
    w.add_marker()
    assert len(w.marker_store.items) == 1
    w.set_files_visible(True)
    _activate(app, w)
    w.files.search.setFocus()
    _pump(app, 3)
    w.undo_any()
    assert len(w.marker_store.items) == 0
    w.redo_any()
    assert len(w.marker_store.items) == 1


# ------------------------------------------------------------------ exportar fotograma como el anterior
def test_export_frame_again_is_per_video_and_asks_only_the_first_time(win, media_dir, tmp_path, monkeypatch):
    import visorpericial.window.export_image as mw
    w, app, _ = win
    _video(w, app, media_dir)
    folder = tmp_path / "salida"
    folder.mkdir()
    asked = []
    monkeypatch.setattr(mw.ExportFrameDialog, "exec", lambda self: (asked.append(1), 1)[1])
    monkeypatch.setattr(mw, "ask_file", lambda parent, default, *a, **k: folder / Path(default).name)
    w.goto_frame(5)
    w.export_frame_again()  # el primero de este vídeo: pregunta
    _wait(app, lambda: len(list(folder.glob("*_f000005.png"))) == 1 and not w.tasks.tasks)
    assert asked == [1]
    monkeypatch.setattr(mw, "ask_file", lambda *a, **k: pytest.fail("no debe preguntar dónde"))
    w.goto_frame(12)
    w.export_frame_again()  # el segundo: sin preguntar, misma carpeta
    _wait(app, lambda: len(list(folder.glob("*_f000012.png"))) == 1 and not w.tasks.tasks)
    assert asked == [1]
    w.goto_frame(12)
    w.export_frame_again()  # el mismo fotograma otra vez: nombre nuevo, nunca escribe encima
    _wait(app, lambda: len(list(folder.glob("*_f000012_2.png"))) == 1 and not w.tasks.tasks)
    # otro vídeo: su primer fotograma vuelve a preguntar
    assert str(media_dir / "frozen.mp4") not in w._frame_export_prefs
    assert w._frame_export_prefs[w.state.path]["folder"] == str(folder)


# ------------------------------------------------------------------ barra superior
def test_toolbar_cannot_be_hidden_by_mistake(win):
    w, app, _ = win
    assert not w.toolbar.toggleViewAction().isVisible()
    w.toolbar.hide()
    w.set_ui_mode("editar", quiet=True)
    assert w.toolbar.isVisible()
    st = w.saveState(w.LAYOUT_VERSION)
    w.toolbar.hide()
    w.restoreState(st, w.LAYOUT_VERSION)
    w._apply_ui_mode()
    assert w.toolbar.isVisible()


# ------------------------------------------------------------------ ayuda
def test_help_is_up_to_date():
    from visorpericial import APP_VERSION, help as H
    # REGLA: la ayuda se actualiza con cada versión (CLAUDE.md). Al subir la versión, revise la ayuda.
    assert H.NOVEDADES_VERSION == APP_VERSION
    titles = [t for t, _k, _b in H.SECTIONS]
    assert any("tres modos" in t.lower() for t in titles) and any(APP_VERSION in t for t in titles)


def test_help_search_and_window(win):
    from visorpericial import help as H
    from visorpericial.glossary import GLOSSARY
    assert H.search("recortar inteligente") and H.search("RECORTAR") == H.search("recortar")
    assert any("Exportar fotogramas" == t for t, _ in H.search("como el anterior"))
    assert H.search("huella", GLOSSARY) and not H.search("zzzqqq", GLOSSARY)
    assert H.search("camara")  # sin acentos también
    w, app, _ = win
    w.show_help("modo editar")
    d = w._help_dlg
    assert d.isVisible() and d.topics.count() >= 1 and "Editar" in d.view.toPlainText()
    d.search.setText("zzzqqq")
    assert d.topics.count() == 0 and "No se ha encontrado" in d.view.toPlainText()
    d.close()


def test_new_shortcuts_listed(win):
    from visorpericial.window.common import SHORTCUTS
    flat = [k for _s, items in SHORTCUTS for k, _d in items]
    assert any("Alt+E" in k for k in flat) and "F1" in flat
