"""Versión 0.8.7: modo rápido (tarjeta gráfica) y modo pericial (procesador)."""
import threading

import pytest

from visorpericial import media, operations as ops
from visorpericial.custody import CaseFolder


@pytest.fixture(autouse=True)
def _restore_mode():
    prev = ops.MODE
    yield
    ops.MODE = prev


def test_hw_in_follows_mode():
    ops.MODE = "rapido"
    assert ops.hw_in() == ["-hwaccel", "auto"]
    ops.MODE = "pericial"
    assert ops.hw_in() == []


def test_in_mode_only_for_that_function_and_thread():
    ops.MODE = "rapido"
    seen = {}

    def fn():
        seen["inside"] = ops.hw_in()
        other = {}
        t = threading.Thread(target=lambda: other.setdefault("x", ops.hw_in()))
        t.start()
        t.join()
        seen["other_thread"] = other["x"]
        return ops.Result([], [])

    r = ops.in_mode(fn, "pericial")()
    assert seen["inside"] == [] and seen["other_thread"] == ["-hwaccel", "auto"]
    assert r.mode == "pericial" and ops.hw_in() == ["-hwaccel", "auto"]


def test_sequence_export_command_by_mode(media_dir, tmp_path):
    src = str(media_dir / "cfr.mp4")
    idx = media.analyze_frames(src, media.probe(src)).to_index()
    d1, d2 = tmp_path / "r", tmp_path / "p"
    d1.mkdir()
    d2.mkdir()
    ops.MODE = "rapido"
    r1 = ops.export_sequence(src, d1, "s", ".png", idx.times[3], idx.times[5], 3, idx.seek_gap(3), count=3)
    r2 = ops.in_mode(ops.export_sequence, "pericial")(src, d2, "s", ".png", idx.times[3], idx.times[5], 3,
                                                      idx.seek_gap(3), count=3)
    assert "-hwaccel" in r1.command and "-hwaccel" not in r2.command
    assert len(r1.outputs) == len(r2.outputs) == 3


def test_analysis_records_mode(media_dir):
    src = str(media_dir / "cfr.mp4")
    ops.MODE = "pericial"
    a = media.analyze_frames(src, media.probe(src))
    assert a.mode == "pericial" and "modo rápido" not in a.verdict()[1]
    ops.MODE = "rapido"
    b = media.analyze_frames(src, media.probe(src))
    assert b.mode == "rapido" and "modo rápido" in b.verdict()[1]
    assert a.times == b.times  # mismo resultado (en este equipo, sin gráfica, decodifica el procesador)


def test_custody_logs_mode(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    ops.MODE = "rapido"
    c = CaseFolder(tmp_path / "c")
    e1 = c.log("A")
    e2 = c.log("B", modo="pericial")
    assert e1["modo"].startswith("rápido") and e2["modo"].startswith("pericial")


def test_modebar_switches_preset():
    from PySide6.QtWidgets import QApplication, QComboBox
    QApplication.instance() or QApplication([])
    from visorpericial.dialogs.ops_dialogs import ModeBar
    ops.ENCODE_PRESETS["H.264 por hardware PRUEBA · recomendado"] = {"ext": ".mp4", "v": [], "hw": True}
    try:
        cb = QComboBox()
        cb.addItems(["H.264 por hardware PRUEBA · recomendado"] + [k for k in ops.ENCODE_PRESETS if "PRUEBA" not in k])
        ops.MODE = "rapido"
        mb = ModeBar(cb)
        assert mb.mode == "rapido" and "PRUEBA" in cb.currentText()
        mb.toggle()
        assert mb.mode == "pericial" and not ops.ENCODE_PRESETS[cb.currentText()].get("hw")
        cb.setCurrentIndex(0)  # elegir un perfil por gráfica vuelve al modo rápido
        assert mb.mode == "rapido"
        ops.MODE = "pericial"
        assert not ops.ENCODE_PRESETS[ModeBar(cb).preset.currentText()].get("hw")
    finally:
        ops.ENCODE_PRESETS.pop("H.264 por hardware PRUEBA · recomendado", None)
