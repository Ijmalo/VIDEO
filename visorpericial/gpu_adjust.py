"""Ajustes de imagen del visor en la tarjeta gráfica (sombreador GLSL de mpv) en lugar de filtros de
FFmpeg. Así un cambio se ve al instante: no hay que volver a decodificar el fotograma ni
reconstruir la cadena de filtros, y la decodificación por hardware sigue activa.

Niveles, curva y negativo se combinan en una tabla (LUT) de 1024 valores; la escala de grises y la
nitidez se calculan en el propio sombreador. Las fórmulas siguen a los filtros de FFmpeg que se usan
al exportar (colorlevels, curves, hue=s=0, unsharp), para que lo exportado se parezca a lo visto."""
from __future__ import annotations

import re

LUT_SIZE = 1024


def _spline(points: list[tuple[float, float]]):
    """Spline cúbico natural (como el filtro curves de FFmpeg). Devuelve f(x) recortada a 0..1."""
    pts = sorted(points)
    n = len(pts)
    if n == 1:
        return lambda x: pts[0][1]
    if n == 2:
        (x0, y0), (x1, y1) = pts
        return lambda x: min(1.0, max(0.0, y0 + (y1 - y0) * (min(max(x, x0), x1) - x0) / ((x1 - x0) or 1)))
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    h = [xs[i + 1] - xs[i] for i in range(n - 1)]
    a = [0.0] * n
    b = [0.0] * n
    c = [0.0] * n
    r = [0.0] * n
    b[0] = b[-1] = 1.0
    for i in range(1, n - 1):
        a[i], b[i], c[i] = h[i - 1], 2 * (h[i - 1] + h[i]), h[i]
        r[i] = 6 * ((ys[i + 1] - ys[i]) / h[i] - (ys[i] - ys[i - 1]) / h[i - 1])
    # Thomas
    for i in range(1, n):
        m = a[i] / b[i - 1] if b[i - 1] else 0.0
        b[i] -= m * c[i - 1]
        r[i] -= m * r[i - 1]
    M = [0.0] * n
    M[-1] = r[-1] / b[-1] if b[-1] else 0.0
    for i in range(n - 2, -1, -1):
        M[i] = (r[i] - c[i] * M[i + 1]) / b[i] if b[i] else 0.0

    def f(x: float) -> float:
        if x <= xs[0]:
            return min(1.0, max(0.0, ys[0]))
        if x >= xs[-1]:
            return min(1.0, max(0.0, ys[-1]))
        i = max(0, min(n - 2, next(k for k in range(n - 1) if x <= xs[k + 1])))
        t, hi = x - xs[i], h[i]
        v = (ys[i] + ((ys[i + 1] - ys[i]) / hi - hi * (2 * M[i] + M[i + 1]) / 6) * t
             + M[i] / 2 * t * t + (M[i + 1] - M[i]) / (6 * hi) * t ** 3)
        return min(1.0, max(0.0, v))
    return f


def curve_function(spec: str):
    """Convierte la curva del menú (sintaxis del filtro de FFmpeg) en una función 0..1 → 0..1."""
    if not spec:
        return None
    if spec.strip() == "negate":
        return lambda x: 1.0 - x
    m = re.search(r"all='([^']+)'", spec)
    if not m:
        return None
    pts = [tuple(float(v) for v in p.split("/")) for p in m.group(1).split()]
    return _spline(pts)


def lut(black: int = 0, white: int = 100, curve: str = "") -> list[float] | None:
    """Tabla de niveles y curva. None si no hace nada."""
    cf = curve_function(curve)
    if black <= 0 and white >= 100 and cf is None:
        return None
    b, w = black / 100.0, white / 100.0
    if w - b < 0.05:
        w = min(1.0, b + 0.05)
    out = []
    for i in range(LUT_SIZE):
        x = i / (LUT_SIZE - 1)
        y = min(1.0, max(0.0, (x - b) / (w - b)))
        if cf:
            y = cf(y)
        out.append(y)
    return out


def shader(black: int = 0, white: int = 100, curve: str = "", gray: bool = False, sharpen: int = 0) -> str | None:
    """Texto del sombreador de usuario de mpv, o None si no hay ajustes."""
    table = lut(black, white, curve)
    amount = sharpen / 10.0
    if table is None and not gray and amount <= 0:
        return None
    parts = ["//!HOOK MAIN", "//!BIND HOOKED"]
    if table is not None:
        parts.append("//!BIND VISORLUT")
    parts += ["//!DESC Visor Pericial: ajustes de imagen", "", "vec4 hook() {", "    vec4 c = HOOKED_texOff(0);"]
    if amount > 0:
        # Máscara de enfoque 5×5, como unsharp=5:5:cantidad
        parts += ["    vec3 blur = vec3(0.0);",
                  "    for (int y = -2; y <= 2; y++)",
                  "        for (int x = -2; x <= 2; x++)",
                  "            blur += HOOKED_texOff(vec2(float(x), float(y))).rgb;",
                  "    blur /= 25.0;",
                  f"    c.rgb = clamp(c.rgb + {amount:.4f} * (c.rgb - blur), 0.0, 1.0);"]
    if gray:
        parts.append("    c.rgb = vec3(dot(c.rgb, vec3(0.299, 0.587, 0.114)));")
    if table is not None:
        s = LUT_SIZE
        parts += [f"    vec3 p = (clamp(c.rgb, 0.0, 1.0) * {s - 1}.0 + 0.5) / {s}.0;",
                  "    c.r = texture(VISORLUT, vec2(p.r, 0.5)).r;",
                  "    c.g = texture(VISORLUT, vec2(p.g, 0.5)).r;",
                  "    c.b = texture(VISORLUT, vec2(p.b, 0.5)).r;"]
    parts += ["    return c;", "}", ""]
    if table is not None:
        vals = [min(65535, max(0, round(v * 65535))) for v in table]
        hexdata = "".join(f"{v & 0xFF:02x}{v >> 8:02x}" for v in vals)  # r16, little-endian
        parts += ["//!TEXTURE VISORLUT", f"//!SIZE {LUT_SIZE} 1", "//!FORMAT r16", "//!FILTER LINEAR",
                  "//!BORDER CLAMP", hexdata, ""]
    return "\n".join(parts)
