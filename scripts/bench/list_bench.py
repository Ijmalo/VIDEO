"""Medición de la lista de archivos (auditoría de rendimiento 0.11.0, apartado 2): apertura de una carpeta de N
archivos con FilesPanel.start_scan, intervalo máximo entre ticks de un temporizador de 10 ms (pausas del bucle de
la interfaz) y tiempo de quitar 1 y 100 filas. Uso: python scripts/bench/list_bench.py N [carpeta_temporal]
Crea N archivos sintéticos (enlaces físicos a un JPG y un MP4 diminutos, alternados) en una carpeta temporal."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def make(n: int, d: Path):
    from PIL import Image
    d.mkdir(parents=True, exist_ok=True)
    j = d / "_src.jpg"
    Image.new("RGB", (90, 60), "red").save(j)
    m = d / "_src.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc2=d=0.2:s=320x240",
                    "-pix_fmt", "yuv420p", str(m)], check=True)
    for i in range(n):
        src = j if i % 2 else m
        dst = d / f"cam_{i % 97}_{i:06d}{src.suffix}"
        if not dst.exists():
            os.link(src, dst)
    j.unlink()
    m.unlink()


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 5000
    d = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(tempfile.mkdtemp()) / "carpeta"
    if not d.exists() or len(list(d.iterdir())) < n:
        make(n, d)
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QSettings, QTimer
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from visorpericial.library.panel import FilesPanel
    from visorpericial.services.scheduler import Scheduler
    sched = Scheduler()
    p = FilesPanel(sched, QSettings(str(d.parent / "s.ini"), QSettings.IniFormat))
    p.resize(320, 700)
    p.show()
    gaps, last = [], [time.perf_counter()]

    def tick():
        t = time.perf_counter()
        gaps.append(t - last[0])
        last[0] = t
    tm = QTimer()
    tm.timeout.connect(tick)
    tm.start(10)
    t0 = time.perf_counter()
    first = [None]
    p.listChanged.connect(lambda: first[0] is None and p.model.rowCount() and first.__setitem__(0, time.perf_counter()))
    p.start_scan(str(d), False, replace=True)
    while (p._scans or p.model.rowCount() < n or getattr(p, "_pending_batches", None)) and time.perf_counter() - t0 < 120:
        app.processEvents()
        time.sleep(0.001)
    total = time.perf_counter() - t0
    tm.stop()
    res = {"n": n, "filas": p.model.rowCount(), "apertura_s": round(total, 3),
           "primera_fila_ms": round((first[0] - t0) * 1000, 1) if first[0] else None,
           "pausa_max_ms": round(max(gaps) * 1000, 1) if gaps else None}
    ents = list(p.model.entries)
    t = time.perf_counter()
    p.remove_entries([ents[len(ents) // 2]])
    app.processEvents()
    res["quitar_1_ms"] = round((time.perf_counter() - t) * 1000, 1)
    sel = ents[10:110:1]
    t = time.perf_counter()
    p.remove_entries(sel)
    app.processEvents()
    res["quitar_100_ms"] = round((time.perf_counter() - t) * 1000, 1)
    print(json.dumps(res, ensure_ascii=False))


if __name__ == "__main__":
    main()
