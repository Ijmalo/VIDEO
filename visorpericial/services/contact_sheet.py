"""Hoja de contactos voluntaria (F5): muestras de un vídeo, un tramo o una lista de archivos en una
cuadrícula con número, tiempo y archivo. Salida PNG, JPEG o PDF (varias páginas si hace falta).
Las muestras se toman cada N segundos: pueden omitir sucesos breves (se dice en la propia hoja)."""
from __future__ import annotations

import io
import math
import os
import uuid
from dataclasses import dataclass
from pathlib import Path

from .. import operations as ops
from .. import tools
from ..media import human_time

INTERVALS = [1, 5, 10, 30, 60]


@dataclass
class Sample:
    src: str
    t: float | None       # None = foto
    label: str


def sample_times(start: float, end: float, interval: float) -> list[float]:
    if end <= start or interval <= 0:
        return [max(0.0, start)]
    n = int(math.floor((end - start) / interval + 1e-9)) + 1
    return [round(start + k * interval, 6) for k in range(n)]


def _thumb(s: Sample, width: int):
    from PIL import Image
    if s.t is None:
        img = ops.open_image(s.src)
        from PIL import ImageOps
        img = ImageOps.exif_transpose(img).convert("RGB")
        img.thumbnail((width, width * 2))
        return img
    cmd = [tools.ffmpeg(), "-v", "error", "-ss", ops.fmt_t(s.t), "-i", s.src, "-map", "0:v:0", "-frames:v", "1",
           "-vf", f"scale={width}:-2", "-f", "image2pipe", "-c:v", "png", "-"]
    r = tools.run(cmd, timeout=120, check=False)
    if r.returncode != 0 or not r.stdout:
        return None
    return Image.open(io.BytesIO(r.stdout)).convert("RGB")


def _font(size: int):
    from PIL import ImageFont
    for name in ("DejaVuSans.ttf", "Arial.ttf", "Helvetica.ttc", "arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except Exception:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def build(samples: list[Sample], out: Path, cols: int = 4, fmt: str = "PNG", thumb_w: int = 320, title: str = "",
          note: str = "", progress=None, cancelled=None) -> ops.Result:
    from PIL import Image, ImageDraw

    from . import guard
    cols = max(3, min(6, int(cols)))
    if not samples:
        raise RuntimeError("No hay muestras para la hoja de contactos.")
    sources = sorted({s.src for s in samples})
    guard.check_dest(out, sources)  # nunca encima de un original (también si se llama al servicio directamente)
    thumbs = []
    for k, s in enumerate(samples):
        if cancelled and cancelled():
            raise RuntimeError("Operación cancelada")
        try:
            im = _thumb(s, thumb_w)
        except Exception:
            im = None
        thumbs.append(im)
        if progress:
            progress((k + 1) / len(samples) * 0.9)
    th = max((im.height for im in thumbs if im is not None), default=int(thumb_w * 9 / 16))
    cap_h, pad, head = 46, 10, 70
    cw, ch = thumb_w + pad, th + cap_h + pad
    rows_per_page = len(samples) if fmt != "PDF" else max(1, int(1600 // ch))
    rows_per_page = min(rows_per_page, max(1, 12000 // ch))  # imágenes de tamaño razonable
    per_page = rows_per_page * cols
    f_small, f_head = _font(13), _font(18)
    pages = []
    for p0 in range(0, len(samples), per_page):
        chunk = list(range(p0, min(len(samples), p0 + per_page)))
        rows = math.ceil(len(chunk) / cols)
        W, H = cols * cw + pad, head + rows * ch + 40
        page = Image.new("RGB", (W, H), (255, 255, 255))
        d = ImageDraw.Draw(page)
        d.text((pad, 10), title, fill=(0, 0, 0), font=f_head)
        d.text((pad, 36), note, fill=(150, 30, 30), font=f_small)
        for j, k in enumerate(chunk):
            x, y = pad + (j % cols) * cw, head + (j // cols) * ch
            im = thumbs[k]
            if im is None:
                d.rectangle([x, y, x + thumb_w, y + th], outline=(200, 0, 0))
                d.text((x + 8, y + th / 2 - 8), "Sin imagen en este instante", fill=(200, 0, 0), font=f_small)
            else:
                page.paste(im, (x, y))
            s = samples[k]
            d.text((x, y + th + 3), f"#{k + 1}  " + (human_time(s.t) if s.t is not None else "foto"),
                   fill=(0, 0, 0), font=f_small)
            d.text((x, y + th + 21), s.label[:48], fill=(80, 80, 80), font=f_small)
        d.text((pad, H - 26), f"Visor Pericial · hoja de contactos · página {len(pages) + 1}", fill=(120, 120, 120),
               font=f_small)
        pages.append(page)
    out = Path(out)
    tmp = out.with_name(f".vp_{uuid.uuid4().hex[:8]}{out.suffix}")
    outs = []
    try:
        if fmt == "PDF":
            pages[0].save(tmp, "PDF", save_all=True, append_images=pages[1:], resolution=150)
            guard.check_dest(out, sources)
            os.replace(tmp, out)
            outs = [str(out)]
        else:
            for n, page in enumerate(pages, 1):
                dest = out if len(pages) == 1 else out.with_name(f"{out.stem}_p{n}{out.suffix}")
                dest = ops.unique_path(dest) if dest != out else dest
                guard.check_dest(dest, sources)
                t2 = dest.with_name(f".vp_{uuid.uuid4().hex[:8]}{dest.suffix}")
                if fmt == "JPEG":
                    page.save(t2, "JPEG", quality=90)
                else:
                    page.save(t2, "PNG")
                try:
                    guard.check_dest(dest, sources)
                    os.replace(t2, dest)
                finally:
                    t2.unlink(missing_ok=True)
                outs.append(str(dest))
    finally:
        tmp.unlink(missing_ok=True)
    if progress:
        progress(1.0)
    missing = sum(1 for im in thumbs if im is None)
    res = ops.Result(outs, ["Visor Pericial", "hoja de contactos", str(len(samples)), "muestras"])
    if missing:
        res.notes = f"{missing} muestra(s) sin imagen (instante fuera del vídeo o archivo dañado)."
    return res
