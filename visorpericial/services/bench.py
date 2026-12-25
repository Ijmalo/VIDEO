"""Medición del rendimiento en el equipo real, con el programa ya empaquetado (0.16.1).

    VisorPericial.exe --medir resultado.json [archivos…]

Abre la ventana con una configuración y un caso temporales (nunca los del usuario), hace lo mismo que haría una persona y
anota cuánto tarda y cuánto rato seguido deja de responder la ventana. Sin archivos, crea unos de prueba. Sirve para
comparar una versión con otra en el mismo equipo. El resultado no lleva rutas ni nombres."""
from __future__ import annotations

import atexit
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

MARKS: list[tuple[str, float]] = []
ON = False


def mark(name: str):
    if ON:
        MARKS.append((name, time.time()))


def prepare(argv: list[str]) -> list[str] | None:
    """Con «--medir» en la línea de órdenes: configuración temporal. Devuelve [resultado, archivos…]."""
    global ON
    if "--medir" not in argv:
        return None
    ON = True
    rest = argv[argv.index("--medir") + 1:]
    work = Path(tempfile.mkdtemp(prefix="visor_medir_"))
    os.environ["VISOR_CONFIG"] = str(work / "config")
    (work / "config").mkdir()
    (work / "config" / "settings.ini").write_text(f"[General]\ncase_dir={(work / 'caso').as_posix()}\n", encoding="utf-8")
    os.environ["VISOR_MEDIR"] = str(work)
    # la configuración se escribe por última vez al cerrarse el programa: la carpeta se borra después (0.16.3)
    atexit.register(shutil.rmtree, work, ignore_errors=True)
    del argv[argv.index("--medir"):]
    return rest


def process_started() -> float | None:
    """Cuándo creó el sistema este proceso (hora Unix): incluye lo que tarda en cargarse antes de Python."""
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes
            t = [wintypes.FILETIME() for _ in range(4)]
            k = ctypes.windll.kernel32
            k.GetCurrentProcess.restype = wintypes.HANDLE
            if not k.GetProcessTimes(wintypes.HANDLE(k.GetCurrentProcess()), *(ctypes.byref(x) for x in t)):
                return None
            return ((t[0].dwHighDateTime << 32) + t[0].dwLowDateTime) / 1e7 - 11644473600
        if sys.platform.startswith("linux"):
            ticks = int(Path("/proc/self/stat").read_text().rsplit(")", 1)[1].split()[19])
            up = float(Path("/proc/uptime").read_text().split()[0])
            return time.time() - up + ticks / os.sysconf("SC_CLK_TCK")
        out = subprocess.run(["ps", "-o", "etime=", "-p", str(os.getpid())], capture_output=True, text=True).stdout
        return time.time() - sum(int(x) * 60 ** i for i, x in enumerate(reversed(out.strip().split(":"))))
    except Exception:  # noqa: BLE001
        return None


def _emulated() -> str | None:
    """Procesador real cuando Windows está traduciendo el programa (x64 en un equipo ARM); None si no traduce."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32")
        k.GetCurrentProcess.restype = wintypes.HANDLE
        k.IsWow64Process2.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.USHORT), ctypes.POINTER(wintypes.USHORT)]
        guest, host = wintypes.USHORT(), wintypes.USHORT()
        if not k.IsWow64Process2(k.GetCurrentProcess(), ctypes.byref(guest), ctypes.byref(host)):
            return None
        return "ARM64" if host.value == 0xAA64 and platform.machine().upper() != "ARM64" else None
    except Exception:  # noqa: BLE001 — Windows antiguos no lo tienen
        return None


def _stats(v: list[float]) -> dict | None:
    if not v:
        return None
    s = sorted(v)
    return {"n": len(s), "mediana": round(statistics.median(s), 1), "p95": round(s[min(len(s) - 1, int(.95 * len(s)))], 1),
            "max": round(s[-1], 1)}


def _samples(work: Path) -> list[Path]:
    from .. import tools
    ff, out = tools.ffmpeg(), []
    for name, size, fps, codec in (("hd.mp4", "1920x1080", 30, ["libx264", "-preset", "veryfast", "-g", "60"]),
                                   ("4k.mp4", "3840x2160", 30, ["libx264", "-preset", "ultrafast", "-g", "60"])):
        subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s={size}:r={fps}:d=12", "-f", "lavfi", "-i",
                        "sine=d=12", "-c:v", *codec, "-pix_fmt", "yuv420p", "-c:a", "aac", "-aac_coder", "twoloop", str(work / name)],
                       creationflags=tools.NO_WINDOW)
        out.append(work / name)
    from PIL import Image
    for i in range(3):
        im = Image.effect_noise((1000, 750), 40 + i).convert("RGB").resize((4000, 3000))
        im.save(work / f"foto{i}.jpg", quality=90)
        out.append(work / f"foto{i}.jpg")
    return [p for p in out if p.is_file()]


class Bench:
    def __init__(self, app, win, dest: str, files: list[str]):
        self.app, self.w, self.dest = app, win, dest
        self.work = Path(os.environ["VISOR_MEDIR"])
        self.files = [Path(f) for f in files]
        self.res: dict = {}
        self.paint = 0.0
        self.settled = 0.0
        from PySide6.QtCore import QTimer
        win.view.frameSwapped.connect(self._painted)
        win.view.seekSettled.connect(lambda: setattr(self, "settled", time.perf_counter()))
        QTimer.singleShot(0, self._shown)

    def _painted(self):
        self.paint = time.perf_counter()

    # ---------------------------------------------------------------- medir
    def _pump(self, until, timeout: float = 15.0) -> tuple[float | None, float]:
        """Deja trabajar a la ventana hasta que `until()` se cumpla. (ms, o None si no llega; ms del mayor parón)."""
        t0 = last = time.perf_counter()
        worst = 0.0
        while True:
            self.app.processEvents()
            now = time.perf_counter()
            worst = max(worst, now - last)
            if until():
                return (now - t0) * 1000, worst * 1000
            if now - t0 > timeout:
                return None, worst * 1000
            time.sleep(0.001)
            last = time.perf_counter()

    def _rest(self, sec: float) -> float:
        end = time.perf_counter() + sec
        return self._pump(lambda: time.perf_counter() > end, sec + 5)[1]

    def _do(self, fn) -> float:
        """Una acción y su pintado: lo que tarda la ventana en volver a responder."""
        t = time.perf_counter()
        fn()
        self.app.processEvents()
        return (time.perf_counter() - t) * 1000

    def _shown(self):
        mark("ventana operativa")
        start = process_started()
        first = start or MARKS[0][1]
        prev, stages = first, {}
        for name, t in MARKS:
            stages[name] = round((t - prev) * 1000)
            prev = t
        self.res["arranque_ms"] = {"total": round((MARKS[-1][1] - first) * 1000), "etapas": stages}
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, self._run)

    def _run(self):
        try:
            self._all()
        except Exception:  # noqa: BLE001 — lo medido hasta aquí también vale
            import traceback
            self.res["error"] = traceback.format_exc()
        text = json.dumps(self.res, ensure_ascii=False, indent=1)
        Path(self.dest).write_text(text, encoding="utf-8")
        self.w.close()
        self.w.settings.sync()
        shutil.rmtree(self.work, ignore_errors=True)
        self.app.quit()

    def _open(self, f: Path) -> dict:
        w = self.w
        t = time.perf_counter()
        w.open_file(str(f), new_tab=False)
        call = (time.perf_counter() - t) * 1000

        def seen():
            try:
                live = getattr(w.p, "_live", None)  # sin preguntar a mpv: la medida no debe esperar por él
                path, out = (live.get("path"), live.get("video-out-params")) if live else (w.p.path, w.p.video_out_params)
                return path == w.state.view_path and out is not None and not (live and w.p.opening())
            except Exception:  # noqa: BLE001
                return False
        ms, worst = self._pump(seen)
        if ms is None:
            return {"sin_imagen": True}
        now = time.perf_counter()
        w.view.update()
        self._pump(lambda: self.paint >= now, 2)
        return {"ms": round((time.perf_counter() - t) * 1000, 1), "paron_ms": round(max(worst, call), 1)}

    def _all(self):
        from .diag import memory_mib
        w, res = self.w, self.res
        res["equipo"] = {"sistema": f"{platform.system()} {platform.release()}", "procesador": platform.machine(),
                         "nucleos": os.cpu_count(), "emulado": _emulated()}
        res["paron_tras_arrancar_ms"] = round(self._rest(2.0), 1)
        res["dibujo"] = str(getattr(w.view, "gl_renderer", ""))
        files = self.files or _samples(self.work)
        videos = [f for f in files if f.suffix.lower() in (".mp4", ".mov", ".mkv", ".avi", ".ts", ".mts")]
        out = res["abrir"] = []
        for turn in ("primera vez", "otra vez"):
            for f in files:
                r = self._open(f)
                r.update(tipo=f.stem if not self.files else f.suffix, vez=turn, paron_despues_ms=round(self._rest(1.5), 1))
                out.append(r)
        res["video"] = []
        for f in videos[:3]:
            self._open(f)
            self._rest(1.5)
            res["video"].append(self._video(f))
            w.set_ui_mode("pericial")
            self._rest(1.5)
            res["video"][-1]["reproducir_en_pericial"] = self._play()
            w.set_ui_mode("ver")
            self._rest(0.5)
        ui = res["ventana_ms"] = {}
        for mode in ("editar", "pericial", "ver", "pericial"):
            ui[f"modo {mode}"] = round(self._do(lambda m=mode: w.set_ui_mode(m)), 1)
            self._rest(1.0)
        ui["ocultar paneles"] = round(self._do(w.toggle_panels), 1)
        ui["mostrar paneles"] = round(self._do(w.toggle_panels), 1)
        size, steps = w.size(), []
        for i in range(20):
            steps.append(self._do(lambda k=i: w.resize(size.width() - 8 * k, size.height() - 5 * k)))
        w.resize(size)
        ui["cambiar de tamaño"] = _stats(steps)
        for name, fn in (("ficha técnica", w.toggle_info), ("cerrar ficha técnica", w.toggle_info)):
            ui[name] = round(self._do(fn), 1)
            self._rest(0.6)
        res["memoria_mib"] = round(memory_mib()[0] or 0)
        c0, t0 = time.process_time(), time.perf_counter()
        from PySide6.QtCore import QEventLoop, QTimer
        loop = QEventLoop()
        QTimer.singleShot(4000, loop.quit)
        loop.exec()
        res["procesador_en_reposo_pct"] = round((time.process_time() - c0) / (time.perf_counter() - t0) * 100, 1)

    def _video(self, f: Path) -> dict:
        import random
        w, rnd = self.w, random.Random(7)
        times = w.state.index.times
        out: dict = {"tipo": f.stem if not self.files else f.suffix, "fotogramas": len(times)}
        if not times:
            return out
        w.p.pause = True

        def land(fn, timeout=4.0):
            t = time.perf_counter()
            fn()
            ms, worst = self._pump(lambda: self.settled > t, timeout)
            if ms is not None:
                now = time.perf_counter()
                w.view.update()
                ms += self._pump(lambda: self.paint >= now, 1)[0] or 0.0
            return ms, worst
        seeks = [land(lambda: w.seek_now(rnd.choice(times)))[0] for _ in range(20)]
        out["salto_exacto_ms"] = _stats([x for x in seeks if x is not None])
        # arrastrar la línea de tiempo: un movimiento cada 16 ms
        worst, n0 = 0.0, time.perf_counter()
        shown, last = 0, self.paint
        for i in range(120):
            worst = max(worst, self._do(lambda k=i: w.seek_abs(times[int(k / 120 * (len(times) - 1))])))
            until = n0 + (i + 1) * 0.016
            worst = max(worst, self._pump(lambda: time.perf_counter() >= until, 1)[1])
            if self.paint != last:
                shown, last = shown + 1, self.paint
        out["arrastrar"] = {"paron_ms": round(worst, 1), "imagenes_en_2s": shown}
        self._rest(1.0)
        w.seek_now(times[len(times) // 3])
        self._rest(0.8)
        for name, n in (("fotograma_adelante_ms", 1), ("fotograma_atras_ms", -1)):
            v = []
            for _ in range(15):
                f0 = w.state.index.frame_at(w.current_time())
                t = time.perf_counter()
                w.step(n)
                ms, _w = self._pump(lambda: self.paint > t and w.state.index.frame_at(w.current_time()) != f0, 2)
                if ms is not None:
                    v.append(ms)
                self._rest(0.03)
            out[name] = _stats(v)
        out["reproducir"] = self._play()
        return out

    def _play(self) -> dict:
        w = self.w
        w.seek_now(0.0)
        self._rest(0.6)
        a = (w.p.frame_drop_count or 0, w.p.decoder_frame_drop_count or 0)
        w.p.pause = False
        c0, t0 = time.thread_time(), time.perf_counter()
        gap = self._rest(5.0)
        busy = 100 * (time.thread_time() - c0) / (time.perf_counter() - t0)
        out = {"paron_ms": round(gap, 1), "ventana_ocupada_pct": round(busy, 1),
               "descartados_al_mostrar": (w.p.frame_drop_count or 0) - a[0],
               "descartados_al_decodificar": (w.p.decoder_frame_drop_count or 0) - a[1],
               "decodificador": w.p.hwdec_current or "procesador"}
        w.p.pause = True
        return out
