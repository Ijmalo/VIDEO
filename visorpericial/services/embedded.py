"""Lo que una foto lleva dentro además de la imagen que se ve (0.14.0).

- Foto en movimiento de Samsung, Google, Xiaomi…: un vídeo MP4 pegado dentro del JPG o del HEIC.
- Live Photo de iPhone: el vídeo va en un archivo .MOV aparte, con el mismo nombre que la foto.
- Varias imágenes en un archivo: ráfagas y fotos espaciales en HEIC, pares de MPO, páginas de TIFF.
- Mapa de profundidad del modo retrato de iPhone (HEIC).

Todo se copia tal cual (el vídeo, byte a byte); el original no se toca."""
from __future__ import annotations

import mmap
import struct
from dataclasses import dataclass, field
from pathlib import Path

_BOXES = {b"ftyp", b"moov", b"mdat", b"free", b"skip", b"wide", b"uuid", b"udta", b"meta", b"moof", b"mfra", b"sidx", b"pdin"}
_IMAGE_BRANDS = (b"heic", b"heix", b"heim", b"heis", b"hevc", b"hevx", b"mif1", b"msf1", b"avif", b"avis", b"crx ")
MOTION_EXTS = {".jpg", ".jpeg", ".heic", ".heif", ".hif", ".mp"}
MULTI_EXTS = {".heic", ".heif", ".hif", ".avif", ".mpo", ".tif", ".tiff", ".jpg", ".jpeg", ".insp"}
MAX_IMAGES = 200


@dataclass
class Contents:
    video: tuple[int, int] | None = None     # posición y longitud del vídeo dentro de la foto
    live: str | None = None                  # .MOV de la Live Photo
    images: int = 1
    depth: int = 0
    notes: list[str] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.video or self.live or self.images > 1 or self.depth)


def _mp4_length(d, p: int) -> int:
    """Longitud del MP4 que empieza en p recorriendo sus cajas; 0 si no es un MP4 con vídeo de verdad."""
    q, seen = p, set()
    while q + 8 <= len(d):
        size, kind = struct.unpack_from(">I4s", d, q)
        if kind not in _BOXES:
            break
        if size == 1 and q + 16 <= len(d):
            size = struct.unpack_from(">Q", d, q + 8)[0]
        elif size == 0:
            size = len(d) - q
        if size < 8 or q + size > len(d):
            break
        seen.add(kind)
        q += size
    return q - p if b"moov" in seen else 0


def find_video(path: str) -> tuple[int, int] | None:
    try:
        with open(path, "rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as d:
            p = d.find(b"ftyp", 16)  # el «ftyp» del propio HEIC está en el byte 4
            while p >= 0:
                size = struct.unpack_from(">I", d, p - 4)[0]
                if 12 <= size <= 256 and d[p + 4:p + 8] not in _IMAGE_BRANDS:
                    n = _mp4_length(d, p - 4)
                    if n:
                        return p - 4, n
                p = d.find(b"ftyp", p + 4)
    except (OSError, ValueError, struct.error):
        pass
    return None


def find_live(path: str) -> str | None:
    """El .MOV de una Live Photo: mismo nombre y misma carpeta."""
    p = Path(path)
    if p.suffix.lower() not in (".heic", ".heif", ".jpg", ".jpeg"):
        return None
    for ext in (".MOV", ".mov"):
        q = p.with_suffix(ext)
        if q.is_file():
            return str(q)
    return None


def _open(path: str):
    from .. import operations as ops
    return ops.open_image(path)


def inspect(path: str) -> Contents:
    ext = Path(path).suffix.lower()
    c = Contents(live=find_live(path))
    if ext in MOTION_EXTS:
        c.video = find_video(path)
    if ext in MULTI_EXTS:
        try:
            with _open(path) as im:
                c.images = int(getattr(im, "n_frames", 1) or 1)
                c.depth = len(im.info.get("depth_images") or [])
        except Exception as e:  # noqa: BLE001
            c.notes.append(f"No se han podido leer las imágenes: {e}")
    return c


def extract(path: str, out_dir: Path, what: Contents, progress=None, cancelled=None):
    """Copia a `out_dir` el vídeo incrustado (idéntico), y cada imagen y mapa de profundidad en PNG."""
    from PIL import ImageOps

    from .. import operations as ops
    from . import guard
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem, outs, notes = Path(path).stem, [], list(what.notes)
    total = max(1, min(what.images, MAX_IMAGES) + what.depth)

    def dest(tail: str) -> Path:
        p = ops.unique_path(out_dir / f"{stem}{tail}")
        guard.check_dest(p, [path])
        return p
    try:
        if what.video:
            a, n = what.video
            p = dest("_video.mp4")
            with open(path, "rb") as fh, open(p, "xb") as out:
                outs.append(str(p))
                fh.seek(a)
                while n:
                    chunk = fh.read(min(n, 4 << 20))
                    if not chunk:
                        raise RuntimeError("La foto se ha cortado mientras se leía el vídeo.")
                    out.write(chunk)
                    n -= len(chunk)
        if what.images > 1 or what.depth:
            with _open(path) as im:
                if what.images > MAX_IMAGES:
                    notes.append(f"El archivo tiene {what.images} imágenes: se han copiado las primeras {MAX_IMAGES}.")
                for k in range(min(what.images, MAX_IMAGES) if what.images > 1 else 0):
                    if cancelled and cancelled():
                        raise RuntimeError("Operación cancelada")
                    try:
                        im.seek(k)
                        pic = ImageOps.exif_transpose(im) or im
                        pic.load()
                    except Exception as e:  # noqa: BLE001  (una imagen dañada no impide sacar las demás)
                        notes.append(f"La imagen {k + 1} no se ha podido leer: {e}")
                        continue
                    if pic.mode not in ("RGB", "RGBA", "L", "LA", "P", "1", "I;16"):
                        pic = pic.convert("RGB")
                    icc = im.info.get("icc_profile")
                    p = dest(f"_imagen{k + 1:02d}.png")
                    outs.append(str(p))
                    pic.save(p, "PNG", compress_level=3, **({"icc_profile": icc} if icc else {}))
                    if progress:
                        progress((k + 1) / total)
                im.seek(0)
                for k, dep in enumerate(im.info.get("depth_images") or []):
                    p = dest(f"_profundidad{k + 1:02d}.png")
                    outs.append(str(p))
                    dep.to_pillow().save(p, "PNG")
        if not outs:
            raise RuntimeError("No se ha podido extraer nada.\n" + "\n".join(notes))
    except BaseException:
        for o in outs:
            Path(o).unlink(missing_ok=True)
        raise
    return ops.Result(outs, ["Visor Pericial", "extraer contenido de la foto", path], "\n".join(notes))
