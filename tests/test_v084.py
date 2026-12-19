"""Versión 0.8.4: correcciones de la auditoría externa."""
import pytest

from visorpericial import gpu_adjust, media, operations as ops
from visorpericial.state import SourceRef

from conftest import ff


# ---------------------------------------------------------------- cadena de custodia
class _Case:
    def __init__(self):
        self.entries = []

    def log(self, action, **kw):
        self.entries.append((action, kw))


class _LiveState:
    """Imita el estado vivo: cambia de archivo (pestaña) después de lanzar la operación."""

    def __init__(self, path, sha):
        self.path, self.sha256 = path, sha

    def source(self):
        return SourceRef(self.path, self.sha256)


def test_sourceref_is_frozen():
    s = SourceRef("/a.mp4", "abc")
    with pytest.raises(Exception):
        s.path = "/b.mp4"


def test_finish_logs_pinned_source(tmp_path, monkeypatch):
    from visorpericial.dialogs import ops_dialogs
    monkeypatch.setattr("visorpericial.ui.feedback.toast", lambda *a, **k: None)
    out = tmp_path / "salida.txt"
    out.write_text("x")
    live = _LiveState("/caso/A.mp4", "sha-A")
    pinned = live.source()
    live.path, live.sha256 = "/caso/B.mp4", "sha-B"  # el usuario cambia de pestaña
    case = _Case()
    res = ops.Result([str(out)], ["ffmpeg"])
    res.hashes = {str(out): "precalculada"}
    ops_dialogs.finish(None, case, pinned, "Prueba", res)
    action, kw = case.entries[0]
    assert kw["entrada"] == "/caso/A.mp4" and kw["entrada_sha256"] == "sha-A"
    assert kw["salidas"][0]["sha256"] == "precalculada"


# ---------------------------------------------------------------- niveles
@pytest.mark.parametrize("black,white", [(0, 100), (60, 40), (95, 95), (100, 0), (50, 52)])
def test_levels_never_cross(black, white):
    b, w = gpu_adjust._bw(black, white)
    assert 0.0 <= b < w <= 1.0 and w - b >= 0.05 - 1e-9
    lut = gpu_adjust.lut(black, white, "") or [0.0, 1.0]  # sin cambios no hace falta tabla
    assert all(y >= x for x, y in zip(lut, lut[1:]))
    assert "nan" not in (ops.levels_filter(black, white) or "").lower()


# ---------------------------------------------------------------- hardware con respaldo
def test_hwaccel_falls_back_to_software(monkeypatch):
    calls = []

    def fake(args, *a, **k):
        calls.append(list(args))
        if "-hwaccel" in args:
            raise RuntimeError("Error de decodificación por hardware")
        return ["ffmpeg"] + args

    monkeypatch.setattr(ops, "_run_ffmpeg", fake)
    ops.run_ffmpeg(["-hwaccel", "auto", "-i", "x.mp4", "-f", "null", "-"])
    assert len(calls) == 2 and "-hwaccel" not in calls[1] and "auto" not in calls[1]


def test_cancel_is_not_retried(monkeypatch):
    calls = []

    def fake(args, *a, **k):
        calls.append(args)
        raise RuntimeError("Operación cancelada")

    monkeypatch.setattr(ops, "_run_ffmpeg", fake)
    with pytest.raises(RuntimeError):
        ops.run_ffmpeg(["-hwaccel", "auto", "-i", "x.mp4"])
    assert len(calls) == 1


# ---------------------------------------------------------------- carátulas
@pytest.fixture(scope="module")
def with_cover(media_dir):
    out = media_dir / "cover.mp4"
    if not out.exists():
        png = media_dir / "cover.png"
        ff("-f", "lavfi", "-i", "color=c=red:size=64x64", "-frames:v", "1", str(png))
        ff("-i", str(media_dir / "cfr.mp4"), "-i", str(png), "-map", "0", "-map", "1", "-c", "copy",
           "-disposition:v:1", "attached_pic", str(out))
    return out


def test_export_frame_ignores_cover_art(with_cover, tmp_path):
    out = tmp_path / "f.png"
    ops.export_frame(str(with_cover), out, 1.0, 0.04)
    from PIL import Image
    assert Image.open(out).size == (320, 240)  # el vídeo, no la portada de 64×64


# ---------------------------------------------------------------- corte inteligente
def test_smart_cut_keeps_chosen_tracks(media_dir, tmp_path):
    src = media_dir / "av_sc.mp4"
    if not src.exists():
        ff("-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=4", "-f", "lavfi", "-i",
           "sine=f=440:d=4", "-c:v", "libx264", "-g", "25", "-c:a", "aac", "-shortest", str(src))
    t_in, t_key, t_end = 0.4, 1.0, 3.0
    n_head = 15
    out = tmp_path / "corte.mp4"
    ops.smart_cut(str(src), out, t_in, n_head, t_key, t_end, "h264", "yuv420p", tmp_path,
                  streams=[0], video_index=0)  # solo vídeo
    kinds = [s["codec_type"] for s in media.probe(str(out))["streams"]]
    assert kinds == ["video"]
    out2 = tmp_path / "corte2.mp4"
    ops.smart_cut(str(src), out2, t_in, n_head, t_key, t_end, "h264", "yuv420p", tmp_path)
    kinds2 = [s["codec_type"] for s in media.probe(str(out2))["streams"]]
    assert kinds2.count("video") == 1 and "audio" in kinds2


def test_smart_cut_ts_source(media_dir, tmp_path):
    src = media_dir / "sc.ts"
    if not src.exists():
        ff("-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=4", "-c:v", "libx264", "-g", "25",
           "-f", "mpegts", str(src))
    out = tmp_path / "corte.ts"
    ops.smart_cut(str(src), out, 0.4, 15, 1.0, 3.0, "h264", "yuv420p", tmp_path)
    assert out.exists() and out.stat().st_size > 1000


# ---------------------------------------------------------------- normalización
def test_normalize_audio_reads_loudnorm(media_dir, tmp_path):
    src = media_dir / "av_norm.mp4"
    if not src.exists():
        ff("-f", "lavfi", "-i", "testsrc2=size=160x120:rate=25:duration=3", "-f", "lavfi", "-i",
           "sine=f=440:d=3", "-c:v", "libx264", "-c:a", "aac", "-shortest", str(src))
    out = tmp_path / "norm.mp4"
    r = ops.normalize_audio(str(src), out, duration=3.0)
    assert out.exists() and "LUFS" in r.notes


# ---------------------------------------------------------------- línea de tiempo
def test_timeline_nearest_handle():
    from PySide6.QtWidgets import QApplication
    from visorpericial.timeline import Timeline
    QApplication.instance() or QApplication([])
    tl = Timeline()
    tl.resize(1000, 60)
    tl.set_duration(10.0)
    tl.set_range(5.0, 5.05)  # asas casi juntas
    x_in, x_out = tl._x(5.0), tl._x(5.05)
    assert tl._handle_at(x_in - 2) == "in"
    assert tl._handle_at(x_out + 2) == "out"
    assert tl._handle_at(tl._x(1.0)) is None

