"""Huellas digitales de archivos (SHA-256 y MD5). El archivo se abre solo en lectura."""
from __future__ import annotations

import hashlib
import os
from typing import Callable

CHUNK = 4 * 1024 * 1024


def file_sig(path: str) -> str | None:
    """Firma rápida del contenido en disco (tamaño y fecha de modificación). Si cambia, el archivo se ha
    sustituido o modificado y nada de lo calculado antes (huella, índice, análisis) le corresponde ya."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return f"{st.st_size}:{st.st_mtime_ns}"


def file_hashes(path: str, progress: Callable[[float], None] | None = None,
                cancelled: Callable[[], bool] | None = None) -> dict[str, str] | None:
    sig = file_sig(path)
    size = os.path.getsize(path) or 1
    sha = hashlib.sha256()
    md5 = hashlib.md5()
    done = 0
    with open(path, "rb") as f:  # solo lectura
        while True:
            if cancelled and cancelled():
                return None
            buf = f.read(CHUNK)
            if not buf:
                break
            sha.update(buf)
            md5.update(buf)
            done += len(buf)
            if progress:
                progress(done / size)
    after = file_sig(path)
    # si el archivo cambió mientras se leía, la huella no corresponde a ninguna versión concreta
    return {"sha256": sha.hexdigest(), "md5": md5.hexdigest(), "sig": sig if sig == after else None}


def sha256(path: str) -> str:
    h = file_hashes(path)
    return h["sha256"] if h else ""


def sha256_stable(path: str, progress=None, cancelled=None) -> str:
    """SHA-256 completo de una versión concreta del archivo (falla si cambia mientras se lee o se cancela)."""
    sig = file_sig(path)
    h = hashlib.sha256()
    size = os.path.getsize(path) or 1
    done = 0
    with open(path, "rb") as f:
        while True:
            if cancelled and cancelled():
                raise RuntimeError("Operación cancelada")
            buf = f.read(CHUNK)
            if not buf:
                break
            h.update(buf)
            done += len(buf)
            if progress:
                progress(done / size)
    if file_sig(path) != sig:
        raise RuntimeError("El archivo de origen cambió mientras se calculaba su huella.")
    return h.hexdigest()
