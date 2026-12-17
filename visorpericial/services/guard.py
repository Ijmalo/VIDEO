"""Protección de los originales frente a cualquier escritura (auditoría 0.10.0, hallazgo 01).

Todas las salidas (imágenes, hojas, páginas numeradas, fichas, manifiestos, CSV…) pasan por
`check_dest` antes de crearse y justo antes de publicarse. Se rechaza el destino si es el mismo archivo
que una de las fuentes de la operación o que cualquier original conocido en la sesión (pestañas abiertas
y lista de archivos), comparando la ruta resuelta (enlaces simbólicos, mayúsculas en sistemas que no las
distinguen) y la identidad en disco (enlaces físicos)."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Callable, Iterable

_providers: list[Callable[[], Iterable[str]]] = []
_extra: set[str] = set()


class ProtectedDestination(ValueError, RuntimeError):
    pass


def add_provider(fn: Callable[[], Iterable[str]]) -> None:
    """La ventana principal registra aquí una función que devuelve los originales que conoce."""
    _providers.append(fn)


def remove_provider(fn) -> None:
    if fn in _providers:
        _providers.remove(fn)


def register(*paths: str) -> None:
    for p in paths:
        if p:
            _extra.add(str(p))


def known() -> list[str]:
    out = list(_extra)
    for fn in list(_providers):
        try:
            out += [str(p) for p in fn() if p]
        except Exception:  # un proveedor caído no debe impedir comprobar el resto
            continue
    return out


def _norm(p) -> str:
    try:
        r = Path(p).expanduser().resolve()
    except OSError:
        r = Path(os.path.abspath(str(p)))
    return os.path.normcase(str(r))


def same_file(a, b) -> bool:
    if not a or not b:
        return False
    if _norm(a) == _norm(b):
        return True
    # enlaces físicos y, en macOS y Windows, el mismo nombre con otras mayúsculas
    try:
        return os.path.exists(a) and os.path.exists(b) and os.path.samefile(a, b)
    except OSError:
        return False


def is_protected(dest, sources: Iterable[str | None] = (), include_known: bool = True) -> bool:
    cands = [s for s in sources if s]
    if include_known:
        cands += known()
    return any(same_file(dest, s) for s in cands)


def check_dest(dest, sources: Iterable[str | None] = (), include_known: bool = True) -> None:
    if is_protected(dest, sources, include_known):
        raise ProtectedDestination(f"El destino «{Path(str(dest)).name}» es un archivo original (o el mismo archivo "
                                   "con otro nombre o enlace): no se puede escribir encima. Elija otro nombre.")
