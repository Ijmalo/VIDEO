"""Preguntar siempre dónde guardar lo que se exporta. Por defecto se propone la carpeta del caso."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QMessageBox, QWidget

from .. import operations as ops

_FILTERS = {
    ".mp4": "Vídeo MP4", ".mov": "Vídeo QuickTime", ".mkv": "Vídeo Matroska", ".m4v": "Vídeo M4V",
    ".avi": "Vídeo AVI", ".ts": "MPEG-TS", ".mxf": "MXF", ".webm": "WebM", ".gif": "GIF animado",
    ".png": "Imagen PNG", ".jpg": "Imagen JPEG", ".jpeg": "Imagen JPEG", ".tif": "Imagen TIFF", ".tiff": "Imagen TIFF",
    ".webp": "Imagen WebP", ".jxl": "Imagen JPEG XL", ".bmp": "Imagen BMP", ".csv": "CSV", ".pdf": "PDF",
    ".wav": "Audio WAV", ".flac": "Audio FLAC", ".mp3": "Audio MP3", ".m4a": "Audio AAC", ".srt": "Subtítulos SRT",
}


def _is_protected(p: Path, protected: list[str | None]) -> bool:
    """¿Es `p` uno de los originales? Se compara la identidad del archivo en disco, no solo la ruta:
    así también se detectan enlaces físicos o simbólicos y mayúsculas distintas."""
    import os
    for o in protected:
        if o:
            try:
                if p.resolve() == Path(o).resolve():
                    return True
                if p.exists() and Path(o).exists() and os.path.samefile(p, o):
                    return True
            except OSError:
                pass
    return False


def ask_file(parent: QWidget | None, default: Path, title: str = "Guardar como",
             protected: list[str | None] | None = None) -> Path | None:
    """Diálogo «Guardar como» con un nombre propuesto. Devuelve None si se cancela.
    Nunca permite escribir encima de un original (los de `protected`)."""
    default = Path(default)
    default.parent.mkdir(parents=True, exist_ok=True)
    ext = default.suffix.lower()
    filt = f"{_FILTERS.get(ext, ext[1:].upper())} (*{ext})" if ext else ""
    start = str(ops.unique_path(default))
    while True:
        f, _ = QFileDialog.getSaveFileName(parent, title, start, filt)
        if not f:
            return None
        p = Path(f)
        if ext and p.suffix.lower() != ext:
            p = p.with_name(p.name + ext)
        if _is_protected(p, protected or []):
            QMessageBox.warning(parent, title, "Ese es el archivo original: no se puede escribir encima. "
                                               "Elija otro nombre o carpeta.")
            start = str(ops.unique_path(default))
            continue
        return p


def ask_dir(parent: QWidget | None, default: Path, title: str = "¿En qué carpeta guardar?") -> Path | None:
    """Elegir carpeta (para exportaciones de varios archivos). Devuelve None si se cancela."""
    default = Path(default)
    default.mkdir(parents=True, exist_ok=True)
    d = QFileDialog.getExistingDirectory(parent, title, str(default))
    return Path(d) if d else None
