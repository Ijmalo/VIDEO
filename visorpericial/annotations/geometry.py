"""Transformación única entre el espacio canónico de las marcas y una salida (vista del editor o archivo
exportado): giro manual en múltiplos de 90° en sentido horario, recorte expresado sobre la imagen ya girada
(en píxeles enteros efectivos, después del redondeo) y escala. Sin Qt: se puede probar aislada."""
from __future__ import annotations

import math


def rot_dims(w: int, h: int, rot: int) -> tuple[int, int]:
    return (h, w) if int(rot) % 180 == 90 else (w, h)


def rotate_uv(u: float, v: float, rot: int) -> tuple[float, float]:
    """Canónico → imagen girada (normalizado). 90° horario: (u, v) → (1 − v, u)."""
    r = int(rot) % 360
    if r == 90:
        return 1.0 - v, u
    if r == 180:
        return 1.0 - u, 1.0 - v
    if r == 270:
        return v, 1.0 - u
    return u, v


def unrotate_uv(u: float, v: float, rot: int) -> tuple[float, float]:
    r = int(rot) % 360
    if r == 90:
        return v, 1.0 - u
    if r == 180:
        return 1.0 - u, 1.0 - v
    if r == 270:
        return 1.0 - v, u
    return u, v


def crop_box(frac, rw: int, rh: int) -> tuple[int, int, int, int]:
    """Recorte [izq, arriba, der, abajo] en fracciones de la imagen girada → píxeles enteros efectivos."""
    if not frac:
        return (0, 0, rw, rh)
    l, t, r, b = frac
    x0 = max(0, min(rw - 1, int(round(l * rw))))
    y0 = max(0, min(rh - 1, int(round(t * rh))))
    x1 = max(x0 + 1, min(rw, int(round(r * rw))))
    y1 = max(y0 + 1, min(rh, int(round(b * rh))))
    return (x0, y0, x1, y1)


class Mapping:
    """De canónico normalizado (u, v) a píxeles de una salida y vuelta."""

    def __init__(self, base_w: int, base_h: int, rot: int = 0, crop_px=None, scale: float = 1.0):
        self.base_w, self.base_h, self.rot, self.scale = int(base_w), int(base_h), int(rot) % 360, float(scale)
        self.rw, self.rh = rot_dims(self.base_w, self.base_h, self.rot)
        self.crop = tuple(crop_px) if crop_px else (0, 0, self.rw, self.rh)
        x0, y0, x1, y1 = self.crop
        self.out_w = (x1 - x0) * self.scale
        self.out_h = (y1 - y0) * self.scale
        # unidad de grosor y tamaño: lado corto de la base, en píxeles de esta salida
        self.unit = min(self.base_w, self.base_h) * self.scale

    def to_out(self, u: float, v: float) -> tuple[float, float]:
        ru, rv = rotate_uv(u, v, self.rot)
        return ((ru * self.rw - self.crop[0]) * self.scale, (rv * self.rh - self.crop[1]) * self.scale)

    def from_out(self, x: float, y: float) -> tuple[float, float]:
        ru = (x / self.scale + self.crop[0]) / self.rw
        rv = (y / self.scale + self.crop[1]) / self.rh
        return unrotate_uv(ru, rv, self.rot)

    def px(self, rel: float) -> float:
        return float(rel) * self.unit

    def base_px(self, u: float, v: float) -> tuple[float, float]:
        """Píxeles del ráster de referencia (la base canónica a resolución completa)."""
        return u * self.base_w, v * self.base_h

    def box_out(self, a, b) -> tuple[float, float, float, float]:
        """Dos esquinas canónicas → caja (x0, y0, x1, y1) ordenada en la salida."""
        ax, ay = self.to_out(*a)
        bx, by = self.to_out(*b)
        return (min(ax, bx), min(ay, by), max(ax, bx), max(ay, by))

    def visibility(self, bbox_uv) -> str:
        """'dentro', 'parcial' o 'fuera' del encuadre de esta salida."""
        x0, y0, x1, y1 = self.box_out(bbox_uv[:2], bbox_uv[2:])
        if x1 < 0 or y1 < 0 or x0 > self.out_w or y0 > self.out_h:
            return "fuera"
        if x0 < 0 or y0 < 0 or x1 > self.out_w or y1 > self.out_h:
            return "parcial"
        return "dentro"


# ------------------------------------------------------------------ curvas
def quad(p0, c, p1, t: float) -> tuple[float, float]:
    a = (1 - t) * (1 - t)
    b = 2 * (1 - t) * t
    d = t * t
    return (a * p0[0] + b * c[0] + d * p1[0], a * p0[1] + b * c[1] + d * p1[1])


def quad_tangent(p0, c, p1, t: float) -> tuple[float, float]:
    return (2 * (1 - t) * (c[0] - p0[0]) + 2 * t * (p1[0] - c[0]),
            2 * (1 - t) * (c[1] - p0[1]) + 2 * t * (p1[1] - c[1]))


def default_ctrl(p0, p1, bend: float = 0.25) -> tuple[float, float]:
    """Control inicial: punto medio desplazado en perpendicular (en píxeles de la salida)."""
    mx, my = (p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    return (mx + dy * bend, my - dx * bend)


def ctrl_through(p0, mid, p1) -> tuple[float, float]:
    """Control para que la curva pase por `mid` en t = ½ (tirador central editable)."""
    return (2 * mid[0] - (p0[0] + p1[0]) / 2, 2 * mid[1] - (p0[1] + p1[1]) / 2)


def sample_quad(p0, c, p1, n: int = 32) -> list[tuple[float, float]]:
    return [quad(p0, c, p1, i / n) for i in range(n + 1)]


# ------------------------------------------------------------------ detección
def dist_seg(p, a, b) -> float:
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    if L <= 1e-12:
        return math.hypot(p[0] - ax, p[1] - ay)
    t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def dist_polyline(p, pts) -> float:
    if not pts:
        return float("inf")
    if len(pts) == 1:
        return math.hypot(p[0] - pts[0][0], p[1] - pts[0][1])
    return min(dist_seg(p, pts[i], pts[i + 1]) for i in range(len(pts) - 1))


def point_in_poly(p, poly) -> bool:
    x, y = p
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi:
            inside = not inside
        j = i
    return inside


# ------------------------------------------------------------------ formas en una caja (salida)
def shape_poly(kind: str, box) -> list[tuple[float, float]]:
    x0, y0, x1, y1 = box
    cx, cy, w, h = (x0 + x1) / 2, (y0 + y1) / 2, x1 - x0, y1 - y0
    if kind == "triangle":
        return [(cx, y0), (x1, y1), (x0, y1)]
    if kind == "rhombus":
        return [(cx, y0), (x1, cy), (cx, y1), (x0, cy)]
    if kind in ("star", "impact"):
        n, inner = (5, 0.42) if kind == "star" else (10, 0.55)
        out = []
        for i in range(n * 2):
            r = 1.0 if i % 2 == 0 else inner
            if kind == "impact" and i % 4 == 2:
                r = 0.8
            a = -math.pi / 2 + i * math.pi / n
            out.append((cx + math.cos(a) * w / 2 * r, cy + math.sin(a) * h / 2 * r))
        return out
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def simplify(pts, tol: float) -> list:
    """Ramer–Douglas–Peucker conservando los extremos (dibujo libre al soltar)."""
    if len(pts) < 3:
        return list(pts)
    a, b = pts[0], pts[-1]
    dmax, idx = 0.0, 0
    for i in range(1, len(pts) - 1):
        d = dist_seg(pts[i], a, b)
        if d > dmax:
            dmax, idx = d, i
    if dmax <= tol:
        return [a, b]
    left = simplify(pts[:idx + 1], tol)
    return left[:-1] + simplify(pts[idx:], tol)


def smooth(pts, k: int = 2) -> list:
    """Media móvil corta que conserva los extremos."""
    if len(pts) < 2 * k + 1:
        return list(pts)
    out = [pts[0]]
    for i in range(1, len(pts) - 1):
        lo, hi = max(0, i - k), min(len(pts), i + k + 1)
        seg = pts[lo:hi]
        out.append((sum(p[0] for p in seg) / len(seg), sum(p[1] for p in seg) / len(seg)))
    out.append(pts[-1])
    return out


def snap45(a, b) -> tuple[float, float]:
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = math.hypot(dx, dy)
    ang = round(math.atan2(dy, dx) / (math.pi / 4)) * (math.pi / 4)
    return (a[0] + L * math.cos(ang), a[1] + L * math.sin(ang))
