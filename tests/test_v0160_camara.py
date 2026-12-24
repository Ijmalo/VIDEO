"""Versión 0.16.0: velocidad, GPS, hora y acelerómetro que graba la cámara (services/telemetry.py)."""
import json
import subprocess
from datetime import datetime
from pathlib import Path

import pytest
from dashcam import add_gps
from test_v0134_fallos import qtbot_app, wait, win  # noqa: F401

from visorpericial import tools
from visorpericial.services import telemetry as T

FF = tools.find_tool("ffmpeg")
needs_exif = pytest.mark.skipif(not tools.find_exiftool(), reason="sin exiftool")
STEP = 20 / 111195  # 20 m hacia el norte, en grados


@pytest.fixture(scope="module")
def car(tmp_path_factory):
    d = tmp_path_factory.mktemp("coche")
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=d=8:s=320x180:r=25", "-c:v", "libx264", "-pix_fmt",
                    "yuv420p", str(d / "a.mp4")], check=True)
    # 20 m cada segundo = 72 km/h
    return add_gps(d / "a.mp4", d / "coche.mp4", [(36000 + i, 40 + i * STEP, -3.7, 72.0) for i in range(8)])


@needs_exif
def test_dashcam(car):
    tel = T.read(str(car), 8.0)
    assert [round(p.t) for p in tel.points] == list(range(8)) and not tel.exact
    p = tel.at(3.2)
    assert p.t == pytest.approx(3) and p.speed == pytest.approx(72, abs=.1) and p.calc == pytest.approx(72, abs=1.5)
    assert p.when == datetime(2020, 12, 31, 10, 0, 3) and p.dist == pytest.approx(60, abs=1)
    assert any("concuerda" in n for n in tel.notes) and any("no dice a qué instante" in n for n in tel.notes)
    assert "72.0 km/h" in tel.text_at(3.2) and "40.0005" in tel.text_at(3.2)
    assert tel.at(60) is None and tel.text_at(60) == ""


@needs_exif
def test_dashcam_without_signal_gives_nothing(car, tmp_path):
    f = add_gps(car.parent / "a.mp4", tmp_path / "v.mp4", [(36000 + i, 40, -3.7, 0) for i in range(4)], valid="V")
    assert not T.read(str(f), 8.0).points


def _docs(speed, gopro=False, mode="3", n=20, **extra):
    """Un bloque por segundo, moviéndose a 20 m/s."""
    return {f"Doc{i + 1}": {"gopro": gopro, "SampleTime": [str(i)], "SampleDuration": ["1"], "GPSLatitude": [str(40 + i * STEP)],
                            "GPSLongitude": ["-3.7"], "GPSSpeed": [str(speed)], "GPSMeasureMode": [mode], **extra}
            for i in range(n)}


def test_units_are_checked_against_the_positions():
    ok = T.build(_docs(72))
    assert ok.exact and ok.points[5].speed == 72 and any("concuerda" in n for n in ok.notes)
    assert T.build(_docs(20, gopro=True)).points[5].speed == pytest.approx(72)     # GoPro: metros por segundo
    ms = T.build(_docs(20))                                                         # otra cámara que usa m/s sin decirlo
    assert ms.points[5].speed == pytest.approx(72) and any("metros por segundo" in n for n in ms.notes)
    mph = T.build(_docs(44.7))                                                      # millas sin decirlo: se avisa
    assert mph.points[5].speed == 44.7 and any("¡Atención!" in n for n in mph.notes)
    assert T.build(_docs(44.7, GPSSpeedRef=["M"])).points[5].speed == pytest.approx(72, abs=.1)


def test_points_without_fix_are_left_out():
    d = _docs(72)
    d["Doc3"]["GPSMeasureMode"] = ["0"]
    d["Doc4"].update(GPSLatitude=["0"], GPSLongitude=["0"])
    tel = T.build(d)
    assert len(tel.points) == 18 and tel.no_fix == 2 and any("2 medidas" in n for n in tel.notes)


def test_several_points_per_block_are_spread_over_its_duration():
    d = {"Doc1": {"gopro": True, "SampleTime": ["10"], "SampleDuration": ["1"], "GPSLatitude": ["40", "40.00001"],
                  "GPSLongitude": ["-3", "-3"], "GPSSpeed": ["1", "2"], "GPSDateTime": ["2024:05:01 10:00:00.5"]}}
    a, b = T.build(d).points
    assert (a.t, b.t) == (10, 10.5) and b.when == datetime(2024, 5, 1, 10, 0, 1) and b.speed == pytest.approx(7.2)


def test_accelerometer_units():
    def raw(k):
        return json.dumps([{"SourceFile": "x", **{f"GoPro:Track4:Doc{i}:{t}": v for i in range(1, 4) for t, v in (
            ("SampleTime", i - 1), ("SampleDuration", 1), ("Accelerometer", " ".join(f"0 0 {k}" for _ in range(10))))}}]).encode()
    for k in (9.81, 1.0):
        acc, note = T._accelerations(raw(k))
        assert len(acc) == 30 and acc[5][0] == pytest.approx(.5) and acc[5][1] == pytest.approx(1, abs=.01) and not note
    assert T._accelerations(raw(16384))[0] == [] and "unidad" in T._accelerations(raw(16384))[1]
    assert T._accelerations(b"nada") == ([], "")


def test_exports(tmp_path):
    tel = T.build(_docs(72, GPSDateTime=["2024:05:01 10:00:00"]))
    T.write_csv(tel, str(tmp_path / "a.csv"), lambda t: int(t * 25))
    rows = (tmp_path / "a.csv").read_text(encoding="utf-8-sig").splitlines()
    assert len(rows) == 21 and rows[2].startswith("1.000;25;40.0001799;-3.7000000;;72.00;")
    T.write_gpx(tel, str(tmp_path / "a.gpx"), "caso <1>")
    import xml.etree.ElementTree as ET
    assert len(ET.parse(tmp_path / "a.gpx").findall(".//{*}trkpt")) == 20


@needs_exif
def test_window(win, car, tmp_path, monkeypatch):  # noqa: F811
    """Ventana de datos: sigue al vídeo, lleva a un instante, se ve sobre la imagen y exporta con registro."""
    from visorpericial.dialogs import save
    win.open_file(str(car), new_tab=False)
    assert wait(lambda: len(win.state.index) == 200)
    win.show_telemetry()
    assert wait(lambda: getattr(win, "_tel_dlg", None) is not None)
    dlg = win._tel_dlg
    win.seek_abs(4.0)
    assert wait(lambda: "10:00:04" in dlg.detail_lbl.text()) and dlg.speed_lbl.text() == "72.0 km/h"
    dlg.plot.timeRequested.emit(6.0)
    assert wait(lambda: "10:00:06" in dlg.detail_lbl.text())
    dlg.over.setChecked(True)
    assert win.hud.isVisible() and "72.0 km/h" in win.hud.text()
    out = tmp_path / "datos.csv"
    monkeypatch.setattr(save, "save_dialog", lambda *a, **k: str(out))
    dlg._csv()
    assert out.exists() and win.case.entries()[-1]["accion"] == "Datos de la cámara exportados"
    dlg.over.setChecked(False)
    assert win.hud.isVisible() == win.hud_act.isChecked()
    # y en los datos impresos de un fotograma
    ctx = win._stamp_context(None)
    assert "72.0 km/h" in dict(win._stamp_rows(ctx, ["camara"], 100))["Cámara"]
    dlg.close()
