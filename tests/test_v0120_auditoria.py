"""0.12.0: auditoría de código, rendimiento y diseño de la 0.11.1 (F-01…F-14, R-01…R-08, U-02…U-04)."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from PIL import Image

from conftest import ff
from test_v0110_auditoria import _pump, _video, win  # noqa: F401  (fixture)

needs_ff = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="sin FFmpeg")


def _photos(tmp, names):
    out = []
    for i, n in enumerate(names):
        p = tmp / f"{n}.png"
        Image.new("RGB", (64, 48), (30 * i, 90, 120)).save(p)
        out.append(p)
    return out


# ------------------------------------------------------------------ F-01
@pytest.mark.parametrize("codec,flag,lo", [("h264_videotoolbox", "-q:v", "28"), ("h264_nvenc", "-cq", "36"),
                                           ("h264_qsv", "-global_quality", "37")])
def test_f01_quality_reaches_hardware_encoders(codec, flag, lo):
    from visorpericial import operations as ops
    v = ["-c:v", codec, flag, "20"]
    out = ops._video_codec_args(v, "Muy baja (archivo mínimo)")
    assert out[out.index(flag) + 1] == lo and out.count(flag) == 1
    hi = ops._video_codec_args(v, "Máxima (casi sin pérdida)")
    assert int(hi[hi.index(flag) + 1]) != int(lo)


def test_f01_target_clears_constant_quality_on_gpu():
    from visorpericial import operations as ops
    nv = ops._video_codec_args(["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "19"], "Alta", 900)
    assert "-cq" not in nv and nv[nv.index("-rc") + 1] == "vbr" and nv[nv.index("-b:v") + 1] == "900k"
    amf = ops._video_codec_args(["-c:v", "h264_amf", "-rc", "cqp", "-qp_i", "18", "-qp_p", "20"], None, 700)
    assert "-qp_i" not in amf and amf[amf.index("-rc") + 1] == "vbr_peak" and amf.count("-rc") == 1
    qsv = ops._video_codec_args(["-c:v", "h264_qsv", "-global_quality", "20"], None, 500)
    assert "-global_quality" not in qsv
    q = ops._video_codec_args(["-c:v", "h264_amf", "-rc", "cqp", "-qp_i", "18", "-qp_p", "20"], "Baja (archivo pequeño)")
    assert q[q.index("-qp_i") + 1] == "30" and q.count("-qp_i") == 1


def test_f01_lossless_disables_quality_rows():
    from PySide6.QtWidgets import QApplication, QComboBox, QFormLayout, QWidget
    QApplication.instance() or QApplication([])
    from visorpericial import operations as ops
    from visorpericial.dialogs.ops_dialogs import VideoQualityRows
    w = QWidget()
    f = QFormLayout(w)
    combo = QComboBox()
    combo.addItems(["H.264 alta calidad (MP4, compatible con todo)", "FFV1 sin pérdida, archivo (MKV)"])
    rows = VideoQualityRows(f)
    rows.bind(combo)
    assert rows.quality.isEnabled() and rows.target.isEnabled()
    combo.setCurrentIndex(1)
    assert ops.is_lossless_preset(combo.currentText())
    assert not rows.quality.isEnabled() and not rows.target.isEnabled()
    combo.setCurrentIndex(0)
    rows.set_source(60.0, 3840, 2160)
    rows.target.setValue(2.0)  # 2 MB para un minuto en 4K: muy poco
    assert "poco" in rows._est.text() and "kb/s" in rows._est.text()


@needs_ff
def test_f01_mp4_has_faststart_and_no_temp_beside(tmp_path):
    from visorpericial import operations as ops
    src = tmp_path / "v.mp4"
    ff("-f", "lavfi", "-i", "testsrc2=d=1:r=25:s=320x240", "-c:v", "libx264", str(src))
    out = tmp_path / "salida" / "o.mp4"
    out.parent.mkdir()
    r = ops.encode(str(src), out, "H.264 alta calidad (MP4, compatible con todo)", duration=1.0)
    assert "+faststart" in " ".join(r.command)
    data = out.read_bytes()
    assert data.find(b"moov") < data.find(b"mdat")  # índice al principio
    assert [p.name for p in out.parent.iterdir()] == ["o.mp4"]  # F-08: nada de temporales junto a la entrega


# ------------------------------------------------------------------ F-02
@needs_ff
def test_f02_smart_cut_when_video_is_not_stream_0(tmp_path):
    from visorpericial import media, operations as ops
    av = tmp_path / "av.mp4"
    ff("-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=4", "-f", "lavfi", "-i", "sine=d=4",
       "-map", "1:a", "-map", "0:v", "-c:v", "libx264", "-g", "25", "-c:a", "aac", "-shortest", str(av))
    kinds = [s["codec_type"] for s in media.probe(str(av))["streams"]]
    assert kinds == ["audio", "video"]  # el vídeo es la pista 1, como en muchos MOV de móvil
    out = tmp_path / "corte" / "c.mp4"
    out.parent.mkdir()
    ops.smart_cut(str(av), out, 0.4, 15, 1.0, 3.0, "h264", "yuv420p")
    got = [s["codec_type"] for s in media.probe(str(out))["streams"]]
    assert got.count("video") == 1 and "audio" in got
    assert [p.name for p in out.parent.iterdir()] == ["c.mp4"]  # trozos intermedios fuera de la entrega


# ------------------------------------------------------------------ F-03
def test_f03_drag_with_search_keeps_hidden_in_place_and_undo_restores_natural(win):
    w, app, tmp = win
    names = ["a0", "a1x", "a2", "a3x", "a4", "a5x"]  # orden natural: intercalados
    ph = _photos(tmp, names)
    w.files.add_paths([str(p) for p in ph], manual=False)
    f = w.files
    assert not f.model.manual_order
    f.search.setText("x")
    _pump(app, 5)
    assert f.proxy.rowCount() == 3
    last = f.model.by_path(str(ph[5]))
    f.move_ids_to([last.id], 0)
    order = [Path(e.path).stem for e in f.model.entries]
    assert order == ["a0", "a5x", "a2", "a1x", "a4", "a3x"]  # los ocultos no se mueven
    w.undo_any()
    assert [Path(e.path).stem for e in f.model.entries] == names
    assert not f.model.manual_order  # vuelve al orden natural


# ------------------------------------------------------------------ F-04 / F-12
def test_f04_no_point_sizes_left_in_ui():
    import re
    root = Path(__file__).resolve().parent.parent / "visorpericial"
    bad = []
    for p in root.rglob("*.py"):
        if p.name == "report.py":  # el PDF va en puntos a propósito
            continue
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"\.pointSize(F)?\(\)", line):
                bad.append(f"{p.name}:{n}")
    assert not bad, bad


def test_f12_icon_default_size_follows_density():
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from visorpericial.ui import theme
    try:
        theme.set_density("ampliada")
        assert max(s.width() for s in theme.icon("play").availableSizes()) >= theme.ICON
        assert theme.icon("play").availableSizes()[0].width() == theme.ICON
    finally:
        theme.set_density("normal")


# ------------------------------------------------------------------ F-05
@needs_ff
def test_f05_join_keeps_audio_with_a_silent_clip_and_odd_size(tmp_path):
    from visorpericial import media, operations as ops
    a = tmp_path / "a.mp4"
    b = tmp_path / "b.mp4"
    ff("-f", "lavfi", "-i", "testsrc2=size=319x239:rate=25:duration=1", "-f", "lavfi", "-i", "sine=d=1",
       "-c:v", "libx264", "-pix_fmt", "yuv444p", "-c:a", "aac", "-shortest", str(a))
    ff("-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=1", "-c:v", "libx264", str(b))  # sin sonido
    out = tmp_path / "u.mp4"
    ops.concat_reencode([str(a), str(b)], out)
    info = media.probe(str(out))
    kinds = [s["codec_type"] for s in info["streams"]]
    assert "audio" in kinds
    v = media.main_video_stream(info)
    assert v["width"] % 2 == 0 and v["height"] % 2 == 0
    assert float(info["format"]["duration"]) > 1.8


# ------------------------------------------------------------------ F-06
def test_f06_command_palette_finds_toolbar_menus(win):
    w, app, tmp = win
    w.set_ui_mode("pericial", quiet=True)
    from visorpericial.dialogs.f7_dialogs import CommandPalette
    names = [n.lower() for n, _a in CommandPalette.collect(w)]
    for word in ("recortar", "gif", "unir", "fotograma actual", "hoja de contactos"):
        assert any(word in n for n in names), word


# ------------------------------------------------------------------ F-08
def test_f08_reverse_memory_estimate():
    from visorpericial.dialogs.process_dialog import reverse_memory_gb
    info = {"streams": [{"codec_type": "video", "width": 3840, "height": 2160, "avg_frame_rate": "30/1"}],
            "format": {"duration": "600"}}
    assert 40 < reverse_memory_gb(info, 0.0, 120.0) < 50  # 2 min en 4K ≈ 45 GB
    assert reverse_memory_gb(info, None, None) > 200


# ------------------------------------------------------------------ F-09 / F-11
def test_f11_double_click_opens_once(win):
    w, app, tmp = win
    ph = _photos(tmp, ["a", "b"])
    w.files.add_paths([str(p) for p in ph], manual=False)
    seen = []
    w.files.openRequested.connect(lambda e, pin: seen.append(e.path))
    ix = w.files.proxy.index(1, 0)
    w.files._double(ix)
    w.files._double(ix)  # «activated» justo después del «doubleClicked»
    assert len(seen) == 1


# ------------------------------------------------------------------ R-01
def test_r01_histogram_does_not_grab_when_nothing_changed():
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from visorpericial.dialogs.f6_dialogs import Histogram
    grabs = []
    img = QImage(64, 64, QImage.Format_RGB32)
    img.fill(0x808080)

    def grab(key_only=False):
        if key_only:
            return None, ("t0", "f", ())
        grabs.append(1)
        return img, ("t0", "f", ())
    h = Histogram(grab)
    h.show()
    _pump(QApplication.instance(), 3)
    n = len(grabs)
    for _ in range(5):
        h.refresh()
    assert len(grabs) == n == 1  # en pausa: ninguna copia más del fotograma
    h.hide()


# ------------------------------------------------------------------ R-03
def test_r03_timeline_static_layer_is_reused():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from visorpericial.timeline import Timeline
    t = Timeline()
    t.resize(600, 56)
    t.set_duration(10.0)
    t.set_wave([0.5] * 1000, 0.01)
    t.show()
    t.grab()
    first = t._static
    for x in range(10):
        t.set_position(x * 0.5)
        t.grab()
    assert t._static is first  # solo el cabezal se repinta
    t.set_segments([(1.0, 2.0), (4.0, 6.0)])
    t.grab()
    assert t._static is not first
    assert t.segment_at(t._x(5.0)) == 1 and t.segment_at(t._x(3.0)) is None
    t.hide()
    del app


# ------------------------------------------------------------------ U-02 / U-03 / U-04
def test_u02_stylesheet_details():
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from visorpericial.ui import theme
    css = theme.stylesheet()
    assert "QCheckBox::indicator:checked" in css and "check_ffffff" in css  # con ✓
    assert "QScrollBar:vertical" in css and "QComboBox::down-arrow" in css
    assert "border: 2px solid transparent" in css  # el foco no cambia el tamaño del botón
    assert "QToolButton:focus {" in css and "border-color" in css.split("QToolButton:focus {")[1].split("}")[0]


def test_u02_jog_wheel_drag_and_keys():
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from visorpericial.ui.jog import JogShuttle
    j = JogShuttle()
    steps = []
    j.step.connect(steps.append)

    def ev(kind, x):
        return QMouseEvent(kind, QPointF(x, 10), QPointF(x, 10), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
    j.dial.mousePressEvent(ev(QMouseEvent.MouseButtonPress, 10))
    j.dial.mouseMoveEvent(ev(QMouseEvent.MouseMove, 34))  # 24 px = 3 fotogramas
    j.dial.mouseMoveEvent(ev(QMouseEvent.MouseMove, 18))  # 16 px atrás = 2
    j.dial.mouseReleaseEvent(ev(QMouseEvent.MouseButtonRelease, 18))
    assert sum(steps) == 1 and steps.count(1) == 3 and steps.count(-1) == 2


def test_u03_jkl_transport(win, media_dir):
    from PySide6.QtCore import Qt
    w, app, _ = win
    _video(w, app, media_dir)
    speeds = []
    w._on_shuttle = lambda sp: speeds.append(sp)
    w.p.pause = True
    w._jkl_key(Qt.Key_L, False)
    w.p.pause = False  # ya reproduce
    w._jkl_key(Qt.Key_L, False)
    w._jkl_key(Qt.Key_L, False)
    w._jkl_key(Qt.Key_J, False)  # cambio de sentido: −1×
    w._jkl_key(Qt.Key_K, False)
    assert speeds == [1.0, 2.0, 4.0, -1.0, 0.0]
    stepped = []
    w.step = lambda d: stepped.append(d)
    w._jkl_key(Qt.Key_L, False)  # con K pulsada: fotograma a fotograma
    w._jkl_key(Qt.Key_J, False)
    assert stepped == [1, -1]


def test_u03_pan_is_clamped(win, media_dir):
    w, app, _ = win
    _video(w, app, media_dir)
    v = w.view
    v._video_aspect = lambda: 4 / 3  # sin pantalla real mpv no informa de la salida
    v.set_zoom(2.0)
    v._pan = [5.0, -5.0]  # muy fuera
    v._apply_view()
    x, y, sw, sh = v._scaled_rect()
    W, H = v.width(), v.height()
    assert min(x + sw, W) - max(x, 0) >= 0.19 * min(sw, W)
    assert min(y + sh, H) - max(y, 0) >= 0.19 * min(sh, H)


def test_u03_density_applies_live(win):
    from visorpericial.ui import theme
    w, app, _ = win
    try:
        w.set_density("ampliada")
        assert theme.DENSITY == "ampliada" and w.toolbar.iconSize().width() == theme.ICON
        assert app.font().pixelSize() == theme.FONT_M
    finally:
        w.set_density("normal")


def test_u04_segments_on_timeline_click_and_delete(win, media_dir):
    w, app, _ = win
    _video(w, app, media_dir)
    w.in_f, w.out_f = 5, 20
    w.add_segment()
    w.in_f, w.out_f = 40, 60
    w.add_segment()
    assert len(w.timeline.segments) == 2
    w._segment_clicked(1)
    assert w.seg_list.currentRow() == 1 and w.timeline.sel_segment == 1
    w._segment_delete(0)
    assert len(w.segments) == 1 and len(w.timeline.segments) == 1
    w.undo_any()
    assert len(w.segments) == 2


def test_u04_quick_form_one_dialog(monkeypatch):
    from PySide6.QtWidgets import QApplication, QDialog
    QApplication.instance() or QApplication([])
    from visorpericial.dialogs import quick_form
    monkeypatch.setattr(QDialog, "exec", lambda self: QDialog.Accepted)
    v = quick_form.ask_form(None, "GIF", [("fps", "fps", "int", (10, 1, 30, 1, "")),
                                          ("m", "Modo", "choice", (["A", "B"], 1)),
                                          ("o", "ms", "float", (2.5, -10.0, 10.0, 1, " ms"))])
    assert v == {"fps": 10, "m": "B", "o": 2.5}


# ------------------------------------------------------------------ U-01 (elegido por Lucas: tres modos)
def test_u01_edit_mode_tools_without_case_or_analysis(win, media_dir):
    from visorpericial import operations as ops
    w, app, _ = win
    w.set_ui_mode("editar", quiet=True)
    assert w.mode_btns["editar"].isChecked() and w.ui_mode_acts["editar"].isChecked()
    assert ops.MODE == "rapido" and w.modality == "vista"  # tarjeta gráfica, nada calculado al abrir
    w.open_file(str(media_dir / "cfr.mp4"))
    _pump(app, 20)
    # (acciones de la barra: en la pantalla de pruebas de 800 px algunos botones pasan al menú «»»)
    assert all(a.isVisible() for a in w._video_tb) and all(a.isVisible() for a in w._pericial_tb)
    assert w.dock.isVisible()  # panel derecho con los ajustes
    assert not w._case_tb.isVisible() and not w.left_tabs.isTabVisible(1)  # sin caso ni marcadores
    from visorpericial.dialogs.f7_dialogs import CommandPalette
    names = [n.lower() for n, _a in CommandPalette.collect(w)]
    assert any("recortar" in n for n in names) and not any(n.startswith("caso") for n in names)
    w.set_ui_mode("pericial", quiet=True)
    assert w._case_tb.isVisible() and ops.MODE == "pericial" and w.modality == "analisis"
    w.set_ui_mode("ver", quiet=True)
    assert not any(a.isVisible() for a in w._video_tb) and not w.dock.isVisible()
