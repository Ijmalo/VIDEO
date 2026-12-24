"""Buscar los momentos con movimiento en una grabación larga (0.16.0).

Compara cada imagen, reducida, con las de unas décimas antes y mide qué parte ha cambiado. Descuenta los cambios de luz de
toda la imagen y el ruido propio de cada zona. Solo sirve para saber DÓNDE mirar: un movimiento muy pequeño, lento o
lejano puede no detectarse, y así se dice en la ventana y en el registro."""
from __future__ import annotations

import statistics
import subprocess
from collections import deque
from dataclasses import dataclass, field

from .. import tools

W, H = 240, 136
FPS = 5.0
FAST_FPS = 1.0
LAGS = (2, 5)             # contra las imágenes de 0,4 y 1 s antes: las cosas rápidas y las lentas
LEVELS = {"alta": 0.06, "media": 0.25, "baja": 1.2}   # % de la imagen que tiene que cambiar


@dataclass
class Activity:
    ts: list[float]
    vs: list[float]                 # % de la zona que cambia en cada instante
    fps: float
    zone: tuple | None = None
    fast: bool = False
    notes: list[str] = field(default_factory=list)

    @property
    def shaky(self) -> bool:
        """La cámara se mueve (o la imagen entera cambia) la mayor parte del tiempo: buscar movimiento no aporta."""
        return bool(self.vs) and statistics.median(self.vs) > 4

    def spans(self, threshold: float, join: float = 2.0, shortest: float = 0.3) -> list[tuple[float, float]]:
        """Tramos con movimiento por encima del umbral. Une los separados por menos de `join` segundos."""
        step = 1 / self.fps
        out: list[list[float]] = []
        for t, v in zip(self.ts, self.vs):
            if v < threshold:
                continue
            if out and t - out[-1][1] <= join:
                out[-1][1] = t
            else:
                out.append([t, t])
        end = self.ts[-1] + step if self.ts else 0
        # el cambio se nota al comparar con la imagen anterior: el movimiento empezó un paso antes
        return [(max(0.0, a - step), min(end, b + step)) for a, b in out if b - a + step >= shortest or self.fast]


def analyze(src: str, duration: float | None = None, zone: tuple[int, int, int, int] | None = None, fast: bool = False,
            stream_index: int | None = None, progress=None, cancelled=None) -> Activity:
    """`zone`: (ancho, alto, x, y) en píxeles del vídeo. `fast`: solo los fotogramas clave (muchas veces más rápido)."""
    import numpy as np

    from .. import operations as ops
    fps = FAST_FPS if fast else FPS
    crop = "crop={}:{}:{}:{},".format(*zone) if zone else ""
    # start_time=0: aunque el primer fotograma no esté en el segundo 0, la imagen n es siempre la del segundo n/fps
    vf = f"{crop}fps={fps:g}:start_time=0,scale={W}:{H}:flags=area,format=gray"
    cmd = [tools.ffmpeg(), "-hide_banner", "-nostdin", "-v", "error"] + (["-skip_frame", "nokey"] if fast else []) + \
          ["-i", src, "-map", ops.vsel(src, stream_index), "-an", "-sn", "-dn", "-vf", vf, "-f", "rawvideo", "-"]
    proc = tools.popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=W * H * 4)
    lags = (1,) if fast else LAGS
    past: deque = deque(maxlen=max(lags))
    noise = None
    ts, vs = [], []
    n = 0
    try:
        while True:
            raw = proc.stdout.read(W * H)
            if len(raw) < W * H:
                break
            if cancelled and cancelled():
                raise RuntimeError("Operación cancelada")
            now = np.frombuffer(raw, np.uint8).reshape(H, W).astype(np.float32)
            n += 1
            ts.append((n - 1) / fps)
            if progress and duration and n % 10 == 0:
                progress(min(1.0, n / fps / duration))
            if fast and past and np.array_equal(now, past[-1]):
                vs.append(vs[-1])  # entre dos fotogramas clave se repite la imagen: vale lo último que se midió
                continue
            changed = np.zeros((H, W), bool)
            for lag in lags:
                if len(past) < lag:
                    continue
                d = now - past[-lag]
                d -= np.median(d)              # un cambio de luz de toda la imagen no es movimiento
                a = np.abs(d)
                if noise is None:              # ruido inicial: el de la mayor parte de la imagen
                    noise = np.full((H, W), max(1.5, 1.3 * float(np.median(a))), np.float32)
                hit = a > np.maximum(9.0, 4.5 * noise)
                changed |= hit
                if lag == lags[0]:
                    # el ruido de cada zona se aprende donde no hay cambios (y muy despacio donde los hay)
                    noise += (np.minimum(a, 40) - noise) * np.where(hit, 0.004, 0.05)
            past.append(now)
            vs.append(float(_clusters(changed).mean() * 100))
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.stdout.close()
        proc.wait()
    if not ts:
        raise RuntimeError("No se ha podido leer la imagen del vídeo.")
    act = Activity(ts, vs, fps, zone, fast)
    if act.shaky:
        act.notes.append("Casi toda la imagen cambia casi todo el tiempo: la cámara se mueve. Esta búsqueda está pensada para "
                         "cámaras fijas.")
    return act


def _clusters(m):
    """Quita los puntos sueltos: solo cuentan los que tienen al menos otros tres cambiados alrededor."""
    import numpy as np
    s = np.zeros((m.shape[0] + 2, m.shape[1] + 2), np.uint8)
    s[1:-1, 1:-1] = m
    near = sum(s[1 + dy:m.shape[0] + 1 + dy, 1 + dx:m.shape[1] + 1 + dx] for dy in (-1, 0, 1) for dx in (-1, 0, 1))
    return m & (near >= 4)
