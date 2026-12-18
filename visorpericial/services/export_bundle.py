"""Publicación verificada de una imagen derivada: se escribe en un temporal exclusivo de la misma carpeta,
se reabre y comprueba (decodifica, dimensiones), se calcula su huella y solo entonces se renombra al
nombre definitivo de forma atómica. Si algo falla, no queda nada a medias ni se toca un archivo previo."""
from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field
from pathlib import Path

FORMATS = {"PNG": ".png", "TIFF": ".tiff", "JPG": ".jpg"}
BACKUP_PREFIX = ".vp_anterior_"


def recover(folder, recursive: bool = True) -> list[str]:
    """Recupera lo que dejó una publicación interrumpida (cierre forzado, corte de luz) entre apartar el archivo
    anterior y poner el nuevo en su sitio: si el destino falta, el anterior vuelve a su nombre. Si el destino
    existe, la copia anterior se deja como está (nunca se borra nada). Se llama al abrir un caso, cuando no
    hay trabajos en marcha. Devuelve los archivos restaurados."""
    restored = []
    folder = Path(folder)
    if not folder.is_dir():
        return restored
    it = folder.rglob(BACKUP_PREFIX + "*") if recursive else folder.glob(BACKUP_PREFIX + "*")
    for b in it:
        name = b.name[len(BACKUP_PREFIX):]
        if "__" not in name:
            continue
        target = b.with_name(name.split("__", 1)[1])
        if not target.exists():
            try:
                os.replace(b, target)
                restored.append(str(target))
            except OSError:
                pass
    return restored


@dataclass
class Published:
    path: str
    sha256: str
    size: tuple[int, int]
    checks: list[str] = field(default_factory=list)
    sidecar: str | None = None
    sanitized: bool = False


def save_image(img, tmp: Path, fmt: str, quality: int = 95):
    """`img`: imagen Pillow RGB. Sin metadatos del original (ni EXIF, ni GPS, ni miniatura)."""
    if fmt == "JPG":
        img.save(tmp, "JPEG", quality=int(quality), subsampling=0, optimize=True)
    elif fmt == "TIFF":
        img.save(tmp, "TIFF", compression="tiff_lzw")
    else:
        img.save(tmp, "PNG", optimize=False)


def publish(img, out: Path, fmt: str = "PNG", quality: int = 95, protect: list[str] | None = None,
            cancelled=None, verify=None, before_commit=None, sidecar=None, sanitize: bool = False) -> Published:
    """Prepara TODO en temporales privados de la misma carpeta y solo publica cuando todo está comprobado.

    `verify(tmp_path) -> list[str]`: comprobaciones sobre la copia reabierta (p. ej. cubiertas); lanza si falla.
    `before_commit()`: última comprobación del origen; lanza si cambió.
    `sidecar(digest, checks) -> str`: texto de la ficha .txt que acompaña a la imagen (se publica con ella).
    `sanitize`: quitar los metadatos de la copia ANTES de comprobarla y de calcular su huella, para que la ficha,
    el registro y el archivo publicado coincidan (revisión 0.11.0, R03: se limpiaba después de publicar y la
    huella del JPG ya no era la de la ficha).
    Si el destino ya existía, se conserva aparte hasta terminar y se restaura si algo falla: nunca queda un
    archivo público sin verificar ni se pierde el anterior."""
    from PIL import Image

    from ..hashing import sha256
    from . import guard
    out = Path(out)
    guard.check_dest(out, protect or [])
    out.parent.mkdir(parents=True, exist_ok=True)
    tok = uuid.uuid4().hex[:10]
    tmp = out.with_name(f".vp_{tok}{out.suffix}")
    side_tmp = side_dest = None
    backup = None
    checks = []
    committed = False
    try:
        save_image(img, tmp, fmt, quality)
        if sanitize:
            from ..operations import _sanitize_image
            _sanitize_image(tmp)
            checks.append("metadatos eliminados antes de calcular la huella")
        if cancelled and cancelled():
            raise RuntimeError("Operación cancelada")
        with Image.open(tmp) as chk:
            chk.load()
            if chk.size != img.size:
                raise RuntimeError(f"La copia escrita mide {chk.size} y debía medir {img.size}.")
        checks.append("archivo reabierto y decodificado")
        checks.append(f"dimensiones {img.size[0]}×{img.size[1]} comprobadas")
        digest = sha256(str(tmp))
        if verify is not None:
            checks += list(verify(str(tmp)) or [])
        if sha256(str(tmp)) != digest:
            raise RuntimeError("La copia preparada cambió durante las comprobaciones.")
        checks.append("huella SHA-256 del resultado comprobada antes y después de publicar")
        if sidecar is not None:
            from ..operations import unique_path
            side_dest = unique_path(Path(str(out) + ".txt"))
            guard.check_dest(side_dest, protect or [])
            side_tmp = side_dest.with_name(f".vp_{tok}.txt")
            side_tmp.write_text(sidecar(digest, list(checks)), encoding="utf-8")
        if cancelled and cancelled():
            raise RuntimeError("Operación cancelada")
        if before_commit is not None:
            before_commit()
        guard.check_dest(out, protect or [])
        if out.exists():
            # el nombre de la copia lleva el destino: si el programa se interrumpe entre los dos cambios de nombre,
            # `recover` sabe a qué archivo devolverla (A05)
            backup = out.with_name(f"{BACKUP_PREFIX}{tok}__{out.name}")
            os.replace(out, backup)
        os.replace(tmp, out)
        committed = True
        if sha256(str(out)) != digest:
            raise RuntimeError("La huella del archivo publicado no coincide con la comprobada.")
        if side_tmp is not None:
            os.replace(side_tmp, side_dest)
    except BaseException:
        if committed:
            Path(out).unlink(missing_ok=True)
        if backup is not None and backup.exists():
            os.replace(backup, out)  # el destino anterior vuelve intacto
        raise
    finally:
        tmp.unlink(missing_ok=True)
        if side_tmp is not None:
            side_tmp.unlink(missing_ok=True)
    if backup is not None:
        backup.unlink(missing_ok=True)
    pub = Published(str(out), digest, img.size, checks)
    pub.sanitized = bool(sanitize)
    pub.sidecar = str(side_dest) if side_dest is not None else None
    return pub


def verify_cover(img_path: str, boxes: list[tuple[int, int, int, int]], colors: list[tuple[int, int, int]],
                 repaint=None, tol: int = 2, shapes: list | None = None) -> list[int]:
    """Comprobación de «Compartir protegido»: reabre la copia y verifica que cada cubierta opaca tapa el 100 %
    de su zona, bordes incluidos. Las marcas pueden ir encima: `repaint(img)` vuelve a pintarlas sobre una
    copia donde la zona se ha rellenado con su color; dentro de cada zona ambas deben coincidir píxel a píxel
    (si debajo hubiera quedado algo de la imagen, no coincidirían).

    `shapes[i]` (máscara L o None = toda la caja) limita la comprobación a la forma: para las elipses es una
    referencia geométrica calculada aparte de la máscara que pinta. Un píxel de la zona i puede llevar su
    color o el de una cubierta POSTERIOR que lo tape (solapes de cubiertas de distinto color). Devuelve las
    zonas que fallan."""
    from PIL import Image, ImageChops
    bad = []
    with Image.open(img_path) as im:
        im = im.convert("RGB")
        shapes = shapes or [None] * len(boxes)
        refs: dict[int, Image.Image] = {}

        def diff_with(j: int) -> Image.Image:
            """Diferencia (máximo de los tres canales) entre la copia y «la cubierta j encima» en toda la
            imagen; 255 fuera de la caja j (allí la cubierta j no puede explicar nada)."""
            if j not in refs:
                ref = im.copy()
                ref.paste(colors[j], boxes[j])
                if repaint is not None:
                    ref = repaint(ref).convert("RGB")
                r, g, b = ImageChops.difference(im, ref).split()
                d = ImageChops.lighter(ImageChops.lighter(r, g), b)
                out = Image.new("L", im.size, 255)
                if shapes[j] is None:
                    out.paste(d.crop(boxes[j]), boxes[j][:2])
                else:
                    # la cubierta j solo explica los píxeles de SU forma (revisión 0.11.0, R06: el color de una
                    # elipse se aceptaba en las esquinas de su caja, fuera de la elipse). Se admite 1 px de borde
                    # para el suavizado del trazo; fuera de eso, 255
                    from PIL import ImageFilter
                    m = shapes[j].convert("L").point(lambda v: 255 if v > 127 else 0).filter(ImageFilter.MaxFilter(3))
                    out.paste(d.crop(boxes[j]), boxes[j][:2], m)
                refs[j] = out
            return refs[j]

        def overlaps(a, b) -> bool:
            return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]

        for i, box in enumerate(boxes):
            diff = diff_with(i).crop(box)
            for j in range(i + 1, len(boxes)):
                if overlaps(box, boxes[j]):
                    diff = ImageChops.darker(diff, diff_with(j).crop(box))
            if shapes[i] is not None:  # solo dentro de la forma
                diff = ImageChops.multiply(diff, shapes[i])
            if diff.getextrema()[1] > tol:
                bad.append(i)
    return bad
