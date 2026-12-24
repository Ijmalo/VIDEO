"""Composición ÚNICA para la vista previa del editor y para el archivo exportado.

Orden: base canónica (ya con las correcciones del visor) → correcciones del editor → giro → recorte →
ocultaciones (pixelado, desenfoque, cubierta opaca) a la resolución de la salida → marcas vectoriales.
Las marcas nunca reciben brillo ni nitidez. La vista previa usa esta misma función sobre una base
reducida y con la escala correspondiente: lo que se ve es lo que se exporta."""
from __future__ import annotations

import math

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath,
                           QPainterPathStroker, QPen, QPolygonF)

from . import geometry as G
from .model import CURVED, PRIVACY, Mark
from ..ui.theme import families

IMAGE_KEYS = ("brightness", "contrast", "gamma", "saturation", "sharpness")


# ------------------------------------------------------------------ imagen
def adjust(img: Image.Image, image: dict | None) -> Image.Image:
    """Correcciones hechas dentro del editor, con Pillow (mismo cálculo en vista previa y salida)."""
    image = image or {}
    b, c = float(image.get("brightness", 0)), float(image.get("contrast", 0))
    g, s, sh = float(image.get("gamma", 0)), float(image.get("saturation", 0)), float(image.get("sharpness", 0))
    if b:
        img = ImageEnhance.Brightness(img).enhance(1 + b / 100)
    if c:
        img = ImageEnhance.Contrast(img).enhance(1 + c / 100)
    if g:
        gam = 2 ** (-g / 50)  # +50 aclara los medios tonos (gamma 0,5), −50 los oscurece
        lut = [min(255, int(round(255 * ((i / 255) ** gam)))) for i in range(256)]
        img = img.point(lut * len(img.getbands()))
    if s:
        img = ImageEnhance.Color(img).enhance(1 + s / 100)
    if sh:
        img = ImageEnhance.Sharpness(img).enhance(1 + sh / 50)
    return img


def has_adjust(image: dict | None) -> bool:
    return any(float((image or {}).get(k, 0) or 0) for k in IMAGE_KEYS)


_TRANSPOSE = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_90}


def geometry_step(img: Image.Image, rot: int, crop_px) -> Image.Image:
    t = _TRANSPOSE.get(int(rot) % 360)
    if t is not None:
        img = img.transpose(t)
    if crop_px and tuple(crop_px) != (0, 0, img.width, img.height):
        img = img.crop(tuple(int(v) for v in crop_px))
    return img


def privacy_box(m: Mark, mp: G.Mapping, w: int, h: int) -> tuple[int, int, int, int] | None:
    """Caja de una ocultación en píxeles enteros de la salida, redondeando HACIA FUERA (cubre bordes)."""
    x0, y0, x1, y1 = mp.box_out(m.pts[0], m.pts[1])
    bx0, by0 = max(0, int(math.floor(x0))), max(0, int(math.floor(y0)))
    bx1, by1 = min(w, int(math.ceil(x1))), min(h, int(math.ceil(y1)))
    if bx1 <= bx0 or by1 <= by0:
        return None
    return bx0, by0, bx1, by1


def _full_box(m: Mark, mp: G.Mapping) -> tuple[int, int, int, int]:
    """Caja de la ocultación SIN recortar al encuadre, redondeada hacia fuera (mismo criterio que privacy_box)."""
    x0, y0, x1, y1 = mp.box_out(m.pts[0], m.pts[1])
    return int(math.floor(x0)), int(math.floor(y0)), int(math.ceil(x1)), int(math.ceil(y1))


def ellipse_mask(m: Mark, mp: G.Mapping, box: tuple[int, int, int, int]) -> Image.Image:
    """Máscara (L, 0/255) de una ocultación elíptica dentro de `box` (la caja ya recortada a la salida).

    La elipse se traza SIEMPRE sobre su caja completa en coordenadas de salida y después se recorta con el mismo
    rectángulo que la imagen. Antes se inscribía una elipse nueva en la caja recortada: al exportar solo una zona
    que cortaba la elipse, la forma cambiaba y quedaban a la vista píxeles que en la imagen completa estaban
    tapados (auditoría 0.10.1, A01)."""
    fx0, fy0, fx1, fy1 = _full_box(m, mp)
    fw, fh = max(1, fx1 - fx0), max(1, fy1 - fy0)
    bx0, by0, bx1, by1 = box
    # solo se dibuja la parte necesaria: la elipse completa se desplaza para que la caja recortada empiece en 0
    mask = Image.new("L", (bx1 - bx0, by1 - by0), 0)
    ox, oy = fx0 - bx0, fy0 - by0
    ImageDraw.Draw(mask).ellipse((ox, oy, ox + fw - 1, oy + fh - 1), fill=255)
    return mask


def ellipse_reference(m: Mark, mp: G.Mapping, box: tuple[int, int, int, int], inset: float = 0.75) -> Image.Image:
    """Referencia INDEPENDIENTE de la que pinta: píxeles cuyo centro cae dentro de la elipse geométrica exacta
    (coordenadas reales, sin redondeos), con un margen `inset` hacia dentro para no depender del trazado de los
    bordes. Todo píxel marcado aquí tiene que estar tapado en la copia."""
    x0, y0, x1, y1 = mp.box_out(m.pts[0], m.pts[1])
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    a, b = (x1 - x0) / 2 - inset, (y1 - y0) / 2 - inset
    bx0, by0, bx1, by1 = box
    ref = Image.new("L", (bx1 - bx0, by1 - by0), 0)
    if a <= 0 or b <= 0:
        return ref
    d = ImageDraw.Draw(ref)
    for y in range(by0, by1):
        dy = (y + 0.5 - cy) / b
        if abs(dy) >= 1:
            continue
        half = a * math.sqrt(1 - dy * dy)
        xa = max(bx0, math.ceil(cx - half - 0.5))
        xb = min(bx1 - 1, math.floor(cx + half - 0.5))
        if xb >= xa:
            d.line((xa - bx0, y - by0, xb - bx0, y - by0), fill=255)
    return ref


def apply_privacy(img: Image.Image, marks: list[Mark], mp: G.Mapping) -> Image.Image:
    for m in marks:
        if not m.visible or m.kind not in PRIVACY or len(m.pts) < 2:
            continue
        box = privacy_box(m, mp, img.width, img.height)
        if box is None:
            continue
        region = img.crop(box)
        rw, rh = region.size
        if m.kind == "pixelate":
            blk = max(2, int(round(mp.px(m.style.get("block_rel", 0.02)))))
            small = region.resize((max(1, math.ceil(rw / blk)), max(1, math.ceil(rh / blk))), Image.Resampling.BOX)
            region = small.resize((rw, rh), Image.Resampling.NEAREST)
        elif m.kind == "blur":
            rad = max(1.0, mp.px(m.style.get("radius_rel", 0.012)))
            # se desenfoca con margen para que el borde no conserve detalle nítido
            pad = int(rad * 3)
            big = img.crop((max(0, box[0] - pad), max(0, box[1] - pad),
                            min(img.width, box[2] + pad), min(img.height, box[3] + pad)))
            big = big.filter(ImageFilter.GaussianBlur(rad))
            ox, oy = box[0] - max(0, box[0] - pad), box[1] - max(0, box[1] - pad)
            region = big.crop((ox, oy, ox + rw, oy + rh))
        else:  # cubierta opaca
            col = QColor(m.style.get("fill") or m.style.get("color") or "#000000")
            region = Image.new(img.mode, (rw, rh), (col.red(), col.green(), col.blue()) + ((255,) if img.mode == "RGBA" else ()))
        if m.style.get("mask_shape") == "ellipse":
            img.paste(region, box[:2], ellipse_mask(m, mp, box))
        else:
            img.paste(region, box[:2])
    return img


def pil_to_qimage(img: Image.Image) -> QImage:
    if img.mode != "RGB":
        img = img.convert("RGB")
    data = img.tobytes("raw", "RGB")
    q = QImage(data, img.width, img.height, img.width * 3, QImage.Format_RGB888)
    return q.convertToFormat(QImage.Format_ARGB32_Premultiplied)  # copia propia (data se libera)


def qimage_to_pil(q: QImage) -> Image.Image:
    q = q.convertToFormat(QImage.Format_RGB888)
    w, h, bpl = q.width(), q.height(), q.bytesPerLine()
    buf = bytes(q.constBits())[: bpl * h]
    return Image.frombuffer("RGB", (w, h), buf, "raw", "RGB", bpl, 1).copy()


def image_base(base: Image.Image, doc_image: dict | None, mp: G.Mapping, corrections: bool = True) -> Image.Image:
    """Base corregida, girada y recortada (sin ocultaciones). Es la parte cara y no depende de las marcas: el
    editor la guarda y al arrastrar una ocultación solo rehace las ocultaciones (auditoría 0.11.1, R-08)."""
    img = base
    if img.mode not in ("RGB",):
        img = img.convert("RGB")
    if corrections:
        img = adjust(img, doc_image)
    return geometry_step(img, mp.rot, tuple(int(round(v * mp.scale)) for v in mp.crop)
                         if mp.crop != (0, 0, mp.rw, mp.rh) else None)


def image_layer(base: Image.Image, doc_image: dict | None, marks: list[Mark], mp: G.Mapping,
                corrections: bool = True, privacy: bool = True, prepared: Image.Image | None = None) -> Image.Image:
    """Capa de imagen de la salida: base (a la escala de `mp`), correcciones, giro, recorte, ocultaciones.
    `prepared`: resultado ya calculado de `image_base` para esa misma base y opciones."""
    img = prepared if prepared is not None else image_base(base, doc_image, mp, corrections)
    if img is base or img is prepared:
        img = img.copy()
    if privacy:
        img = apply_privacy(img, marks, mp)
    return img


def compose(base: Image.Image, doc_image: dict | None, marks: list[Mark], mp: G.Mapping,
            corrections: bool = True, with_marks: bool = True, privacy: bool = True) -> QImage:
    q = pil_to_qimage(image_layer(base, doc_image, marks, mp, corrections, privacy))
    if with_marks:
        p = QPainter(q)
        paint_marks(p, marks, mp)
        p.end()
    return q


# ------------------------------------------------------------------ marcas
_DASH = {"solid": Qt.SolidLine, "dash": Qt.DashLine, "dot": Qt.DotLine, "dashdot": Qt.DashDotLine}


TRANSPARENT = "transparent"  # color de línea o de relleno transparente (QColor lo entiende con alfa 0)


def is_clear(c) -> bool:
    """Color transparente: no se dibuja nada con él."""
    return isinstance(c, str) and c.lower() == TRANSPARENT


def _pen(m: Mark, w: float, color: str | None = None) -> QPen:
    pen = QPen(QColor(color or m.style.get("color") or "#FFCC00"), w)
    pen.setStyle(_DASH.get(m.style.get("dash", "solid"), Qt.SolidLine))
    pen.setCapStyle(Qt.RoundCap if pen.style() == Qt.SolidLine else Qt.FlatCap)
    pen.setJoinStyle(Qt.RoundJoin)
    return pen


def stroke_width(m: Mark, mp: G.Mapping) -> float:
    return max(1.0, mp.px(m.style.get("width_rel", 0.004)))


def mark_points(m: Mark, mp: G.Mapping) -> list[tuple[float, float]]:
    return [mp.to_out(*p) for p in m.pts]


def curve_points(m: Mark, mp: G.Mapping, n: int = 64) -> list[tuple[float, float]]:
    a, b = mp.to_out(*m.pts[0]), mp.to_out(*m.pts[1])
    if m.kind in CURVED and m.ctrl is not None:
        return G.sample_quad(a, mp.to_out(*m.ctrl), b, n)
    return [a, b]


def _trim_end(pts, length: float):
    """Acorta una polilínea `length` píxeles desde el final (para que la punta no asome)."""
    pts = list(pts)
    while len(pts) >= 2 and length > 0:
        a, b = pts[-2], pts[-1]
        d = math.hypot(b[0] - a[0], b[1] - a[1])
        if d > length:
            k = (d - length) / d
            pts[-1] = (a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k)
            return pts
        pts.pop()
        length -= d
    return pts


def _head(tip, frm, size: float) -> QPolygonF:
    ang = math.atan2(tip[1] - frm[1], tip[0] - frm[0])
    p1 = (tip[0] - size * math.cos(ang - math.pi / 7), tip[1] - size * math.sin(ang - math.pi / 7))
    p2 = (tip[0] - size * math.cos(ang + math.pi / 7), tip[1] - size * math.sin(ang + math.pi / 7))
    return QPolygonF([QPointF(*tip), QPointF(*p1), QPointF(*p2)])


def _dir_point(pts, from_end: bool, dist: float):
    """Punto de la polilínea a `dist` píxeles del extremo (orientación de la punta según la tangente)."""
    seq = list(reversed(pts)) if from_end else list(pts)
    acc = 0.0
    for i in range(len(seq) - 1):
        a, b = seq[i], seq[i + 1]
        d = math.hypot(b[0] - a[0], b[1] - a[1])
        if acc + d >= dist:
            k = (dist - acc) / d if d else 0
            return (a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k)
        acc += d
    return seq[-1]


def _poly_path(pts, closed: bool) -> QPainterPath:
    path = QPainterPath()
    if not pts:
        return path
    path.moveTo(QPointF(*pts[0]))
    for p in pts[1:]:
        path.lineTo(QPointF(*p))
    if closed:
        path.closeSubpath()
    return path


def _draw_stroked(p: QPainter, path: QPainterPath, m: Mark, w: float, fill: QColor | None = None):
    line_clear = is_clear(m.style.get("color"))
    if fill is not None and fill.alpha() == 0:
        fill = None
    if line_clear and fill is None:
        return  # línea y relleno transparentes: no hay nada que dibujar
    if m.style.get("shadow"):
        sh = QColor(0, 0, 0, 110)
        off = max(1.5, w * 0.8)
        p.save()
        p.translate(off, off)
        sp = QPen(sh, w + (max(2.0, w * 0.9) if m.style.get("halo") else 0))
        sp.setCapStyle(Qt.RoundCap)
        sp.setJoinStyle(Qt.RoundJoin)
        p.setPen(Qt.NoPen if line_clear else sp)
        p.setBrush(QBrush(sh) if fill is not None else Qt.NoBrush)
        p.drawPath(path)
        p.restore()
    if m.style.get("halo") and not line_clear:
        hp = QPen(QColor(m.style.get("halo_color", "#000000")), w + max(2.0, w * 0.9))
        hp.setCapStyle(Qt.RoundCap)
        hp.setJoinStyle(Qt.RoundJoin)
        p.setPen(hp)
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
    p.setPen(Qt.NoPen if line_clear else _pen(m, w))
    p.setBrush(QBrush(fill) if fill is not None else Qt.NoBrush)
    p.drawPath(path)


def _draw_heads(p: QPainter, pts, m: Mark, w: float):
    head = m.style.get("head", "end")
    size = max(8.0, w * 4.5)
    # la punta se rellena con el color de relleno si lo hay; si no, con el de la línea
    col = QColor(m.style.get("fill") or m.style.get("color") or "#FFCC00")
    if col.alpha() == 0:
        return
    ends = []
    if head in ("end", "both"):
        ends.append((pts[-1], _dir_point(pts, True, size * 0.9)))
    if head in ("start", "both"):
        ends.append((pts[0], _dir_point(pts, False, size * 0.9)))
    for tip, frm in ends:
        poly = _head(tip, frm, size)
        if m.style.get("halo") and not is_clear(m.style.get("color")):
            hp = QPen(QColor(m.style.get("halo_color", "#000000")), max(2.0, w * 0.9))
            hp.setJoinStyle(Qt.RoundJoin)
            p.setPen(hp)
            p.setBrush(QBrush(QColor(m.style.get("halo_color", "#000000"))))
            p.drawPolygon(poly)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(col))
        p.drawPolygon(poly)


def text_font(m: Mark, mp: G.Mapping) -> QFont:
    f = QFont()
    f.setFamilies(families("Helvetica Neue", "Arial", "DejaVu Sans", "sans-serif"))
    f.setPixelSize(max(6, int(round(mp.px(m.style.get("font_rel", 0.035))))))
    f.setBold(bool(m.style.get("bold", True)))
    return f


def text_rect(m: Mark, mp: G.Mapping) -> QRectF:
    """Caja del texto en la salida: anclada en la esquina superior izquierda (punto 0)."""
    f = text_font(m, mp)
    fm = QFontMetricsF(f)
    lines = (m.text or " ").split("\n")
    w = max(fm.horizontalAdvance(s) for s in lines)
    h = fm.lineSpacing() * len(lines)
    pad = f.pixelSize() * 0.3
    x, y = mp.to_out(*m.pts[0])
    return QRectF(x, y, w + 2 * pad, h + 2 * pad)


def border_color(m: Mark) -> QColor | None:
    """Línea de la caja de texto o llamada: «line» (color o transparente). Los documentos anteriores usaban
    «border» = sí/no con el color del texto."""
    c = m.style.get("line")
    if c is None and m.style.get("border"):
        c = m.style.get("color") or "#FFFFFF"
    if not c or is_clear(c):
        return None
    return QColor(c)


def _draw_text_box(p: QPainter, m: Mark, mp: G.Mapping, rect: QRectF):
    f = text_font(m, mp)
    pad = f.pixelSize() * 0.3
    if m.style.get("bg") and not is_clear(m.style["bg"]):
        p.setPen(Qt.NoPen)
        bg = QColor(m.style["bg"])
        bg.setAlphaF(0.85)
        p.setBrush(QBrush(bg))
        p.drawRoundedRect(rect, pad, pad)
    border = border_color(m)
    if border is not None:
        p.setPen(QPen(border, max(1.0, f.pixelSize() * 0.08)))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(rect, pad, pad)
    al = {"left": Qt.AlignLeft, "center": Qt.AlignHCenter, "right": Qt.AlignRight}.get(m.style.get("align"), Qt.AlignLeft)
    inner = rect.adjusted(pad, pad, -pad, -pad)
    if m.style.get("halo") and not is_clear(m.style.get("color")):
        path = QPainterPath()
        fm = QFontMetricsF(f)
        for i, line in enumerate((m.text or "").split("\n")):
            lw = fm.horizontalAdvance(line)
            dx = 0 if al == Qt.AlignLeft else (inner.width() - lw) / (2 if al == Qt.AlignHCenter else 1)
            path.addText(QPointF(inner.left() + dx, inner.top() + fm.ascent() + i * fm.lineSpacing()), f, line)
        st = QPainterPathStroker()
        st.setWidth(max(2.0, f.pixelSize() * 0.18))
        st.setJoinStyle(Qt.RoundJoin)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(m.style.get("halo_color", "#000000"))))
        p.drawPath(st.createStroke(path))
    p.setFont(f)
    p.setPen(QColor(m.style.get("color", "#FFFFFF")))
    p.drawText(inner, int(al | Qt.AlignTop), m.text or "")


def stamp_geom(m: Mark, mp: G.Mapping) -> tuple[QPointF, float]:
    c = QPointF(*mp.to_out(*m.pts[0]))
    r = max(6.0, mp.px(m.style.get("font_rel", 0.03)) * 0.95)
    return c, r


def ruler_length_px(m: Mark, mp: G.Mapping) -> float:
    (u0, v0), (u1, v1) = m.pts[0], m.pts[1]
    return math.hypot((u1 - u0) * mp.base_w, (v1 - v0) * mp.base_h)


def _paint_privacy_outline(p: QPainter, m: Mark, mp: G.Mapping):
    """Línea opcional alrededor de una ocultación (por defecto, ninguna)."""
    c = m.style.get("outline")
    if not c or is_clear(c) or len(m.pts) < 2:
        return
    x0, y0, x1, y1 = mp.box_out(m.pts[0], m.pts[1])
    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setPen(_pen(m, stroke_width(m, mp), c))
    p.setBrush(Qt.NoBrush)
    r = QRectF(x0, y0, x1 - x0, y1 - y0)
    if m.style.get("mask_shape") == "ellipse":
        p.drawEllipse(r)
    else:
        p.drawRect(r)
    p.restore()


def paint_mark(p: QPainter, m: Mark, mp: G.Mapping):
    if m.visible and m.kind in PRIVACY:
        _paint_privacy_outline(p, m, mp)
    if not m.visible or m.kind in PRIVACY or not m.pts:
        return
    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.TextAntialiasing, True)
    p.setOpacity(float(m.style.get("opacity", 1.0)))
    w = stroke_width(m, mp)
    k = m.kind
    fill = QColor(m.style["fill"]) if m.style.get("fill") else None
    if k in ("arrow", "line", "curve_arrow", "curve") and len(m.pts) >= 2:
        pts = curve_points(m, mp)
        head = m.style.get("head", "end") if k in ("arrow", "curve_arrow") or m.style.get("head") != "none" else "none"
        size = max(8.0, w * 4.5)
        line = list(pts)
        if head in ("end", "both"):
            line = _trim_end(line, size * 0.75)
        if head in ("start", "both"):
            line = list(reversed(_trim_end(list(reversed(line)), size * 0.75)))
        if len(line) >= 2:
            _draw_stroked(p, _poly_path(line, False), m, w)
        if head != "none":
            _draw_heads(p, pts, m, w)
    elif k == "ruler" and len(m.pts) >= 2:
        a, b = mp.to_out(*m.pts[0]), mp.to_out(*m.pts[1])
        _draw_stroked(p, _poly_path([a, b], False), m, w)
        ang = math.atan2(b[1] - a[1], b[0] - a[0]) + math.pi / 2
        t = max(6.0, w * 4)
        for c in (a, b):
            tick = [(c[0] - math.cos(ang) * t, c[1] - math.sin(ang) * t), (c[0] + math.cos(ang) * t, c[1] + math.sin(ang) * t)]
            _draw_stroked(p, _poly_path(tick, False), m, w)
        lbl = Mark("text", [m.pts[0]], text=f"{ruler_length_px(m, mp):.1f} px",
                   style={"color": "#FFFFFF" if is_clear(m.style.get("color")) else m.style.get("color"),
                          "bg": m.style.get("fill") or "#000000", "font_rel": 0.022, "halo": False})
        r = text_rect(lbl, mp)
        r.moveCenter(QPointF((a[0] + b[0]) / 2, (a[1] + b[1]) / 2 - r.height() * 0.8))
        _draw_text_box(p, lbl, mp, r)
    elif k in ("rect", "rrect", "ellipse", "triangle", "rhombus", "star", "impact") and len(m.pts) >= 2:
        x0, y0, x1, y1 = mp.box_out(m.pts[0], m.pts[1])
        path = QPainterPath()
        if k == "rect":
            path.addRect(QRectF(x0, y0, x1 - x0, y1 - y0))
        elif k == "rrect":
            rr = min(x1 - x0, y1 - y0) * float(m.style.get("corner_rel", 0.15))
            path.addRoundedRect(QRectF(x0, y0, x1 - x0, y1 - y0), rr, rr)
        elif k == "ellipse":
            path.addEllipse(QRectF(x0, y0, x1 - x0, y1 - y0))
        else:
            path = _poly_path(G.shape_poly(k, (x0, y0, x1, y1)), True)
        _draw_stroked(p, path, m, w, fill)
    elif k in ("polygon", "freehand", "highlighter"):
        pts = mark_points(m, mp)
        if k == "highlighter":
            # un único trazo con transparencia: los cruces no se oscurecen por repintado
            pen = QPen(QColor(m.style.get("color", "#FFEB3B")), w)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            st = QPainterPathStroker(pen)
            shape = st.createStroke(_poly_path(pts, False)).simplified()
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(pen.color()))
            p.drawPath(shape)
        else:
            _draw_stroked(p, _poly_path(pts, k == "polygon"), m, w, fill)
    elif k == "text":
        _draw_text_box(p, m, mp, text_rect(m, mp))
    elif k == "callout" and len(m.pts) >= 2:
        r = text_rect(m, mp)
        tip = QPointF(*mp.to_out(*m.pts[1]))
        c = r.center()
        # puntero desde el borde de la caja hacia la punta
        base_w = max(4.0, min(r.width(), r.height()) * 0.25)
        ang = math.atan2(tip.y() - c.y(), tip.x() - c.x()) + math.pi / 2
        b1 = QPointF(c.x() + math.cos(ang) * base_w, c.y() + math.sin(ang) * base_w)
        b2 = QPointF(c.x() - math.cos(ang) * base_w, c.y() - math.sin(ang) * base_w)
        col = QColor(m.style.get("bg") or m.style.get("color") or "#000000")
        if col.alpha():
            col.setAlphaF(0.85)
        border = border_color(m)
        p.setPen(QPen(border, max(1.0, w * 0.5)) if border is not None else Qt.NoPen)
        p.setBrush(QBrush(col) if col.alpha() else Qt.NoBrush)
        p.drawPolygon(QPolygonF([b1, tip, b2]))
        _draw_text_box(p, m, mp, r)
    elif k == "stamp":
        c, r = stamp_geom(m, mp)
        shape = m.style.get("shape", "circle")
        path = QPainterPath()
        if shape == "square":
            path.addRect(QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r))
        elif shape == "rhombus":
            path = _poly_path(G.shape_poly("rhombus", (c.x() - r * 1.2, c.y() - r * 1.2, c.x() + r * 1.2, c.y() + r * 1.2)), True)
        elif shape == "tag":
            path.addRoundedRect(QRectF(c.x() - r * 1.5, c.y() - r * 0.8, r * 3, r * 1.6), r * 0.3, r * 0.3)
        else:
            path.addEllipse(c, r, r)
        bg = QColor(m.style.get("fill") or "#000000")
        line_clear = is_clear(m.style.get("color"))
        p.setPen(Qt.NoPen if line_clear else QPen(QColor(m.style.get("color") or "#FFCC00"), max(1.5, r * 0.12)))
        p.setBrush(QBrush(bg) if bg.alpha() else Qt.NoBrush)
        p.drawPath(path)
        f = text_font(m, mp)
        f.setPixelSize(max(6, int(r * (0.95 if len(m.text or "") <= 2 else 0.7))))
        p.setFont(f)
        # con la línea transparente, el número se escribe en blanco para que siga leyéndose
        p.setPen(QColor("#FFFFFF") if line_clear else QColor(m.style.get("color") or "#FFCC00"))
        p.drawText(path.boundingRect(), int(Qt.AlignCenter), m.text or "")
    p.restore()


def paint_marks(p: QPainter, marks: list[Mark], mp: G.Mapping):
    for m in marks:
        paint_mark(p, m, mp)


def mark_bounds(m: Mark, mp: G.Mapping) -> QRectF:
    """Caja aproximada en la salida (detección, aviso de fuera del encuadre)."""
    if m.kind in ("text", "callout"):
        r = text_rect(m, mp)
        if m.kind == "callout" and len(m.pts) >= 2:
            r = r.united(QRectF(QPointF(*mp.to_out(*m.pts[1])), QPointF(*mp.to_out(*m.pts[1]))))
        return r
    if m.kind == "stamp":
        c, r = stamp_geom(m, mp)
        return QRectF(c.x() - r * 1.5, c.y() - r * 1.5, r * 3, r * 3)
    pts = curve_points(m, mp, 24) if m.kind in CURVED and len(m.pts) >= 2 else mark_points(m, mp)
    if not pts:
        return QRectF()
    xs, ys = [q[0] for q in pts], [q[1] for q in pts]
    return QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))


def hit(m: Mark, mp: G.Mapping, pt, tol: float) -> bool:
    k = m.kind
    if not m.pts:
        return False
    if k in ("text", "callout", "stamp"):
        return mark_bounds(m, mp).adjusted(-tol, -tol, tol, tol).contains(QPointF(*pt))
    if k in ("arrow", "line", "curve_arrow", "curve", "ruler"):
        return G.dist_polyline(pt, curve_points(m, mp, 32)) <= tol + stroke_width(m, mp) / 2
    if k in ("polygon", "freehand", "highlighter"):
        pts = mark_points(m, mp)
        if k == "polygon" and len(pts) >= 3 and (m.style.get("fill") and G.point_in_poly(pt, pts)):
            return True
        return G.dist_polyline(pt, pts + ([pts[0]] if k == "polygon" else [])) <= tol + stroke_width(m, mp) / 2
    if len(m.pts) >= 2:
        x0, y0, x1, y1 = mp.box_out(m.pts[0], m.pts[1])
        inside = x0 - tol <= pt[0] <= x1 + tol and y0 - tol <= pt[1] <= y1 + tol
        if not inside:
            return False
        if k in PRIVACY or m.style.get("fill"):
            return True
        # contorno sin relleno: cerca del borde (o dentro si es pequeño)
        edge = min(pt[0] - x0, x1 - pt[0], pt[1] - y0, y1 - pt[1])
        return edge <= tol + stroke_width(m, mp) or (x1 - x0) < 4 * tol or (y1 - y0) < 4 * tol
    return False
