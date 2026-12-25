"""Huellas digitales de archivos (SHA-256 y MD5). El archivo se abre solo en lectura."""
from __future__ import annotations

import hashlib
import os
import queue
import threading
from typing import Callable

CHUNK = 4 * 1024 * 1024
AHEAD = 4  # bloques leídos por adelantado: 16 MB como mucho


def file_sig(path: str) -> str | None:
    """Firma rápida del contenido en disco (tamaño y fecha de modificación). Si cambia, el archivo se ha
    sustituido o modificado y nada de lo calculado antes (huella, índice, análisis) le corresponde ya."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return f"{st.st_size}:{st.st_mtime_ns}"


def _digest(path: str, algos: tuple[str, ...], progress: Callable[[float], None] | None,
            cancelled: Callable[[], bool] | None) -> list[str] | None:
    """Huellas de un archivo leído UNA vez. None si se cancela.

    Leer y cada huella van en su propio hilo (0.17.0): Python suelta su cerrojo mientras lee y mientras resume, así que
    se hacen a la vez en lugar de una detrás de otra. Todas reciben los mismos bloques y en el mismo orden: el resultado
    es el mismo, bit a bit, que con un solo hilo. En archivos pequeños no compensa y se hace seguido."""
    hs = [getattr(hashlib, a)() for a in algos]
    size = os.path.getsize(path) or 1
    done = 0
    with open(path, "rb") as f:  # solo lectura
        if size <= 2 * CHUNK:
            while buf := f.read(CHUNK):
                if cancelled and cancelled():
                    return None
                for h in hs:
                    h.update(buf)
                done += len(buf)
                if progress:
                    progress(done / size)
            return None if cancelled and cancelled() else [h.hexdigest() for h in hs]
        queues = [queue.Queue(AHEAD) for _ in hs]
        errors: list[BaseException] = []

        def work(h, q):
            while (block := q.get()) is not None:
                if errors:
                    continue  # se sigue vaciando la cola: quien lee no puede quedarse esperando
                try:
                    h.update(block)
                except BaseException as e:  # noqa: BLE001 — se vuelve a lanzar en el hilo que lee
                    errors.append(e)
        threads = [threading.Thread(target=work, args=x, name="huella", daemon=True) for x in zip(hs, queues)]
        for t in threads:
            t.start()
        stopped = False
        try:
            while buf := f.read(CHUNK):
                if errors or (cancelled and cancelled()):
                    stopped = True
                    break
                for q in queues:
                    q.put(buf)
                done += len(buf)
                if progress:
                    progress(done / size)
        finally:
            for q in queues:
                q.put(None)
            for t in threads:
                t.join()
        if errors:
            raise errors[0]
        return None if stopped or (cancelled and cancelled()) else [h.hexdigest() for h in hs]


def file_hashes(path: str, progress: Callable[[float], None] | None = None,
                cancelled: Callable[[], bool] | None = None) -> dict[str, str] | None:
    sig = file_sig(path)
    got = _digest(path, ("sha256", "md5"), progress, cancelled)
    if got is None:
        return None
    after = file_sig(path)
    # si el archivo cambió mientras se leía, la huella no corresponde a ninguna versión concreta
    return {"sha256": got[0], "md5": got[1], "sig": sig if sig == after else None}


def sha256(path: str) -> str:
    h = file_hashes(path)
    return h["sha256"] if h else ""


def sha256_stable(path: str, progress=None, cancelled=None) -> str:
    """SHA-256 completo de una versión concreta del archivo (falla si cambia mientras se lee o se cancela)."""
    sig = file_sig(path)
    got = _digest(path, ("sha256",), progress, cancelled)
    if got is None:
        raise RuntimeError("Operación cancelada")
    if file_sig(path) != sig:
        raise RuntimeError("El archivo de origen cambió mientras se calculaba su huella.")
    return got[0]
