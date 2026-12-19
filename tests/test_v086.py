"""Versión 0.8.6: regresiones de la auditoría (identidad de fotogramas, custodia, vigilancia, medición)."""
import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from visorpericial import media, operations as ops, tools
from visorpericial.custody import CaseFolder

from conftest import ff


@pytest.fixture(scope="module")
def gap_video(tmp_path_factory):
    """10 imágenes FFV1 a 25 fps con un salto de 440 ms tras la 2.ª (tiempos 0, 40, 480, 520… ms)."""
    d = tmp_path_factory.mktemp("gap")
    src = d / "gap.mkv"
    ff("-f", "lavfi", "-i", "testsrc2=size=160x96:rate=25:duration=0.4", "-vf", "setpts='if(lt(N,2),N,N+10)'",
       "-fps_mode", "passthrough", "-c:v", "ffv1", str(src))
    ref = d / "ref"
    ref.mkdir()
    subprocess.run([tools.ffmpeg(), "-v", "error", "-i", str(src), "-fps_mode", "passthrough", str(ref / "%02d.png")],
                   check=True)
    refs = [_px(ref / f"{i + 1:02d}.png") for i in range(10)]
    a = media.analyze_frames(str(src), media.probe(str(src)))
    return src, a.to_index(), refs


def _px(p) -> str:
    return hashlib.md5(Image.open(p).convert("RGB").tobytes()).hexdigest()


def test_index_has_the_gap(gap_video):
    _src, idx, _refs = gap_video
    assert [round(t, 3) for t in idx.times[:4]] == [0.0, 0.04, 0.48, 0.52]
    assert abs(idx.seek_gap(1) - 0.04) < 1e-6  # el margen no usa el salto de 440 ms


def test_h01_every_frame_matches_reference(gap_video, tmp_path):
    src, idx, refs = gap_video
    for i in range(len(idx)):
        out = tmp_path / f"f{i}.png"
        ops.export_frame(str(src), out, idx.times[i], idx.seek_gap(i))
        assert _px(out) == refs[i], f"el fotograma {i} no corresponde a sus píxeles"


def test_h02_sequence_exact_count_and_identity(gap_video, tmp_path):
    src, idx, refs = gap_video
    for a, b in ((1, 3), (2, 4), (0, 9)):
        d = tmp_path / f"s{a}_{b}"
        d.mkdir()
        r = ops.export_sequence(str(src), d, "s", ".png", idx.times[a], idx.times[b], a, idx.seek_gap(a),
                                count=b - a + 1)
        assert len(r.outputs) == b - a + 1
        assert [Path(p).name for p in r.outputs] == [f"s_f{k:06d}.png" for k in range(a, b + 1)]
        assert [_px(p) for p in r.outputs] == refs[a:b + 1]


def test_h03_no_image_keeps_existing_and_fails(gap_video, tmp_path):
    src, _idx, _refs = gap_video
    out = tmp_path / "previa.png"
    Image.new("RGB", (8, 8), (1, 2, 3)).save(out)
    before = out.read_bytes()
    with pytest.raises(RuntimeError):
        ops.export_frame(str(src), out, 10.0, 0.04)
    assert out.read_bytes() == before
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".tmp_")]


def test_bframes_frames_match(media_dir, tmp_path):
    """Vídeo H.264 con fotogramas B: varios fotogramas sueltos coinciden con la decodificación lineal."""
    src = media_dir / "cfr.mp4"
    ref = tmp_path / "ref"
    ref.mkdir()
    subprocess.run([tools.ffmpeg(), "-v", "error", "-i", str(src), "-fps_mode", "passthrough", str(ref / "%03d.png")],
                   check=True)
    idx = media.analyze_frames(str(src), media.probe(str(src))).to_index()
    for i in (0, 1, 2, 9, 10, 11, 37, 74):
        out = tmp_path / f"b{i}.png"
        ops.export_frame(str(src), out, idx.times[i], idx.seek_gap(i))
        assert _px(out) == _px(ref / f"{i + 1:03d}.png"), i


def test_cancel_or_failure_removes_partial_output(tmp_path):
    out = tmp_path / "parcial.mp4"
    with pytest.raises(RuntimeError):
        ops.run_ffmpeg(["-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=30", "-c:v", "libx264",
                        str(out)], 30, None, lambda: True)
    assert not out.exists()


# ---------------------------------------------------------------- registro de custodia
def test_h07_damaged_line_is_reported(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    c = CaseFolder(tmp_path / "caso")
    c.log("Uno")
    with open(c.log_path, "a", encoding="utf-8") as f:
        f.write('{"fecha": "x", "accion": "rot\n')
    c.log("Dos")
    e = c.entries()
    assert len(e) == 4  # caso abierto, uno, línea dañada, dos
    assert any(x["accion"].startswith("⚠ LÍNEA DAÑADA") for x in e)
    assert c.read_problems and "INCOMPLETO" in c.integrity_note()
    csv = tmp_path / "r.csv"
    c.export_csv(str(csv))
    assert "AVISO" in csv.read_text(encoding="utf-8-sig").splitlines()[0]


def test_h08_pending_entries_survive_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    # en Mac y Windows la configuración va bajo HOME / APPDATA: nunca en la carpeta real (revisión 0.12.0, N-06)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    root = tmp_path / "caso"
    c = CaseFolder(root)
    real = c.log_path
    c.log_path = tmp_path / "es_una_carpeta"  # escribir aquí falla siempre (también como administrador)
    c.log_path.mkdir()
    c.log("Pendiente")
    assert c.pending and c.queue_path.exists()
    c.log_path = real
    c2 = CaseFolder(root)  # «reinicio»
    assert c2.recovered == 1
    assert any(e["accion"] == "Pendiente" for e in c2.entries())
    assert not c2.queue_path.exists()
    assert CaseFolder(root).recovered == 0  # solo una vez


def test_h09_hard_link_is_protected(tmp_path):
    from visorpericial.dialogs.save import _is_protected
    a = tmp_path / "original.mp4"
    a.write_bytes(b"x")
    b = tmp_path / "enlace.mp4"
    os.link(a, b)
    assert _is_protected(b, [str(a)])
    assert not _is_protected(tmp_path / "otro.mp4", [str(a)])


# ---------------------------------------------------------------- semáforo
@pytest.mark.parametrize("dups", [0, 1, 3])
def test_h10_verdict_states_counts(dups):
    n = 201
    near = [False] * n
    for k in range(dups):
        near[50 + k * 10] = True
    a = media.FrameAnalysis(times=[i / 25 for i in range(n)], types=["P"] * n, keyframes=[0], checksums=["x"] * n,
                            exact_dup=list(near), near_dup=list(near), nominal_fps=25, avg_fps=25, duration=8)
    _lvl, text = a.verdict()
    if dups:
        assert f"{dups} fotograma(s)" in text and "ningún" not in text
    else:
        assert "ningún fotograma igual" in text


def test_h11_partial_analysis_is_flagged():
    a = media.FrameAnalysis(times=[0, .04], types=["I", "P"], keyframes=[0], checksums=["a", "b"],
                            exact_dup=[False, False], near_dup=[False, False], nominal_fps=25, avg_fps=25,
                            duration=1, partial="código de salida 1")
    lvl, text = a.verdict()
    assert lvl == "alerta" and "INCOMPLETO" in text


# ---------------------------------------------------------------- vigilancia
def test_h13_output_inside_watched_folder_is_rejected(tmp_path):
    from visorpericial.dialogs.watch_dialog import _inside
    assert _inside(tmp_path, tmp_path)
    assert _inside(tmp_path / "sub", tmp_path)
    assert not _inside(tmp_path.parent / "otra", tmp_path)


def test_custody_entries_json_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    c = CaseFolder(tmp_path / "c")
    c.log("Prueba", detalles={"a": 1})
    assert json.loads(c.log_path.read_text(encoding="utf-8").splitlines()[-1])["accion"] == "Prueba"


def test_export_all_frames_with_timestamps(gap_video, tmp_path):
    src, idx, refs = gap_video
    n = len(idx)
    d = tmp_path / "todos"
    d.mkdir()
    r = ops.export_sequence(str(src), d, "v", ".png", idx.times[0], idx.times[-1], 0, idx.seek_gap(0), count=n,
                            times=list(idx.times))
    names = [Path(p).name for p in r.outputs]
    assert names[1] == "v_f000001_t00-00-00.040.png" and names[2] == "v_f000002_t00-00-00.480.png"
    assert [_px(p) for p in r.outputs] == refs
    csv_path = d / "indice.csv"
    ops.write_frame_index(csv_path, list(range(n)), list(idx.times), r.outputs)
    rows = csv_path.read_text(encoding="utf-8-sig").splitlines()
    assert rows[0].startswith("fotograma;tiempo_s;tiempo;archivo;sha256")
    assert rows[3].split(";")[:3] == ["2", "0.480000", "00:00:00.480"] and len(rows) == n + 1
