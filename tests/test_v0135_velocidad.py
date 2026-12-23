"""0.13.5: velocidad (arranque, copias de fotos para el visor y ajuste automático de todo el vídeo).

Comprueban que lo rápido da el MISMO resultado que lo lento; los tiempos se midieron aparte (ver SEGUIMIENTO)."""
from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest
from test_v0134_fallos import _clip, needs_ff, pump, qtbot_app, wait, win  # noqa: F401


def _photo(path, mode="RGB", size=(64, 40), orientation=6, icc=None):
    from PIL import Image
    im = Image.effect_noise(size, 80).convert("RGB")
    im.putpixel((0, 0), (250, 10, 20))
    if mode != "RGB":
        im = im.convert(mode)
    ex = Image.Exif()
    ex[0x0112] = orientation
    im.save(path, exif=ex, **({"icc_profile": icc} if icc else {}))
    return str(path)


# ---------------------------------------------------------------- copia para el visor
def test_view_copy_has_same_pixels_orientation_and_colour_profile(tmp_path, monkeypatch):
    from PIL import Image, ImageCms
    from visorpericial import operations as ops
    icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    src = _photo(tmp_path / "girada.jpg", icc=icc)
    fast = ops.image_view_path(src, tmp_path / "a")
    monkeypatch.setattr(ops, "VIEW_RAW_MAX_BYTES", 0)
    slow = ops.image_view_path(src, tmp_path / "b")
    assert (Path(fast).suffix, Path(slow).suffix) == (".tif", ".png")
    with Image.open(fast) as f, Image.open(slow) as s:
        assert f.size == s.size == (40, 64) and f.mode == s.mode
        assert f.tobytes() == s.tobytes()
        assert f.info.get("icc_profile") == s.info.get("icc_profile") == icc
    assert ops.exif_orientation(fast) == 1  # ya girada: no se gira dos veces


@needs_ff
def test_export_from_view_copy_is_identical(tmp_path, monkeypatch):
    from PIL import Image
    from visorpericial import operations as ops
    src = _photo(tmp_path / "girada.jpg")
    fast = ops.image_view_path(src, tmp_path / "a")
    monkeypatch.setattr(ops, "VIEW_RAW_MAX_BYTES", 0)
    slow = ops.image_view_path(src, tmp_path / "b")
    px = []
    for i, v in enumerate((fast, slow)):
        out = tmp_path / f"o{i}.png"
        ops.export_image_view(v, out, ["hue=s=0"], 90, None)
        with Image.open(out) as im:
            px.append((im.mode, im.size, im.tobytes()))
    assert px[0] == px[1]


def test_view_copy_with_transparency_stays_png(tmp_path):
    from PIL import Image
    from visorpericial import operations as ops
    src = _photo(tmp_path / "t.png", mode="RGBA")
    v = ops.image_view_path(src, tmp_path / "a")
    assert Path(v).suffix == ".png"
    with Image.open(v) as im:
        assert im.mode == "RGBA"


def test_reduced_view_still_reports_real_size(tmp_path):
    from visorpericial import operations as ops
    src = _photo(tmp_path / "g.jpg", size=(400, 200))
    v, full = ops.image_view(src, tmp_path / "a", max_side=100, max_pixels=10**9)
    assert Path(v).suffix == ".tif" and full and max(full) == 400


def test_view_copy_falls_back_to_png_if_it_cannot_be_written(tmp_path, monkeypatch):
    from PIL import Image
    from visorpericial import operations as ops
    src = _photo(tmp_path / "g.jpg")
    real = Image.Image.save

    def save(self, fp, format=None, **kw):
        if format == "TIFF":
            Path(fp).write_bytes(b"a medias")
            raise OSError("disco lleno")
        return real(self, fp, format, **kw)
    monkeypatch.setattr(Image.Image, "save", save)
    v = ops.image_view_path(src, tmp_path / "a")
    assert Path(v).suffix == ".png" and [p.name for p in (tmp_path / "a").iterdir()] == [Path(v).name]


# ---------------------------------------------------------------- ajuste automático de todo el vídeo
@needs_ff
def test_sampled_frames_are_the_same_and_in_order(tmp_path):
    from visorpericial import operations as ops, tools
    src = _clip(tmp_path / "v.mp4")
    seen = []
    data = ops.sample_luma(src, 2.0, 6, progress=seen.append)
    one_by_one = b"".join(tools.run(
        [tools.ffmpeg(), "-v", "error", "-ss", f"{2.0 * (k + 0.5) / 6:.3f}", "-i", src, "-map", ops.vsel(src),
         "-frames:v", "1", "-vf", "scale=240:-2,format=gray", "-f", "rawvideo", "-"]).stdout for k in range(6))
    assert data and data == one_by_one
    assert seen == sorted(seen) and seen[-1] == 1


def test_sampling_stops_when_cancelled(monkeypatch):
    from visorpericial import operations as ops, tools
    stop, calls = threading.Event(), []

    class R:
        stdout = b"x"

    def run(*_a, **_k):
        calls.append(1)
        stop.set()
        time.sleep(0.02)
        return R
    monkeypatch.setattr(ops, "vsel", lambda *_a: "0:0")
    monkeypatch.setattr(tools, "run", run)
    monkeypatch.setattr(tools, "ffmpeg", lambda: "ffmpeg")
    with pytest.raises(RuntimeError, match="cancelada"):
        ops.sample_luma("a.mp4", 10.0, 40, cancelled=stop.is_set)
    assert len(calls) <= 3


# ---------------------------------------------------------------- arranque
def test_app_filters_are_installed_after_building_the_window(qtbot_app, tmp_path, monkeypatch):  # noqa: F811
    try:
        from visorpericial.mainwindow import MainWindow
    except OSError as e:  # sin libmpv (pruebas de GitHub en Linux) no hay ventana, como en las demás pruebas
        pytest.skip(f"no se puede crear la ventana aquí: {e}")
    from visorpericial.ui import undo_keys
    order = []
    mode, add = MainWindow.set_ui_mode, undo_keys.add_key_filter
    monkeypatch.setattr(MainWindow, "set_ui_mode", lambda s, *a, **k: (order.append("modo"), mode(s, *a, **k))[1])
    monkeypatch.setattr(undo_keys, "add_key_filter", lambda f: (order.append("filtro"), add(f))[1])
    w = qtbot_app(tmp_path, monkeypatch)
    assert order[:3] == ["modo", "filtro", "filtro"]
    from visorpericial.ui import fit
    assert fit._installed is not None
    w.close()


def test_hardware_encoders_are_searched_after_showing_the_window(qtbot_app, tmp_path, monkeypatch):  # noqa: F811
    from visorpericial import operations as ops
    calls = []
    monkeypatch.setattr(ops, "register_hw_presets", lambda: calls.append(time.monotonic()) or [])
    w = qtbot_app(tmp_path, monkeypatch)
    assert calls == []
    assert wait(lambda: calls, 10)
    w.close()


# ---------------------------------------------------------------- disco
def test_old_view_copies_are_deleted_but_not_the_ones_in_use(win, tmp_path):  # noqa: F811
    files = []
    for k in range(4):
        p = tmp_path / f"c{k}.tif"
        p.write_bytes(b"0" * 100)
        files.append(str(p))
    win.VIEW_COPIES_MAX = 250
    win.docs = [{"path": "x", "state": {"view_path": files[0]}}]
    for p in files:
        win._trim_view_copies(p)
    win.docs = []
    assert [Path(p).exists() for p in files] == [True, False, False, True]


def test_rotated_photo_opens_with_the_fast_copy(win, tmp_path):  # noqa: F811
    src = _photo(tmp_path / "girada.jpg", size=(320, 200))
    win.open_file(src)
    assert wait(lambda: win.state.view_path and win.state.view_path.endswith(".tif"))
    from visorpericial import operations as ops
    assert ops.image_size(win.state.view_path) == (200, 320)
    assert Path(win.state.view_path).parent == Path(win.tmp)  # nunca junto al original


# ---------------------------------------------------------------- deshacer marcadores
def test_automatic_marker_data_does_not_add_an_undo_step(win, tmp_path):  # noqa: F811
    from visorpericial.library.markers import TemporalMarker
    path = str(tmp_path / "v.mp4")
    win.marker_store.items.append(TemporalMarker(path=path, t=0.4, ordinal=9, name="Golpe"))
    win._markers_changed()
    assert [e["label"] for e in win._undo_stack] == ["Añadir marcador"]
    win.marker_store.verify(path, "a" * 64, "1:2", True, times=[k / 10 for k in range(20)])
    win._markers_changed()
    assert win.marker_store.items[0].sha256 and win.marker_store.items[0].exact_index
    assert [e["label"] for e in win._undo_stack] == ["Añadir marcador"]
    win.marker_store.items[0].comment = "del perito"  # lo que cambia la persona sí se puede deshacer
    win._markers_changed()
    assert [e["label"] for e in win._undo_stack] == ["Añadir marcador", "Editar marcador"]
    win.undo_any()
    win.undo_any()
    assert win.marker_store.items == []


def test_icons_are_refreshed_even_if_a_button_was_destroyed_meanwhile(qtbot_app):  # noqa: F811
    import shiboken6
    from PySide6.QtWidgets import QApplication, QPushButton, QWidget
    from visorpericial.ui import theme
    app = QApplication.instance() or QApplication([])  # noqa: F841
    root = QWidget()
    a, b = QPushButton(root), QPushButton(root)
    for x in (a, b):
        x.setIcon(theme.icon("play"))
    before = b.icon().cacheKey()

    class Root:  # findChildren entrega la lista y uno se destruye antes de llegar a él
        def findChildren(self, cls):  # noqa: N802
            found = root.findChildren(cls)
            if a in found:
                shiboken6.delete(a)
            return found
    name = theme._current["name"]
    theme._current["name"] = "claro" if name != "claro" else "oscuro"
    try:
        theme.refresh_icons(Root())
        assert b.icon().cacheKey() != before
    finally:
        theme._current["name"] = name
