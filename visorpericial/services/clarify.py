"""Aclarar una matrícula u otro detalle uniendo varios fotogramas, y enderezarla (0.17.0).

En cada fotograma el ruido y la compresión son distintos, pero la matrícula es la misma: si se colocan todos encima, el ruido
se compensa y lo que se repite queda. Pasos:

1. En el fotograma de referencia se marcan las cuatro esquinas.
2. Se busca esa zona en los fotogramas de antes y de después, y se calcula cómo ha cambiado (sitio, tamaño e inclinación).
3. Se colocan todos sobre el de referencia y se hace la media o la mediana, a mayor tamaño.

No inventa nada: cada punto del resultado sale de los píxeles del vídeo. Pero un fotograma mal colocado deja trazos dobles
o falsos, así que los que no coinciden se apartan, se dice cuáles se han usado y se guarda al lado el fotograma suelto.

Solo NumPy y Pillow, que ya van con el programa y se cargan al usar la función: no añade nada al arranque.

Coordenadas: continuas, con el borde de la imagen en 0 y el centro del primer píxel en 0,5 (como Pillow)."""
from __future__ import annotations

import math
import subprocess
import tempfile
from dataclasses import dataclass, field

from .. import tools

MAX_SIDE_FRAMES = 40        # como mucho, fotogramas a cada lado
MIN_BOX = 8                 # px: por debajo no hay nada que alinear
GOOD = 0.5                  # coincidencia mínima con el resultado para unir un fotograma
LOST = 3                    # fotogramas seguidos sin encontrar la zona: se deja de buscar en ese sentido
ALIGN_PX = 40_000           # puntos con los que se alinea (más no mejora y tarda)
OUT_PX = 900_000            # tamaño máximo del resultado
MARGIN = 0.12               # lo que se deja alrededor de la zona marcada
BUDGET = 200 * 1024 * 1024  # memoria para leer hacia atrás

# (clave, texto, ancho/alto). Medidas de las placas españolas en mm (Reglamento General de Vehículos, anexo XVIII)
SHAPES = [("", "La que se ve en la imagen", None), ("larga", "Matrícula larga (520 × 110 mm)", 520 / 110),
          ("alta", "Matrícula alta (340 × 220 mm)", 340 / 220), ("moto", "Motocicleta (220 × 160 mm)", 220 / 160)]
SCALES = (2, 3, 4, 6)
METHODS = [("media", "Media"), ("mediana", "Mediana (descarta reflejos y objetos que pasan)")]


@dataclass
class Shot:
    """Un fotograma y dónde está en él la zona."""
    ordinal: int
    t: float
    score: float = 0.0              # coincidencia con el resultado, 0 a 1
    warp: object = None             # 3×3: del fotograma de referencia a este
    patch: object = None            # recorte del fotograma, RGB de 8 bits
    origin: tuple[int, int] = (0, 0)
    gain: float = 1.0
    bias: float = 0.0
    why: str = ""                   # por qué no se une; vacío = se une


@dataclass
class Stack:
    ref: int                        # posición de la referencia en `shots`
    quad: list                      # las cuatro esquinas en el fotograma de referencia
    shots: list[Shot]
    par: float = 1.0                # proporción del píxel (ancho/alto) con la que hay que verlo
    notes: list[str] = field(default_factory=list)

    @property
    def good(self) -> list[int]:
        return [i for i, s in enumerate(self.shots) if not s.why]


@dataclass
class Source:
    """De dónde salen los fotogramas. Los tiempos y el orden son los del índice del visor."""
    path: str
    times: list[float]
    stream_index: int | None = None
    linear: bool = False            # sin contenedor: hay que leer desde el principio y contar
    filters: tuple[str, ...] = ()   # desentrelazar y girar, como se ve en el visor
    index: object = None            # FrameIndex: huecos y tiempos repetidos


# ====================================================================== lectura
def _ppm(stream):
    """Imágenes PPM seguidas: cada una dice su tamaño."""
    import numpy as np
    while True:
        head = stream.readline()
        if not head:
            return
        if head.strip() != b"P6":
            raise RuntimeError("FFmpeg ha dado una imagen que no se entiende.")
        w, h = map(int, stream.readline().split())
        stream.readline()
        raw = stream.read(w * h * 3)
        if len(raw) < w * h * 3:
            return
        yield np.frombuffer(raw, np.uint8).reshape(h, w, 3)


def read_frames(src: Source, first: int, count: int, cancelled=None):
    """`count` fotogramas seguidos desde el número `first`. Pueden salir menos si el vídeo está dañado."""
    from .. import operations as ops
    vf = ops.hdr_filters(src.path, src.stream_index) + list(src.filters)
    if src.linear:
        seek, sel = [], [f"select=gte(n\\,{first})"]
    else:
        # misma forma de situarse que al exportar un fotograma (operations.export_frame)
        ss = max(0.0, src.times[first] - src.index.seek_gap(first) * 0.25)
        seek, sel = ops.decode_seek(src.path, ss, src.stream_index)
        skip = src.index.tie_skip(first)
        sel = list(sel) + ([f"select=gte(n\\,{skip})"] if skip else [])
    cmd = ([tools.ffmpeg(), "-hide_banner", "-nostdin", "-v", "error"] + seek
           + ["-i", src.path, "-map", ops.vsel(src.path, src.stream_index), "-frames:v", str(count), "-fps_mode", "passthrough"]
           + (["-vf", ",".join(sel + vf)] if sel + vf else [])
           + ["-pix_fmt", "rgb24", "-c:v", "ppm", "-f", "image2pipe", "-"])
    with tempfile.TemporaryFile() as err:
        proc = tools.popen(cmd, stdout=subprocess.PIPE, stderr=err, bufsize=1 << 20)
        n = 0
        try:
            for img in _ppm(proc.stdout):
                if cancelled and cancelled():
                    raise RuntimeError("Operación cancelada")
                n += 1
                yield img
        finally:
            if proc.poll() is None and n < count:
                proc.kill()
            proc.stdout.close()
            proc.wait()


# ====================================================================== geometría
def _mat(rows):
    import numpy as np
    return np.array(rows, float)


def homography(src, dst):
    """3×3 que lleva los cuatro puntos `src` a los cuatro `dst`."""
    import numpy as np
    rows, rhs = [], []
    for (x, y), (u, v) in zip(src, dst):
        rows += [[x, y, 1, 0, 0, 0, -u * x, -u * y], [0, 0, 0, x, y, 1, -v * x, -v * y]]
        rhs += [u, v]
    try:
        h = np.linalg.solve(np.array(rows, float), np.array(rhs, float))
    except np.linalg.LinAlgError as e:
        raise ValueError("Las cuatro esquinas no forman una zona válida.") from e
    return np.append(h, 1.0).reshape(3, 3)


def apply(m, pts):
    import numpy as np
    p = np.c_[np.asarray(pts, float), np.ones(len(pts))] @ np.asarray(m).T
    return p[:, :2] / p[:, 2:]


def check_quad(quad) -> str:
    """Por qué no valen las esquinas, o vacío. Van en orden: arriba izquierda, arriba derecha, abajo derecha, abajo izquierda."""
    q = [tuple(map(float, p)) for p in quad]
    if len(q) != 4:
        return "Marque la zona en la imagen."
    cross = []
    for i in range(4):
        (ax, ay), (bx, by), (cx, cy) = q[i], q[(i + 1) % 4], q[(i + 2) % 4]
        cross.append((bx - ax) * (cy - by) - (by - ay) * (cx - bx))
    if not all(c > 0 for c in cross):
        return "Las esquinas están cruzadas: cada una tiene que estar en su sitio."
    xs, ys = [p[0] for p in q], [p[1] for p in q]
    if max(xs) - min(xs) < MIN_BOX or max(ys) - min(ys) < MIN_BOX / 2 or sum(cross) / 4 < 24:
        return "La zona es demasiado pequeña."
    return ""


def _sample(img, m, w: int, h: int, nearest: bool = False):
    """Imagen de w×h en la que cada punto p sale de m·p en `img` (float, un canal). Interpolación bicúbica."""
    import numpy as np
    from PIL import Image
    m = np.asarray(m, float) / m[2, 2]
    im = img if isinstance(img, Image.Image) else Image.fromarray(np.ascontiguousarray(img, np.float32))
    out = im.transform((w, h), Image.PERSPECTIVE, tuple(m.ravel()[:8]), Image.NEAREST if nearest else Image.BICUBIC)
    return np.asarray(out, np.float32)


def _luma(rgb):
    import numpy as np
    return rgb @ np.array([0.299, 0.587, 0.114], np.float32)


def _blur(a, sigma: float):
    import numpy as np
    r = max(1, int(math.ceil(sigma * 2.5)))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2).astype(np.float32)
    k /= k.sum()
    for axis in (0, 1):
        pad = [(0, 0)] * a.ndim
        pad[axis] = (r, r)
        p = np.pad(a, pad, mode="edge")
        n = a.shape[axis]
        a = sum(c * p.take(range(i, i + n), axis) for i, c in enumerate(k))
    return a


# ====================================================================== alineado
class _Template:
    """La zona tal como se busca: suavizada y con lo necesario para afinar su sitio (Lucas-Kanade inverso)."""

    def __init__(self, img):
        import numpy as np
        self.h, self.w = img.shape
        self.img = _blur(img, 1.0)
        self.zero = self.img - self.img.mean()
        self.std = float(self.zero.std())
        if self.std < 1.0:
            raise RuntimeError("En la zona marcada no hay ningún detalle con el que alinear los fotogramas.")
        gy, gx = np.gradient(self.zero / self.std)
        v, u = np.mgrid[0:self.h, 0:self.w].astype(np.float32)
        u, v = u + 0.5 - self.w / 2, v + 0.5 - self.h / 2   # respecto al centro
        self.k = 2.0 / max(self.w, self.h)                  # para que todos los parámetros pesen parecido
        u, v = u * self.k, v * self.k
        self.jac = {6: np.stack([gx * u, gx * v, gx, gy * u, gy * v, gy], -1).reshape(-1, 6),
                    2: np.stack([gx, gy], -1).reshape(-1, 2)}
        self.inv = {n: np.linalg.pinv(j.T @ j, hermitian=True) for n, j in self.jac.items()}

    def score(self, img) -> float:
        z = img - img.mean()
        return float((z * self.zero).sum() / max(1e-6, float(z.std()) * self.std * z.size))

    def step(self, img, n: int):
        """Cambio (3×3, en puntos de la plantilla) que acerca `img` a la plantilla."""
        import numpy as np
        z = (img - img.mean()) / max(1e-6, float(img.std())) - self.zero / self.std
        p = self.inv[n] @ (self.jac[n].T @ z.ravel())
        if n == 2:
            p = np.array([0, 0, p[0], 0, 0, p[1]])
        d = _mat([[1 + p[0] * self.k, p[1] * self.k, p[2]], [p[3] * self.k, 1 + p[4] * self.k, p[5]], [0, 0, 1]])
        c = _mat([[1, 0, self.w / 2], [0, 1, self.h / 2], [0, 0, 1]])
        return c @ d @ np.linalg.inv(c)


def _shift(m, dx: float, dy: float):
    return m @ _mat([[1, 0, dx], [0, 1, dy], [0, 0, 1]])


def _search(tpl: _Template, wide) -> tuple[float, float, float]:
    """Mejor sitio de la plantilla dentro de `wide`: correlación normalizada. Devuelve (x, y, coincidencia)."""
    import numpy as np
    H, W = wide.shape
    ny, nx = H - tpl.h + 1, W - tpl.w + 1
    size = (H, W)
    num = np.fft.irfft2(np.fft.rfft2(wide) * np.conj(np.fft.rfft2(tpl.zero, size)), size)[:ny, :nx]

    def box(a):
        c = np.pad(np.cumsum(np.cumsum(a.astype(np.float64), 0), 1), ((1, 0), (1, 0)))
        return c[tpl.h:, tpl.w:] - c[:-tpl.h, tpl.w:] - c[tpl.h:, :-tpl.w] + c[:-tpl.h, :-tpl.w]
    n = tpl.h * tpl.w
    var = np.maximum(box(wide * wide) - box(wide) ** 2 / n, n * 1.0)
    z = num / (np.sqrt(var * n) * tpl.std)
    yy, xx = np.mgrid[0:ny, 0:nx]
    far = np.hypot((xx - (nx - 1) / 2) / max(1, nx / 2), (yy - (ny - 1) / 2) / max(1, ny / 2))
    y, x = np.unravel_index(np.argmax(z - 0.08 * far), z.shape)   # a igualdad, lo más cercano a donde se espera
    return float(x), float(y), float(z[y, x])


def _refine(tpl: _Template, luma, m):
    """Afina `m` (de la plantilla al fotograma). Primero el sitio y luego también tamaño e inclinación, si mejora."""
    import numpy as np

    def look(mm):
        return _blur(_sample(luma, mm, tpl.w, tpl.h), 1.0)
    img = look(m)
    best, best_score = m, tpl.score(img)
    for n in (2, 6):
        cur, img = best, look(best)
        for _ in range(25):
            d = tpl.step(img, n)
            if not np.isfinite(d).all() or abs(np.linalg.det(d)) < 0.5:
                break
            cur = cur @ np.linalg.inv(d)
            img = look(cur)
            s = tpl.score(img)
            if s > best_score:
                best, best_score = cur, s
            corners = [(0, 0), (tpl.w, 0), (tpl.w, tpl.h), (0, tpl.h)]
            if float(np.abs(apply(d, corners) - corners).max()) < 0.01:
                break
    return best, best_score


def _inside(m, w: int, h: int, shape) -> bool:
    p = apply(m, [(0, 0), (w, 0), (w, h), (0, h)])
    return bool((p[:, 0] >= -1).all() and (p[:, 1] >= -1).all() and (p[:, 0] <= shape[1] + 1).all()
                and (p[:, 1] <= shape[0] + 1).all())


def _sane(rel) -> bool:
    """¿El cambio respecto a la referencia es posible para un objeto rígido entre fotogramas cercanos?"""
    import numpy as np
    s = np.linalg.svd(rel[:2, :2], compute_uv=False)
    return bool(np.linalg.det(rel[:2, :2]) > 0 and 0.25 < s[-1] and s[0] < 4 and s[0] / s[-1] < 1.6)


def gather(src: Source, ref: int, quad, before: int, after: int, par: float = 1.0, progress=None, cancelled=None) -> Stack:
    """Busca la zona `quad` del fotograma `ref` en los de alrededor y dice cuáles se pueden unir."""
    import numpy as np
    bad = check_quad(quad)
    if bad:
        raise ValueError(bad)
    n = len(src.times)
    before, after = min(before, ref, MAX_SIDE_FRAMES), min(after, n - 1 - ref, MAX_SIDE_FRAMES)
    total = before + after + 1
    done = [0]

    def tick(part: float = 0.85):
        done[0] += 1
        if progress:
            progress(min(1.0, part * done[0] / total))

    q = np.asarray(quad, float)
    lo, hi = q.min(0), q.max(0)
    pad = np.maximum(2.0, (hi - lo) * MARGIN)
    lo, hi = lo - pad, hi + pad
    size = hi - lo
    d = max(1.0, math.sqrt(float(size[0] * size[1]) / ALIGN_PX))
    w, h = max(8, round(size[0] / d)), max(8, round(size[1] / d))
    base = _mat([[size[0] / w, 0, lo[0]], [0, size[1] / h, lo[1]], [0, 0, 1]])   # de la plantilla a la referencia
    inv = np.linalg.inv(base)
    notes: list[str] = []
    stack = Stack(0, [tuple(map(float, p)) for p in quad], [], par, notes)

    def keep(shot: Shot, img, m):
        """Guarda solo el trozo del fotograma que hace falta (con sitio para afinar después)."""
        shot.warp = m @ inv
        p = apply(m, [(0, 0), (w, 0), (w, h), (0, h)])
        x0, y0 = np.maximum(0, np.floor(p.min(0) - 12)).astype(int)
        x1, y1 = np.ceil(p.max(0) + 12).astype(int)
        shot.patch = img[y0:y1, x0:x1].copy()
        shot.origin = (int(x0), int(y0))

    frames = read_frames(src, ref, after + 1, cancelled)
    img = next(frames, None)
    if img is None:
        raise RuntimeError("No se ha podido leer el fotograma de referencia.")
    if hi[0] - pad[0] > img.shape[1] + 1 or hi[1] - pad[1] > img.shape[0] + 1 or (lo + pad < -1).any():
        raise ValueError("La zona marcada se sale de la imagen.")
    tpl = _Template(_sample(_luma(img.astype(np.float32)), base, w, h))
    first = Shot(ref, src.times[ref], 1.0)
    keep(first, img, base)
    tick()

    def follow(images, state) -> bool:
        """Sigue la zona de un fotograma al siguiente. False: perdida o fuera de la imagen."""
        for ordinal, im in images:
            shot = Shot(ordinal, src.times[ordinal])
            state["out"].append(shot)
            tick()
            luma = _luma(im.astype(np.float32))
            guess = state["m"].copy()
            if state["old"] is not None:
                guess[:, 2] += state["m"][:, 2] - state["old"][:, 2]   # sigue como iba
            box = max(w, h)
            found = None
            # la primera vez no se sabe hacia dónde va; después se busca cerca, y lejos si no aparece
            for reach in ([1.2 * box + 48] if state["old"] is None else [0.35 * box + 12, 1.2 * box + 48]):
                r = int(min(reach, 260))
                wide = _blur(_sample(luma, _shift(guess, -r, -r), w + 2 * r, h + 2 * r), 1.0)
                x, y, _s = _search(state["tpl"], wide)
                m, score = _refine(tpl, luma, _shift(guess, x - r, y - r))
                if (found is None or score > found[1]) and _sane(m @ inv):
                    found = (m, score)
                if found and found[1] >= GOOD:
                    break
            if found and not _inside(found[0], w, h, im.shape):
                shot.why = "la zona se sale de la imagen"
                return False
            if not found or found[1] < GOOD * 0.6:
                shot.why = "no se encuentra la zona"
                state["lost"] += 1
                state["old"] = None
                if state["lost"] >= LOST:
                    return False
                continue
            state["lost"] = 0
            m, shot.score = found
            keep(shot, im, m)
            prev = state["last"]
            if prev is not None and prev.patch is not None and prev.origin == shot.origin and np.array_equal(prev.patch, shot.patch):
                shot.why = "imagen repetida"
            state["old"], state["m"], state["last"] = state["m"], m, shot
        return True

    fwd = {"m": base, "old": None, "lost": 0, "out": [], "last": first, "tpl": tpl}
    follow(((ref + 1 + k, im) for k, im in enumerate(frames)), fwd)
    frames.close()
    back = {"m": base, "old": None, "lost": 0, "out": [], "last": first, "tpl": tpl}
    chunk = max(1, min(16, BUDGET // max(1, img.nbytes)))
    if src.linear:
        chunk = max(1, min(before or 1, 3 * BUDGET // max(1, img.nbytes)))  # cada lectura empieza desde el principio
    end = ref
    while end > ref - before:
        a = max(ref - before, end - chunk)
        got = list(read_frames(src, a, end - a, cancelled))
        if len(got) != end - a:  # sin todos no se sabe con certeza cuál es cada uno
            notes.append(f"No se han podido leer los fotogramas anteriores al {end}.")
            break
        if not follow(((a + k, got[k]) for k in range(len(got) - 1, -1, -1)), back):
            break
        end = a
    stack.shots = back["out"][::-1] + [first] + fwd["out"]
    stack.ref = len(back["out"])
    _settle(stack, base, w, h, cancelled)
    if progress:
        progress(1.0)
    return stack


def _settle(stack: Stack, base, w: int, h: int, cancelled=None):
    """Segunda vuelta: el resultado de unirlos es mejor modelo que un solo fotograma con ruido. Se vuelve a colocar cada uno
    sobre él, se iguala su luz y se aparta el que no coincide."""
    import numpy as np
    shots = [s for s in stack.shots if s.patch is not None and not s.why]
    ref = stack.shots[stack.ref]
    lumas = {id(s): _luma(s.patch.astype(np.float32)) for s in shots}

    def local(s, m):
        return _mat([[1, 0, -s.origin[0]], [0, 1, -s.origin[1]], [0, 0, 1]]) @ m

    for _turn in range(2):
        if len(shots) < 3:
            break
        if cancelled and cancelled():
            raise RuntimeError("Operación cancelada")
        views = []
        for s in shots:
            v = _sample(lumas[id(s)], local(s, s.warp @ base), w, h)
            views.append((v - v.mean()) / max(1.0, float(v.std())))
        pool = np.stack([v for v, s in zip(views, shots) if s.score >= GOOD or s is ref])
        model = np.median(pool, 0) if len(pool) > 4 else pool.mean(0)
        tpl = _Template(model * 40 + 128)
        fix = None
        for s in shots:
            m, s.score = _refine(tpl, lumas[id(s)], local(s, s.warp @ base))
            back = _mat([[1, 0, s.origin[0]], [0, 1, s.origin[1]], [0, 0, 1]]) @ m
            s.warp = back @ np.linalg.inv(base)
            if s is ref:
                fix = np.linalg.inv(s.warp)  # la referencia no se mueve: las esquinas marcadas son suyas
        for s in shots:
            s.warp = s.warp @ fix
    scores = [s.score for s in shots]
    mid = float(np.median(scores)) if scores else 1.0
    spread = float(np.median([abs(x - mid) for x in scores])) if scores else 0.0
    # otra matrícula parecida coincide mucho (0,91–0,96, por el marco): se compara con lo que coinciden las demás (0,99)
    limit = max(GOOD, mid - max(0.02, 6 * spread))
    target = _sample(lumas[id(ref)], local(ref, base), w, h)
    for s in shots:
        if s is not ref and s.score < limit:
            s.why = "no coincide lo suficiente"
            continue
        v = _sample(lumas[id(s)], local(s, s.warp @ base), w, h)
        s.gain = min(2.0, max(0.5, float(target.std()) / max(1.0, float(v.std()))))
        s.bias = float(target.mean() - s.gain * v.mean())
    ref.why, ref.gain, ref.bias = "", 1.0, 0.0


# ====================================================================== resultado
def layout(stack: Stack, scale: float = 4, straighten: bool = True, ratio: float | None = None):
    """Tamaño del resultado y 3×3 que lleva cada punto suyo al fotograma de referencia."""
    import numpy as np
    q = np.asarray(stack.quad, float)
    view = q * [stack.par, 1.0] if stack.par >= 1 else q * [1.0, 1 / stack.par]   # como se ve, con el píxel ya cuadrado
    if straighten:
        side = [float(np.hypot(*(view[(i + 1) % 4] - view[i]))) for i in range(4)]
        w, h = max(side[0], side[2]), max(side[1], side[3])
        if ratio:
            w, h = max(w, h * ratio), max(h, w / ratio)
        corners = [(0, 0), (w, 0), (w, h), (0, h)]
        m = homography(corners, q)
    else:
        lo, hi = view.min(0), view.max(0)
        w, h = hi - lo
        k = [stack.par, 1.0] if stack.par >= 1 else [1.0, 1 / stack.par]
        m = _mat([[1 / k[0], 0, lo[0] / k[0]], [0, 1 / k[1], lo[1] / k[1]], [0, 0, 1]])
    px, py = max(2.0, w * MARGIN / 2), max(2.0, h * MARGIN)
    full = (w + 2 * px, h + 2 * py)
    scale = min(scale, max(1.0, math.sqrt(OUT_PX / (full[0] * full[1]))))
    if not straighten and scale == int(scale):  # en los bordes de los píxeles del vídeo: sin medios píxeles que emborronen
        x0, y0 = math.floor(lo[0] - px), math.floor(lo[1] - py)
        full = (math.ceil(hi[0] + px) - x0, math.ceil(hi[1] + py) - y0)
        px, py = lo[0] - x0, lo[1] - y0
    W, H = max(8, round(full[0] * scale)), max(8, round(full[1] * scale))
    return (W, H), m @ _mat([[full[0] / W, 0, -px], [0, full[1] / H, -py], [0, 0, 1]]), scale


def _placed(s: Shot, m, W: int, H: int):
    """El fotograma colocado sobre el resultado: RGB en coma flotante, con la luz igualada."""
    import numpy as np
    mm = _mat([[1, 0, -s.origin[0]], [0, 1, -s.origin[1]], [0, 0, 1]]) @ s.warp @ m
    # se repite el borde: al interpolar en el límite del recorte no entra negro
    p = np.pad(s.patch, ((3, 3), (3, 3), (0, 0)), mode="edge").astype(np.float32)
    mm = _mat([[1, 0, 3], [0, 1, 3], [0, 0, 1]]) @ mm
    return np.stack([_sample(p[..., c], mm, W, H) for c in range(3)], -1) * s.gain + s.bias


def combine(stack: Stack, use: list[int] | None = None, method: str = "media", scale: float = 4, straighten: bool = True,
            ratio: float | None = None, sharpen: int = 0, stretch: bool = False, progress=None, cancelled=None) -> dict:
    """Une los fotogramas `use` (posiciones en `shots`; todos los válidos si no se dice). Da el resultado y el fotograma de
    referencia solo, con el mismo encuadre y tamaño, para compararlos."""
    import numpy as np
    use = stack.good if use is None else [i for i in use if stack.shots[i].warp is not None]
    if not use:
        raise ValueError("Marque al menos un fotograma.")
    (W, H), m, scale = layout(stack, scale, straighten, ratio)
    single = _placed(stack.shots[stack.ref], m, W, H)

    def step(k: int):
        if cancelled and cancelled():
            raise RuntimeError("Operación cancelada")
        if progress:
            progress((k + 1) / len(use))
    if method == "mediana" and len(use) > 2:
        pile = np.empty((len(use), H, W, 3), np.uint8)   # de 8 bits: la mediana de muchos grandes no llena la memoria
        for k, i in enumerate(use):
            pile[k] = np.clip(_placed(stack.shots[i], m, W, H) + 0.5, 0, 255)
            step(k)
        out = np.empty((H, W, 3), np.float32)
        for y in range(0, H, 64):
            out[y:y + 64] = np.median(pile[:, y:y + 64], 0)
    else:
        method = "media"
        out = np.zeros((H, W, 3), np.float32)
        for k, i in enumerate(use):
            out += _placed(stack.shots[i], m, W, H)
            step(k)
        out /= len(use)
    if sharpen:
        out = out + (sharpen / 50.0) * (out - _blur(out, max(0.8, 0.45 * scale)))
    span = None
    if stretch:
        lum = _luma(out)
        a, b = np.percentile(lum, (0.5, 99.5))
        if b - a > 4:
            out = (out - a) * (255.0 / (b - a))
            span = (round(float(a), 1), round(float(b), 1))
    to8 = (lambda x: np.clip(x + 0.5, 0, 255).astype(np.uint8))
    shots = [stack.shots[i] for i in use]
    return {"image": to8(out), "single": to8(single), "size": (W, H), "details": {
        "metodo": method, "fotograma_de_referencia": stack.shots[stack.ref].ordinal,
        "fotogramas_unidos": [s.ordinal for s in shots], "tiempos_s": [round(s.t, 6) for s in shots],
        "coincidencia": [round(s.score, 3) for s in shots],
        "fotogramas_no_usados": {str(s.ordinal): s.why or "quitado a mano" for i, s in enumerate(stack.shots) if i not in set(use)},
        "colocacion_de_cada_fotograma": [[round(float(x), 6) for x in s.warp.ravel()[:6]] for s in shots],
        "luz_igualada": [[round(s.gain, 4), round(s.bias, 2)] for s in shots],
        "esquinas_px": [[round(x, 2), round(y, 2)] for x, y in stack.quad],
        "enderezada": straighten, "proporcion": round(ratio, 4) if ratio and straighten else None,
        "ampliacion": round(scale, 3), "tamano": [W, H], "interpolacion": "bicúbica",
        "nitidez_pct": sharpen, "contraste_estirado_entre": span, "notas": stack.notes}}


def export(result: dict, src: Source, sig: str | None, sha: str | None, dest, single_dest=None, progress=None, cancelled=None):
    """Guarda el resultado y, al lado, el fotograma suelto con el mismo encuadre. Comprueba antes que el original sigue siendo
    el que se abrió. Cada imagen se escribe aparte y solo ocupa su sitio cuando está entera (operations._finalize)."""
    from pathlib import Path

    from PIL import Image

    from .. import operations as ops
    from ..hashing import sha256_stable
    ops.check_source(src.path, sig)
    sha = sha or sha256_stable(src.path, progress, cancelled)
    plan = [(result["single"], Path(single_dest))] if single_dest else []
    plan.append((result["image"], Path(dest)))   # el último: si algo falla antes, lo que hubiera en su sitio no se toca
    made: list[str] = []
    temps = []
    try:
        for rgb, path in plan:
            before, tmp = ops.file_ident(path), ops._reserve_beside(path)
            temps.append((tmp, path, before))
            Image.fromarray(rgb).save(tmp, "TIFF" if path.suffix.lower() in (".tif", ".tiff") else "PNG")
        ops.check_source(src.path, sig)
        for tmp, path, before in temps:
            ops._finalize(tmp, path, before, clean=False, cancelled=cancelled)
            made.append(str(path))
    except BaseException:
        for tmp, _path, _before in temps:
            tmp.unlink(missing_ok=True)
        for f in made:
            Path(f).unlink(missing_ok=True)
        raise
    made.reverse()   # primero el resultado
    d = result["details"]
    res = ops.Result(made, ["Visor Pericial", "aclarar", d["metodo"], f"{len(d['fotogramas_unidos'])} fotogramas"])
    res.src_sha = sha
    return res
