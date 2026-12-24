"""Caché en disco de índices y análisis, por versión del archivo de origen y del algoritmo.

La clave combina la ruta, el tamaño, la fecha de modificación y una «huella de muestra» (SHA-256 de
tres trozos del archivo: inicio, mitad y final). Sirve SOLO para no repetir trabajo al volver a abrir
un archivo: nunca sustituye a la huella SHA-256 completa, que es la que vale como evidencia. Se puede
desactivar, consultar su tamaño y vaciar desde las preferencias."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import asdict
from pathlib import Path

SAMPLE = 256 * 1024
# cambiar estos números invalida lo guardado con versiones anteriores del algoritmo
ALGO = {"paquetes": 2, "analisis": 4}
ENABLED = True


def cache_dir() -> Path:
    from ..paths import config_dir
    d = config_dir() / "cache" / "indices"
    d.mkdir(parents=True, exist_ok=True)
    return d


def sample_fingerprint(path: str) -> str | None:
    """Huella rápida: tamaño, fecha y tres muestras del contenido. Lee como mucho 768 KB."""
    try:
        st = os.stat(path)
        h = hashlib.sha256(f"{st.st_size}:{st.st_mtime_ns}".encode())
        with open(path, "rb") as f:
            for pos in (0, max(0, st.st_size // 2 - SAMPLE // 2), max(0, st.st_size - SAMPLE)):
                f.seek(pos)
                h.update(f.read(SAMPLE))
        return h.hexdigest()
    except OSError:
        return None


def _key(kind: str, path: str, fp: str) -> Path:
    k = hashlib.sha256(f"{kind}|{ALGO[kind]}|{os.path.abspath(path)}|{fp}".encode()).hexdigest()[:40]
    return cache_dir() / f"{kind}_{k}.json"


def load(kind: str, path: str, fp: str | None) -> dict | None:
    if not ENABLED or not fp:
        return None
    p = _key(kind, path, fp)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if data.get("algo") != ALGO[kind] or data.get("fp") != fp:
            return None
        os.utime(p)  # uso reciente (para recortar la caché por antigüedad)
        return data.get("data")
    except (OSError, ValueError):
        return None


def save(kind: str, path: str, fp: str | None, data: dict) -> None:
    if not ENABLED or not fp:
        return
    p = _key(kind, path, fp)
    try:
        fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".tmp_", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"algo": ALGO[kind], "fp": fp, "data": data}, f)
        os.replace(tmp, p)
        trim()
    except OSError:
        pass


def size_bytes() -> int:
    try:
        return sum(p.stat().st_size for p in cache_dir().glob("*.json"))
    except OSError:
        return 0


def clear() -> int:
    n = 0
    for p in cache_dir().glob("*.json"):
        try:
            p.unlink()
            n += 1
        except OSError:
            pass
    return n


def trim(max_bytes: int = 256 * 1024 * 1024) -> None:
    """Quita lo usado hace más tiempo si la caché supera el tope."""
    try:
        files = sorted(cache_dir().glob("*.json"), key=lambda p: p.stat().st_mtime)
        total = sum(p.stat().st_size for p in files)
        while files and total > max_bytes:
            p = files.pop(0)
            total -= p.stat().st_size
            p.unlink(missing_ok=True)
    except OSError:
        pass


# ---------------------------------------------------------------- conversión de los objetos del índice
def index_to_dict(idx) -> dict:
    return asdict(idx)


def index_from_dict(d: dict):
    from ..media import FrameIndex
    return FrameIndex(**{k: d[k] for k in ("times", "keyframes", "types", "exact") if k in d})


def analysis_to_dict(a) -> dict:
    return asdict(a)


def analysis_from_dict(d: dict):
    from dataclasses import fields

    from ..media import FrameAnalysis
    names = {f.name for f in fields(FrameAnalysis)}
    return FrameAnalysis(**{k: v for k, v in d.items() if k in names})
