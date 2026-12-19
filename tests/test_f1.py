"""F1: planificador, cancelación efectiva de procesos, caché de índices y perfiles de rendimiento."""
import os
import sys
import threading
import time

import pytest
from PySide6.QtWidgets import QApplication

from visorpericial import jobs, media, tools
from visorpericial.services import cache, perf, scheduler


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _spin(app, cond, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end and not cond():
        app.processEvents()
        time.sleep(0.01)
    return cond()


def test_scheduler_limits_secondary_and_runs_view_first(app):
    started, lock = [], threading.Lock()

    def work(name, progress=None, cancelled=None):
        with lock:
            started.append(name)
        end = time.time() + 0.3
        while time.time() < end and not cancelled():
            time.sleep(0.01)
        return name

    s = scheduler.Scheduler(limit=lambda: 1)
    done = []
    for k in range(3):
        s.submit(work, f"fondo{k}", priority=scheduler.BACKGROUND, on_done=done.append)
    s.submit(work, "vista", priority=scheduler.VIEW, on_done=done.append)
    # con límite 1 solo corre un trabajo secundario; el de vista no espera
    assert _spin(app, lambda: "vista" in started, 2)
    assert sum(1 for t in s.running if t.priority >= scheduler.BACKGROUND) <= 1
    assert _spin(app, lambda: len(done) == 4, 10)


def test_scheduler_cancels_delayed_and_discards_late_results(app):
    s = scheduler.Scheduler()
    got = []
    t1 = s.submit(lambda progress=None, cancelled=None: 1, priority=scheduler.BACKGROUND, tag="a",
                  delay_ms=300, on_done=got.append)
    assert t1 in s.waiting
    assert s.cancel_tag("a") == 1
    _spin(app, lambda: False, 0.6)
    assert got == [] and not s.pending()

    def slow(progress=None, cancelled=None):
        time.sleep(0.3)
        return "tarde"
    s.submit(slow, priority=scheduler.BACKGROUND, tag="b", on_done=got.append)
    _spin(app, lambda: bool(s.running), 2)
    s.cancel_tag("b")
    _spin(app, lambda: not s.running, 3)
    assert got == []  # el resultado tardío de un trabajo cancelado no se entrega


def test_cancel_kills_child_process(app):
    """Cancelar un trabajo detiene de verdad su proceso externo (antes seguía hasta terminar)."""
    cmd = [sys.executable, "-c", "import time; time.sleep(30)"]
    out = {}

    def job(progress=None, cancelled=None):
        t0 = time.time()
        try:
            tools.run(cmd)
        except tools.Cancelled:
            out["cancelled_after"] = time.time() - t0
        return None

    j = jobs.start(job)
    time.sleep(0.5)
    j.cancel()
    assert j.wait(5000)
    assert out.get("cancelled_after", 99) < 3


def test_index_cache_roundtrip_and_invalidation(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "cache_dir", lambda: tmp_path)
    monkeypatch.setattr(cache, "ENABLED", True)
    f = tmp_path / "v.bin"
    f.write_bytes(b"x" * 100_000)
    fp = cache.sample_fingerprint(str(f))
    idx = media.FrameIndex(times=[0.0, 0.04, 0.08], keyframes=[0], types=["I", "P", "P"], exact=False)
    cache.save("paquetes", str(f), fp, cache.index_to_dict(idx))
    back = cache.index_from_dict(cache.load("paquetes", str(f), fp))
    assert back.times == idx.times and back.keyframes == [0]
    # mismo tamaño y misma fecha pero otro contenido: la huella de muestra cambia y no se reutiliza
    st = os.stat(f)
    f.write_bytes(b"y" * 100_000)
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
    fp2 = cache.sample_fingerprint(str(f))
    assert fp2 != fp and cache.load("paquetes", str(f), fp2) is None
    assert cache.size_bytes() > 0 and cache.clear() >= 1


def test_analysis_cache_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "cache_dir", lambda: tmp_path)
    a = media.FrameAnalysis(times=[0.0, 0.1], types=["I", "P"], keyframes=[0], checksums=["a", "b"],
                            exact_dup=[False, False], near_dup=[False, False], nominal_fps=10.0, avg_fps=10.0,
                            duration=0.2, decode_errors=["x"])
    b = cache.analysis_from_dict(cache.analysis_to_dict(a))
    assert b.times == a.times and b.decode_errors == ["x"] and b.verdict()[0] == a.verdict()[0]


def test_perf_profiles():
    assert perf.resolve("economico").cache_bytes == 32 * perf.MiB
    assert perf.resolve("economico").secondary_jobs == 1 and perf.resolve("economico").prefetch == "none"
    assert perf.resolve("alto").secondary_jobs == 4
    assert perf.resolve("auto").key in perf.PROFILES
    assert perf.total_ram() is None or perf.total_ram() > 0


def test_strip_cache_budget():
    from visorpericial.scrubstrip import Strip, StripCache
    c = StripCache(keep=10, budget=1000)
    for k in range(5):
        s = Strip(f"/v{k}.mp4", 10, 25)
        s._jpeg_bytes = 400
        c.put(s)
    assert c.total_bytes() <= 1000 and c.get("/v4.mp4") is not None  # el último (visible) se conserva
