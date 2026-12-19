"""0.12.1: revisión de la 0.12.0 (N-01…N-06)."""
from __future__ import annotations

import time

import pytest

from test_v0110_auditoria import _pump, _video, win  # noqa: F401  (fixture)


def _names(w):
    return {t.name for t in w.sched.pending(w._doc_tag())}


def _open_wait_index(w, app, path):
    w.open_file(str(path))
    t = time.time()
    while time.time() - t < 15 and not len(w.state.index):
        app.processEvents()
        time.sleep(0.01)
    assert len(w.state.index) == 75
    _pump(app, 10)


# ------------------------------------------------------------------ N-01
def test_n01_ver_and_editar_do_not_hash_or_exiftool_on_open(win, media_dir):
    w, app, _ = win
    w.set_ui_mode("ver", quiet=True)
    _open_wait_index(w, app, media_dir / "cfr.mp4")
    names = _names(w)
    assert "huella" not in names and "metadatos" not in names
    assert not w.state.hashes and "exportar" in w.hash_lbl.text()
    # Editar: los metadatos se piden (panel Archivo visible), la huella sigue sin leerse
    w.set_ui_mode("editar", quiet=True)
    assert "metadatos" in _names(w) or w.state.exif is not None
    assert "huella" not in _names(w) and not w.state.hashes
    # Pericial: la huella se calcula sola
    w.set_ui_mode("pericial", quiet=True)
    assert "huella" in _names(w) or w.state.hashes


def test_n01_editar_open_skips_hash_but_export_asks_for_it(win, media_dir):
    w, app, _ = win
    w.set_ui_mode("editar", quiet=True)
    _open_wait_index(w, app, media_dir / "cfr.mp4")
    assert "huella" not in _names(w)
    assert w._need_video()  # una operación la pide
    assert "huella" in _names(w) or w.state.hashes


# ------------------------------------------------------------------ N-02
def test_n02_segment_edit_undo_redo_restores_handles(win, media_dir):
    w, app, _ = win
    _video(w, app, media_dir)
    w.in_f, w.out_f = 5, 20
    w.add_segment()
    w.in_f, w.out_f = 40, 60
    w.add_segment()
    assert w.segments == [(5, 20), (40, 60)] and w.in_f is None
    w._segment_edit(0)
    assert w.segments == [(40, 60)] and (w.in_f, w.out_f) == (5, 20)
    w.undo_any()
    assert w.segments == [(5, 20), (40, 60)] and w.in_f is None and w.out_f is None
    w.redo_any()
    assert w.segments == [(40, 60)] and (w.in_f, w.out_f) == (5, 20)


def test_n02_segment_delete_redo_removes_the_same_pair(win, media_dir):
    w, app, _ = win
    _video(w, app, media_dir)
    for a, b in ((5, 20), (30, 35), (40, 60)):
        w.in_f, w.out_f = a, b
        w.add_segment()
    w._segment_delete(2)
    w.undo_any()
    assert w.segments == [(5, 20), (30, 35), (40, 60)]
    w.redo_any()
    assert w.segments == [(5, 20), (30, 35)]


def test_n02_panel_buttons_are_undoable(win, media_dir):
    w, app, _ = win
    _video(w, app, media_dir)
    w.in_f, w.out_f = 5, 20
    w.add_segment()
    w.seg_list.setCurrentRow(0)
    w.remove_segment()
    assert w.segments == []
    w.undo_any()
    assert w.segments == [(5, 20)]
    w.undo_any()
    assert w.segments == [] and (w.in_f, w.out_f) == (5, 20)


# ------------------------------------------------------------------ N-03
def test_n03_estimate_follows_size_speed_crop_and_audio(win, media_dir, tmp_path):
    from visorpericial.dialogs.process_dialog import ProcessDialog
    w, app, _ = win
    _video(w, app, media_dir)
    d = ProcessDialog(w.state, w.case, None, [], None, tmp_path, w)
    dur, vw, vh, audio = d.out_geometry()
    assert (vw, vh) == (320, 240) and audio and abs(dur - 3.0) < 0.2
    d.scale.setCurrentText("50 %")
    assert d.out_geometry()[1:3] == (160, 120)
    d.scale.setCurrentText("Original")
    d.crop_sp[0].setValue(200)
    d.crop_sp[1].setValue(100)
    d.crop_on.setChecked(True)
    assert d.out_geometry()[1:3] == (200, 100)
    d.speed.setCurrentText("×2")
    assert abs(d.out_geometry()[0] - 1.5) < 0.1
    d.audio.setCurrentIndex(d.audio.findData("none"))
    assert d.out_geometry()[3] is False
    d.qrows.target.setValue(1.0)
    assert "sin audio" in d.qrows._est.text()
    # el aviso de bloques depende del tamaño de salida
    d.crop_on.setChecked(False)
    d.speed.setCurrentText("Normal")
    d.qrows.set_source(100.0, 3840, 2160, True)
    d.qrows.target.setValue(20.0)
    assert "bloques" in d.qrows._est.text()
    d.qrows.set_source(100.0, 320, 180, True)
    assert "bloques" not in d.qrows._est.text()
    d.deleteLater()


# ------------------------------------------------------------------ N-04
def test_n04_mode_shortcuts_follow_visual_order(win):
    w, app, _ = win
    sc = {k: a.shortcut().toString() for k, a in w.ui_mode_acts.items()}
    assert sc == {"ver": "Ctrl+1", "editar": "Ctrl+2", "pericial": "Ctrl+3"}


# ------------------------------------------------------------------ N-05
def test_n05_concat_with_na_duration(monkeypatch, tmp_path):
    from visorpericial import media, operations as ops
    infos = [{"format": {"duration": "4.0"}, "streams": [{"codec_type": "video", "width": 320, "height": 240},
                                                         {"codec_type": "audio"}]},
             {"format": {"duration": "N/A"}, "streams": [{"codec_type": "video", "width": 320, "height": 240,
                                                          "duration": "2.5"}]}]
    it = iter(infos)
    monkeypatch.setattr(media, "probe", lambda f: next(it))
    seen = {}
    monkeypatch.setattr(ops, "run_ffmpeg", lambda args, *a, **k: seen.setdefault("args", args) and "cmd")
    ops.concat_reencode(["a.mkv", "b.mkv"], tmp_path / "u.mp4")
    a = seen["args"]
    assert a[a.index("anullsrc=r=48000:cl=stereo") - 2] == "2.500000"


# ------------------------------------------------------------------ N-06
def test_n06_overlay_without_drawtext_gives_clear_error(monkeypatch, tmp_path):
    from visorpericial import operations as ops
    monkeypatch.setattr(ops, "has_filter", lambda name: name != "drawtext")
    pr = ops.Processing(overlay=["texto"], overlay_text="Caso 1")
    with pytest.raises(RuntimeError, match="drawtext"):
        ops._overlay_filter(pr, tmp_path)
    assert ops._overlay_filter(ops.Processing(), tmp_path) is None
