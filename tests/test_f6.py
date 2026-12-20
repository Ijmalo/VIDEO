"""F6: mediciones y sensibilidad (A18), manifiesto de derivados (A17), plantilla de datos impresos, ajustes
(preajustes, deshacer y copia selectiva) y sesión del caso."""
from __future__ import annotations

import json

import pytest
from PIL import Image

from visorpericial.services import manifest
from visorpericial.services import measurements as MS


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_a18_speeds_with_true_pts():
    times = [i / 25 for i in range(40)]
    for n, kmh in ((12, 75.00), (11, 81.82), (13, 69.23)):
        r = MS.evaluate(times, 5, 5 + n, 10.0)
        assert r["intervalos"] == n and round(r["kmh"], 2) == kmh
    # A posterior a B: se conserva el sentido y el resultado es el mismo
    r = MS.evaluate(times, 17, 5, 10.0)
    assert r["sentido"] == "B anterior a A" and round(r["kmh"], 2) == 75.00
    # PTS iguales: no hay velocidad
    tied = [0.0, 0.04, 0.04, 0.08]
    r = MS.evaluate(tied, 1, 2, 10.0)
    assert r["kmh"] is None and any("mismo tiempo" in w for w in r["avisos"])
    # VFR: se usan los tiempos del archivo, no la frecuencia nominal
    vfr = [0.0, 0.04, 0.08, 0.2, 0.24]
    assert round(MS.evaluate(vfr, 0, 4, 10.0)["kmh"], 2) == 150.00
    assert any("saltos" in w for w in MS.evaluate(vfr, 0, 4, 10.0)["avisos"])


def test_sensitivity_combinations_and_exclusions():
    times = [i / 25 for i in range(20)]
    s = MS.sensitivity(times, 0, 12, 10.0, 1)
    assert len(s["filas"]) + len(s["excluidas"]) == 9
    assert any(why == "fuera del vídeo" for *_d, why in s["excluidas"])
    assert round(s["kmh_min"], 2) == 69.23 and round(s["kmh_max"], 2) == 90.00  # A+1 y B−1: 10 intervalos
    assert "no es una incertidumbre formal" in s["nota"]


def test_measure_store_roundtrip(tmp_path):
    st = MS.MeasureStore(tmp_path)
    m = st.add(MS.Measurement(path=str(tmp_path / "v.mp4"), a=3, b=15, ta=0.12, tb=0.6, dist_m=10))
    assert m.name == "Medición 1" and m.color
    st2 = MS.MeasureStore(tmp_path)
    assert st2.items[0].id == m.id and st2.for_path(str(tmp_path / "v.mp4"))
    (tmp_path / "mediciones.json").write_text('{"schema": 7}', encoding="utf-8")
    st3 = MS.MeasureStore(tmp_path)
    assert st3.problem
    st3.save()
    assert json.loads((tmp_path / "mediciones.json").read_text())["schema"] == 7  # no se pisa


def test_a17_manifest_build_and_verify(tmp_path):
    from visorpericial.custody import CaseFolder
    from visorpericial.hashing import sha256
    case = CaseFolder(tmp_path / "caso")
    out = case.sub("fotogramas") / "f1.png"
    Image.new("RGB", (8, 8), (1, 2, 3)).save(out)
    ext = tmp_path / "fuera.png"
    Image.new("RGB", (8, 8), (9, 9, 9)).save(ext)
    case.log("Exportar fotograma", salidas=[{"archivo": str(out), "sha256": sha256(str(out))},
                                            {"archivo": str(ext), "sha256": sha256(str(ext))}])
    mp = tmp_path / "caso" / "manifiesto.json"
    d = manifest.build(case, mp)
    rel = [x for x in d["derivados"] if x["relativa_al_caso"]]
    assert rel and not rel[0]["archivo"].startswith("/") and (mp.parent / rel[0]["archivo"]).is_file()
    r = manifest.verify(mp)
    assert r["total"] == 2 and len(r["coinciden"]) == 2
    Image.new("RGB", (8, 8), (0, 0, 0)).save(out)
    ext.unlink()
    r = manifest.verify(mp)
    assert r["cambiados"] and r["faltan"]


def test_stamp_style_order_and_params(app, tmp_path, monkeypatch):
    from visorpericial import operations as ops
    monkeypatch.setattr(ops, "_stamp_style_path", lambda: tmp_path / "plantilla.json")
    st = ops.stamp_style()
    assert st["order"][0] == "fotograma" and abs(st["bg_alpha"] - 0.804) < 1e-6
    ops.set_stamp_style({"font_scale": 9, "margin_scale": 1.0, "bg_alpha": 0.5, "order": ["sha", "fotograma"]})
    st = ops.stamp_style()
    assert st["font_scale"] == 3.0  # acotado
    assert st["order"][:2] == ["sha", "fotograma"] and len(st["order"]) == len(ops.STAMP_FIELDS)
    assert ops.order_stamp_keys(["fotograma", "tiempo", "sha"], st) == ["sha", "fotograma", "tiempo"]
    src = tmp_path / "a.png"
    Image.new("RGB", (640, 360), (200, 200, 200)).save(src)
    small, big = tmp_path / "s.png", tmp_path / "b.png"
    rows = [("Fotograma", "12"), ("Archivo", "cam.mp4")]
    ops.stamp_image(str(src), small, rows, "abajo", style={"font_scale": 1.0, "margin_scale": 1.0, "bg_alpha": 0.8})
    ops.stamp_image(str(src), big, rows, "abajo", style={"font_scale": 2.0, "margin_scale": 1.0, "bg_alpha": 0.8})
    assert Image.open(big).height > Image.open(small).height > 360
    # posición desconocida: banda inferior (nunca falla la exportación)
    ops.stamp_image(str(src), tmp_path / "x.png", rows, "no-existe")
    assert Image.open(tmp_path / "x.png").height > 360
    # recuadro con opacidad elegida: el fondo bajo el recuadro se oscurece según la opacidad
    for a in (0.3, 1.0):
        o = tmp_path / f"o{a}.png"
        ops.stamp_image(str(src), o, rows, "inf_izq", style={"font_scale": 1.0, "margin_scale": 1.0, "bg_alpha": a})
        # se cuentan los píxeles negros de la esquina, no uno fijo: con otra letra (Windows) ese píxel podía
        # caer sobre el texto del sello (0.13.3)
        im = Image.open(o).convert("L").crop((0, 260, 220, 360))
        black = sum(1 for v in im.getdata() if v < 10)
        assert (black > 2000) == (a == 1.0), black


def test_copy_adjust_dialog_only_chosen(app):
    from visorpericial.f6_mixin import NEUTRAL, CopyAdjustDialog
    cur = dict(NEUTRAL, contrast=30, sharpen=5, gray=True)
    d = CopyAdjustDialog(None, cur)
    assert d.checks["eq"].isChecked() and d.checks["sharpen"].isChecked() and not d.checks["curve"].isChecked()
    d.checks["sharpen"].setChecked(False)
    d.go()
    assert d.result_values == {"brightness": 0, "contrast": 30, "gamma": 0, "saturation": 0, "gray": True}


def test_case_colour_stable(tmp_path):
    from visorpericial.f6_mixin import CASE_COLORS, case_colour
    assert case_colour(tmp_path) == case_colour(str(tmp_path)) and case_colour(tmp_path) in CASE_COLORS
