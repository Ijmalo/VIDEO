"""Publicación verificada de una imagen derivada: se escribe en un temporal exclusivo de la misma carpeta,
se reabre y comprueba (decodifica, dimensiones), se calcula su huella y solo entonces se renombra al
nombre definitivo de forma atómica. Si algo falla, no queda nada a medias ni se toca un archivo previo."""
from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field
from pathlib import Path

FORMATS = {"PNG": ".png", "TIFF": ".tiff", "JPG": ".jpg"}


@dataclass
class Published:
    path: str
    sha256: str
    size: tuple[int, int]
    checks: list[str] = field(default_factory=list)


def save_image(img, tmp: Path, fmt: str, quality: int = 95):
    """`img`: imagen Pillow RGB. Sin metadatos del original (ni EXIF, ni GPS, ni miniatura)."""
    if fmt == "JPG":
        img.save(tmp, "JPEG", quality=int(quality), subsampling=0, optimize=True)
    elif fmt == "TIFF":
        img.save(tmp, "TIFF", compression="tiff_lzw")
    else:
        img.save(tmp, "PNG", optimize=False)


def publish(img, out: Path, fmt: str = "PNG", quality: int = 95, protect: list[str] | None = None,
            cancelled=None) -> Published:
    from PIL import Image

    from ..hashing import sha256
    out = Path(out)
    for p in protect or []:
        try:
            if p and Path(p).exists() and out.exists() and os.path.samefile(p, out):
                raise RuntimeError("El destino es el archivo original: no se puede escribir encima.")
        except FileNotFoundError:
            pass
        if p and Path(p).resolve() == out.resolve():
            raise RuntimeError("El destino es el archivo original: no se puede escribir encima.")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(f".vp_{uuid.uuid4().hex[:10]}{out.suffix}")
    checks = []
    try:
        save_image(img, tmp, fmt, quality)
        if cancelled and cancelled():
            raise RuntimeError("Operación cancelada")
        with Image.open(tmp) as chk:
            chk.load()
            if chk.size != img.size:
                raise RuntimeError(f"La copia escrita mide {chk.size} y debía medir {img.size}.")
        checks.append("archivo reabierto y decodificado")
        checks.append(f"dimensiones {img.size[0]}×{img.size[1]} comprobadas")
        digest = sha256(str(tmp))
        os.replace(tmp, out)
        if sha256(str(out)) != digest:
            raise RuntimeError("La huella del archivo publicado no coincide con la comprobada.")
        checks.append("huella SHA-256 del resultado comprobada tras publicar")
    finally:
        tmp.unlink(missing_ok=True)
    return Published(str(out), digest, img.size, checks)


def verify_cover(img_path: str, boxes: list[tuple[int, int, int, int]], colors: list[tuple[int, int, int]],
                 repaint=None, tol: int = 2) -> list[int]:
    """Comprobación de «Compartir protegido»: reabre la copia y verifica que cada cubierta opaca tapa el 100 %
    de su zona, bordes incluidos. Las marcas pueden ir encima: `repaint(img)` vuelve a pintarlas sobre una
    copia donde las zonas se han rellenado con su color; dentro de cada zona ambas deben coincidir píxel a
    píxel (si debajo hubiera quedado algo de la imagen, no coincidirían). Devuelve las zonas que fallan."""
    from PIL import Image, ImageChops
    bad = []
    with Image.open(img_path) as im:
        im = im.convert("RGB")
        ref = im.copy()
        for box, col in zip(boxes, colors):
            ref.paste(col, box)
        if repaint is not None:
            ref = repaint(ref).convert("RGB")
        for i, box in enumerate(boxes):
            diff = ImageChops.difference(im.crop(box), ref.crop(box)).getextrema()
            if any(hi > tol for _lo, hi in diff):
                bad.append(i)
    return bad
