"""Sincronización de varias cámaras (F7).

Cada cámara conserva sus tiempos nativos (PTS del archivo). La relación con la cámara de referencia se
estima con parejas de instantes del MISMO suceso visto en las dos (un destello, un impacto, el cambio de un
semáforo): con una pareja solo hay desfase; con dos o más se ajusta por mínimos cuadrados
t_B = desfase + pendiente × t_A, de donde sale la deriva (diferencia de ritmo de los relojes) y los residuos
de cada pareja. Si en el instante pedido una cámara no tiene imagen, se dice «Sin imagen»: nunca se reutiliza
el último fotograma disponible."""
from __future__ import annotations

import bisect
import math
import statistics


class SyncError(ValueError):
    pass


def fit(pairs: list[tuple[float, float]]) -> dict:
    """pairs: [(t_A, t_B)] en segundos nativos de cada cámara."""
    pairs = [(float(a), float(b)) for a, b in pairs]
    if any(not (math.isfinite(a) and math.isfinite(b)) for a, b in pairs):
        raise SyncError("Hay instantes no válidos (infinitos o vacíos) en las parejas.")
    n = len(pairs)
    if n == 0:
        return {"n": 0, "offset": 0.0, "slope": 1.0, "drift_ppm": 0.0, "residuals": [], "rms": None,
                "nota": "Sin parejas: se suponen relojes iguales y sin desfase (no verificado)."}
    if n == 1:
        a, b = pairs[0]
        return {"n": 1, "offset": b - a, "slope": 1.0, "drift_ppm": 0.0, "residuals": [0.0], "rms": None,
                "nota": "Una sola pareja: solo se conoce el desfase; la deriva no se puede estimar."}
    ma = sum(a for a, _ in pairs) / n
    mb = sum(b for _, b in pairs) / n
    sxx = sum((a - ma) ** 2 for a, _ in pairs)
    if sxx <= 1e-12:
        off = mb - ma
        res = [b - (a + off) for a, b in pairs]
        return {"n": n, "offset": off, "slope": 1.0, "drift_ppm": 0.0, "residuals": res,
                "rms": (sum(r * r for r in res) / n) ** 0.5,
                "nota": "Las parejas están en el mismo instante de A: la deriva no se puede estimar."}
    slope = sum((a - ma) * (b - mb) for a, b in pairs) / sxx
    if not math.isfinite(slope) or slope <= 0:
        raise SyncError("Las parejas indican que el reloj de B va hacia atrás o se detiene respecto al de A "
                        f"(pendiente {slope:.4f}). Revise las parejas: un reloj real siempre avanza.")
    if abs(slope - 1.0) > 0.05:
        raise SyncError(f"Las parejas implican que un reloj va un {abs(slope - 1) * 100:.1f} % más rápido que el otro, "
                        "algo incompatible con cámaras reales. Revise las parejas.")
    off = mb - slope * ma
    res = [b - (off + slope * a) for a, b in pairs]
    rms = (sum(r * r for r in res) / n) ** 0.5
    nota = ("Dos parejas: el ajuste pasa exactamente por ellas (residuos nulos); con tres o más se puede "
            "comprobar la coherencia." if n == 2 else "Ajuste lineal por mínimos cuadrados.")
    return {"n": n, "offset": off, "slope": slope, "drift_ppm": (slope - 1.0) * 1e6, "residuals": res,
            "rms": rms, "nota": nota}


def map_time(t_a: float, sync: dict) -> float:
    return sync["offset"] + sync["slope"] * t_a


def unmap_time(t_b: float, sync: dict) -> float:
    return (t_b - sync["offset"]) / (sync["slope"] or 1.0)


def coverage_end(times: list[float], duration: float | None = None) -> tuple[float | None, bool]:
    """Fin EXCLUSIVO de la cobertura (s, misma escala que `times`) y si es fiable. Con la duración del flujo
    (ffprobe) es fiable; sin ella se estima con la duración típica de un fotograma (mediana), nunca con el
    último intervalo (que puede ser un hueco)."""
    if not times:
        return None, False
    if duration and duration > 0 and duration + 1e-6 >= times[-1]:
        return float(duration), True
    d = [b - a for a, b in zip(times, times[1:]) if b > a]
    typ = statistics.median_low(d[-200:]) if d else 0.04
    return times[-1] + typ, False


def frame_at(times: list[float], t: float, end: float | None = None) -> int | None:
    """Fotograma que se ve en el instante t (el último cuyo tiempo es ≤ t), o None si t cae fuera de la
    cobertura del archivo: antes del primero o en/después del fin exclusivo `end` (ver coverage_end)."""
    if not times:
        return None
    if t < times[0] - 1e-4:
        return None
    if end is None:
        end, _ok = coverage_end(times)
    if t >= end - 1e-6:
        return None
    i = bisect.bisect_right(times, t + 1e-4) - 1
    return max(0, min(i, len(times) - 1))


def composite(images, labels: list[list[str]], title: str = ""):
    """Composición rotulada lado a lado (PIL). `images`: imágenes PIL o None («Sin imagen»).
    Debajo de cada cámara van sus datos; arriba, el título (derivada, referencia común)."""
    from PIL import Image, ImageDraw, ImageFont
    h = max([im.height for im in images if im is not None] or [360])
    cells = []
    for im in images:
        if im is None:
            w = int(h * 16 / 9)
            cell = Image.new("RGB", (w, h), (40, 40, 44))
            d = ImageDraw.Draw(cell)
            font = _font(ImageFont, max(14, h // 12))
            txt = "SIN IMAGEN"
            bw = d.textlength(txt, font=font)
            d.text(((w - bw) / 2, h / 2 - h // 24), txt, fill=(235, 235, 235), font=font)
        else:
            cell = im.convert("RGB")
            if cell.height != h:
                cell = cell.resize((max(1, round(cell.width * h / cell.height)), h), Image.LANCZOS)
        cells.append(cell)
    fs = max(12, h // 32)
    font = _font(ImageFont, fs)
    line = int(fs * 1.5)
    band = line * max([len(lb) for lb in labels] or [1]) + fs
    top = (line + fs) if title else 0
    W = sum(c.width for c in cells) + 8 * (len(cells) - 1)
    out = Image.new("RGB", (W, top + h + band), (0, 0, 0))
    d = ImageDraw.Draw(out)
    if title:
        d.text((fs // 2, fs // 2), title, fill=(255, 255, 255), font=font)
    x = 0
    for c, lb in zip(cells, labels):
        out.paste(c, (x, top))
        for k, t in enumerate(lb):
            d.text((x + fs // 2, top + h + fs // 2 + k * line), t, fill=(230, 230, 230), font=font)
        x += c.width + 8
    return out


def _font(ImageFont, size: int):
    for name in ("DejaVuSans.ttf", "Arial.ttf", "Helvetica.ttc", "segoeui.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except Exception:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()
