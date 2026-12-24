"""Correcciones de uso pedidas por Lucas el 18-12-2026: avisos discretos con historial, arrastrar abre solo ese
archivo, sin posición del cursor, histograma visible y editable, forma de onda visible, Ctrl+Z en toda la
ventana y lista de archivos con selección múltiple, quitar y reordenar arrastrando."""
from __future__ import annotations

import shutil

import pytest
from PIL import Image

from test_v0110_auditoria import _pump, _video, win  # noqa: F401  (fixture)


def _photos(tmp, n=4):
    out = []
    for i in range(n):
        p = tmp / f"foto_{i}.png"
        Image.new("RGB", (64, 48), (40 * i, 90, 120)).save(p)
        out.append(p)
    return out


def test_toasts_are_one_line_max_three_and_all_kept(win):
    from visorpericial.ui import feedback
    w, app, tmp = win
    n0 = len(feedback.history())
    for i in range(5):
        feedback.toast(w, f"Aviso {i}", "Texto largo " * 40)
    _pump(app, 5)
    vis = [t for t in w._toasts if t.isVisible()]
    assert len(vis) == feedback.MAX_VISIBLE
    assert all(t.height() <= 40 for t in vis)  # una línea, no media pantalla
    assert all(t.width() <= 500 for t in vis)  # 420 de texto como mucho, más el punto y el botón de cerrar
    assert len(feedback.history()) == n0 + 5  # todos quedan en «Avisos»
    assert w.avisos_btn.text() == str(len(feedback.history()))
    w.statusBar().showMessage("Cambio de prueba", 1000)
    assert feedback.history()[-1]["titulo"] == "Cambio de prueba"


def test_drop_one_file_opens_only_that_file(win):
    from PySide6.QtCore import QMimeData, QPointF, QUrl, Qt
    from PySide6.QtGui import QDropEvent
    w, app, tmp = win
    ph = _photos(tmp)
    md = QMimeData()
    md.setUrls([QUrl.fromLocalFile(str(ph[1]))])
    ev = QDropEvent(QPointF(10, 10), Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier)
    w.dropEvent(ev)
    _pump(app, 30)
    while w.files.batches_pending():
        w.files._drain_batches()
    assert [e.path for e in w.files.model.entries] == [str(ph[1])]
    assert w.state.path == str(ph[1])


def test_no_cursor_position_box(win):
    w, app, tmp = win
    assert not hasattr(w, "video_pix") and not hasattr(w, "photo_pix")


def test_histogram_in_adjust_panel_is_editable(win):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtCore import QEvent
    w, app, tmp = win
    h = w.levels_hist
    h.resize(256, 110)

    def press(x, kind=QEvent.MouseButtonPress):
        e = QMouseEvent(kind, QPointF(x, 100), QPointF(x, 100), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
        {QEvent.MouseButtonPress: h.mousePressEvent, QEvent.MouseMove: h.mouseMoveEvent,
         QEvent.MouseButtonRelease: h.mouseReleaseEvent}[kind](e)
    press(1)
    press(40, QEvent.MouseMove)
    press(40, QEvent.MouseButtonRelease)
    assert 14 <= w.lv_black.value() <= 17
    press(254)
    press(200, QEvent.MouseMove)
    press(200, QEvent.MouseButtonRelease)
    assert 77 <= w.lv_white.value() <= 80
    g0 = w.sliders["gamma"].value()
    mid = h._x(h._pos()["gamma"])
    press(mid)
    press(mid - 30, QEvent.MouseMove)
    press(mid - 30, QEvent.MouseButtonRelease)
    assert w.sliders["gamma"].value() > g0  # a la izquierda aclara
    h.mouseDoubleClickEvent(None)
    assert (w.lv_black.value(), w.lv_white.value(), w.sliders["gamma"].value()) == (0, 100, 0)


def test_wave_on_by_default_and_in_both_modes(win, media_dir):
    w, app, tmp = win
    assert w.wave_act.isChecked() and w.wave_btn.isChecked()
    w.set_ui_mode("ver", quiet=True)
    assert w.wave_act.isVisible()
    w.wave_btn.setChecked(False)  # sin archivo la barra está desactivada: se cambia el estado directamente
    assert not w.wave_act.isChecked()
    w.wave_btn.setChecked(True)
    assert w.wave_act.isChecked()
    w.timeline.set_wave([0.5] * 100, 0.1)
    assert w.timeline.height() >= 80 or w.timeline.minimumHeight() >= 80


def test_ctrl_z_undoes_range_markers_and_list(win, media_dir):
    w, app, tmp = win
    _video(w, app, media_dir)
    w.goto_frame(10)
    _pump(app, 10)
    w.mark_in()
    assert w.in_f is not None
    w.undo_any()
    assert w.in_f is None
    w.redo_any()
    assert w.in_f is not None
    n = len(w.marker_store.items)
    w.add_marker()
    assert len(w.marker_store.items) == n + 1
    w.undo_any()
    assert len(w.marker_store.items) == n
    w.redo_any()
    assert len(w.marker_store.items) == n + 1
    # lista: quitar y reordenar
    ph = _photos(tmp)
    w.files.add_paths([str(p) for p in ph], manual=True)
    order = [e.path for e in w.files.model.entries]
    gone = [w.files.model.by_path(str(ph[1])), w.files.model.by_path(str(ph[2]))]
    w.files.remove_entries(gone)
    assert str(ph[1]) not in [e.path for e in w.files.model.entries]
    w.undo_any()
    assert [e.path for e in w.files.model.entries] == order
    assert w.undo_act.isEnabled()


def test_list_multi_select_remove_and_drag_reorder(win):
    from PySide6.QtCore import QItemSelectionModel
    w, app, tmp = win
    ph = _photos(tmp, 5)
    w.files.add_paths([str(p) for p in ph], manual=False)
    f = w.files
    v = f.active_view()
    assert v.selectionMode() == v.SelectionMode.ExtendedSelection
    assert v.dragEnabled() and v.acceptDrops()
    sm = v.selectionModel()
    for r in (0, 3):
        sm.select(f.proxy.index(r, 0), QItemSelectionModel.Select | QItemSelectionModel.Rows)
    sel = [e.path for e in f.selected_entries()]
    assert len(sel) == 2
    f.remove_selected()
    left = [e.path for e in f.model.entries]
    assert len(left) == 3 and not set(sel) & set(left)
    # arrastrar el último delante del primero
    last = f.model.by_path(left[-1])
    f.move_ids_to([last.id], 0)
    vis = [f.entry_at(f.proxy.index(i, 0)).path for i in range(f.proxy.rowCount())]
    assert vis == [left[-1]] + left[:-1]
    assert f.model.manual_order
    w.undo_any()
    vis = [f.entry_at(f.proxy.index(i, 0)).path for i in range(f.proxy.rowCount())]
    assert vis == left
