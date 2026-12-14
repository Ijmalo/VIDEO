"""Huellas digitales de archivos (SHA-256 y MD5). El archivo se abre solo en lectura."""
from __future__ import annotations

import hashlib
import os
from typing import Callable

CHUNK = 4 * 1024 * 1024


def file_hashes(path: str, progress: Callable[[float], None] | None = None,
                cancelled: Callable[[], bool] | None = None) -> dict[str, str] | None:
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
    return {"sha256": sha.hexdigest(), "md5": md5.hexdigest()}


def sha256(path: str) -> str:
    h = file_hashes(path)
    return h["sha256"] if h else ""
