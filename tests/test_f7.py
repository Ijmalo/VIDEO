"""F7: sincronización multicámara (A21), lanzadera, densidad, paleta de comandos y ventana en pantalla."""
from __future__ import annotations

import pytest
from PIL import Image

from visorpericial.services import multicam as MC


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_a21_offset_and_drift():
    # B va 2,5 s por delante y su reloj adelanta 200 ppm
    pairs = [(t, 2.5 + t * 1.0002) for t in (1.0, 20.0, 45.0, 80.0)]
    s = MC.fit(pairs)
    assert abs(s["offset"] - 2.5) < 1e-9 and abs(s["drift_ppm"] - 200) < 1e-3
    assert max(abs(r) for r in s["residuals"]) < 1e-9
    assert abs(MC.unmap_time(MC.map_time(33.3, s), s) - 33.3) < 1e-9
    one = MC.fit([(1.0, 3.0)])
    assert one["offset"] == 2.0 and one["drift_ppm"] == 0 and "deriva" in one["nota"]
    # un par incoherente se nota en los residuos
    bad = MC.fit(pairs + [(50.0, 53.0)])
    assert bad["rms"] > 0.05


def test_frame_at_coverage():
    times = [10.0, 10.04, 10.08, 10.12]
    assert MC.frame_at(times, 9.0) is None  # antes de que empiece: sin imagen
    assert MC.frame_at(times, 10.05) == 1
    assert MC.frame_at(times, 10.15) == 3  # aún dura el último fotograma
    assert MC.frame_at(times, 11.0) is None  # después: sin imagen (no se reutiliza el último)
    assert MC.frame_at([], 1.0) is None


def test_composite_labels_and_missing():
    a = Image.new("RGB", (320, 180), (200, 0, 0))
    out = MC.composite([a, None], [["Cámara A", "f 1"], ["Cámara B", "SIN IMAGEN"]], "Título")
    assert out.width > 640 and out.height > 180
    # la celda vacía es gris oscuro, no la imagen de la otra cámara
    px = out.getpixel((out.width - 5, out.height // 2))
    assert px[0] < 80 and px[1] < 80


def test_shuttle_speed():
    from visorpericial.ui.jog import shuttle_speed
    assert shuttle_speed(0) == 0 and shuttle_speed(5) == 0
    assert shuttle_speed(100) == 8.0 and shuttle_speed(-100) == -8.0
    assert 0 < shuttle_speed(20) < shuttle_speed(60) < shuttle_speed(100)


def test_density_scales_theme():
    from visorpericial.ui import theme
    try:
        theme.set_density("ampliada")
        assert theme.CTRL > 32 and theme.FONT_M > 13 and theme.mono_font().pointSize() == theme.FONT_M
        theme.set_density("compacta")
        assert theme.CTRL < 32
    finally:
        theme.set_density("normal")
    assert theme.CTRL == 32 and theme.FONT_M == 13


def test_palette_and_window(app, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    try:
        from visorpericial.mainwindow import MainWindow
    except Exception as e:  # pragma: no cover - sin libmpv
        pytest.skip(str(e))
    w = MainWindow()
    try:
        from visorpericial.dialogs.f7_dialogs import CommandPalette
        # 0.11: en modo Ver la paleta no ofrece lo que el modo oculta (el histograma es pericial)
        w.set_ui_mode("ver", quiet=True)
        pal = CommandPalette(w)
        pal.edit.setText("histograma")
        assert not any("Histograma" in pal.list.item(i).text() for i in range(pal.list.count()))
        w.set_ui_mode("pericial", quiet=True)
        pal = CommandPalette(w)
        pal.edit.setText("histograma")
        assert pal.list.count() >= 1 and "Histograma" in pal.list.item(0).text()
        pal.edit.setText("fijar pestana")  # sin tilde también se encuentra
        assert pal.list.count() >= 1 and "Ctrl+Alt+P" in pal.list.item(0).text()
        # la ventana fuera de cualquier pantalla vuelve al escritorio
        w.setGeometry(-5000, -5000, 800, 600)
        w.ensure_on_screen()
        assert w.geometry().x() > -1000
        assert w.label_accessibility() >= 0
        names = [b.accessibleName() for b in w.findChildren(type(w.play_btn)) if b.icon() and not b.text()]
        assert names and all(names)
        # 0.11: los espacios de trabajo se sustituyen por el modo Ver | Pericial
        w.set_ui_mode("ver")
        assert not w.dock.isVisible() and not w.case_btn.isVisibleTo(w)
    finally:
        w.close()
