"""Versión 0.16.0: el informe del caso en un solo PDF (services/case_report.py)."""
import subprocess
from pathlib import Path

import pytest
from PIL import Image
from test_v0134_fallos import qtbot_app, wait, win  # noqa: F401

from visorpericial import tools
from visorpericial.custody import CaseFolder
from visorpericial.hashing import sha256
from visorpericial.library.markers import MarkerStore, TemporalMarker
from visorpericial.services import case_report as cr
from visorpericial.services.measurements import Measurement, MeasureStore

FF = tools.find_tool("ffmpeg")
ALL = {k for k, _t in cr.SECTIONS}


@pytest.fixture
def case(tmp_path):
    c = CaseFolder(tmp_path / "caso")
    v = tmp_path / "cámara 1.mp4"
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x180:r=25:d=2", str(v)], check=True)
    c.log("Archivo abierto (solo lectura)", str(v), sha256(str(v)), detalles={"md5": "0" * 32, "tamaño_bytes": v.stat().st_size})
    d = c.sub("fotogramas")

    def frame(name, colour="red"):
        Image.new("RGB", (320, 180), colour).save(d / name)
        return {"archivo": str(d / name), "sha256": sha256(str(d / name))}
    c.log("Exportación de fotograma", str(v), sha256(str(v)), detalles={"fotograma": 10, "tiempo": .4},
          salidas=[frame("a_f10.png"), frame("a_f10_con_datos.png", "blue")])
    c.log("Exportación de fotogramas", str(v), sha256(str(v)), salidas=[frame(f"b_{i}.png") for i in range(20)])
    c.log("Archivo abierto (solo lectura)", str(d / "a_f10.png"), sha256(str(d / "a_f10.png")))
    MeasureStore(c.root).add(Measurement(str(v), 5, 30, .2, 1.2, 10.0, exact_index=True, dist_source="cinta"))
    MarkerStore(c.root).add(TemporalMarker(str(v), .4, 10, name="Primer <contacto>"))
    c.video = v
    return c


def test_collects_what_the_case_has(case):
    d = cr.collect(case)
    assert [Path(o.path).name for o in d.originals] == ["cámara 1.mp4"]  # el fotograma reabierto no es un original
    assert len(d.pictures) == 22 and len(d.derived) == 22 and len(d.measures) == 1 and len(d.markers) == 1
    # de un fotograma y su copia con datos se propone la segunda; la exportación en serie no se marca
    assert [Path(p.path).name for p in d.pictures if p.chosen] == ["a_f10_con_datos.png"]
    assert d.pictures[1].describe() == "Exportación de fotograma · de cámara 1.mp4 · fotograma 10 · tiempo 00:00:00.400"


def test_document(case, tmp_path):
    d = cr.collect(case)
    pics = [p for p in d.pictures if p.chosen]
    pics[0].caption = "Instante del <golpe>"
    small = cr.prepare(d, pics, tmp_path)
    html = cr.body(d, {"referencia": "DP 1/2026", "texto": "Uno\nDos"}, ALL, pics, small)
    for text in ("DP 1/2026", "<p>Uno</p><p>Dos</p>".replace("</p><p>", "</p>\n<p>"), sha256(str(case.video)), "36,0 km/h", "cinta",
                 "Primer &lt;contacto&gt;", "Instante del &lt;golpe&gt;", "20 archivos en fotogramas", "Coinciden todos"):
        assert text in html, text
    assert "⚠" not in html
    none = cr.body(d, {}, set(), pics, small)
    assert "<h2" not in none


def test_changed_and_missing_files_are_said(case, tmp_path):
    (case.root / "fotogramas" / "b_3.png").write_bytes(b"otra cosa")
    (case.root / "fotogramas" / "b_4.png").unlink()
    with open(case.video, "ab") as f:
        f.write(b"x")
    d = cr.collect(case)
    html = cr.body(d, {}, ALL, [], cr.prepare(d, [], tmp_path))
    assert "No se ha podido confirmar la huella de: cámara 1.mp4" in html
    assert "⚠ 2 con problemas" in html and "b_3.png" in html and "b_4.png" in html and "b_5.png" not in html
    assert sorted(x["comprobacion"] for x in d.derived if x["comprobacion"] != "Coincide") == [
        "⚠ HA CAMBIADO", "⚠ No está en su sitio"]


def test_damaged_log_is_said(case, tmp_path):
    with open(case.log_path, "a", encoding="utf-8") as f:
        f.write("{roto\n")
    d = cr.collect(case)
    assert "REGISTRO INCOMPLETO" in cr.body(d, {}, ALL, [], cr.prepare(d, [], tmp_path, verify=False))


def test_window(win, case, tmp_path, monkeypatch):  # noqa: F811
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QDialog
    from visorpericial.dialogs import save
    from visorpericial.dialogs.case_report_dialog import CaseReportDialog
    from visorpericial.library.markers import MarkerStore as MS
    win.case, win.marker_store = case, MS(case.root)
    out = tmp_path / "informe.pdf"
    monkeypatch.setattr(save, "save_dialog", lambda *a, **k: str(out))

    def fill(dlg):
        dlg.fields["titulo"].setText("Informe de prueba")
        dlg.list.setCurrentRow(0)
        assert not dlg.preview.pixmap().isNull()
        dlg.caption.setText("Pie de la primera")
        dlg.caption.textEdited.emit("Pie de la primera")
        dlg.list.item(0).setCheckState(Qt.Checked)
        assert len(dlg.pictures()) == 2 and "(2 de 22)" in dlg.tabs.tabText(1)
        dlg.checks["operaciones"].setChecked(False)
        return QDialog.Accepted
    monkeypatch.setattr(CaseReportDialog, "exec", fill)
    before = sha256(str(case.video))
    win.case_report()
    assert wait(lambda: case.entries()[-1]["accion"] == "Informe del caso", 30)
    e = case.entries()[-1]
    assert e["salidas"][0]["sha256"] == sha256(str(out)) and e["detalles"]["imagenes_incluidas"] == 2
    assert e["detalles"]["con_problemas"] == [] and out.read_bytes()[:5] == b"%PDF-" and out.stat().st_size > 10000
    assert sha256(str(case.video)) == before
    # la próxima vez, todo está como se dejó
    dlg = CaseReportDialog(cr.collect(case), win)
    assert dlg.fields["titulo"].text() == "Informe de prueba" and not dlg.checks["operaciones"].isChecked()
    assert [p.caption for p in dlg.pictures()] == ["Pie de la primera", ""]
