"""Versión 0.9.0: datos impresos en los fotogramas, ajuste automático, tipos de fotograma y temas."""
from datetime import datetime, timezone

import pytest
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from visorpericial import gpu_adjust, media, operations as ops
from visorpericial.glossary import frame_type_tip, frame_types_html
from visorpericial.ui import theme


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _img(tmp_path, w=640, h=360):
    im = QImage(w, h, QImage.Format_RGB32)
    im.fill(QColor(200, 30, 30))
    p = tmp_path / "f.png"
    im.save(str(p))
    return p


ROWS = [("Fotograma", "125"), ("PTS", "12.250000 s"), ("Tipo", "B"), ("SHA-256", "ab" * 32)]


def test_stamp_band_does_not_cover_image(app, tmp_path):
    src = _img(tmp_path)
    out = ops.stamp_image(str(src), tmp_path / "b.png", ROWS, "abajo", "Visor · fotograma 125")
    im = QImage(str(out))
    assert im.width() == 640 and im.height() > 360
    assert QColor(im.pixel(10, 10)) == QColor(200, 30, 30)  # la imagen original queda intacta arriba
    assert QColor(im.pixel(5, im.height() - 3)) == QColor(0, 0, 0)  # banda negra debajo
    out2 = ops.stamp_image(str(src), tmp_path / "a.png", ROWS, "arriba")
    im2 = QImage(str(out2))
    assert QColor(im2.pixel(10, im2.height() - 5)) == QColor(200, 30, 30)
    assert QColor(im2.pixel(5, 3)) == QColor(0, 0, 0)


@pytest.mark.parametrize("pos", [k for k, _ in ops.STAMP_POSITIONS if k not in ("abajo", "arriba")])
def test_stamp_overlay_positions(app, tmp_path, pos):
    src = _img(tmp_path)
    out = ops.stamp_image(str(src), tmp_path / f"{pos}.png", ROWS, pos)
    im = QImage(str(out))
    assert (im.width(), im.height()) == (640, 360)
    # el recuadro oscurece la zona indicada y deja intacta la contraria
    top = pos.startswith("sup")
    probe_y = 14 if top else 346  # franja de margen interior del recuadro (sin texto)
    other_y = 346 if top else 14
    col = {"izq": 16, "centro": 320, "der": 624}[pos.split("_")[1]]
    assert QColor(im.pixel(col, probe_y)).red() < 150
    assert QColor(im.pixel(col, other_y)) == QColor(200, 30, 30)


def test_auto_levels():
    h = [0] * 256
    for i in range(30, 120):  # imagen oscura y con poco contraste
        h[i] = 100
    v = gpu_adjust.auto_levels(h)
    assert v["black"] >= 10 and v["white"] <= 50
    assert gpu_adjust.auto_levels([1] * 256) == {"gamma": 0, "black": 0, "white": 100}  # ya está bien
    night = [0] * 256
    for i in range(60):
        night[i] = 100
    night[250] = 50  # noche con una farola
    assert gpu_adjust.auto_levels(night)["gamma"] > 20  # aclara los medios tonos
    assert gpu_adjust.luma_histogram(bytes([0, 0, 255]))[0] == 2


def test_recording_start():
    info = {"format": {"tags": {"creation_time": "2026-12-01T10:15:00.000000Z"}}, "streams": []}
    assert media.recording_start(info) == datetime(2026, 12, 1, 10, 15, tzinfo=timezone.utc)
    info = {"format": {"tags": {"com.apple.quicktime.creationdate": "2026-12-01T11:15:00+0100"}}, "streams": []}
    d = media.recording_start(info)
    assert d.utcoffset().total_seconds() == 3600 and d.hour == 11
    assert media.recording_start({"format": {}, "streams": []}) is None


def test_frame_index_has_pts(tmp_path, app):
    src = _img(tmp_path)
    csv_path = tmp_path / "i.csv"
    ops.write_frame_index(csv_path, [0], [0.5], [str(src)], start=7.25)
    head, row = csv_path.read_text(encoding="utf-8-sig").splitlines()[:2]
    assert head.split(";")[5] == "pts_s" and row.split(";")[5] == "7.750000"


def test_stamp_rows(app):
    try:
        from visorpericial.mainwindow import MainWindow
    except (ImportError, OSError):  # sin libmpv (servidor de pruebas)
        pytest.skip("libmpv no disponible")
    ctx = {"src": "/x/v.mp4", "sha": "f" * 64, "n": 3, "st": 7.25, "times": [0.0, 0.04, 0.08],
           "types": ["I", "B", "P"], "keys": {0}, "near": [False, True, False], "exact": [False, True, False],
           "rec": datetime(2026, 12, 1, 10, 15, tzinfo=timezone.utc), "res": "1920×1080", "case": "Caso 1"}
    keys = [k for k, _l, _d in ops.STAMP_FIELDS]
    rows = dict(MainWindow._stamp_rows(ctx, keys, 1, "Atestado 12/2026"))
    assert rows["PTS"] == "7.290000 s"
    assert rows["Tipo"] == "B"
    assert rows["Repetido"].startswith("IDÉNTICO")
    assert rows["Fecha metad."].startswith("01/12/2026 10:15:00.040") and "sin verificar" in rows["Fecha metad."]
    assert rows["Nota"] == "Atestado 12/2026"
    assert dict(MainWindow._stamp_rows(ctx, ["tipo"], 0))["Tipo"] == "I · clave"


def test_frame_type_help():
    tip = frame_type_tip("P", False)
    assert "✓" in tip and "✗" in tip and "velocidad" in tip.lower()
    assert "clave" in frame_type_tip("I", True)
    html = frame_types_html()
    assert all(x in html for x in ("Fotograma I", "Fotograma P", "Fotograma B", "Resumen"))


def test_themes_complete_and_video_neutral():
    keys = set(theme.THEMES["oscuro"])
    assert set(theme.THEME_LABELS) == set(theme.THEMES)
    for name, c in theme.THEMES.items():
        assert set(c) == keys, name
        v = QColor(c["video_bg"])
        assert v.red() == v.green() == v.blue(), f"{name}: la zona del vídeo debe ser gris neutro"
    assert {"pastel", "grafito", "medianoche", "nordico", "arena", "alto_contraste"} <= set(theme.THEMES)


def test_date_warning_visible_only_when_checked(app):
    from visorpericial.dialogs.tools_dialogs import StampOptions
    w = StampOptions(None, None, has_date=True)
    w.show()
    assert not w.date_warn.isVisible()
    w.checks["fecha"].setChecked(True)
    assert w.date_warn.isVisible() and "exportó o copió" in w.date_warn.text()
    w2 = StampOptions(None, None, has_date=False)
    w2.show()
    assert not w2.date_warn.isVisible()
