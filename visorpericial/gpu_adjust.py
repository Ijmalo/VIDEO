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


def _bw(black: int, white: int) -> tuple[float, float]:
    """Punto negro y blanco con al menos un 5 % de separación (nunca se cruzan ni dividen por cero)."""
    b = min(0.95, max(0.0, black / 100.0))
    w = min(1.0, max(0.05, white / 100.0))
    if w - b < 0.05:
        w = min(1.0, b + 0.05)
        b = w - 0.05
    return b, w


def lut(black: int = 0, white: int = 100, curve: str = "") -> list[float] | None:
    """Tabla de niveles y curva. None si no hace nada."""
    cf = curve_function(curve)
    if black <= 0 and white >= 100 and cf is None:
        return None
    b, w = _bw(black, white)
    out = []
    for i in range(LUT_SIZE):
        x = i / (LUT_SIZE - 1)
        y = min(1.0, max(0.0, (x - b) / (w - b)))
        if cf:
            y = cf(y)
        out.append(y)
    return out


HIST_W, HIST_H = 128, 72  # muestra reducida para el histograma (9216 puntos)
HISTEQ_STRENGTH = 0.25    # como histeq=strength=0.25 de FFmpeg

_HIST_PASSES = f"""//!HOOK MAIN
//!BIND HOOKED
//!SAVE VISORSMALL
//!WIDTH {HIST_W}
//!HEIGHT {HIST_H}
//!COMPONENTS 1
//!DESC Visor Pericial: histograma (1/2)

vec4 hook() {{
    vec2 cell = 1.0 / vec2({HIST_W}.0, {HIST_H}.0);
    float s = 0.0;
    for (int y = 0; y < 4; y++)
        for (int x = 0; x < 4; x++) {{
            vec2 p = HOOKED_pos + cell * (vec2(float(x), float(y)) - 1.5) / 4.0;
            s += dot(HOOKED_tex(p).rgb, vec3(0.299, 0.587, 0.114));
        }}
    return vec4(clamp(s / 16.0, 0.0, 1.0));
}}

//!HOOK MAIN
//!BIND VISORSMALL
//!SAVE VISORCDF
//!WIDTH 256
//!HEIGHT 1
//!COMPONENTS 1
//!DESC Visor Pericial: histograma (2/2)

vec4 hook() {{
    float level = (floor(VISORSMALL_pos.x * 256.0) + 1.0) / 256.0;
    float n = 0.0;
    for (int y = 0; y < {HIST_H}; y++)
        for (int x = 0; x < {HIST_W}; x++)
            n += step(VISORSMALL_tex(vec2((float(x) + 0.5) / {HIST_W}.0, (float(y) + 0.5) / {HIST_H}.0)).r, level);
    return vec4(n / {HIST_W * HIST_H}.0);
}}

"""


def shader(black: int = 0, white: int = 100, curve: str = "", gray: bool = False, sharpen: int = 0,
           histeq: bool = False) -> str | None:
    """Texto del sombreador de usuario de mpv, o None si no hay ajustes. Todo se calcula en la
    tarjeta gráfica, también «ecualizar histograma» (histograma de cada fotograma en dos pasadas)."""
    table = lut(black, white, curve)
    amount = sharpen / 10.0
    if table is None and not gray and amount <= 0 and not histeq:
        return None
    parts = [_HIST_PASSES] if histeq else []
    parts += ["//!HOOK MAIN", "//!BIND HOOKED"]
    if histeq:
        parts.append("//!BIND VISORCDF")
    if table is not None:
        parts.append("//!BIND VISORLUT")
    parts += ["//!DESC Visor Pericial: ajustes de imagen", "", "vec4 hook() {", "    vec4 c = HOOKED_texOff(0);"]
    if histeq:
        parts += ["    float l = dot(c.rgb, vec3(0.299, 0.587, 0.114));",
                  "    float e = VISORCDF_tex(vec2((clamp(l, 0.0, 1.0) * 255.0 + 0.5) / 256.0, 0.5)).r;",
                  f"    float t = mix(l, e, {HISTEQ_STRENGTH});",
                  "    c.rgb = l > 0.0001 ? clamp(c.rgb * (t / l), 0.0, 1.0) : vec3(t);"]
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


# --------------------------------------------------------------------------- 0.8.3: ajustes en vivo
# Un único sombreador para todos los ajustes. Los valores de los controles van en una textura
# diminuta (VISORPARAMS) y no en el código: al mover un control el código GLSL es idéntico, mpv
# reutiliza el programa ya compilado y solo sube 32 bytes nuevos, así que la respuesta es inmediata.
# Brillo, contraste, gamma y saturación también van aquí (antes eran del propio mpv, que en fotos
# PNG, HEIC o RAW, que son imágenes RGB, no aplicaba la saturación). Las fórmulas son las del
# filtro eq de FFmpeg que se usa al exportar.
import struct  # noqa: E402

PARAMS = ("vp_bri", "vp_con", "vp_gam", "vp_sat", "vp_blk", "vp_wht", "vp_gray", "vp_sharp")


def live_params(brightness: int = 0, contrast: int = 0, gamma: int = 0, saturation: int = 0,
                black: int = 0, white: int = 100, gray: bool = False, sharpen: int = 0) -> dict[str, float]:
    """Valores de los parámetros a partir de los controles (misma escala que operations.eq_filter)."""
    import math
    b, w = _bw(black, white)
    return {"vp_bri": brightness / 100.0, "vp_con": max(0.0, 1.0 + contrast / 100.0),
            "vp_gam": math.exp(math.log(8.0) * gamma / 100.0), "vp_sat": max(0.0, 1.0 + saturation / 100.0),
            "vp_blk": b, "vp_wht": w, "vp_gray": 1.0 if gray else 0.0, "vp_sharp": sharpen / 10.0}


def is_neutral(params: dict[str, float], curve: str = "", histeq: bool = False) -> bool:
    return params == live_params() and not curve_function(curve) and not histeq


def live_shader(curve: str = "", histeq: bool = False, params: dict[str, float] | None = None) -> str:
    """Sombreador completo con los valores de los controles en la textura VISORPARAMS."""
    params = params or live_params()
    cf = curve_function(curve)
    out = [_HIST_PASSES] if histeq else []
    out += ["//!HOOK MAIN", "//!BIND HOOKED", "//!BIND VISORPARAMS"]
    if histeq:
        out.append("//!BIND VISORCDF")
    if cf:
        out.append("//!BIND VISORCURVE")
    out += ["//!DESC Visor Pericial: ajustes de imagen", "",
            "vec4 hook() {",
            "    vec4 c = HOOKED_texOff(0);",
            "    vec4 pa = texture(VISORPARAMS, vec2(0.25, 0.5));  // brillo, contraste, gamma, saturación",
            "    vec4 pb = texture(VISORPARAMS, vec2(0.75, 0.5));  // negro, blanco, grises, nitidez",
            "    const vec3 W = vec3(0.299, 0.587, 0.114);",
            "    if (pa != vec4(0.0, 1.0, 1.0, 1.0)) {",
            "        float y = dot(c.rgb, W);",
            "        vec3 ch = c.rgb - y;",
            "        float y2 = clamp((y - 0.5) * pa.y + 0.5 + pa.x, 0.0, 1.0);",
            "        y2 = pow(max(y2, 1e-6), 1.0 / pa.z);",
            "        c.rgb = clamp(y2 + ch * pa.w, 0.0, 1.0);",
            "    }"]
    if histeq:
        out += ["    float l = dot(c.rgb, W);",
                "    float e = VISORCDF_tex(vec2((clamp(l, 0.0, 1.0) * 255.0 + 0.5) / 256.0, 0.5)).r;",
                f"    float t = mix(l, e, {HISTEQ_STRENGTH});",
                "    c.rgb = l > 0.0001 ? clamp(c.rgb * (t / l), 0.0, 1.0) : vec3(t);"]
    out += ["    if (pb.w > 0.0) {",
            "        vec3 blur = vec3(0.0);",
            "        for (int y = -2; y <= 2; y++)",
            "            for (int x = -2; x <= 2; x++)",
            "                blur += HOOKED_texOff(vec2(float(x), float(y))).rgb;",
            "        blur /= 25.0;",
            "        c.rgb = clamp(c.rgb + pb.w * (c.rgb - blur), 0.0, 1.0);",
            "    }",
            "    if (pb.z > 0.5)",
            "        c.rgb = vec3(dot(c.rgb, W));",
            "    if (pb.x > 0.0 || pb.y < 1.0)",
            "        c.rgb = clamp((c.rgb - pb.x) / max(pb.y - pb.x, 0.05), 0.0, 1.0);"]
    if cf:
        n = LUT_SIZE
        out += [f"    vec3 p = (clamp(c.rgb, 0.0, 1.0) * {n - 1}.0 + 0.5) / {n}.0;",
                "    c.r = texture(VISORCURVE, vec2(p.r, 0.5)).r;",
                "    c.g = texture(VISORCURVE, vec2(p.g, 0.5)).r;",
                "    c.b = texture(VISORCURVE, vec2(p.b, 0.5)).r;"]
    out += ["    return c;", "}", ""]
    vals = [params[k] for k in PARAMS]
    out += ["//!TEXTURE VISORPARAMS", "//!SIZE 2 1", "//!FORMAT rgba32f", "//!FILTER NEAREST",
            "//!BORDER CLAMP", struct.pack("<8f", *vals).hex(), ""]
    if cf:
        lv = [min(65535, max(0, round(min(1.0, max(0.0, cf(i / (LUT_SIZE - 1)))) * 65535)))
              for i in range(LUT_SIZE)]
        out += ["//!TEXTURE VISORCURVE", f"//!SIZE {LUT_SIZE} 1", "//!FORMAT r16", "//!FILTER LINEAR",
                "//!BORDER CLAMP", "".join(f"{v & 0xFF:02x}{v >> 8:02x}" for v in lv), ""]
    return "\n".join(out)


# --------------------------------------------------------------------------- 0.9.0: ajuste automático
def auto_levels(hist: list[int], clip: float = 0.005, target: float = 0.5) -> dict[str, int]:
    """Valores de los controles (gamma, negro, blanco) para un histograma de luminancia de 256 niveles.

    Negro y blanco: los niveles por debajo y por encima de los que queda un 0,5 % de los píxeles (se estira
    el contraste sin tocar los colores). Gamma: la que deja el tono medio (mediana) cerca de `target`.
    Se prueba cada gamma con el mismo cálculo que hace la pantalla: primero gamma y luego niveles."""
    import math
    total = sum(hist)
    if total <= 0:
        return {"gamma": 0, "black": 0, "white": 100}

    def pct(cum_vals: list[tuple[float, int]], q: float) -> float:
        acc, lim = 0, q * total
        for v, n in cum_vals:
            acc += n
            if acc >= lim:
                return v
        return cum_vals[-1][0]

    best = None
    for g in range(-60, 61, 2):
        e = math.exp(math.log(8.0) * g / 100.0)
        vals = [((i / 255.0) ** (1.0 / e), n) for i, n in enumerate(hist) if n]
        lo, hi, med = pct(vals, clip), pct(vals, 1 - clip), pct(vals, 0.5)
        black = max(0, min(60, int(math.floor(lo * 100))))
        white = max(40, min(100, int(math.ceil(hi * 100))))
        b, w = _bw(black, white)
        m = min(1.0, max(0.0, (med - b) / max(w - b, 0.05)))
        score = max(0.0, abs(m - target) - 0.03) + abs(g) * 0.0008  # sin cambios si ya está bien
        if best is None or score < best[0]:
            best = (score, g, black, white)
    _s, g, black, white = best
    return {"gamma": g, "black": black, "white": white}


def luma_histogram(gray_bytes: bytes) -> list[int]:
    """Histograma de 256 niveles de una imagen en escala de grises de 8 bits."""
    h = [0] * 256
    for v, n in __import__("collections").Counter(gray_bytes).items():
        h[v] = n
    return h
