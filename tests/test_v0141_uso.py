"""0.14.1: fallos de manejo de la prueba de uso de la 0.14.0 (distancia, teclado, tramos perdidos, archivo dañado)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from test_v0134_fallos import _clip, _photo, needs_ff, pump, qtbot_app, wait, win  # noqa: F401


# ---------------------------------------------------------------- casillas con decimales
@pytest.mark.parametrize("text,want", [
    ("25.5", 25.5), ("25,5", 25.5), ("1.250,75", 1250.75), ("1,250.75", 1250.75), (",5", 0.5), ("12", 12.0),
    ("1.250", 1.25), ("1.234.567,8", 1234567.8), ("1.2.3", None), ("1,2,3", None), ("", None), ("12.34,56", None)])
def test_parse_decimal(text, want):
    pytest.importorskip("PySide6")
    from visorpericial.ui.decimal_spin import parse_decimal
    assert parse_decimal(text) == want


@pytest.mark.parametrize("lang", ["es_ES", "en_US", "C"])
def test_distance_accepts_point_and_comma_in_any_language(qtbot_app, tmp_path, monkeypatch, lang):  # noqa: F811
    from PySide6.QtCore import QLocale
    from PySide6.QtTest import QTest
    before = QLocale()
    QLocale.setDefault(QLocale(lang))
    w = qtbot_app(tmp_path, monkeypatch)
    try:
        w.tabs.setEnabled(True)  # sin archivo abierto el panel está apagado
        for text, want in (("25.5", 25.5), ("25,5", 25.5), ("1.250,75", 1250.75), ("7,", 7.0)):
            w.dist.setValue(0)
            w.dist.selectAll()
            QTest.keyClicks(w.dist, text)
            w.dist.interpretText()
            assert w.dist.value() == want, text
        w.dist.setValue(25.5)
        assert w.dist.text() == "25.50 m"
    finally:
        QLocale.setDefault(before)
        w.close()


def test_no_decimal_box_depends_on_the_system_language():
    root = Path(__file__).resolve().parent.parent / "visorpericial"
    bad = [p.name for p in root.rglob("*.py") if "QDoubleSpinBox()" in p.read_text(encoding="utf-8")]
    assert not bad


def test_decimal_box_keeps_its_special_text(win):  # noqa: F811
    from visorpericial.ui.decimal_spin import DecimalSpinBox
    b = DecimalSpinBox(win)
    b.setRange(0, 100)
    b.setSpecialValueText("No")
    b.setValue(5)
    b.setValue(0)
    b.interpretText()
    assert b.text() == "No" and b.value() == 0


# ---------------------------------------------------------------- teclado
def _ready(w, path):
    w.open_file(path)
    assert wait(lambda: w.state.path == str(Path(path).resolve()) and len(w.state.index) > 0)


def _needs_picture(w):
    """Moverse por el vídeo exige que mpv dibuje: sin OpenGL (pantalla simulada) no hay posición."""
    if not wait(lambda: w._time() is not None, 6):
        pytest.skip("aquí mpv no puede dibujar (sin OpenGL)")


@needs_ff
def test_keys_reach_the_video_from_the_file_list(win, tmp_path):  # noqa: F811
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    win.set_ui_mode("editar", quiet=True)
    v, img = _clip(tmp_path / "video.mp4"), _photo(tmp_path / "img.png")
    win.files.add_paths([v, img], manual=True)
    win.open_entry(win.files.model.by_path(v))
    assert wait(lambda: len(win.state.index) > 0)
    _needs_picture(win)
    view = win.files.active_view()
    QTest.keyClick(view, Qt.Key_I)
    assert win.in_f == 0 and win.state.path == str(Path(v).resolve())  # antes saltaba a «img.png»
    pump(0.6)
    assert win.state.path == str(Path(v).resolve())
    QTest.keyClick(view, Qt.Key_Right)
    assert wait(lambda: win.current_frame() == 1)
    QTest.keyClick(view, Qt.Key_Down)  # arriba y abajo siguen recorriendo la lista
    assert wait(lambda: win.state.path == str(Path(img).resolve()))


@needs_ff
def test_frame_box_returns_the_keyboard(win, tmp_path):  # noqa: F811
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    win.set_ui_mode("editar", quiet=True)
    _ready(win, _clip(tmp_path / "v.mp4"))
    _needs_picture(win)
    win.activateWindow()
    win.focus_frame_box()
    if not wait(lambda: win.frame_spin.hasFocus(), 3):
        pytest.skip("aquí no hay foco de teclado")
    QTest.keyClicks(win.frame_spin, "7")
    QTest.keyClick(win.frame_spin, Qt.Key_Return)
    assert wait(lambda: QApplication.focusWidget() is win.view) and wait(lambda: win.current_frame() == 7)
    QTest.keyClick(QApplication.focusWidget(), Qt.Key_I)
    assert win.in_f == 7
    win.focus_frame_box()
    QTest.keyClicks(win.frame_spin, "3")
    QTest.keyClick(win.frame_spin, Qt.Key_Escape)
    assert wait(lambda: QApplication.focusWidget() is win.view)
    assert win.current_frame() == 7 and win.frame_spin.value() == 7  # Escape descarta lo escrito


# ---------------------------------------------------------------- panel Medir
@needs_ff
def test_measure_panel_keeps_its_width(win, tmp_path):  # noqa: F811
    from PySide6.QtWidgets import QScrollArea
    win.set_ui_mode("pericial", quiet=True)
    _ready(win, _clip(tmp_path / "v.mp4"))
    win.meas = {"a": 0, "b": 15}
    win.tabs.setCurrentIndex(3)
    for d in (0.0, 25.5, 99999.0):
        win.dist.setValue(d)
        win._update_measure()
        pump(0.2)
        sc = win.tabs.widget(3)
        assert isinstance(sc, QScrollArea) and sc.horizontalScrollBar().maximum() == 0, d


# ---------------------------------------------------------------- lo marcado en cada archivo
def _mark(w):
    w.in_f, w.out_f, w.segments, w.meas = 3, 12, [(2, 5), (8, 11)], {"a": 4, "b": 14}
    w._refresh_segments()
    w._update_range()
    w.dist.setValue(25.5)
    w.meas_src.setText("cinta")


def _marked(w):
    return (w.in_f, w.out_f, w.segments, w.meas, w.dist.value(), w.meas_src.text()) == (
        3, 12, [(2, 5), (8, 11)], {"a": 4, "b": 14}, 25.5, "cinta")


@needs_ff
def test_marks_survive_changing_file_and_closing(qtbot_app, tmp_path, monkeypatch):  # noqa: F811
    a, b = _clip(tmp_path / "a.mp4"), _clip(tmp_path / "b.mp4")
    w = qtbot_app(tmp_path, monkeypatch)
    try:
        w.set_ui_mode("editar", quiet=True)
        w.files.add_paths([a, b], manual=True)
        w.open_entry(w.files.model.by_path(a))
        assert wait(lambda: w._work_path == str(Path(a).resolve()))
        _mark(w)
        w.open_entry(w.files.model.by_path(b))
        assert w.in_f is None and w.segments == [] and w.meas == {"a": None, "b": None} and w.meas_src.text() == ""
        assert wait(lambda: w._work_path == str(Path(b).resolve()))
        assert w.in_f is None and w.dist.value() == 0
        w.open_entry(w.files.model.by_path(a))
        assert wait(lambda: w._work_path == str(Path(a).resolve())) and _marked(w)
        root = Path(w.case.root)
    finally:
        w.close()
    assert "a.mp4" in (root / "trabajo.json").read_text(encoding="utf-8")
    w = qtbot_app(tmp_path, monkeypatch)
    try:
        assert Path(w.case.root) == root
        w.set_ui_mode("editar", quiet=True)
        w.open_file(a)
        assert wait(lambda: w._work_path == str(Path(a).resolve())) and _marked(w)
        w.clear_range()
        w.segments = []
        w.clear_measure()
        w.dist.setValue(0)
        w.keep_work()
        assert w.work_store.get(a) is None  # lo que se quita no vuelve
    finally:
        w.close()


@needs_ff
def test_leaving_before_the_index_does_not_erase_marks(win, tmp_path):  # noqa: F811
    a, b = _clip(tmp_path / "a.mp4"), _clip(tmp_path / "b.mp4")
    _ready(win, a)
    _mark(win)
    win.open_file(b, new_tab=False)
    win.open_file(a, new_tab=False)
    win.open_file(b, new_tab=False)  # sin dar tiempo a leer el índice de «a»
    assert win.work_store.get(str(Path(a).resolve()))["segments"]


@needs_ff
def test_marks_of_a_changed_file_are_not_applied(win, tmp_path):  # noqa: F811
    a, b = _clip(tmp_path / "a.mp4"), _clip(tmp_path / "b.mp4")
    _ready(win, a)
    _mark(win)
    win.open_file(b, new_tab=False)
    _clip(tmp_path / "a.mp4", dur=3)
    win.open_file(a, new_tab=False)
    assert wait(lambda: win._work_path == str(Path(a).resolve()))
    assert win.in_f is None and win.segments == []


@needs_ff
def test_privacy_mode_does_not_write_marks(win, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(win, "privacy_mode", lambda: True)
    a, b = _clip(tmp_path / "a.mp4"), _clip(tmp_path / "b.mp4")
    _ready(win, a)
    _mark(win)
    win.open_file(b, new_tab=False)
    assert not (Path(win.case.root) / "trabajo.json").exists()
    win.open_file(a, new_tab=False)
    assert wait(lambda: win._work_path == str(Path(a).resolve())) and _marked(win)


def test_work_store_follows_time_and_keeps_unreadable_files(tmp_path):
    from visorpericial.library.work_store import WorkStore
    s = WorkStore(tmp_path)
    assert s.put("/x/a.mp4", "1:1", {"in": [3, 0.3]}) and WorkStore(tmp_path).get("/x/a.mp4")["in"] == [3, 0.3]
    assert s.put("/x/a.mp4", "2:2", {}) and s.get("/x/a.mp4")  # vacío y de otra versión: no borra
    assert s.put("/x/a.mp4", "1:1", {}) and s.get("/x/a.mp4") is None
    f = tmp_path / "trabajo.json"
    f.write_text("{roto", encoding="utf-8")
    s = WorkStore(tmp_path)
    assert s.problem and not s.put("/x/a.mp4", "1:1", {"in": [3, 0.3]}) and f.read_text(encoding="utf-8") == "{roto"
    f.write_text(json.dumps({"schema": 1, "files": {}}), encoding="utf-8")
    assert WorkStore(tmp_path).problem is None


# ---------------------------------------------------------------- archivo dañado
@needs_ff
def test_broken_file_shows_nothing_of_the_previous_one(win, tmp_path, monkeypatch):  # noqa: F811
    from PySide6.QtWidgets import QMessageBox
    good = _clip(tmp_path / "bien.mp4")
    bad = tmp_path / "roto.mp4"
    bad.write_bytes(Path(good).read_bytes()[:3000])
    _ready(win, good)
    win.frame_spin.setValue(9)
    win.delta_chip.setText("Δ 40.00 ms")
    seen = []
    monkeypatch.setattr(win, "offer_dvr", lambda *a, **k: seen.append((win.view._blank, win.frame_spin.value())))
    win.open_file(str(bad), new_tab=False)
    assert win.frame_spin.value() == 0 and win.total_lbl.text() == "/ –" and win.delta_chip.text() == "Δ —"  # ya antes de examinarlo
    assert wait(lambda: win.state.unreadable)
    assert all(s == (True, 0) for s in seen)  # al abrirse el aviso, la imagen anterior ya no está
    assert win.view._blank and not win.transport.isEnabled() and not win.exp_btn.isEnabled()
    said = []
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: said.append(a[2])))
    assert not win._need_video() and "no se puede ver" in said[0]
    win.open_file(good, new_tab=False)
    assert wait(lambda: len(win.state.index) > 0)
    assert not win.view._blank and win.transport.isEnabled() and not win.state.unreadable


def test_result_after_closing_is_discarded(qtbot_app, tmp_path, monkeypatch):  # noqa: F811
    """Un archivo dañado que se termina de examinar con la ventana ya cerrada no toca el reproductor."""
    w = qtbot_app(tmp_path, monkeypatch)
    got, sent = [], []
    monkeypatch.setattr(w.sched, "submit", lambda fn, *a, **k: sent.append(k))
    w._submit_doc(lambda: None, priority=0, name="x", on_done=got.append, on_fail=got.append)
    w.close()
    sent[0]["on_done"]({"error": "x"})
    sent[0]["on_fail"]("x")
    assert got == []
