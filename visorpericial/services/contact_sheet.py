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
    stream_index: int | None = None   # pista de vídeo (la misma que muestra el visor); None = la principal
    sar: str = ""                     # forma del píxel si se eligió otra proporción; «» = la que indica el vídeo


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
    # alto según la proporción con la que se ve, no según los píxeles guardados: salían estrechadas (0.15.0)
    shape = ([f"setsar={s.sar}"] if s.sar else []) + [f"scale={width}:trunc({width}/dar/2)*2", "setsar=1"]
    seek, trim = ops.decode_seek(s.src, s.t, s.stream_index)  # exacto también en TS, MTS, MPG y VOB (0.15.2)
    shape = trim + shape
    cmd = [tools.ffmpeg(), "-v", "error", *seek, "-i", s.src, "-map", ops.vsel(s.src, s.stream_index),
           "-frames:v", "1",
           "-vf", ",".join(shape + ops.hdr_filters(s.src, s.stream_index)), "-f", "image2pipe", "-c:v", "png", "-"]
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
    # Memoria acotada: las miniaturas se extraen y se componen página a página (nunca todas a la vez) y el PDF
    # se escribe añadiendo cada página al archivo temporal.
    th = int(thumb_w * 9 / 16)
    for s0 in samples[:8]:  # altura de celda: la de las primeras miniaturas que se puedan leer
        try:
            im0 = _thumb(s0, thumb_w)
        except Exception:
            im0 = None
        if im0 is not None:
            th = min(im0.height, thumb_w * 2)
            im0.close()
            break
    cap_h, pad, head = 46, 10, 70
    cw, ch = thumb_w + pad, th + cap_h + pad
    rows_per_page = max(1, int(1600 // ch)) if fmt == "PDF" else max(1, 12000 // ch)
    per_page = rows_per_page * cols
    f_small, f_head = _font(13), _font(18)
    out = Path(out)
    tmp = out.with_name(f".vp_{uuid.uuid4().hex[:8]}{out.suffix}")
    outs, temps, missing, per_src = [], [], 0, {}
    ready: list[tuple[Path, Path]] = []
    npages = math.ceil(len(samples) / per_page)
    try:
        for pn, p0 in enumerate(range(0, len(samples), per_page), 1):
            chunk = list(range(p0, min(len(samples), p0 + per_page)))
            rows = math.ceil(len(chunk) / cols)
            W, H = cols * cw + pad, head + rows * ch + 40
            page = Image.new("RGB", (W, H), (255, 255, 255))
            d = ImageDraw.Draw(page)
            d.text((pad, 10), title, fill=(0, 0, 0), font=f_head)
            d.text((pad, 36), note, fill=(150, 30, 30), font=f_small)
            # las miniaturas de la página se sacan en paralelo (hasta 4 procesos a la vez): antes, una detrás
            # de otra, una hoja de 600 muestras eran 600 arranques de FFmpeg en serie (auditoría 0.11.1, R-04)
            def grab(k):
                if cancelled and cancelled():
                    return None
                try:
                    return _thumb(samples[k], thumb_w)
                except Exception:
                    return None
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=max(1, min(4, os.cpu_count() or 1))) as pool:
                thumbs = list(pool.map(grab, chunk))
            for j, k in enumerate(chunk):
                if cancelled and cancelled():
                    raise RuntimeError("Operación cancelada")
                s = samples[k]
                im = thumbs[j]
                if im is not None and im.height > th:
                    im.thumbnail((thumb_w, th))  # se reduce entera (nunca se recorta)
                ps = per_src.setdefault(s.src, {"archivo": s.src, "muestras": 0, "sin_imagen": 0,
                                                "pista": s.stream_index})
                ps["muestras"] += 1
                x, y = pad + (j % cols) * cw, head + (j // cols) * ch
                if im is None:
                    missing += 1
                    ps["sin_imagen"] += 1
                    d.rectangle([x, y, x + thumb_w, y + th], outline=(200, 0, 0))
                    d.text((x + 8, y + th / 2 - 8), "Sin imagen en este instante", fill=(200, 0, 0), font=f_small)
                else:
                    page.paste(im, (x, y))
                    im.close()
                d.text((x, y + th + 3), f"#{k + 1}  " + (human_time(s.t) if s.t is not None else "foto"),
                       fill=(0, 0, 0), font=f_small)
                d.text((x, y + th + 21), s.label[:48], fill=(80, 80, 80), font=f_small)
                if progress:
                    progress((k + 1) / len(samples) * 0.95)
            d.text((pad, H - 26), f"Visor Pericial · hoja de contactos · página {pn} de {npages}",
                   fill=(120, 120, 120), font=f_small)
            if fmt == "PDF":
                page.save(tmp, "PDF", resolution=150, append=pn > 1)
            else:
                dest = out if npages == 1 else out.with_name(f"{out.stem}_p{pn}{out.suffix}")
                dest = ops.unique_path(dest) if dest != out else dest
                guard.check_dest(dest, sources)
                t2 = dest.with_name(f".vp_{uuid.uuid4().hex[:8]}{dest.suffix}")
                temps.append(t2)
                if fmt == "JPEG":
                    page.save(t2, "JPEG", quality=90)
                else:
                    page.save(t2, "PNG")
                ready.append((t2, dest))  # se publica al final, todas juntas (A05)
            page.close()
        # Nada se publica hasta tener TODAS las páginas: si se cancela antes, no queda ninguna página suelta
        # sin su asiento en el registro (auditoría 0.10.1, A05).
        if cancelled and cancelled():
            raise RuntimeError("Operación cancelada")
        if fmt == "PDF":
            guard.check_dest(out, sources)
            os.replace(tmp, out)
            outs = [str(out)]
        else:
            for t2, dest in ready:
                guard.check_dest(dest, sources)
            # todas o ninguna (revisión 0.11.0, R05): si falla la publicación de una página, se retiran las ya
            # publicadas por ESTA operación y vuelven los archivos que había antes con esos nombres
            published, backups = [], []
            try:
                for t2, dest in ready:
                    if dest.exists():
                        bk = dest.with_name(f".vp_bk_{uuid.uuid4().hex[:8]}__{dest.name}")
                        os.replace(dest, bk)
                        backups.append((bk, dest))
                    os.replace(t2, dest)
                    published.append(dest)
            except BaseException:
                for d in published:
                    d.unlink(missing_ok=True)
                for bk, d in backups:
                    os.replace(bk, d)
                raise
            for bk, _d in backups:
                bk.unlink(missing_ok=True)
            outs += [str(d) for _t, d in ready]
    finally:
        tmp.unlink(missing_ok=True)
        for t2 in temps:
            t2.unlink(missing_ok=True)
    if progress:
        progress(1.0)
    res = ops.Result(outs, ["Visor Pericial", "hoja de contactos", str(len(samples)), "muestras"])
    res.sources = list(per_src.values())
    if missing:
        res.notes = f"{missing} muestra(s) sin imagen (instante fuera del vídeo o archivo dañado)."
    return res
