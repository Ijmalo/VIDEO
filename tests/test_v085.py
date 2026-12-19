"""Versión 0.8.5: fotograma «mejorado» y gráfico de intervalos con salto al fotograma."""
from PIL import Image, ImageStat

from visorpericial import operations as ops


def test_export_frame_enhanced_is_brighter(media_dir, tmp_path):
    src = str(media_dir / "cfr.mp4")
    a, b = tmp_path / "o.png", tmp_path / "m.png"
    ops.export_frame(src, a, 1.0, 0.04)
    r = ops.export_frame(src, b, 1.0, 0.04, filters=["eq=brightness=0.3"])
    assert "eq=brightness=0.3" in " ".join(r.command)
    la = ImageStat.Stat(Image.open(a).convert("L")).mean[0]
    lb = ImageStat.Stat(Image.open(b).convert("L")).mean[0]
    assert lb > la + 10
    assert Image.open(a).size == Image.open(b).size


def _app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_interval_plot_spikes_and_click():
    _app()
    from visorpericial.ui.interval_plot import IntervalPlot
    times = [i / 25 for i in range(100)]
    times = times[:50] + [t + 0.2 for t in times[50:]]  # salto de 200 ms en el fotograma 50
    pl = IntervalPlot()
    pl.resize(600, 140)
    pl.set_data(times, [False] * 100)
    assert pl.is_spike(50) and not pl.is_spike(10) and not pl.is_spike(0)
    assert abs(pl.median - 0.04) < 1e-9
    got = []
    pl.frameRequested.connect(got.append)
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtCore import QEvent
    a = pl._area()
    x = a.left() + a.width() * 49 / 99
    ev = QMouseEvent(QEvent.MouseButtonPress, QPointF(x, 50), QPointF(x, 50), Qt.LeftButton, Qt.LeftButton,
                     Qt.NoModifier)
    pl.mousePressEvent(ev)
    assert got == [49]  # va exactamente al fotograma bajo el puntero
    assert pl._nearest_spike(49) == 50
    pl.grab()  # dibuja sin errores


def test_interval_plot_large_video_bins():
    _app()
    from visorpericial.ui.interval_plot import IntervalPlot
    pl = IntervalPlot()
    pl.resize(800, 140)
    n = 300_000
    pl.set_data([i / 30 for i in range(n)], [i % 1000 == 0 for i in range(n)])
    bins = pl._bins(700)
    assert 690 <= len(bins) <= 700 and any(b[3] for b in bins)
    pl.grab()
