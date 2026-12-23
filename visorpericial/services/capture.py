"""Selección inmutable de lo que se va a marcar (foto o fotograma) y obtención de la base sin pérdida.

La selección se fija UNA vez, al pulsar «Anotar», con copias de todos los datos (origen, firma,
huella si ya existe, pista, ordinal, PTS, repetidos, estado del índice, giro, ajustes y zona visible).
Nada de lo que pase después en el visor (otro archivo, otro fotograma, análisis que termina) la cambia."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from pathlib import Path

from .. import operations as ops
from . import aspect


@dataclass(frozen=True)
class Selection:
    kind: str                       # "photo" | "video"
    src: str
    sig: str | None
    sha: str | None                 # puede llegar después (se calcula en la preparación)
    case_root: str
    session: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    # vídeo
    stream_index: int | None = None
    ordinal: int | None = None
    t: float | None = None          # tiempo relativo al inicio (s)
    pts: float | None = None        # PTS absoluto como lo da ffprobe (s)
    gap: float = 0.0
    tie_skip: int = 0
    index_exact: bool = False
    linear: bool = False
    total: int = 0
    # vista
    rotation: int = 0
    filters: tuple[str, ...] = ()   # correcciones del visor (FFmpeg), en orden; sin el giro
    adj_desc: str = ""
    size: tuple[int, int] | None = None   # vídeo: tamaño con la proporción corregida (services/aspect.py)
    size_desc: str = ""
    visible: tuple[float, float, float, float] | None = None   # zona visible (imagen girada)
    view_path: str | None = None    # foto: copia de vista (ya orientada) o el original
    reduced: bool = False           # foto: la vista es una copia reducida

    def label(self) -> str:
        if self.kind == "video":
            return f"{Path(self.src).name} · fotograma {self.ordinal}"
        return Path(self.src).name

    def key(self, legacy: bool = False) -> str:
        """Clave del borrador: caso + archivo + pista + fotograma concreto. El mismo archivo en dos casos tiene
        borradores distintos. `legacy`: clave de las versiones anteriores (sin el caso), solo para recuperar."""
        import hashlib
        base = f"{Path(self.src).resolve()}|{self.ordinal if self.kind == 'video' else ''}|{self.stream_index}"
        if not legacy:
            try:
                root = str(Path(self.case_root).resolve())
            except (OSError, TypeError):
                root = str(self.case_root)
            base = f"caso={root}|" + base
        return hashlib.sha1(base.encode("utf-8")).hexdigest()[:20]

    def frame_dict(self) -> dict | None:
        if self.kind != "video":
            return None
        return {"stream_index": self.stream_index, "ordinal": self.ordinal, "relative_seconds": self.t,
                "pts_seconds": self.pts, "pts_ticks": None, "time_base": None, "tie_ordinal": self.tie_skip,
                "index": "exacto" if self.index_exact else "provisional",
                "time_origin": "PTS del contenedor (ffprobe)" if not self.linear else "orden de decodificación"}


@dataclass
class Capture:
    raw: str        # base sin correcciones (canónica: orientada, sin giro manual)
    corrected: str  # base con las correcciones del visor (misma geometría)
    width: int
    height: int
    sha: str | None
    notes: list[str] = field(default_factory=list)


class SourceMismatch(RuntimeError):
    pass


def _mismatch(expected: str, got: str):
    raise SourceMismatch("El contenido del archivo de origen ya no es el que se abrió: su huella SHA-256 no coincide "
                         f"con la registrada ({expected[:12]}… frente a {got[:12]}…), aunque conserve tamaño y fecha. "
                         "No se ha preparado nada; vuelva a abrir el archivo para trabajar con la versión actual.")


def verify_source(src: str, sig: str | None, expected_sha: str | None, progress=None, cancelled=None) -> str:
    """Huella COMPLETA del origen, comparada con la esperada. Se usa al preparar y antes de publicar."""
    from ..hashing import sha256_stable
    ops.check_source(src, sig)
    got = sha256_stable(src, progress, cancelled)
    if expected_sha and got != expected_sha:
        _mismatch(expected_sha, got)
    return got


def capture(sel: Selection, work: Path, progress=None, cancelled=None) -> Capture:
    """Trabajo en segundo plano: extrae la base sin pérdida (PNG) y su versión corregida.

    La base queda ligada a una versión concreta del origen: las fotos se decodifican desde una instantánea
    privada cuyos bytes son los que se resumen en la huella; en vídeo se calcula la huella completa antes de
    extraer y se comprueba la firma al terminar (y de nuevo la huella antes de publicar)."""
    import hashlib

    from PIL import Image
    work.mkdir(parents=True, exist_ok=True)
    ops.check_source(sel.src, sel.sig)
    notes: list[str] = []
    stem = f"{sel.session}"
    if sel.kind == "video":
        sha = verify_source(sel.src, sel.sig, sel.sha,
                            (lambda v: progress(v * 0.6)) if progress else None, cancelled)
        raw = work / f"{stem}_base.png"
        square = aspect.filters(sel.size)  # se marca sobre la imagen como se ve, no estrechada (0.15.0)
        ops.export_frame(sel.src, raw, sel.t, sel.gap, sel.stream_index, square, skip=sel.tie_skip,
                         ordinal=sel.ordinal, linear=sel.linear)
        if sel.size:
            notes.append(sel.size_desc[:1].upper() + sel.size_desc[1:] + ".")
        if ops.is_hdr(sel.src, sel.stream_index):
            notes.append(ops.hdr_note(sel.src, sel.stream_index))
        corr = raw
        if sel.filters:
            corr = work / f"{stem}_corregida.png"
            ops.export_frame(sel.src, corr, sel.t, sel.gap, sel.stream_index, list(sel.filters) + square,
                             skip=sel.tie_skip,
                             ordinal=sel.ordinal, linear=sel.linear)
            if any(f.startswith(("bwdif", "yadif")) for f in sel.filters):
                notes.append("Desentrelazado calculado por FFmpeg a partir del vídeo (no sobre la imagen suelta).")
    else:
        # instantánea privada: se decodifica exactamente lo que se resume en la huella
        data = Path(sel.src).read_bytes()
        ops.check_source(sel.src, sel.sig)
        sha = hashlib.sha256(data).hexdigest()
        if sel.sha and sha != sel.sha:
            _mismatch(sel.sha, sha)
        snap = work / f"{stem}_origen{Path(sel.src).suffix.lower()}"
        snap.write_bytes(data)
        del data
        try:
            base = ops.full_res_view(str(snap), work) if sel.reduced else str(snap)
            raw = work / f"{stem}_base.png"
            img = ops.open_image(str(base))
            from PIL import ImageOps
            if str(base) == str(snap):
                img = ImageOps.exif_transpose(img)  # la orientación del origen se aplica UNA sola vez
            if img.info.get("vp_aviso"):
                notes.append(img.info["vp_aviso"])
            if img.mode not in ("RGB", "RGBA", "L"):
                notes.append(f"La foto ({img.mode}) se convierte a RGB de 8 bits para marcarla.")
            if img.mode == "RGBA":
                notes.append("La transparencia de la foto no se conserva en la copia con marcas.")
            if getattr(img, "bits", 8) and getattr(img, "bits", 8) > 8:
                notes.append("La profundidad de color se reduce a 8 bits por canal.")
            img.convert("RGB").save(raw, "PNG")
            if str(base) != str(snap):
                Path(str(base)).unlink(missing_ok=True)
        finally:
            snap.unlink(missing_ok=True)
        corr = raw
        if sel.filters:
            corr = work / f"{stem}_corregida.png"
            ops.export_image_view(str(raw), corr, list(sel.filters), 0, None, progress, cancelled)
    a, b = Image.open(raw), Image.open(corr)
    try:
        if a.size != b.size:
            raise RuntimeError("La imagen corregida no tiene el mismo tamaño que la base; no se puede marcar.")
        w, h = a.size
    finally:
        a.close()
        b.close()
    ops.check_source(sel.src, sel.sig)  # el original no ha cambiado mientras se preparaba
    return Capture(str(raw), str(corr), w, h, sha, notes)
