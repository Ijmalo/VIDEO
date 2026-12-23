"""Proporción de la imagen (0.15.0): la que declara el vídeo o la que elige el usuario.

Muchas cámaras graban con píxeles que no son cuadrados (704×576 que debe verse a 1024×576) y algunas ni siquiera lo
dicen en el archivo. En pantalla la corrección la hace mpv. Un fotograma exportado son los píxeles tal cual, así que
en otro programa coches y personas salen estrechados: aquí se calcula el tamaño al que hay que llevar la COPIA.

La copia nunca pierde píxeles: se amplía el lado que falta y el otro se queda igual. La proporción elegida es la de
la imagen derecha, es decir, después del giro que indique el archivo y antes del que se ponga a mano."""
from __future__ import annotations

import re
from fractions import Fraction

from .. import media

SQUARE = "píxel cuadrado"
# (clave guardada, texto). «» es lo que declara el archivo
CHOICES = [("", "La que indica el vídeo"), ("4:3", "4:3"), ("16:9", "16:9"), ("5:4", "5:4"), ("3:2", "3:2"),
           (SQUARE, "Píxeles cuadrados (sin corregir)")]
MIN_RATIO, MAX_RATIO = Fraction(1, 5), Fraction(5)


def _fraction(text) -> Fraction | None:
    """«16:11», «16/11»… de ffprobe. None si falta o no es válida («0:1» significa que el archivo no lo dice)."""
    m = re.fullmatch(r"\s*(\d+)\s*[:/]\s*(\d+)\s*", str(text or ""))
    if not m or not int(m[1]) or not int(m[2]):
        return None
    return Fraction(int(m[1]), int(m[2]))


def parse(text: str) -> str | None:
    """Lo que escribe el usuario («4:3», «1,85», «640x480», «2.35:1») como clave «a:b», o None si no se entiende."""
    s = str(text or "").strip().lower().replace(",", ".")
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(?:\s*[:/x×]\s*(\d+(?:\.\d+)?))?", s)
    if not m:
        return None
    a, b = Fraction(m[1]), Fraction(m[2] or "1")
    if not a or not b or not MIN_RATIO <= a / b <= MAX_RATIO:
        return None
    if m[2] and a.denominator == b.denominator == 1:
        return f"{a}:{b}"  # como se ha escrito: 640:480 no se convierte en 4:3
    r = (a / b).limit_denominator(1000)
    return f"{r.numerator}:{r.denominator}"


def label(choice: str) -> str:
    return dict(CHOICES).get(choice, choice)


def _rotated(vs: dict) -> bool:
    for sd in vs.get("side_data_list") or []:
        if "rotation" in sd:
            return round(media.fnum(sd["rotation"], 0) or 0) % 180 != 0
    return False


def stored_size(info: dict | None) -> tuple[int, int] | None:
    """Píxeles del fotograma tal como sale de FFmpeg (ya con el giro que indique el archivo)."""
    vs = media.main_video_stream(info or {}) or {}
    w, h = int(vs.get("width") or 0), int(vs.get("height") or 0)
    if not w or not h:
        return None
    return (h, w) if _rotated(vs) else (w, h)


def ratio(info: dict | None, choice: str = "") -> Fraction | None:
    """Proporción con la que hay que ver la imagen derecha."""
    size = stored_size(info)
    if not size:
        return None
    square = Fraction(*size)
    if choice == SQUARE:
        return square
    if choice:
        return _fraction(choice)
    vs = media.main_video_stream(info or {}) or {}
    sar = _fraction(vs.get("sample_aspect_ratio"))
    if not sar:
        return square
    return square / sar if _rotated(vs) else square * sar


def target(info: dict | None, choice: str = "") -> tuple[int, int] | None:
    """Tamaño de la copia corregida, o None si los píxeles ya son cuadrados (o casi: menos de un 0,5 %)."""
    size, r = stored_size(info), ratio(info, choice)
    if not size or not r:
        return None
    w, h = size
    now = Fraction(w, h)
    if abs(r / now - 1) < Fraction(1, 200):
        return None
    return (round(h * r), h) if r > now else (w, round(w / r))


def filters(size: tuple[int, int] | None) -> list[str]:
    """Filtros de FFmpeg que llevan el fotograma al tamaño corregido."""
    return [f"scale={size[0]}:{size[1]}:flags=lanczos", "setsar=1"] if size else []


def sar(info: dict | None, choice: str) -> str:
    """Forma del píxel («16/11») que hay que declarar en un vídeo recodificado con la proporción elegida."""
    size, r = stored_size(info), ratio(info, choice)
    if not choice or not size or not r:
        return ""
    p = (r / Fraction(*size)).limit_denominator(1000)
    return f"{p.numerator}/{p.denominator}"


def mpv_value(info: dict | None, choice: str) -> str:
    """Valor de «video-aspect-override». mpv lo aplica ANTES del giro que indica el archivo."""
    r = ratio(info, choice) if choice else None
    if not r:
        return "-1"
    if _rotated(media.main_video_stream(info or {}) or {}):
        r = 1 / r
    return f"{float(r):.6f}"


def explain(info: dict | None, choice: str = "") -> str:
    """Una línea para el panel: qué se está viendo y por qué."""
    size = stored_size(info)
    if not size:
        return ""
    w, h = size
    t = target(info, choice)
    if not t:
        return f"{w}×{h}, sin deformación que corregir." if choice != SQUARE else f"{w}×{h}, tal como está guardada."
    return f"Guardada a {w}×{h}; se ve a {t[0]}×{t[1]}."


def describe(info: dict | None, choice: str = "") -> str:
    """Para la ficha y el registro."""
    size, t = stored_size(info), target(info, choice)
    if not size or not t:
        return ""
    why = f"proporción {choice} elegida a mano" if choice else "proporción que indica el propio vídeo"
    return f"proporción corregida de {size[0]}×{size[1]} a {t[0]}×{t[1]} píxeles ({why})"
