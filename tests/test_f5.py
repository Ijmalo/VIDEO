"""F5: marcadores temporales, cronología, hoja de contactos, clasificación por caso y escala por fotograma."""
from __future__ import annotations

import json

import pytest
from PIL import Image

from visorpericial.library.case_state import CaseState
from visorpericial.library.markers import MarkerStore, TemporalMarker, chronology, fmt_signed
from visorpericial.services import contact_sheet as CS


def test_markers_store_roundtrip_and_verify(tmp_path):
    case = tmp_path / "caso"
    vid = case / "videos" / "cam1.mp4"
    vid.parent.mkdir(parents=True)
    vid.write_bytes(b"x")
    st = MarkerStore(case)
    m = st.add(TemporalMarker(path=str(vid), t=1.04, ordinal=None, category="contacto"))
    assert m.name == "Primer contacto 1" and m.provisional
    raw = json.loads((case / "marcadores.json").read_text(encoding="utf-8"))
    assert raw["schema"] == 1 and raw["markers"][0]["path"] == "videos/cam1.mp4".replace("/", __import__("os").sep)
    st2 = MarkerStore(case)
    assert st2.items[0].path == str(vid.resolve())
    # al conocerse índice exacto y huella deja de ser provisional y el ordinal sale del tiempo
    st2.verify(str(vid), "abc", "sig", True, [0.0, 0.5, 1.0, 1.04, 1.5])
    assert st2.items[0].ordinal == 3 and not st2.items[0].provisional
    # otra huella con la misma ruta: queda señalado, no se «verifica» en silencio
    st2.verify(str(vid), "otra", "sig", True, [0.0])
    assert st2.items[0].mismatch and st2.items[0].status().startswith("Identidad incompatible")
    assert not st2.items[0].comment.startswith("⚠")  # el comentario del perito no se toca


def test_markers_bad_file_is_preserved(tmp_path):
    (tmp_path / "marcadores.json").write_text('{"schema": 9, "markers": []}', encoding="utf-8")
    st = MarkerStore(tmp_path)
    assert st.problem
    st.add(TemporalMarker(path=str(tmp_path / "a.mp4"), t=0))
    assert json.loads((tmp_path / "marcadores.json").read_text())["schema"] == 9  # no se pisa


def test_chronology_relative_times(tmp_path):
    p = str(tmp_path / "c.mp4")
    ms = [TemporalMarker(path=p, t=2.0, ordinal=50, exact_index=True, sha256="h", name="Frenada"),
          TemporalMarker(path=p, t=3.2, ordinal=80, exact_index=True, sha256="h", name="Contacto"),
          TemporalMarker(path=p, t=5.0, ordinal=None, exact_index=False, name="Final")]
    rows = chronology(ms, zero_id=ms[1].id)
    assert [r["nombre"] for r in rows] == ["Frenada", "Contacto", "Final"]
    assert rows[0]["rel"] == pytest.approx(-1.2) and rows[1]["rel"] == 0 and rows[1]["cero"]
    assert rows[1]["intervalo"] == pytest.approx(1.2) and rows[1]["fotogramas_desde_anterior"] == 30
    assert rows[2]["fotogramas_desde_anterior"] is None  # índice provisional: no se cuentan fotogramas
    assert fmt_signed(-1.2) == "−1.200 s" and fmt_signed(0.5) == "+0.500 s"


def test_contact_sheet(media_dir, tmp_path):
    src = str(media_dir / "cfr.mp4")
    photo = tmp_path / "f.png"
    Image.new("RGB", (64, 48), (200, 10, 10)).save(photo)
    assert CS.sample_times(0, 2, 1) == [0.0, 1.0, 2.0]
    samples = [CS.Sample(src, t, "cfr.mp4") for t in CS.sample_times(0, 1.5, 0.5)] + \
        [CS.Sample(str(photo), None, "f.png"), CS.Sample(src, 999.0, "fuera")]
    res = CS.build(samples, tmp_path / "hoja.png", cols=3, fmt="PNG", title="t", note="n")
    im = Image.open(res.outputs[0])
    assert im.width > 3 * 300 and "sin imagen" in res.notes
    pdf = CS.build(samples * 5, tmp_path / "hoja.pdf", cols=6, fmt="PDF")
    assert open(pdf.outputs[0], "rb").read(4) == b"%PDF"
    with pytest.raises(RuntimeError):
        CS.build(samples, tmp_path / "c.png", cancelled=lambda: True)
    assert not (tmp_path / "c.png").exists()


def test_case_state_classification_and_privacy(tmp_path):
    from visorpericial.library.media_list import MediaEntry
    cs = CaseState(tmp_path)
    e = MediaEntry(str(tmp_path / "a.mp4"))
    e.favorite, e.status = True, "relevante"
    cs.store(e)
    e2 = MediaEntry(str(tmp_path / "a.mp4"))
    CaseState(tmp_path).apply(e2)
    assert e2.favorite and e2.status == "relevante"
    cs.visit(str(tmp_path / "a.mp4"), 3.0, private=True)
    assert not (tmp_path / "historial.json").exists()
    cs.visit(str(tmp_path / "a.mp4"), 3.0, private=False)
    assert json.loads((tmp_path / "historial.json").read_text())["items"][0]["t"] == 3.0


def test_timeline_ordinal_scale():
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from visorpericial.timeline import Timeline
    tl = Timeline()
    tl.resize(1010, 56)
    tl.set_duration(10.0)
    times = [0.0, 0.04, 0.08, 5.0, 5.04, 10.0]  # salto de casi 5 s
    tl.set_ordinal_scale(times)
    xs = [tl._x(t) for t in times]
    gaps = [b - a for a, b in zip(xs, xs[1:])]
    assert max(gaps) - min(gaps) < 1e-6  # uniforme por fotograma
    for t in (0.04, 2.0, 5.04):
        assert abs(tl._t(tl._x(t)) - t) < 1e-6
    tl.set_ordinal_scale(None)
    assert abs(tl._x(5.0) - (10 + 990 * 0.5)) < 1e-6  # proporcional al tiempo
