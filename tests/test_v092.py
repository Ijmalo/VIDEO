"""Versión 0.9.2: correcciones de la auditoría de la 0.9.1 (VP-01 … VP-21)."""
import json
import os
import shutil
import subprocess

import pytest
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from visorpericial import custody, hashing, media, operations as ops, tools

FF = shutil.which("ffmpeg") or tools.ffmpeg()


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _ff(*args):
    subprocess.run([FF, "-v", "error", "-y", *args], check=True)


def _luma(png) -> int:
    im = QImage(str(png))
    return QColor(im.pixel(im.width() // 2, im.height() // 2)).red()


def _decoded_lumas(path) -> list[int]:
    """Luma de cada fotograma decodificado, en orden (la referencia)."""
    r = subprocess.run([FF, "-v", "error", "-i", str(path), "-map", "0:v:0", "-fps_mode", "passthrough",
                        "-vf", "scale=1:1,format=gray", "-f", "rawvideo", "-"], capture_output=True, check=True)
    return list(r.stdout)


GRAY = "color=black:s=64x48:r=10:d=1,format=gray,geq=lum='N*20'"


def test_main_track_used_not_first(tmp_path):
    """VP-01: con dos pistas, se exporta la marcada como predeterminada (la que se ve), no la primera."""
    src = tmp_path / "dual.mkv"
    _ff("-f", "lavfi", "-i", "color=red:s=64x48:r=10:d=1", "-f", "lavfi", "-i", "color=blue:s=64x48:r=10:d=1",
        "-map", "0", "-map", "1", "-c:v", "ffv1", "-disposition:v:0", "0", "-disposition:v:1", "default", str(src))
    info = media.probe(str(src))
    vs = media.main_video_stream(info)
    assert vs["index"] == 1 and ops.vsel(str(src)) == "0:1"
    out = tmp_path / "o"
    out.mkdir()
    res = ops.export_sequence(str(src), out, "d", ".png", 0.0, 0.2, 0, 0.1, count=3, stream_index=vs["index"])
    im = QImage(res.outputs[0])
    c = QColor(im.pixel(5, 5))
    assert c.blue() > 200 and c.red() < 50
    assert not any(p.name.startswith(".en_curso") for p in out.iterdir())


def test_equal_pts_frames_exported_by_order(tmp_path):
    """VP-02: dos fotogramas con el MISMO tiempo se exportan cada uno por su número, no el primero dos veces."""
    src = tmp_path / "dup.mkv"
    _ff("-f", "lavfi", "-i", GRAY, "-vf", r"setpts='(N-eq(N\,2))/10/TB'", "-fps_mode", "passthrough",
        "-c:v", "ffv1", str(src))
    info = media.probe(str(src))
    a = media.analyze_frames(str(src), info)
    idx = a.to_index()
    assert idx.ties() >= 1
    assert "tiempo" in a.verdict()[1].lower() or a.verdict()[0] != "ok"
    ref = _decoded_lumas(src)
    assert len(ref) == len(idx)
    for i in range(min(5, len(idx))):
        o = tmp_path / f"f{i}.png"
        ops.export_frame(str(src), o, idx.times[i], idx.seek_gap(i), skip=idx.tie_skip(i), ordinal=i)
        assert abs(_luma(o) - ref[i]) <= 3, f"fotograma {i}"
    out = tmp_path / "seq"
    out.mkdir()
    res = ops.export_sequence(str(src), out, "s", ".png", idx.times[2], idx.times[4], 2, idx.seek_gap(2), count=3,
                              skip=idx.tie_skip(2))
    assert [abs(_luma(f) - ref[2 + k]) <= 3 for k, f in enumerate(res.outputs)] == [True] * 3


def test_truncated_file_is_alerted(tmp_path):
    """VP-07: un archivo cortado no puede dar «ok»."""
    src = tmp_path / "ten.mkv"
    _ff("-f", "lavfi", "-i", "testsrc=s=320x240:r=25:d=4", "-vf", "noise=alls=30:allf=t", "-c:v", "libx264",
        "-g", "25", str(src))
    ok = media.analyze_frames(str(src), media.probe(str(src)))
    assert ok.verdict()[0] == "ok", ok.verdict()
    # un nombre de carpeta o de archivo con «corrupt»/«truncated» no es un error de lectura
    d = tmp_path / "corrupt_truncated"
    d.mkdir()
    shutil.copy(src, d / "invalid data.mkv")
    ok2 = media.analyze_frames(str(d / "invalid data.mkv"), media.probe(str(d / "invalid data.mkv")))
    assert ok2.verdict()[0] == "ok", ok2.verdict()
    cut = tmp_path / "trunc.mkv"
    data = src.read_bytes()
    cut.write_bytes(data[: int(len(data) * 0.6)])
    a = media.analyze_frames(str(cut), media.probe(str(cut)))
    assert a.verdict()[0] == "alerta"


def test_raw_stream_extracted_by_order(tmp_path):
    """VP-10: en un .264 sin contenedor se extrae el fotograma por su número de orden."""
    src = tmp_path / "raw.264"
    _ff("-f", "lavfi", "-i", GRAY, "-c:v", "libx264", "-qp", "0", "-bf", "2", "-g", "4", "-f", "h264", str(src))
    info = media.probe(str(src))
    assert media.is_raw_stream(info)
    a = media.analyze_frames(str(src), info)
    idx = a.to_index()
    ref = _decoded_lumas(src)
    for i in (0, 1, 2, 7):
        o = tmp_path / f"r{i}.png"
        ops.export_frame(str(src), o, idx.times[i], idx.seek_gap(i), ordinal=i, linear=True)
        assert abs(_luma(o) - ref[i]) <= 3


def test_recording_start_without_zone_is_naive():
    """VP-11: una fecha sin zona horaria no se da por UTC."""
    info = {"format": {"tags": {"creation_time": "2026-05-01T10:00:00"}}, "streams": []}
    d = media.recording_start(info)
    assert d is not None and d.tzinfo is None
    info2 = {"format": {"tags": {"creation_time": "2026-05-01T10:00:00Z"}}, "streams": []}
    assert media.recording_start(info2).utcoffset().total_seconds() == 0


def test_custody_structure_errors_are_visible(tmp_path):
    """VP-18: una línea JSON válida pero que no es una anotación aparece como dañada."""
    c = custody.CaseFolder(tmp_path / "caso")
    with open(c.log_path, "a", encoding="utf-8") as f:
        f.write("[]\n")
        f.write(json.dumps({"accion": "x", "salidas": "no-lista"}) + "\n")
    es = c.entries()
    assert sum(1 for e in es if "LÍNEA DAÑADA" in e["accion"]) == 2
    assert len(c.read_problems) == 2


def test_damaged_queue_line_is_kept(tmp_path, monkeypatch):
    """VP-15: una línea dañada de la cola de pendientes no se pierde al recuperarla."""
    monkeypatch.setattr("visorpericial.paths.config_dir", lambda: tmp_path / "cfg")
    root = tmp_path / "caso2"
    c = custody.CaseFolder(root)
    q = c.queue_path
    q.parent.mkdir(parents=True, exist_ok=True)
    q.write_text(json.dumps({"accion": "buena"}) + "\n{rota\n", encoding="utf-8")
    c2 = custody.CaseFolder(root)
    assert c2.recovered == 2 and c2.recovered_damaged == 1
    acts = [e["accion"] for e in c2.entries()]
    assert "buena" in acts and any("LÍNEA DAÑADA RECUPERADA" in a for a in acts)
    assert not q.exists()


def test_effective_engine_from_command():
    """VP-13: el registro dice el motor que se usó de verdad, leído del comando."""
    assert custody.effective_engine("ffmpeg -ss 1 -i a.mp4 -frames:v 1 out.png") == "procesador"
    assert custody.effective_engine("ffmpeg -hwaccel videotoolbox -i a.mp4 -c:v h264_videotoolbox o.mp4") \
        .startswith("tarjeta gráfica")


def test_file_sig_changes_when_replaced(tmp_path):
    """VP-04: si el archivo se sustituye, la firma cambia y la operación se detiene."""
    p = tmp_path / "v.bin"
    p.write_bytes(b"a" * 100)
    s1 = hashing.file_sig(str(p))
    h = hashing.file_hashes(str(p))
    assert h["sig"] == s1
    p.write_bytes(b"b" * 120)
    os.utime(p, ns=(1, 1))
    assert hashing.file_sig(str(p)) != s1
    with pytest.raises(RuntimeError):
        ops.check_source(str(p), s1)
    ops.check_source(str(p), hashing.file_sig(str(p)))


def test_stamp_rows_last_frame_delta():
    """VP-09: el último fotograma no inventa su duración."""
    try:
        from visorpericial.mainwindow import MainWindow
    except (ImportError, OSError):
        pytest.skip("sin libmpv")
    ctx = {"times": [0.0, 0.1, 0.1, 0.3], "n": 4, "st": 0.0, "types": [], "keys": set(), "near": None,
           "exact": None, "rec": None, "rec_field": None, "res": "—", "case": "c", "sha": "x", "src": "a.mp4",
           "vs_index": 0}
    rows = dict(MainWindow._stamp_rows(ctx, ["delta"], 3))
    assert any("último" in v for v in rows.values())
    rows1 = dict(MainWindow._stamp_rows(ctx, ["delta"], 1))
    assert any("0.2" in v or "200" in v for v in rows1.values())  # hasta el siguiente tiempo DISTINTO


def test_stamp_never_elides_values(app, tmp_path):
    """VP-20: en una imagen pequeña los valores largos se parten en líneas, no se cortan con «…»."""
    im = QImage(320, 180, QImage.Format_RGB32)
    im.fill(QColor(90, 90, 90))
    src = tmp_path / "s.png"
    im.save(str(src))
    sha = "ab" * 32
    rows = [("Fotograma", "1"), ("SHA-256", sha), ("Fecha", "2026-12-17 10:11:12.400 (metadatos, sin verificar)")]
    out = ops.stamp_image(str(src), tmp_path / "o_band.png", rows, "abajo")
    assert QImage(str(out)).height() > 180
    # un recuadro que no cabe entero sobre la imagen pasa a la banda exterior (no se recorta)
    many = rows + [(f"Dato {k}", "valor largo " * 3) for k in range(6)]
    out = ops.stamp_image(str(src), tmp_path / "o_box.png", many, "sup_der")
    assert QImage(str(out)).height() > 180
    from PySide6.QtGui import QFont, QFontMetricsF
    f = QFont()
    f.setPixelSize(12)
    lines = ops._wrap_text(QFontMetricsF(f), sha, 120)
    assert "".join(lines) == sha and len(lines) > 1


def test_frame_index_csv_has_both_copies(tmp_path):
    """VP-21: el CSV lleva la ruta relativa y la huella de la copia con datos."""
    (tmp_path / "con_datos").mkdir()
    a, b = tmp_path / "f0.png", tmp_path / "con_datos" / "f0_datos.png"
    a.write_bytes(b"1")
    b.write_bytes(b"2")
    csv_path = tmp_path / "i.csv"
    ops.write_frame_index(csv_path, [0], [0.0], [str(a)], None, [str(b)], 1.5)
    lines = csv_path.read_text(encoding="utf-8-sig").splitlines()
    assert lines[0].endswith("copia_con_datos;sha256_copia_con_datos")
    row = lines[1].split(";")
    assert row[3] == "f0.png" and row[6] == "con_datos/f0_datos.png"
    assert row[7] == hashing.sha256(str(b)) and row[5] == "1.500000"
