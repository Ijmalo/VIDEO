"""Medición de rendimiento del visor (fase F0 y siguientes del plan de desarrollo).

Abre la ventana real con un HOME temporal (nunca la configuración ni los casos del usuario) y mide sobre
un banco sintético (scripts/bench/make_corpus.py):

- arranque hasta la ventana operativa;
- tiempo desde «abrir» hasta la primera imagen realmente pintada, frío y caliente;
- latencia de cambio de archivo al avanzar por una lista;
- trabajos en segundo plano y procesos externos (ffmpeg, ffprobe, exiftool) lanzados por cada archivo
  visitado: lo que se quiere es que navegar no dispare lecturas completas;
- memoria residente del árbol de procesos, CPU en reposo con el vídeo en pausa e hilos activos.

    python scripts/bench/measure.py /tmp/banco [--salida informe.json] [--vueltas 20]

Los datos son solo tiempos y recuentos: el informe no incluye nombres de expedientes ni rutas del usuario.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
WORK = Path(tempfile.mkdtemp(prefix="visor_medicion_"))
os.environ["HOME"] = str(WORK)
os.environ["USERPROFILE"] = str(WORK)

T0 = time.perf_counter()
COUNTS: dict[str, int] = {}
_LOCK = threading.Lock()


def _count(key: str):
    with _LOCK:
        COUNTS[key] = COUNTS.get(key, 0) + 1


def _patch_processes():
    """Cuenta cada programa externo que se lanza (por nombre) y cada trabajo en segundo plano."""
    real_popen = subprocess.Popen.__init__

    def popen_init(self, args, *a, **k):
        try:
            name = Path(str(args[0] if isinstance(args, (list, tuple)) else str(args).split()[0])).stem.lower()
            _count("proc:" + name)
        except Exception:
            pass
        return real_popen(self, args, *a, **k)
    subprocess.Popen.__init__ = popen_init
    from visorpericial import jobs
    real_start = jobs.start

    def start(fn, *a, **k):
        _count("job:" + getattr(fn, "__name__", "?"))
        return real_start(fn, *a, **k)
    jobs.start = start
    try:
        from visorpericial.services import scheduler
        real_submit = scheduler.Scheduler.submit

        def submit(self, fn, *a, **k):
            _count("plan:" + getattr(fn, "__name__", "?"))
            return real_submit(self, fn, *a, **k)
        scheduler.Scheduler.submit = submit
    except Exception:
        pass


def tree_rss_mib(pid: int) -> float:
    """Memoria residente del proceso y de todos sus hijos (ps funciona igual en macOS y Linux)."""
    try:
        out = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,rss="], capture_output=True, text=True).stdout
    except Exception:
        return float("nan")
    kids, rss = {}, {}
    for ln in out.splitlines():
        try:
            p, pp, r = (int(x) for x in ln.split())
        except ValueError:
            continue
        kids.setdefault(pp, []).append(p)
        rss[p] = r
    total, stack = 0, [pid]
    while stack:
        p = stack.pop()
        total += rss.get(p, 0)
        stack += kids.get(p, [])
    return total / 1024


def pct(v: list[float], q: float) -> float:
    if not v:
        return float("nan")
    s = sorted(v)
    return s[min(len(s) - 1, int(round(q * (len(s) - 1))))]


def summary(v: list[float]) -> dict:
    return {"n": len(v), "mediana": round(statistics.median(v), 1) if v else None,
            "p95": round(pct(v, 0.95), 1) if v else None, "max": round(max(v), 1) if v else None}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("banco")
    ap.add_argument("--salida", default="")
    ap.add_argument("--vueltas", type=int, default=20)
    a = ap.parse_args(argv)
    bank = Path(a.banco)
    _patch_processes()
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox
    QMessageBox.warning = staticmethod(lambda *x, **k: QMessageBox.Ok)
    QMessageBox.information = staticmethod(lambda *x, **k: QMessageBox.Ok)
    QMessageBox.question = staticmethod(lambda *x, **k: QMessageBox.No)
    import visorpericial.app as appmod
    from visorpericial import mainwindow, player
    # la ventana que explica por qué un archivo dañado no se abre esperaba un clic y paraba la medición (0.15.2)
    mainwindow.MainWindow.offer_dvr = lambda self, *x, **k: None
    paints = {"last": 0.0}
    real_paint = player.MpvWidget.paintGL

    def paintGL(self):
        real_paint(self)
        paints["last"] = time.perf_counter()
        paints["n"] = paints.get("n", 0) + 1
    player.MpvWidget.paintGL = paintGL
    holder = {}
    real_init = mainwindow.MainWindow.__init__

    def init(self, *x, **k):
        real_init(self, *x, **k)
        holder["W"] = self
        self.resize(1400, 900)
        QTimer.singleShot(500, lambda: run_all(self))
    mainwindow.MainWindow.__init__ = init
    res: dict = {"sistema": {"so": f"{platform.system()} {platform.release()}", "maquina": platform.machine(),
                             "cpus": os.cpu_count(), "python": platform.python_version()}}
    out_path = Path(a.salida) if a.salida else None

    videos = sorted(p for p in (bank / "videos").glob("*") if p.is_file())
    photos = sorted(p for p in (bank / "fotos").glob("*") if p.is_file())
    many = sorted(p for p in (bank / "muchos").glob("*") if p.is_file())[:100]

    app = None

    def wait_first_image(t_start: float, timeout: float = 15.0) -> float | None:
        """Espera a que mpv tenga imagen y se haya pintado después de abrir."""
        end = time.perf_counter() + timeout
        seen = None
        while time.perf_counter() < end:
            app.processEvents()
            try:
                want = W.state.view_path
                ok = bool(want) and W.p.path == want and W.p.video_out_params is not None
            except Exception:
                ok = False
            if ok and seen is None:
                seen = time.perf_counter()
                W.view.update()  # mpv ya tiene la imagen: se fuerza el pintado para medir hasta verla
            if seen is not None and paints["last"] >= seen:
                return (paints["last"] - t_start) * 1000
            time.sleep(0.002)
        print("  sin imagen a tiempo:", Path(W.state.path or "?").name, flush=True)
        return None

    def settle(sec: float):
        end = time.perf_counter() + sec
        while time.perf_counter() < end:
            app.processEvents()
            time.sleep(0.005)

    def run_all(W_):
        nonlocal app, W
        W = W_
        app = QApplication.instance()
        run()

    W = None

    def run():
        res["arranque_ms"] = round((time.perf_counter() - T0) * 1000)
        settle(1.0)
        # primera imagen: frío (primera vez) y caliente (repetida)
        firsts = {}
        for kind, files in (("video", videos), ("foto", photos)):
            cold, warm = [], []
            for f in files:
                if f.suffix in (".heic",) and kind == "foto":
                    pass
                t = time.perf_counter()
                W.open_file(str(f), new_tab=False)
                v = wait_first_image(t)
                if v is not None:
                    cold.append(v)
                settle(0.3)
            for _ in range(2):
                for f in files[:4]:
                    t = time.perf_counter()
                    W.open_file(str(f), new_tab=False)
                    v = wait_first_image(t)
                    if v is not None:
                        warm.append(v)
                    settle(0.2)
            print(kind, "hecho", flush=True)
            firsts[kind] = {"frio": summary(cold), "caliente": summary(warm)}
        res["primera_imagen_ms"] = firsts
        settle(2.0)
        # recorrido rápido de 100 archivos: latencia de cambio y trabajos disparados
        COUNTS.clear()
        lat, rss = [], []
        for k in range(3):
            for f in many:
                t = time.perf_counter()
                W.open_file(str(f), new_tab=False)
                v = wait_first_image(t, 8.0)
                if v is not None:
                    lat.append(v)
                app.processEvents()
            settle(1.0)
            rss.append(round(tree_rss_mib(os.getpid()), 1))
        res["recorrido_100_archivos"] = {"cambio_ms": summary(lat), "rss_mib_tras_cada_vuelta": rss,
                                         "trabajos_y_procesos": dict(sorted(COUNTS.items())),
                                         "pestanas": W.doc_tabs.count(), "hilos": threading.active_count()}
        # reposo con vídeo en pausa
        W.open_file(str(videos[0]), new_tab=False)
        settle(6.0)
        from PySide6.QtCore import QEventLoop
        c0, t0 = time.process_time(), time.perf_counter()
        paints["n0"] = paints.get("n", 0)
        loop = QEventLoop()  # reposo real: bucle de eventos de Qt, sin sondeo activo del medidor
        QTimer.singleShot(5000, loop.quit)
        loop.exec()
        cpu = (time.process_time() - c0) / (time.perf_counter() - t0) / (os.cpu_count() or 1) * 100
        p0 = paints.get("n", 0)
        res["reposo"] = {"cpu_pct_capacidad_total": round(cpu, 2), "rss_mib": round(tree_rss_mib(os.getpid()), 1),
                         "hilos": threading.active_count(), "pintados_en_5s": p0 - paints.get("n0", p0)}
        txt = json.dumps(res, ensure_ascii=False, indent=1)
        print(txt, flush=True)
        if out_path:
            out_path.write_text(txt, encoding="utf-8")
        W.close()
        app.quit()

    sys.argv = sys.argv[:1]
    try:
        appmod.main()
    except SystemExit:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
